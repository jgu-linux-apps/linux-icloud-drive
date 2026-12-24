"""Downloaded files, kept up to a size limit (least recently used go first).

A `Download` can be read while it is still running: `read` waits until the wanted bytes have arrived.
A file enters the cache only when it is complete; interrupted downloads leave nothing behind.
"""
import hashlib
import logging
import os
import pathlib
import shutil
import threading
import uuid

from .model import DriveError

log = logging.getLogger(__name__)
KEEP_FREE = 1024 ** 3              # always leave 1 GB of disk space


class NoSpace(DriveError):
    pass


class Download:
    def __init__(self, cache, key, size, chunks, close):
        self.cache, self.key, self.size = cache, key, size
        self.path = cache.folder / key
        self.part = cache.folder / f"{key}-{uuid.uuid4().hex}.part"
        self.users = 1
        self.received = 0
        self.done = False              # set last: readers may go on
        self.finished = False          # the writer no longer uses the file
        self.error = None
        self.cancelled = False
        self._chunks, self._close = chunks, close
        self._cond = threading.Condition()
        fd = os.open(self.part, os.O_RDWR | os.O_CREAT | os.O_TRUNC, 0o600)
        self._file = open(fd, "r+b", buffering=0)
        threading.Thread(target=self._run, name="download", daemon=True).start()

    def _run(self):
        error = None
        try:
            for chunk in self._chunks:
                if self.cancelled:
                    raise DriveError("cancelled")
                view = memoryview(chunk)
                while view:
                    n = os.pwrite(self._file.fileno(), view, self.received)
                    view = view[n:]
                    with self._cond:
                        self.received += n
                        self._cond.notify_all()
            if self.size is not None and self.received != self.size:
                raise DriveError("incomplete download")
        except OSError as e:
            error = NoSpace(e.strerror)
        except Exception as e:                       # noqa: BLE001 - handed to the readers
            error = e
        finally:
            try:
                self._close()
            except Exception:                        # noqa: BLE001
                pass
        self.cache._finished(self, error)
        with self._cond:
            self.error, self.done = error, True
            self._cond.notify_all()

    def read(self, offset, length):
        with self._cond:
            while not self.done and not self.cancelled and self.received < offset + length:
                self._cond.wait(1)
            if self.received < offset + length and (self.error or self.cancelled):
                raise self.error or DriveError("cancelled")
        return os.pread(self._file.fileno(), length, offset)

    def close(self):
        self._file.close()

    def cancel(self):
        with self._cond:
            self.cancelled = True
            self._cond.notify_all()
        try:
            self._close()
        except Exception:                            # noqa: BLE001
            pass


class CachedFile:
    def __init__(self, path):
        self._file = open(path, "rb", buffering=0)
        self.size = os.fstat(self._file.fileno()).st_size

    def read(self, offset, length):
        return os.pread(self._file.fileno(), length, offset)

    def close(self):
        self._file.close()


class Cache:
    def __init__(self, folder, limit_bytes):
        self.folder = pathlib.Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder.chmod(0o700)
        self.limit = limit_bytes
        self._lock = threading.Lock()
        self._running = {}
        self._opening = {}
        for part in self.folder.glob("*.part"):
            part.unlink(missing_ok=True)

    @staticmethod
    def key(item):
        return hashlib.sha256(f"{item.id}\0{item.version}\0{item.size}\0{item.mtime}".encode()).hexdigest()

    def open(self, item, start):
        """start() -> (size, chunks, close). Several readers of one file share one download."""
        key = self.key(item)
        with self._lock:
            gate = self._opening.setdefault(key, threading.Lock())
        with gate:
            with self._lock:
                running = self._running.get(key)
                if running and not running.cancelled:
                    running.users += 1
                    return running
                try:
                    cached = CachedFile(self.folder / key)
                    os.utime(self.folder / key)
                    return cached
                except FileNotFoundError:
                    pass
            if shutil.disk_usage(self.folder).free - item.size < KEEP_FREE:
                raise NoSpace("disk is almost full")
            size, chunks, close = start()
            with self._lock:
                download = Download(self, key, size, chunks, close)
                self._running[key] = download
                return download

    def release(self, handle):
        """The last reader left: close the file and stop a download nobody waits for."""
        if isinstance(handle, CachedFile):
            handle.close()
        else:
            with self._lock:
                handle.users -= 1
                stop = handle.users <= 0 and not handle.finished
                if stop:
                    handle.cancelled = True          # _finished() closes the file
                elif handle.users <= 0:
                    handle.close()
            if stop:
                handle.cancel()

    def _finished(self, download, error):
        with self._lock:
            current = self._running.get(download.key) is download
            if current:
                del self._running[download.key]
            if current and error is None:
                os.replace(download.part, download.path)
            else:
                download.part.unlink(missing_ok=True)
            download.finished = True
            if download.users <= 0:
                download.close()
            self._trim()

    def _files(self):
        out = []
        for path in self.folder.iterdir():
            if path.suffix != ".part":
                try:
                    st = path.stat()
                except FileNotFoundError:
                    continue
                out.append((st.st_mtime, st.st_size, path))
        return sorted(out)

    def _trim(self):
        files = self._files()
        total = sum(f[1] for f in files)
        for _, size, path in files:
            if total <= self.limit:
                break
            path.unlink(missing_ok=True)       # open readers keep their data until they close
            total -= size

    def set_limit(self, limit_bytes):
        with self._lock:
            self.limit = limit_bytes
            self._trim()

    def used(self):
        return sum(f[1] for f in self._files())

    def clear(self):
        with self._lock:
            for _, _, path in self._files():
                path.unlink(missing_ok=True)

    def stop(self):
        with self._lock:
            running = list(self._running.values())
        for download in running:
            download.cancel()
