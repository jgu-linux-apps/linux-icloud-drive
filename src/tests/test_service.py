"""Account logic on fictional data: how often a password is sent, and what happens around it. No network."""
import json
import pathlib
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from linux_icloud_drive import client as client_mod, fs, model, service as service_mod  # noqa: E402
from linux_icloud_drive.config import Settings  # noqa: E402
from linux_icloud_drive.demo import DemoClient  # noqa: E402

ID = "demo@example.com"
service_mod.Keyring = None          # the real system keyring is out of reach for tests


class FakeKeyring(dict):
    def get(self, k):
        return dict.get(self, k, "")

    def set(self, k, v):
        self[k] = v

    def delete(self, k):
        self.pop(k, None)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self.tmp.name)
        self.settings = Settings(self.base / "config/settings.json")
        self.settings.set(folder=str(self.base / "iCloud Drive"))
        self.client, self.keyring, self.now = DemoClient(), FakeKeyring(), 1_000_000.0
        self.service = service_mod.Service(self.settings, self.client, keyring=self.keyring,
                                           cache_dir=self.base / "cache", clock=lambda: self.now,
                                           photos_dir=self.base / "photos")

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def sign_in(self, password="demo", code="123456"):
        self.service.sign_in(ID, password).result(20)
        if self.service.state == "code":
            self.service.send_code(code).result(20)

    def attempts(self):
        return self.client.calls.count("sign_in")


class Account(Base):
    def test_sign_in_opens_folder(self):
        self.sign_in()
        self.assertEqual(self.service.state, "connected")
        self.assertTrue((self.base / "iCloud Drive/Przepisy/Strudel.md").exists())
        self.assertEqual(self.keyring, {ID: "demo"})
        text = self.settings.path.read_text()
        self.assertNotIn("demo\"", text.replace(ID, ""))
        self.assertEqual(stat.S_IMODE(self.settings.path.stat().st_mode), 0o600)

    def test_wrong_passwords_stop_after_two(self):
        self.keyring[ID] = "old"
        self.sign_in("bad")
        self.assertEqual((self.service.state, self.service.problem), ("signed-out", "wrong-password"))
        self.assertEqual(self.keyring, {})                       # a rejected password is not kept
        self.sign_in("bad")
        self.assertEqual(self.service.problem, "pause")
        for _ in range(5):
            self.sign_in("bad")
            self.sign_in("demo")
        self.assertEqual(self.attempts(), 2)                     # nothing more was sent
        restarted = service_mod.Service(Settings(self.settings.path), self.client, keyring=self.keyring,
                                        cache_dir=self.base / "cache2", clock=lambda: self.now)
        self.assertGreater(restarted.pause_left(), 0)            # a restart does not lift the pause
        restarted.close()
        self.now += service_mod.PAUSE + 1
        self.sign_in("demo")
        self.assertEqual(self.service.state, "connected")
        self.assertEqual(self.settings["wrong_passwords"], 0)

        self.settings.set(wrong_passwords=2, wrong_password_at=self.now)
        self.service.sign_in(ID, "demo", ignore_pause=True).result(20)      # only after the user confirms
        self.assertEqual(self.attempts(), 4)

    def test_photos_session(self):
        photos = self.base / "photos"
        self.assertFalse(self.service.photos_available())
        (photos / "session").mkdir(parents=True)
        (photos / "config.json").write_text(json.dumps({"apple_id": ID}))
        self.assertFalse(self.service.photos_available())
        for suffix in ("session", "cookiejar"):
            (photos / "session" / f"demoexamplecom.{suffix}").write_text("x")
        self.assertTrue(self.service.photos_available())
        self.service.use_photos().result(20)
        self.assertEqual(self.service.state, "connected")
        self.assertEqual(self.attempts(), 0)                     # no password was involved
        self.service.sign_out().result(20)
        self.assertTrue(self.service.photos_available())         # Photos keeps its session
        self.client.resume = lambda apple_id: False
        self.service.use_photos().result(20)
        self.assertEqual((self.service.state, self.service.problem), ("signed-out", "photos-expired"))

    def test_expired_session_never_sends_password(self):
        self.sign_in()
        before = self.attempts()
        self.client.resume = lambda apple_id: False
        for _ in range(3):
            self.service.connect().result(20)
        self.assertEqual((self.service.state, self.service.problem), ("signed-out", "expired"))
        self.assertEqual(self.attempts(), before)

    def test_apple_unavailable_is_not_a_wrong_password(self):
        self.client.sign_in = mock.Mock(side_effect=model.Offline())
        self.sign_in()
        self.assertEqual(self.service.problem, "unavailable")
        self.assertEqual(self.settings["wrong_passwords"], 0)
        self.assertEqual(self.client.sign_in.call_count, 1)

    def test_wrong_code_then_right_code(self):
        self.sign_in(code="000000")
        self.assertEqual((self.service.state, self.service.problem), ("code", "wrong-code"))
        self.service.send_code("123456").result(20)
        self.assertEqual(self.service.state, "connected")
        self.assertEqual(self.attempts(), 1)

    def test_offline_and_back(self):
        self.settings.set(apple_id=ID, signed_in_at=1)
        self.client.resume = mock.Mock(side_effect=model.Offline())
        self.service.connect().result(20)
        self.assertEqual(self.service.state, "offline")
        self.assertIsNotNone(self.service._timer)
        self.client.resume = lambda apple_id: True
        self.service.connect().result(20)
        self.assertEqual(self.service.state, "connected")
        self.assertEqual(self.attempts(), 0)

    def test_sign_out_cleans_up(self):
        self.sign_in()
        (self.base / "iCloud Drive/Przepisy/Strudel.md").read_bytes()
        time.sleep(0.2)
        self.assertGreater(self.service.cache.used(), 0)
        self.service.sign_out().result(20)
        self.assertEqual((self.service.state, self.keyring, self.service.cache.used()), ("signed-out", {}, 0))
        self.assertIn("forget", self.client.calls)
        self.assertIsNone(fs.is_mounted(self.settings["folder"]))

    def test_eject_outside_and_reconnect(self):
        import subprocess
        self.sign_in()
        subprocess.run([fs.FUSERMOUNT, "-u", self.settings["folder"]], check=True)
        for _ in range(50):
            if self.service.state == "disconnected":
                break
            time.sleep(0.1)
        self.assertEqual(self.service.state, "disconnected")
        self.service.connect().result(20)
        self.assertEqual(self.service.state, "connected")

    def test_folder_with_files_is_refused(self):
        folder = self.base / "pelny"
        folder.mkdir()
        (folder / "moje.txt").write_text("x")
        self.sign_in()
        self.service.set_folder(folder).result(20)
        self.assertEqual((self.service.state, self.service.problem), ("disconnected", "not-empty"))
        self.assertEqual((folder / "moje.txt").read_text(), "x")


