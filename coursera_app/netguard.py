"""Abort network calls on cancel or after a wall-clock deadline (M3 residual R2).

A ``requests`` timeout limits each read, not the whole reply, so a server that trickles bytes
can hold a request for ever, and a silent one delays a cancel until the read times out. A
``Guard`` watches both and shuts down the sockets of the sessions it made, which makes the
blocked read fail at once. A connection still being opened cannot be interrupted; the connect
timeout bounds it.
"""

from __future__ import annotations

import contextlib
import os
import socket
import threading
import time
import weakref
from collections.abc import Iterator

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

CONNECT_TIMEOUT = 5.0  # also the longest a cancel waits while a connection is being opened
_POLL = 0.1
_scope = threading.local()


def current_cancel() -> threading.Event | None:
    """The cancel event of the work running on this thread, if any."""
    return getattr(_scope, "cancel", None)


def cancelled() -> bool:
    event = current_cancel()
    return event is not None and event.is_set()


@contextlib.contextmanager
def cancel_scope(cancel: threading.Event | None) -> Iterator[None]:
    """Calls made on this thread inside the block can be aborted through ``cancel``."""
    previous = current_cancel()
    _scope.cancel = cancel
    try:
        yield
    finally:
        _scope.cancel = previous


def _abort(sock: socket.socket) -> None:
    # The base class method: SSLSocket's own shutdown would race the thread that is reading.
    with contextlib.suppress(OSError):
        socket.socket.shutdown(sock, socket.SHUT_RDWR)
    if os.name == "nt":  # Windows does not wake a pending read on shutdown, only on close
        with contextlib.suppress(OSError):
            fd = socket.socket.detach(sock)
            if fd != -1:
                socket.close(fd)


class Guard:
    """Use as a context manager. ``reason`` is None, 'cancelled' or 'deadline'."""

    def __init__(self, cancel: threading.Event | None = None, seconds: float | None = None):
        self.cancel = cancel
        self.reason: str | None = None
        self._deadline = None if seconds is None else time.monotonic() + seconds
        self._lock = threading.Lock()
        self._sockets: weakref.WeakSet = weakref.WeakSet()
        self._done = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> Guard:
        if self.cancel is not None or self._deadline is not None:
            self._thread = threading.Thread(target=self._watch, name="netguard", daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()
        if self._thread is not None:
            self._thread.join()

    def disarm(self) -> None:
        """Drop the deadline; a cancel still applies."""
        with self._lock:
            self._deadline = None

    def session(self) -> requests.Session:
        return self.mount(requests.Session())

    def mount(self, session: requests.Session) -> requests.Session:
        adapter = _Adapter(self)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        return session

    def _register(self, sock: socket.socket | None) -> None:
        if sock is None:
            return
        with self._lock:
            self._sockets.add(sock)
            if self.reason:
                _abort(sock)

    def _watch(self) -> None:
        while not self._done.wait(_POLL):
            with self._lock:
                if self.cancel is not None and self.cancel.is_set():
                    self.reason = "cancelled"
                elif self._deadline is not None and time.monotonic() > self._deadline:
                    self.reason = "deadline"
                else:
                    continue
                for sock in list(self._sockets):
                    _abort(sock)
                return


def _pools(guard: Guard) -> dict:
    """urllib3 pool classes whose connections report their sockets to ``guard``."""

    def tracked(base):
        class Tracked(base):
            def _new_conn(self):  # before any TLS handshake or proxy tunnel
                sock = super()._new_conn()
                guard._register(sock)
                return sock

            def connect(self):
                super().connect()
                guard._register(self.sock)  # TLS replaces the socket object

        return Tracked

    class Pool(HTTPConnectionPool):
        ConnectionCls = tracked(HTTPConnection)

    class TLSPool(HTTPSConnectionPool):
        ConnectionCls = tracked(HTTPSConnection)

    return {"http": Pool, "https": TLSPool}


class _Adapter(HTTPAdapter):
    def __init__(self, guard: Guard) -> None:
        self._guard = guard
        super().__init__()

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = _pools(self._guard)

    def proxy_manager_for(self, proxy, **kwargs):
        manager = super().proxy_manager_for(proxy, **kwargs)
        if not proxy.lower().startswith("socks"):  # SOCKS needs its own connection classes
            manager.pool_classes_by_scheme = _pools(self._guard)
        return manager
