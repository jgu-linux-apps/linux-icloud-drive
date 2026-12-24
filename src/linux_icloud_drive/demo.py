"""Fictional iCloud Drive used by tests and screenshots (LINUX_ICLOUD_DRIVE_DEMO=1). Never contacts Apple."""
import time

from .model import Item, Offline, WrongPassword

T0 = 1_780_000_000


class DemoClient:
    def __init__(self, tree=None, chunk=64 * 1024, delay=0.0):
        self.tree = tree if tree is not None else {
            "Dokumenty": {"Innsbruck – plan.txt": b"Dzien 1: Nordkette\nDzien 2: Altstadt\n",
                          "Lista zakupow.txt": b"chleb\nmaslo\n", "Archiwum": {}},
            "Przepisy": {"Strudel.md": b"# Strudel\n\njablka, cynamon\n"},
            "Pages": {"Notatka.pages": b"PK\x03\x04" + b"demo" * 500},
            "Film.bin": bytes(range(256)) * 4096,
        }
        self.chunk, self.delay = chunk, delay
        self.offline = False
        self.calls = []

    def resume(self, apple_id):
        return True

    def sign_in(self, apple_id, password):
        self.calls.append("sign_in")
        if password != "demo":
            raise WrongPassword()
        return "2fa"

    def verify_code(self, code):
        return code == "123456"

    def adopt(self, files):
        self.calls.append("adopt")

    def forget(self):
        self.calls.append("forget")

    def _item(self, path, name, value):
        folder = isinstance(value, dict)
        return Item("/".join((path, name)), name, folder, 0 if folder else len(value), T0,
                    "" if folder else str(hash(value)), {"value": value})

    def root(self):
        return self._item("", "root", self.tree)

    def list(self, item):
        self.calls.append("list " + item.name)
        if self.offline:
            raise Offline()
        return [self._item(item.id, n, v) for n, v in item.raw["value"].items()]

    def open(self, item):
        self.calls.append("open " + item.name)
        if self.offline:
            raise Offline()
        data = item.raw["value"]

        def chunks():
            for i in range(0, len(data), self.chunk):
                if self.delay:
                    time.sleep(self.delay)
                if self.offline:
                    raise Offline()
                yield data[i:i + self.chunk]
        return len(data), chunks(), lambda: None
