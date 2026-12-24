"""Core tests on fictional data; no network. The folder is really mounted, in a temporary directory."""
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from linux_icloud_drive import cache as cache_mod, client, fs, model  # noqa: E402
from linux_icloud_drive.demo import DemoClient  # noqa: E402


class Names(unittest.TestCase):
    def test_safe_names(self):
        items = [model.Item(str(i), n, False) for i, n in enumerate(["a/b.txt", "x.txt", "x.txt", "..", "ą" * 200 + ".pdf"])]
        names = model.safe_names(items)
        self.assertEqual(len(names), 5)
        self.assertIn("a:b.txt", names)
        self.assertIn("x (2).txt", names)
        self.assertNotIn("..", names)
        self.assertTrue(all(len(n.encode()) <= 255 and "/" not in n for n in names))
        self.assertTrue(any(n.endswith(".pdf") for n in names))


class ReadOnlyList(unittest.TestCase):
    def test_requests(self):
        ok = [("POST", "https://p1-drivews.icloud.com/retrieveItemDetailsInFolders?x=1"),
              ("GET", "https://p1-docws.icloud.com/ws/com.apple.CloudDocs/download/by_id?document_id=1"),
              ("GET", "https://cvws.icloud-content.com/B/abc/file")]
        bad = [("POST", "https://p1-drivews.icloud.com/moveItemsToTrash"), ("POST", "https://p1-drivews.icloud.com/deleteItems"),
               ("POST", "https://p1-drivews.icloud.com/renameItems"), ("POST", "https://p1-drivews.icloud.com/createFolders"),
               ("POST", "https://p1-docws.icloud.com/ws/com.apple.CloudDocs/upload/web"),
               ("POST", "https://p1-docws.icloud.com/ws/com.apple.CloudDocs/update/documents"),
               ("POST", "https://idmsa.apple.com/appleauth/auth/signin/init"), ("PUT", "https://cvws.icloud-content.com/x"),
               ("GET", "http://cvws.icloud-content.com/x"), ("GET", "https://evil-icloud.com/download/by_id"),
               ("GET", "https://icloud.com.example.org/download/by_id")]
        for r in ok:
            client.check_request(*r)
        for r in bad:
            with self.assertRaises(model.ReadOnlyViolation, msg=r):
                client.check_request(*r)


