"""iCloud access through pyicloud.

Two safety rules live here:
* outside of sign-in, only requests on the read-only list leave this computer (see `check_request`);
* a password is sent only by `sign_in`, once per call. Nothing in this module retries a sign-in.
"""
import logging
import json
import pathlib
import re
import shutil
import threading
from datetime import timezone
from urllib.parse import urlsplit

from .model import (AccountLocked, DriveError, Item, Offline, ReadOnlyViolation, SignInNeeded, WrongPassword)

log = logging.getLogger(__name__)

API_POST = ("/validate", "/requestWebAccessState", "/requestPCS", "/enableDeviceConsentForPCS",
            "/retrieveItemDetailsInFolders")
TIMEOUT = (15, 60)
CHUNK = 256 * 1024


def _in_domain(host, *domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def check_request(method, url):
    """Raise unless the request only reads iCloud Drive."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "https":
        if method == "POST" and _in_domain(host, "icloud.com") and parts.path.endswith(API_POST):
            return
        if method == "GET" and _in_domain(host, "icloud.com") and "/download/by_id" in parts.path:
            return
        if method == "GET" and _in_domain(host, "icloud-content.com"):
            return
    raise ReadOnlyViolation(f"{method} {host}/.../{parts.path.rsplit('/', 1)[-1][:40]}")


def _codes(error):
    """Every status or service code found in an exception and its causes."""
    found, seen = set(), set()
    queue = [error]
    while queue:
        e = queue.pop()
        if not isinstance(e, BaseException) or id(e) in seen:
            continue
        seen.add(id(e))
        for value in (getattr(e, "code", None), getattr(getattr(e, "response", None), "status_code", None)):
            if value is not None:
                found.add(str(value))
        found.update(re.findall(r'"code"\s*:\s*"(-?\d+)"', str(e)))     # Apple's own code inside the answer
        queue += [e.__cause__, *e.args]
    return found


def translate(error):
    """pyicloud / requests exception -> one of our errors. Messages never contain account data."""
    from pyicloud import exceptions as px
    import requests

    if isinstance(error, DriveError):
        return error
    codes = _codes(error)
    kind = type(error).__name__
    if isinstance(error, px.PyiCloudAccountLockedException):
        return AccountLocked(kind)
    if isinstance(error, (px.PyiCloudConnectionException, requests.RequestException)):
        return Offline(kind)
    if codes & {"500", "502", "503", "504", "429"}:
        return Offline(f"{kind} {'/'.join(sorted(codes))}")
    if isinstance(error, (px.PyiCloudAuthRequiredException, px.PyiCloud2FARequiredException,
                          px.PyiCloud2SARequiredException, px.TokenException)) or codes & {"401", "421", "450"}:
        return SignInNeeded(kind)
    return DriveError(f"{kind} {'/'.join(sorted(codes))}".strip())


def photos_account(photos_dir):
    """(Apple ID, session files) of a signed-in Linux iCloud Photos, or None. Reads names only, no tokens."""
    photos_dir = pathlib.Path(photos_dir)
    try:
        apple_id = json.loads((photos_dir / "config.json").read_text(encoding="utf-8")).get("apple_id") or ""
    except (OSError, ValueError, AttributeError):
        return None
    stem = "".join(re.findall(r"\w", apple_id))
    files = [photos_dir / "session" / (stem + suffix) for suffix in (".session", ".cookiejar")]
    return (apple_id, files) if stem and all(f.is_file() for f in files) else None


def to_item(node):
    data = node.data
    when = node.date_modified or node.date_changed
    name = node.name[:-1] if data.get("extension") == "" and node.name.endswith(".") else node.name
    return Item(id=data.get("drivewsid") or data["docwsid"], name=name, is_dir=node.type != "file",
                size=int(data.get("size") or 0),
                mtime=when.replace(tzinfo=when.tzinfo or timezone.utc).timestamp() if when else 0.0,
                version=str(data.get("etag") or ""), raw={k: v for k, v in data.items() if k != "items"})


class ICloudClient:
    """`folder` keeps pyicloud's cookies and session tokens (0700, files 0600)."""

    def __init__(self, folder):
        self.folder = pathlib.Path(folder)
        self.api = None
        self._lock = threading.RLock()           # pyicloud's session object is not thread-safe
        self._signing_in = False

    # ---------------------------------------------------------------- session
    def _create(self, apple_id, password=None):
        from pyicloud import PyiCloudService

        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder.chmod(0o700)
        self.api = PyiCloudService(apple_id, password, cookie_directory=str(self.folder), authenticate=False)
        self._guard(self.api.session)

    def _guard(self, session):
        send, save = session.send, session._save_session_data

        def guarded_send(request, **kwargs):
            if not self._signing_in:
                check_request(request.method, request.url)
            if kwargs.get("timeout") is None:
                kwargs["timeout"] = TIMEOUT
            return send(request, **kwargs)

        def private_save():
            save()
            for path in (session.session_path, session.cookiejar_path):
                try:
                    pathlib.Path(path).chmod(0o600)
                except OSError:
                    pass

        session.send = guarded_send
        session._save_session_data = private_save

    def resume(self, apple_id):
        """Use or renew the saved session. False if a sign-in is needed; never sends a password.

        Being offline raises Offline: it must not look like an expired session."""
        with self._lock:
            try:
                self._create(apple_id)
                if not self.api.session.data.get("session_token"):
                    return False
                try:
                    self.api.data = self.api._validate_token()
                    self.api._update_state()
                except Exception as error:
                    if isinstance(translate(error), (Offline, AccountLocked)):
                        raise
                    self._signing_in = True
                    try:
                        self.api._authenticate_with_token()     # session token only, no password
                    finally:
                        self._signing_in = False
                return bool(self.api.is_trusted_session)
            except Exception as error:
                translated = translate(error)
                if isinstance(translated, (Offline, AccountLocked)):
                    raise translated from None
                log.info("saved session not usable: %s", translated)
                return False

    def sign_in(self, apple_id, password):
        """One sign-in attempt. Returns "ok" or "2fa"."""
        from pyicloud import exceptions as px

        with self._lock:
            self._create(apple_id, password)
            self._signing_in = True
            try:
                self.api.authenticate()
            except px.PyiCloudFailedLoginException as error:
                translated = translate(error)
                if isinstance(translated, (AccountLocked, Offline)):
                    raise translated from None
                log.warning("sign-in rejected, codes %s", sorted(_codes(error)))
                # Only a refusal by Apple is a wrong password; anything else is an unknown failure.
                if _codes(error) & {"401", "-20101", "-20283"}:
                    raise WrongPassword() from None
                raise DriveError(str(translated)) from None
            except Exception as error:
                raise translate(error) from None
            finally:
                self._signing_in = False
                self.api._password_raw = None      # keep it in memory no longer than needed
            return "2fa" if self.api.requires_2fa else "ok"

    def verify_code(self, code):
        with self._lock:
            self._signing_in = True
            try:
                return bool(self.api.validate_2fa_code(code))
            except Exception as error:
                raise translate(error) from None
            finally:
                self._signing_in = False

    def adopt(self, files):
        """Copy the session of Linux iCloud Photos; its own files are only read."""
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.folder.chmod(0o700)
            for source in files:
                target = self.folder / source.name
                target.unlink(missing_ok=True)
                target.touch(mode=0o600)
                shutil.copyfile(source, target)

    def forget(self):
        """Remove the local session. Does not contact Apple."""
        with self._lock:
            if self.folder.is_dir():
                for path in self.folder.iterdir():
                    if path.suffix in (".session", ".cookiejar"):
                        path.unlink(missing_ok=True)
            self.api = None

    # ---------------------------------------------------------------- reading
    def root(self):
        with self._lock:
            try:
                self._drive = self.api.drive
                return to_item(self._drive.root)
            except Exception as error:
                raise translate(error) from None

    def list(self, item):
        from pyicloud.services.drive import DriveNode

        with self._lock:
            try:
                node = DriveNode(self._drive, dict(item.raw))
                return [to_item(child) for child in node.get_children(force=True)]
            except Exception as error:
                raise translate(error) from None

    def open(self, item):
        """Start a download. Returns (size or None, iterator of byte chunks, close function)."""
        from pyicloud.services.drive import DriveNode

        if not item.size:
            return 0, iter(()), lambda: None
        with self._lock:
            try:
                response = DriveNode(self._drive, item.raw).open(
                    stream=True, headers={"Accept-Encoding": "identity"})
                response.raise_for_status()
            except Exception as error:
                raise translate(error) from None
        length = response.headers.get("Content-Length")
        encoded = response.headers.get("Content-Encoding", "identity") != "identity"
        return (int(length) if length and not encoded else None), self._chunks(response), response.close

    @staticmethod
    def _chunks(response):
        try:
            yield from response.iter_content(CHUNK)
        except Exception as error:
            raise translate(error) from None
