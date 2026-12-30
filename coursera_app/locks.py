"""Exclusive locks so that two downloads never write the same files.

``course_lock`` covers one course folder, across threads (browser tabs) and processes (the app
and the job manager). ``file_lock`` covers one target file inside this process. Both wait for
the holder, check ``cancel`` while waiting, and are reentrant in the thread that holds them.
"""

from __future__ import annotations

import contextlib
import os
import threading

from coursera_app import tmpstore
from coursera_app.errors import Cancelled

LOCK_NAME = "download.lock"  # in <course>/.cache; left in place, the lock is what matters
_POLL = 0.2


class _Entry:
    def __init__(self) -> None:
        self.mutex = threading.RLock()
        self.depth = 0
        self.fd: int | None = None


_guard = threading.Lock()
_entries: dict[tuple[str, str], _Entry] = {}


def _check(cancel: threading.Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled("Cancelled while waiting for another download.")


@contextlib.contextmanager
def _held(kind: str, path: str, cancel: threading.Event | None):
    key = (kind, os.path.normcase(os.path.realpath(path)))
    with _guard:
        entry = _entries.setdefault(key, _Entry())
    while not entry.mutex.acquire(timeout=_POLL):
        _check(cancel)
    try:
        yield entry
    finally:
        entry.mutex.release()


@contextlib.contextmanager
def file_lock(path: str, cancel: threading.Event | None = None):
    with _held("file", path, cancel):
        yield


@contextlib.contextmanager
def course_lock(course_dir: str, cancel: threading.Event | None = None):
    course_dir = str(course_dir)
    with _held("course", course_dir, cancel) as entry:
        if entry.depth == 0:
            entry.fd = _lock_file(course_dir, cancel)
        entry.depth += 1
        try:
            yield
        finally:
            entry.depth -= 1
            if entry.depth == 0:
                os.close(entry.fd)  # releases the lock, as a crash would
                entry.fd = None


def _lock_file(course_dir: str, cancel: threading.Event | None) -> int:
    folder = os.path.join(course_dir, ".cache")
    os.makedirs(folder, exist_ok=True)  # OSError is mapped by the caller, as for any write
    fd = os.open(os.path.join(folder, LOCK_NAME), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        while not tmpstore._try_lock(fd):
            _check(cancel)
            threading.Event().wait(_POLL)
        _check(cancel)
    except BaseException:
        os.close(fd)
        raise
    return fd