class Mounted(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.path = base / "iCloud Drive"
        self.demo = DemoClient()
        self.cache = cache_mod.Cache(base / "cache", 50 * 1024 * 1024)
        self.errors = []
        self.mount = fs.Mount(self.demo, self.cache, self.path, self.errors.append)

    def tearDown(self):
        self.mount.stop()
        self.assertIsNone(fs.is_mounted(str(self.path)))
        self.assertEqual(list(self.path.iterdir()), [])
        self.tmp.cleanup()

    def opens(self):
        return [c for c in self.demo.calls if c.startswith("open")]

    def test_list_and_read(self):
        self.assertEqual(sorted(os.listdir(self.path)), ["Dokumenty", "Film.bin", "Pages", "Przepisy"])
        self.assertEqual((self.path / "Przepisy/Strudel.md").read_bytes(), self.demo.tree["Przepisy"]["Strudel.md"])
        self.assertEqual((self.path / "Film.bin").read_bytes(), self.demo.tree["Film.bin"])
        (self.path / "Film.bin").read_bytes()
        self.assertEqual(self.opens().count("open Film.bin"), 1)        # second read came from the cache

    def test_nothing_can_be_changed(self):
        before = repr(self.demo.tree)
        f = self.path / "Przepisy/Strudel.md"
        for action in (lambda: f.write_text("x"), f.unlink, lambda: f.rename(self.path / "y"), lambda: f.chmod(0o777),
                       lambda: (self.path / "new").mkdir(), lambda: (self.path / "new.txt").write_text("x"),
                       lambda: (self.path / "Dokumenty/Archiwum").rmdir(), lambda: os.truncate(f, 0),
                       lambda: os.utime(f), lambda: f.open("a")):
            with self.assertRaises(OSError):
                action()
        self.assertEqual(repr(self.demo.tree), before)

    def test_browsing_downloads_nothing(self):
        for folder in ("", "Dokumenty", "Przepisy", "Pages"):
            subprocess.run(["gio", "list", "-l", "-a", "*", self.path / folder], check=True, capture_output=True)
        out = subprocess.run(["gio", "info", self.path / "Przepisy/Strudel.md"], check=True, capture_output=True, text=True).stdout
        self.assertIn("text/markdown", out)
        self.assertEqual(self.opens(), [])

    def test_treated_as_remote(self):
        out = subprocess.run(["gio", "info", "-f", self.path], check=True, capture_output=True, text=True).stdout
        self.assertRegex(out, "filesystem::remote: TRUE")
        self.assertRegex(out, "filesystem::readonly: TRUE")

    def test_offline(self):
        os.listdir(self.path)
        (self.path / "Przepisy/Strudel.md").read_bytes()
        self.demo.offline = True
        self.mount.refresh()
        time.sleep(0.2)
        self.assertEqual(len(os.listdir(self.path)), 4)                  # last known listing
        self.assertTrue((self.path / "Przepisy/Strudel.md").read_bytes())  # downloaded earlier
        with self.assertRaises(OSError):
            (self.path / "Film.bin").read_bytes()
        self.assertTrue(any(isinstance(e, model.Offline) for e in self.errors))

    def test_remote_change_after_refresh(self):
        f = self.path / "Przepisy/Strudel.md"
        f.read_bytes()
        self.demo.tree["Przepisy"]["Strudel.md"] = b"nowa, dluzsza wersja przepisu na strudel\n"
        self.demo.tree["Nowy"] = {}
        self.mount.refresh()
        time.sleep(fs.KERNEL_TTL + 0.5)
        self.assertIn("Nowy", os.listdir(self.path))
        self.assertEqual(f.read_bytes(), b"nowa, dluzsza wersja przepisu na strudel\n")

    def test_size_differs_from_listing(self):
        real = self.demo.open
        self.demo.open = lambda item: (3, iter([b"abc"]), lambda: None) if item.name == "Notatka.pages" else real(item)
        f = self.path / "Pages/Notatka.pages"
        self.assertGreater(f.stat().st_size, 3)
        self.assertEqual(f.read_bytes(), b"abc")
        self.assertEqual(f.stat().st_size, 3)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, name, size):
        return model.Item(name, name, False, size, 1.0, "v1")

    def fetch(self, cache, name, data):
        h = cache.open(self.item(name, len(data)), lambda: (len(data), iter([data]), lambda: None))
        got = h.read(0, len(data))
        while not getattr(h, "done", True):
            time.sleep(0.01)
        cache.release(h)
        return got

    def test_limit_drops_oldest(self):
        cache = cache_mod.Cache(self.folder, 250)
        for i, name in enumerate("abc"):
            self.fetch(cache, name, bytes([i]) * 100)
            time.sleep(0.02)
        self.assertEqual(cache.used(), 200)
        self.assertFalse((self.folder / cache.key(self.item("a", 100))).exists())

    def test_interrupted_download_is_not_kept(self):
        cache = cache_mod.Cache(self.folder, 10 ** 9)

        def broken():
            yield b"x" * 10
            raise model.Offline()
        h = cache.open(self.item("a", 100), lambda: (100, broken(), lambda: None))
        with self.assertRaises(model.Offline):
            h.read(0, 100)
        cache.release(h)
        self.assertEqual(list(self.folder.iterdir()), [])
        short = cache.open(self.item("a", 100), lambda: (100, iter([b"x" * 10]), lambda: None))
        with self.assertRaises(model.DriveError):
            short.read(0, 100)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_read_while_downloading_shared_and_cancel(self):
        cache = cache_mod.Cache(self.folder, 10 ** 9)
        gate, starts = threading.Event(), []

        def chunks():
            yield b"start"
            gate.wait(5)
            yield b"-end!"

        def start():
            starts.append(1)
            return 10, chunks(), gate.set
        a = cache.open(self.item("a", 10), start)
        b = cache.open(self.item("a", 10), start)
        self.assertEqual(a.read(0, 5), b"start")                         # before the download is complete
        self.assertEqual(len(starts), 1)
        cache.release(a)
        self.assertFalse(b.cancelled)
        cache.release(b)
        self.assertTrue(b.cancelled)
        time.sleep(0.2)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.fetch(cache, "a", b"0123456789"), b"0123456789")


class MountPoint(unittest.TestCase):
    def test_never_hides_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "moje.txt").write_text("x")
            with self.assertRaises(fs.MountError):
                fs.prepare(tmp)
            self.assertEqual(os.listdir(tmp), ["moje.txt"])


if __name__ == "__main__":
    unittest.main()
