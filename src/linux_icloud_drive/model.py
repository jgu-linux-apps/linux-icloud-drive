"""Data shared by the iCloud client, the demo client and the folder."""
from dataclasses import dataclass, field


class DriveError(Exception):
    """Base of all errors a client raises."""


class Offline(DriveError):
    """iCloud cannot be reached or is refusing service for now."""


class SignInNeeded(DriveError):
    """The session is not valid any more."""


class WrongPassword(DriveError):
    """Apple checked the Apple ID and password and rejected them."""


class AccountLocked(DriveError):
    """Apple reports that the account is locked."""


class ReadOnlyViolation(DriveError):
    """A request that is not on the read-only list was stopped before it was sent."""


@dataclass
class Item:
    id: str
    name: str
    is_dir: bool
    size: int = 0
    mtime: float = 0.0
    version: str = ""                              # changes when the file changes
    raw: dict = field(default_factory=dict, repr=False)


def safe_names(items):
    """File-system names for a folder: no '/', no '.'/'..', at most 255 bytes, no duplicates."""
    out = {}
    for item in sorted(items, key=lambda i: i.id):
        name = item.name.replace("/", ":").replace("\0", "")
        if name in ("", ".", ".."):
            name = "_" + name
        stem, dot, ext = name.rpartition(".")
        if not dot or not stem or len(ext.encode()) > 20:
            stem, ext = name, ""
        else:
            ext = "." + ext
        n = 1
        while True:
            suffix = (f" ({n})" if n > 1 else "") + ext
            room = 255 - len(suffix.encode())
            candidate = stem.encode()[:room].decode(errors="ignore") + suffix
            if candidate not in out:
                break
            n += 1
        out[candidate] = item
    return out
