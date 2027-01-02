"""Private, lock-guarded temporary cookie files (roadmap 3.3).

Each cookie file has a ``.lock`` sidecar that its owner holds locked. The lock is taken before
the cookie file exists and released after it is gone, so a sweep that can take the lock knows
the file is stale. The operating system drops the lock if the owner crashes.
"""

from __future__ import annotations

import contextlib
import errno
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Mapping

from coursera_app import winsec
from coursera_app.errors import StorageError

log = logging.getLogger(__name__)

PREFIX = "coursera_"
SUFFIX = ".cookies.txt"
LOCK_SUFFIX = ".lock"
STAGE_SUFFIX = ".stage"
LEGACY_DIR = os.path.join("data", "tmp")
_ORPHAN_LOCK_AGE = 3600  # seconds; a younger lock may belong to a file being created
_held: dict[str, int] = {}  # cookie path -> lock descriptor


def default_dir(os_name: str | None = None, env: Mapping[str, str] | None = None) -> str:
    """``data/tmp`` on POSIX; on Windows a folder under LOCALAPPDATA, or StorageError.

    Windows has no fallback location. LOCALAPPDATA must be an existing, absolute, non-UNC folder.
    Its permissions are not trusted: ``create`` sets and verifies them (see ``winsec``).
    """
    os_name = os_name or os.name
    env = os.environ if env is None else env
    if os_name != "nt":
        return os.path.join("data", "tmp")
    base = env.get("LOCALAPPDATA") or ""
    if (
        not os.path.isabs(base)
        or base.startswith(("\\\\", "//"))
        or (os.name == "nt" and not os.path.splitdrive(base)[0])
        or not os.path.isdir(base)
    ):
        raise StorageError(
            "No private folder is available for the temporary sign-in file.",
            hint="Set LOCALAPPDATA to your Windows profile's local AppData folder, then restart.",
        )
    return os.path.join(base, "coursera-downloader", "tmp")


# What "another holder has the lock" looks like. Anything else means locking does not work here.
_BUSY_ERRNOS = frozenset(
    {errno.EACCES, errno.EDEADLOCK} if os.name == "nt" else {errno.EWOULDBLOCK, errno.EAGAIN}
)


def _try_lock(fd: int) -> bool:
    """True if locked, False if someone else holds it; any other failure raises OSError."""
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in _BUSY_ERRNOS:
            return False
        raise
    return True


def _lock_new(fd: int, directory: str) -> None:
    try:
        locked = _try_lock(fd)
    except OSError as exc:
        raise StorageError(f"File locking does not work in {directory}.") from exc
    if not locked:
        raise StorageError("Could not lock a temporary file.")


def _private_dir(directory: str) -> None:
    os.makedirs(directory, mode=0o700, exist_ok=True)
    if os.name == "nt":
        winsec.restrict_directory(directory)
    elif os.name == "posix":
        info = os.lstat(directory)
        if os.path.islink(directory) or info.st_uid != os.getuid():
            raise StorageError("The temporary folder is not private to this user.")
        os.chmod(directory, 0o700)


def _lock_path(cookie_path: str) -> str:
    return cookie_path.removesuffix(SUFFIX) + LOCK_SUFFIX


def create(text: str, directory: str) -> str:
    """Write ``text`` to a new owner-only file and keep its lock until ``remove``."""
    _private_dir(directory)
    lock_fd, lock = tempfile.mkstemp(prefix=PREFIX, suffix=LOCK_SUFFIX, dir=directory)
    path = lock.removesuffix(LOCK_SUFFIX) + SUFFIX
    try:
        _lock_new(lock_fd, directory)
        _held[path] = lock_fd
        if os.name == "nt":
            fd = winsec.create_private_file(path)  # verified before anything is written
        else:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            fh = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
        except BaseException:
            os.close(fd)  # an open descriptor would block deletion on Windows
            raise
        with fh:
            fh.write(text)
    except BaseException:
        if path in _held:
            remove(path)
        else:
            os.close(lock_fd)
            with contextlib.suppress(OSError):
                os.remove(lock)
        raise
    return path


