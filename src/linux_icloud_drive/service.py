"""Connects the parts: account, folder, cache and state. No GTK here.

All account work runs in one worker thread, so two sign-ins can never overlap. A password is sent only
from `sign_in`, which only the user's click calls.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import BIN_NAME
from .cache import Cache
from .client import photos_account
from .config import CACHE_DIR, CONFIG_DIR, PHOTOS_DIR
from .fs import Mount, MountError
from .model import AccountLocked, DriveError, Offline, SignInNeeded, WrongPassword

log = logging.getLogger(__name__)
GB = 1024 ** 3
MAX_WRONG = 2                 # wrong passwords in a row before a pause
PAUSE = 3600                  # seconds
RETRY_OFFLINE = 60


class Keyring:
    """The password in the system keyring. A missing or locked keyring is not an error."""

    def get(self, apple_id):
        try:
            import keyring
            return keyring.get_password(BIN_NAME, apple_id) or ""
        except Exception as error:                   # noqa: BLE001
            log.info("keyring: %s", type(error).__name__)
            return ""

    def set(self, apple_id, password):
        try:
            import keyring
            if type(keyring.get_keyring()).__module__.startswith("keyrings.alt"):
                return False                         # plain-text files are not an option
            keyring.set_password(BIN_NAME, apple_id, password)
            return True
        except Exception as error:                   # noqa: BLE001
            log.info("keyring: %s", type(error).__name__)
            return False

    def delete(self, apple_id):
        try:
            import keyring
            if keyring.get_password(BIN_NAME, apple_id) is not None:
                keyring.delete_password(BIN_NAME, apple_id)
        except Exception as error:                   # noqa: BLE001
            log.info("keyring: %s", type(error).__name__)


class Service:
    """state: signed-out | connecting | code | connected | offline | disconnected | error
    problem: "" or a key the window turns into a sentence."""

    def __init__(self, settings, client, changed=lambda: None, keyring=None, cache_dir=None, clock=time.time,
                 photos_dir=PHOTOS_DIR):
        self.settings, self.client, self.changed = settings, client, changed
        self.keyring = Keyring() if keyring is None else keyring
        self.clock = clock
        self.photos_dir = photos_dir
        self.cache = Cache(cache_dir or CACHE_DIR / "files", settings["cache_gb"] * GB)
        self.state, self.problem = "signed-out", ""
        self.mount = None
        self._pending = None          # (apple_id, password, remember) while a code is awaited
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="account")
        self._timer = None
        self._recovering = False
        self._closed = False

    def _set(self, state, problem=""):
        if (state, problem) != (self.state, self.problem):
            self.state, self.problem = state, problem
            log.info("state: %s %s", state, problem)
        self.changed()

    def _do(self, function, *args):
        def run():
            try:
                function(*args)
            except Exception:                        # noqa: BLE001 - never leave the window waiting
                log.exception("unexpected")
                self._set("error", "unexpected")
        if not self._closed:
            return self._worker.submit(run)

    # ---------------------------------------------------------------- connect
    def start(self):
        if self.settings["apple_id"]:
            self.connect()

    def connect(self):
        self._set("connecting")
        return self._do(self._connect)

    def _connect(self):
        self._cancel_timer()
        try:
            if self.client.resume(self.settings["apple_id"]):
                self._open_folder()
            else:
                self._set("signed-out", "expired" if self.had_session() else "")
        except Offline:
            self._set("offline")
            self._retry_later()
        except AccountLocked:
            self._set("signed-out", "locked")

    def _open_folder(self):
        try:
            if self.mount:
                self.client.root()
                self.mount.refresh()
            else:
                self.mount = Mount(self.client, self.cache, self.settings["folder"], self._folder_error, self._folder_ended)
            self._set("connected")
        except MountError as error:
            self._set("disconnected", str(error) if str(error) in ("busy", "not-empty") else "mount")
        except Offline:
            self._set("offline")
            self._retry_later()
        except SignInNeeded:
            self._set("signed-out", "expired")
        except DriveError as error:
            log.warning("drive: %s", error)
            self._set("error", "drive")

    def _retry_later(self):
        self._cancel_timer()
        if not self._closed:
            self._timer = threading.Timer(RETRY_OFFLINE, self._do, (self._connect,))
            self._timer.daemon = True
            self._timer.start()

    def _cancel_timer(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None

    def _folder_error(self, error):
        """Called from the folder's threads when iCloud failed; renews the session once, without a password."""
        if isinstance(error, (SignInNeeded, Offline)) and self.state == "connected" and not self._recovering:
            self._recovering = True
            self._do(self._recover)

    def _recover(self):
        try:
            if self.state == "connected":
                self._connect()
        finally:
            self._recovering = False

    def _folder_ended(self):
        """The folder was unmounted from outside, e.g. with Eject in Files."""
        if self.mount and not self._closed:
            self.mount = None
            self._set("disconnected")

    def disconnect(self):
        return self._do(self._disconnect)

    def _disconnect(self):
        self._cancel_timer()
        self._unmount()
        self._set("disconnected")

    def _unmount(self):
        mount, self.mount = self.mount, None
        if mount:
            mount.stop()

    def refresh(self):
        if self.mount:
            self.mount.refresh()

    # ---------------------------------------------------------------- sign-in
    def pause_left(self):
        """Seconds until another password may be tried, so that Apple does not lock the account."""
        if self.settings["wrong_passwords"] < MAX_WRONG:
            return 0
        left = self.settings["wrong_password_at"] + PAUSE - self.clock()
        return left if 0 < left <= PAUSE else 0

    def had_session(self):
        return bool(self.settings["signed_in_at"] or self.settings["via_photos"])

    def photos_available(self):
        return photos_account(self.photos_dir) is not None

    def use_photos(self):
        """Continue with the session of Linux iCloud Photos: no password, no code."""
        self._set("connecting")
        return self._do(self._use_photos)

    def _use_photos(self):
        self._cancel_timer()
        account = photos_account(self.photos_dir)
        if account:
            apple_id, files = account
            try:
                self.client.adopt(files)
                if self.client.resume(apple_id):
                    self.settings.set(apple_id=apple_id, via_photos=True, signed_in_at=0)
                    self._open_folder()
                    return
            except Offline:
                self._set("signed-out", "unavailable")
                return
            except (AccountLocked, OSError) as error:
                log.warning("photos session: %s", type(error).__name__)
            self.client.forget()
        self._set("signed-out", "photos-expired")

    def sign_in(self, apple_id, password, remember=True, ignore_pause=False):
        """ignore_pause: the user has read the warning and wants to try anyway."""
        self._set("connecting")
        return self._do(self._sign_in, apple_id.strip(), password, remember, ignore_pause)

    def _sign_in(self, apple_id, password, remember, ignore_pause=False):
        self._cancel_timer()
        if self.pause_left() and not ignore_pause:
            self._set("signed-out", "pause")
            return
        if self.settings["wrong_passwords"] >= MAX_WRONG and not self.pause_left():
            self.settings.set(wrong_passwords=0)             # the pause is over
        self.settings.set(apple_id=apple_id)
        try:
            result = self.client.sign_in(apple_id, password)
        except WrongPassword:
            self.settings.set(wrong_passwords=self.settings["wrong_passwords"] + 1, wrong_password_at=self.clock())
            self.keyring.delete(apple_id)
            self._set("signed-out", "pause" if self.pause_left() else "wrong-password")
            return
        except AccountLocked:
            self._set("signed-out", "locked")
            return
        except Offline:
            self._set("signed-out", "unavailable")
            return
        except DriveError as error:
            log.warning("sign-in: %s", error)
            self._set("signed-out", "sign-in-failed")
            return
        self.settings.set(wrong_passwords=0)
        self._pending = (apple_id, password, remember)
        if result == "2fa":
            self._set("code")
        else:
            self._signed_in()

    def send_code(self, code):
        self._set("connecting")
        return self._do(self._send_code, code.strip())

    def _send_code(self, code):
        try:
            accepted = self.client.verify_code(code)
        except Offline:
            self._set("code", "unavailable")
            return
        except DriveError as error:
            log.warning("code: %s", error)
            self._pending = None
            self._set("signed-out", "sign-in-failed")
            return
        if accepted:
            self._signed_in()
        else:
            self._set("code", "wrong-code")

    def cancel_code(self):
        self._pending = None
        self._set("signed-out")

    def _signed_in(self):
        (apple_id, password, remember), self._pending = self._pending, None
        if remember:
            self.keyring.set(apple_id, password)
        else:
            self.keyring.delete(apple_id)
        self.settings.set(signed_in_at=self.clock(), via_photos=False)
        self._open_folder()

    def sign_out(self):
        return self._do(self._sign_out)

    def _sign_out(self):
        self._cancel_timer()
        self._unmount()
        self.client.forget()
        self.keyring.delete(self.settings["apple_id"])
        self.cache.clear()                                   # another account must not see these files
        self.settings.set(apple_id="", signed_in_at=0, via_photos=False)
        self._set("signed-out")

    # ---------------------------------------------------------------- settings
    def set_folder(self, path):
        return self._do(self._set_folder, str(path))

    def _set_folder(self, path):
        connected = self.mount is not None
        self._unmount()
        self.settings.set(folder=path)
        if connected or self.state == "disconnected":
            self._open_folder()
        else:
            self.changed()

    def set_cache_gb(self, value):
        self.settings.set(cache_gb=int(value))
        self.cache.set_limit(int(value) * GB)

    def close(self):
        self._closed = True
        self._cancel_timer()
        self._unmount()
        self._worker.shutdown(wait=False, cancel_futures=True)


def session_dir():
    return CONFIG_DIR / "session"
