"""The iCloud Drive folder: a read-only FUSE file system.

It runs in its own thread with a trio loop. Everything that may wait for iCloud runs in worker threads,
so one slow download does not block listing other folders.
"""
import errno
import logging
import os
import pathlib
import stat
import subprocess
import threading
import time

import pyfuse3
import trio

from .cache import NoSpace
from .model import Offline, SignInNeeded, safe_names

log = logging.getLogger(__name__)
LIST_TTL = 60            # seconds a folder listing is considered fresh
KERNEL_TTL = 5           # seconds the kernel may reuse names and attributes
WORKERS = 24
FUSERMOUNT = "/usr/bin/fusermount3"


class MountError(Exception):
    pass


class Node:
    __slots__ = ("inode", "item", "children", "listed_at", "size", "lock")

    def __init__(self, inode, item):
        self.inode, self.item = inode, item
        self.children = None           # name -> Node
        self.listed_at = 0.0
        self.size = item.size
        self.lock = trio.Lock()


class DriveFS(pyfuse3.Operations):
    enable_writeback_cache = False

    def __init__(self, client, cache, root, on_error=lambda error: None):
        super().__init__()
        self.client, self.cache, self.on_error = client, cache, on_error
        self.nodes = {pyfuse3.ROOT_INODE: Node(pyfuse3.ROOT_INODE, root)}
        self.by_id = {root.id: self.nodes[pyfuse3.ROOT_INODE]}
        self.next_inode = pyfuse3.ROOT_INODE + 1
        self.handles = {}
        self.next_handle = 1
        self.generation = 0            # raised by refresh(): older listings are stale
        self.uid, self.gid = os.getuid(), os.getgid()
        self.limiter = trio.CapacityLimiter(WORKERS)

    async def _work(self, function, *args):
        try:
            return await trio.to_thread.run_sync(function, *args, limiter=self.limiter)
        except Exception as error:                    # noqa: BLE001 - becomes an errno for the caller
            self.on_error(error)
            log.info("%s: %s", getattr(function, "__name__", "call"), type(error).__name__)
            raise pyfuse3.FUSEError(self._errno(error)) from None

    @staticmethod
    def _errno(error):
        if isinstance(error, Offline):
            return errno.ENETUNREACH
        if isinstance(error, SignInNeeded):
            return errno.EACCES
        if isinstance(error, NoSpace):
            return errno.ENOSPC
        return errno.EIO

    def refresh(self):
        self.generation += 1

    # ---------------------------------------------------------------- names
    def _node(self, item):
        node = self.by_id.get(item.id)
        if node is None or node.item.is_dir != item.is_dir:
            node = Node(self.next_inode, item)
            self.next_inode += 1
            self.nodes[node.inode] = self.by_id[item.id] = node
        elif (node.item.version, node.item.size, node.item.mtime) != (item.version, item.size, item.mtime):
            node.size = item.size
        node.item = item
        return node

    async def _children(self, inode):
        node = self.nodes[inode]
        if not node.item.is_dir:
            raise pyfuse3.FUSEError(errno.ENOTDIR)
        async with node.lock:
            generation = self.generation
            stamp = (generation, time.monotonic())
            fresh = node.children is not None and node.listed_at and \
                node.listed_at[0] == generation and stamp[1] - node.listed_at[1] < LIST_TTL
            if not fresh:
                try:
                    items = await self._work(self.client.list, node.item)
                except pyfuse3.FUSEError as error:
                    if node.children is None or error.errno != errno.ENETUNREACH:
                        raise
                    # offline: the last known listing is better than an error
                    node.listed_at = stamp
                    return node.children
                node.children = {name: self._node(item) for name, item in safe_names(items).items()}
                node.listed_at = stamp
            return node.children

    def _attributes(self, node):
        entry = pyfuse3.EntryAttributes()
        entry.st_ino = node.inode
        if node.item.is_dir:
            entry.st_mode, entry.st_nlink, entry.st_size = stat.S_IFDIR | 0o555, 2, 0
        else:
            entry.st_mode, entry.st_nlink, entry.st_size = stat.S_IFREG | 0o444, 1, node.size
        entry.st_blksize = 4096
        entry.st_blocks = (entry.st_size + 511) // 512
        entry.st_uid, entry.st_gid = self.uid, self.gid
        entry.st_atime_ns = entry.st_mtime_ns = entry.st_ctime_ns = int(node.item.mtime * 1e9)
        entry.entry_timeout = entry.attr_timeout = KERNEL_TTL
        return entry

    # ---------------------------------------------------------------- FUSE calls
    async def getattr(self, inode, ctx=None):
        return self._attributes(self.nodes[inode])

    async def lookup(self, parent, name, ctx=None):
        if name == b".":
            return self._attributes(self.nodes[parent])
        children = await self._children(parent)
        node = children.get(os.fsdecode(name))
        if node is None:
            raise pyfuse3.FUSEError(errno.ENOENT)
        return self._attributes(node)

    async def access(self, inode, mode, ctx=None):
        return not mode & os.W_OK

    async def forget(self, inode_list):
        pass                           # nodes are small and keep their inode number for the whole mount

    async def opendir(self, inode, ctx):
        children = await self._children(inode)
        return self._handle(list(children.items()))

    async def readdir(self, handle, start_id, token):
        entries = self.handles[handle]
        for i in range(start_id, len(entries)):
            name, node = entries[i]
            if not pyfuse3.readdir_reply(token, os.fsencode(name), self._attributes(node), i + 1):
                return

    async def releasedir(self, handle):
        self.handles.pop(handle, None)

    def _handle(self, value):
        handle, self.next_handle = self.next_handle, self.next_handle + 1
        self.handles[handle] = value
        return handle

    async def open(self, inode, flags, ctx):
        node = self.nodes[inode]
        if flags & (os.O_WRONLY | os.O_RDWR):
            raise pyfuse3.FUSEError(errno.EROFS)
        if flags & os.O_NOATIME:
            # GLib peeks into every file of a folder to guess its type, which would download the whole
            # folder. Refusing the peek makes it use the file extension instead.
            raise pyfuse3.FUSEError(errno.EACCES)
        item = node.item
        reader = await self._work(self.cache.open, item, lambda: self.client.open(item))
        if reader.size is not None and reader.size != node.size:
            node.size = reader.size    # e.g. Pages documents: the listing gives a different size
            await trio.to_thread.run_sync(self._forget_size, inode)
        return pyfuse3.FileInfo(fh=self._handle(reader), keep_cache=False)

    @staticmethod
    def _forget_size(inode):
        try:
            pyfuse3.invalidate_inode(inode, attr_only=True)
        except OSError:
            pass

    async def read(self, handle, offset, size):
        return await self._work(self.handles[handle].read, offset, size)

    async def release(self, handle):
        reader = self.handles.pop(handle, None)
        if reader is not None:
            self.cache.release(reader)

    async def statfs(self, ctx):
        data = pyfuse3.StatvfsData()
        data.f_bsize = data.f_frsize = 4096
        data.f_blocks = data.f_bfree = data.f_bavail = 0
        data.f_files = data.f_ffree = data.f_favail = 0
        data.f_namemax = 255
        return data