def _delete(path: str) -> bool:
    """Delete a secret file. If it cannot be deleted, at least try to empty it."""
    try:
        os.remove(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        with contextlib.suppress(OSError):
            os.truncate(path, 0)
        log.warning(
            "Could not delete a temporary sign-in file (%s); it will be retried at next start.",
            type(exc).__name__,
        )
        return False
    return True


def remove(path: str) -> None:
    """Delete the file, then release its lock. Never raises."""
    deleted = _delete(path)
    fd = _held.pop(path, None)
    if fd is not None:
        with contextlib.suppress(OSError):
            os.close(fd)
    if deleted:  # otherwise the lock file stays so that a later sweep retries
        with contextlib.suppress(OSError):
            os.remove(_lock_path(path))


def _claim(lock: str) -> tuple[bool, int | None]:
    """(is stale, lock descriptor to close). A missing lock file means stale."""
    try:
        fd = os.open(lock, os.O_RDWR)
    except FileNotFoundError:
        return True, None
    except OSError:
        return False, None
    try:
        if _try_lock(fd):
            return True, fd
    except OSError:
        pass  # cannot tell whether it is held: leave the file alone
    os.close(fd)
    return False, None


def long_path(path: str) -> str:
    """On Windows, the form of ``path`` that is not limited to 260 characters.

    The engine builds deep trees from course titles under the scratch folder, before our path
    shortening applies.
    """
    if os.name != "nt" or path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\" + os.path.abspath(path)


@contextlib.contextmanager
def staging(directory: str):
    """A private scratch folder for one crawl, removed afterwards.

    The engine writes signed URLs there, so it gets the same protection and crash cleanup as
    the cookie file: it lives in the private folder and is locked while in use.
    """
    _private_dir(directory)
    lock_fd, lock = tempfile.mkstemp(prefix=PREFIX, suffix=LOCK_SUFFIX, dir=directory)
    path = lock.removesuffix(LOCK_SUFFIX) + STAGE_SUFFIX
    try:
        _lock_new(lock_fd, directory)
        os.mkdir(path)  # inside the owner-only parent; Windows children inherit its access list
        yield long_path(path)
    finally:
        gone = _remove_tree(path)
        os.close(lock_fd)
        if gone:  # otherwise the lock file stays so that a later sweep retries
            with contextlib.suppress(OSError):
                os.remove(lock)


def _remove_tree(path: str) -> bool:
    shutil.rmtree(long_path(path), ignore_errors=True)
    if os.path.exists(path):
        log.warning("Could not delete a temporary folder; it will be retried at next start.")
        return False
    return True


def sweep(directory: str) -> int:
    """Delete cookie files and scratch folders whose owner is gone. Returns how many."""
    try:
        names = set(os.listdir(directory))
    except OSError:
        return 0
    removed = 0
    for name in names:
        if not name.startswith(PREFIX):
            continue
        path = os.path.join(directory, name)
        if name.endswith(STAGE_SUFFIX):
            lock = path.removesuffix(STAGE_SUFFIX) + LOCK_SUFFIX
            stale, fd = _claim(lock)
            if not stale:
                continue
            deleted = _remove_tree(path)
            removed += deleted
        elif name.endswith(SUFFIX):
            lock = _lock_path(path)
            stale, fd = _claim(lock)
            if not stale:
                continue
            deleted = _delete(path)
            removed += deleted
        elif name.endswith(LOCK_SUFFIX) and not names & {
            name.removesuffix(LOCK_SUFFIX) + SUFFIX,
            name.removesuffix(LOCK_SUFFIX) + STAGE_SUFFIX,
        }:
            try:
                if time.time() - os.path.getmtime(path) < _ORPHAN_LOCK_AGE:
                    continue
            except OSError:
                continue
            lock = path
            deleted, fd = _claim(lock)
        else:
            continue
        if fd is not None:
            os.close(fd)
            if deleted:
                with contextlib.suppress(OSError):
                    os.remove(lock)
    return removed