class Client(unittest.TestCase):
    """ICloudClient with pyicloud's network methods replaced."""

    def setUp(self):
        from pyicloud.base import PyiCloudService
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = pathlib.Path(self.tmp.name) / "session"
        self.folder.mkdir()
        self.client = client_mod.ICloudClient(self.folder)
        self.cls = PyiCloudService
        name = "".join(c for c in ID if c.isalnum() or c == "_")
        (self.folder / f"{name}.session").write_text(json.dumps({"session_token": "x", "client_id": "c"}))
        self.trusted = {"hsaTrustedBrowser": True, "dsInfo": {"dsid": "1"}, "webservices": {}}

    def tearDown(self):
        self.tmp.cleanup()

    def patch(self, **methods):
        for name, value in methods.items():
            p = mock.patch.object(self.cls, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_resume(self):
        from pyicloud import exceptions as px
        srp, renew = mock.Mock(), mock.Mock()
        self.patch(_srp_authentication=srp, _validate_token=mock.Mock(return_value=self.trusted), _authenticate_with_token=renew)
        self.assertTrue(self.client.resume(ID))
        self.patch(_validate_token=mock.Mock(side_effect=px.PyiCloudConnectionException("x")))
        with self.assertRaises(model.Offline):
            self.client.resume(ID)
        renew.assert_not_called()
        self.patch(_validate_token=mock.Mock(side_effect=px.PyiCloudAPIResponseException("Missing", 421)),
                   _authenticate_with_token=mock.Mock(side_effect=px.PyiCloudFailedLoginException("Invalid authentication token.")))
        self.assertFalse(self.client.resume(ID))
        srp.assert_not_called()                                   # resuming never uses a password
        self.assertFalse(self.client._signing_in)

    def test_sign_in_errors(self):
        from pyicloud import exceptions as px

        def failing(code):
            error = px.PyiCloudFailedLoginException("Invalid email/password combination.")
            error.__cause__ = px.PyiCloudAPIResponseException("x", code)
            return mock.Mock(side_effect=error)
        for code, expected in ((401, model.WrongPassword), (503, model.Offline), (403, model.DriveError)):
            call = failing(code)
            self.patch(authenticate=call)
            with self.assertRaises(expected) as caught:
                self.client.sign_in(ID, "secret-password")
            self.assertEqual(call.call_count, 1)
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIsInstance(caught.exception, model.WrongPassword if code != 401 else model.Offline)
            self.assertIsNone(self.client.api._password_raw)
            self.assertFalse(self.client._signing_in)

    def test_adopt_copies_privately(self):
        source = pathlib.Path(self.tmp.name) / "photos"
        source.mkdir()
        files = [source / "a.session", source / "a.cookiejar"]
        for f in files:
            f.write_text("token")
            f.chmod(0o664)
        self.client.adopt(files)
        for f in files:
            copy = self.folder / f.name
            self.assertEqual((copy.read_text(), stat.S_IMODE(copy.stat().st_mode)), ("token", 0o600))
            self.assertEqual(f.read_text(), "token")

    def test_apple_code_is_found(self):
        from pyicloud import exceptions as px
        error = px.PyiCloudFailedLoginException("Invalid")
        error.__cause__ = px.PyiCloudAPIResponseException('{ "serviceErrors" : [ { "code" : "-20283" } ] }', 401)
        self.assertEqual(client_mod._codes(error), {"401", "-20283"})

    def test_requests_are_stopped_before_sending(self):
        import requests
        with mock.patch.object(requests.Session, "send") as send:
            self.client._create(ID)
            for url in ("https://p1-drivews.icloud.com/moveItemsToTrash", "https://idmsa.apple.com/appleauth/auth/signin/init"):
                with self.assertRaises(model.ReadOnlyViolation):
                    self.client.api.session.post(url, json={})
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