def is_mounted(path):
    target = os.path.realpath(os.path.dirname(path)) + "/" + os.path.basename(path)
    escaped = target.replace("\\", "\\134").replace(" ", "\\040").replace("\t", "\\011").replace("\n", "\\012")
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            fields = line.split(" ")
            if fields[4] == escaped:
                return line.split(" - ", 1)[1].split(" ")[1]     # the source: our name or another one
    return None


SOURCE = "linux-icloud-drive"


def prepare(path):
    """Make the mount point ready. Never mounts over existing files."""
    path = pathlib.Path(path)
    source = is_mounted(str(path))
    if source == SOURCE:                                         # left over from a crash
        subprocess.run([FUSERMOUNT, "-u", "-z", "--", str(path)], check=False, capture_output=True)
        source = is_mounted(str(path))
    if source:
        raise MountError("busy")
    try:
        path.mkdir(parents=True, exist_ok=True)
        if any(path.iterdir()):
            raise MountError("not-empty")
    except (FileExistsError, NotADirectoryError):
        raise MountError("not-empty") from None
    except OSError as error:
        raise MountError(error.strerror) from None


class Mount:
    """Runs the file system in a background thread."""

    def __init__(self, client, cache, path, on_error=lambda e: None, on_end=lambda: None):
        self.path, self.on_end = str(path), on_end
        prepare(path)
        self.fs = None
        self._make = lambda root: DriveFS(client, cache, root, on_error)
        self._root = client.root()
        self._cache = cache
        self._ready = threading.Event()
        self._failure = None
        self._thread = threading.Thread(target=self._run, name="folder", daemon=True)
        self._thread.start()
        self._ready.wait()
        if self._failure:
            raise MountError(str(self._failure))

    def _run(self):
        mounted = False
        try:
            trio.run(self._main)
            mounted = True
        except BaseException as error:                 # noqa: BLE001 - reported to the app
            log.error("folder stopped: %s", type(error).__name__)
            self._failure = error
        finally:
            started = self._ready.is_set()
            self._ready.set()
            if started or mounted:
                self.on_end()

    async def _main(self):
        self.fs = self._make(self._root)
        options = set(pyfuse3.default_options)
        # GLib knows only a few FUSE types as remote; for the others Nautilus would make thumbnails, that is
        # download every picture and film of a folder it shows.
        options |= {"subtype=sshfs", "fsname=" + SOURCE, "ro", "nosuid", "nodev", "noexec"}
        pyfuse3.init(self.fs, self.path, options)
        self._trio = trio.lowlevel.current_trio_token()
        self._ready.set()
        try:
            await pyfuse3.main()
        finally:
            pyfuse3.close(unmount=True)

    def refresh(self):
        self._trio.run_sync_soon(self.fs.refresh)

    def stop(self, timeout=10):
        """Unmount. Files still open elsewhere keep the old folder alive but get read errors."""
        if not self._thread.is_alive():
            return
        self._cache.stop()
        subprocess.run([FUSERMOUNT, "-u", "-z", "--", self.path], check=False, capture_output=True)
        self._thread.join(timeout)
        if self._thread.is_alive():
            try:
                self._trio.run_sync_soon(pyfuse3.terminate)
            except trio.RunFinishedError:
                pass
            self._thread.join(timeout)
