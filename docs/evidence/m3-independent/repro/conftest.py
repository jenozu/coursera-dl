"""Fixtures for the independent M3 probes. Synthetic data and loopback servers only."""

from __future__ import annotations

import socket
import threading

import pytest

from coursera_app import engine, security, tmpstore
from coursera_app.services import auth_service
from tests.fake_coursera import FakeCoursera


class RawServer:
    """A loopback server whose reply bytes the test controls completely."""

    def __init__(self) -> None:
        self.reply = None  # callable(headers: dict, send: callable) -> None
        self.requests: list[dict] = []
        self._sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self._sock.getsockname()[1]}/file.bin"
        self._open = True
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while self._open:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn) -> None:
        with conn:
            data = b""
            while b"\r\n\r\n" not in data:
                piece = conn.recv(4096)
                if not piece:
                    return
                data += piece
            lines = data.split(b"\r\n\r\n")[0].decode("latin-1").split("\r\n")[1:]
            headers = {k.lower(): v.strip() for k, _, v in (x.partition(":") for x in lines)}
            self.requests.append(headers)
            try:
                self.reply(headers, conn.sendall)
            except OSError:
                pass

    def close(self) -> None:
        self._open = False
        self._sock.close()


def head(status: str, **headers: object) -> bytes:
    lines = [f"HTTP/1.1 {status}", "Connection: close"]
    lines += [f"{k.replace('_', '-')}: {v}" for k, v in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setattr(engine, "COOKIE_TMP_DIR", str(tmp_path / "cookie-tmp"))
    monkeypatch.setattr(tmpstore, "LEGACY_DIR", str(tmp_path / "cookie-legacy"))
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def raw():
    server = RawServer()
    yield server
    server.close()


@pytest.fixture
def site(monkeypatch):
    """FakeCoursera standing in for the whole site, so the real dl_coursera crawl runs."""
    from dl_coursera import Crawler, define

    server = FakeCoursera()
    server.start()
    monkeypatch.setattr(security, "COOKIE_DOMAIN", "127.0.0.1")
    monkeypatch.setattr(auth_service, "_SCHEME", "http")
    monkeypatch.setattr(define, "URL_ROOT", server.base_url)
    monkeypatch.setattr(Crawler, "URL_ROOT", server.base_url)
    server.add_lecture("Intro")
    yield server
    server.stop()


SECRET = "SYNTHETIC-CAUTH-7f3a91"  # noqa: S105 - synthetic


@pytest.fixture
def cookies():
    return [{"domain": "127.0.0.1", "path": "/", "name": "CAUTH", "value": SECRET}]
