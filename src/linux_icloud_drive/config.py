"""Settings (JSON) and XDG paths."""
import json
import os
import pathlib

from . import BIN_NAME

HOME = pathlib.Path.home()
CONFIG_DIR = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / BIN_NAME
CACHE_DIR = pathlib.Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / BIN_NAME

PHOTOS_DIR = CONFIG_DIR.parent / "linux-icloud-photos"

DEFAULTS = {
    "apple_id": "",
    "folder": str(HOME / "iCloud Drive"),
    "cache_gb": 5,
    "autostart": False,
    "theme": "aurora",            # aurora | system
    "signed_in_at": 0,            # time of the last sign-in with a code
    "via_photos": False,          # the session was copied from Linux iCloud Photos
    "wrong_passwords": 0,         # rejected passwords in a row
    "wrong_password_at": 0,
}


class Settings:
    def __init__(self, path=None):
        self.path = pathlib.Path(path or CONFIG_DIR / "settings.json")
        self.data = dict(DEFAULTS)
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                self.data.update(saved)
        except (OSError, ValueError):
            pass

    def __getitem__(self, key):
        return self.data[key]

    def set(self, **values):
        self.data.update(values)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.path)
