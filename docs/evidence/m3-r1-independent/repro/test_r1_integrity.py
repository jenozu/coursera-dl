"""M3-R1 challenge probes: reply handling and partial-file promotion. Synthetic data only."""

from __future__ import annotations

import gzip
import os
import random
import shutil
import socket
import ssl
import subprocess
import threading
import zlib

import pytest
from conftest import head

from coursera_app.downloader import download_one
from coursera_app.errors import DiskError
from coursera_app.services.download_service import run_downloads

BODY = random.Random(7).randbytes(300_000)  # noqa: S311
ZEROS = bytes(20_000_000)


def get(url, path, **kw):
    kw = {"cancel": threading.Event(), "base_delay": 0.01, "timeout": (2, 2),
          "max_attempts": 2, **kw}
    return download_one(url, str(path), **kw)


def chunked(data, size):
    return b"".join(b"%x\r\n%s\r\n" % (len(data[i:i + size]), data[i:i + size])
                    for i in range(0, len(data), size))


def send_all(*parts):
    return lambda headers, send: [send(p) for p in parts]


def split(data, seed):
    rnd, i = random.Random(seed), 0  # noqa: S311
    while i < len(data):
        n = rnd.choice([1, 3, 7, 100, 1448, 65536, 70000])
        yield data[i:i + n]
        i += n


@pytest.mark.parametrize("wire", [
    head("200 OK", Transfer_Encoding="chunked") + chunked(BODY, 5000),          # no terminator
    head("200 OK", Transfer_Encoding="chunked") + chunked(BODY, 5000)[:-700],   # mid-chunk
    head("200 OK", Transfer_Encoding="chunked") + b"zz\r\nhello\r\n",           # bad size line
    head("200 OK", Content_Length=len(BODY)) + BODY[:-1],                       # one byte short
    head("200 OK", Content_Length=len(gzip.compress(BODY)) + 50,
         Content_Encoding="gzip") + gzip.compress(BODY),                        # complete stream,
    head("200 OK", Content_Encoding="gzip", Transfer_Encoding="chunked")        # short body
    + chunked(gzip.compress(BODY), 5000),                                       # no terminator
], ids=["no-terminator", "mid-chunk", "bad-size", "one-short", "gzip-short-length",
        "gzip-chunked-unterminated"])
def test_truncated_framing_is_never_promoted(raw, tmp_path, wire):
    raw.reply = send_all(wire)
    result = get(raw.url, tmp_path / "f")
    print(result.status, result.error_code)
    assert result.status == "failed" and not (tmp_path / "f").exists()


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("name", ["gzip", "gzip-chunked", "deflate", "members", "zeros"])
def test_valid_compressed_replies_split_anyhow(raw, tmp_path, name, seed):
    expected = ZEROS if name == "zeros" else BODY
    if name == "deflate":
        wire, enc = zlib.compress(expected), "deflate"
    elif name == "members":
        wire = b"".join(gzip.compress(expected[i:i + 50_000]) for i in range(0, 300_000, 50_000))
        enc = "gzip"
    else:
        wire, enc = gzip.compress(expected), "gzip"
    if name == "gzip-chunked":
        start = head("200 OK", Content_Encoding=enc, Transfer_Encoding="chunked")
        wire = chunked(wire, 999) + b"0\r\n\r\n"
    else:
        start = head("200 OK", Content_Encoding=enc, Content_Length=len(wire))
    raw.reply = send_all(start, *split(wire, seed))
    assert get(raw.url, tmp_path / "f").status == "done"
    assert (tmp_path / "f").read_bytes() == expected


def raw_deflate(data):
    c = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return c.compress(data) + c.flush()


@pytest.mark.parametrize(("wire", "enc"), [
    (gzip.compress(BODY) + b"\0" * 16, "gzip"),
    (raw_deflate(BODY), "deflate"),
], ids=["gzip-zero-padding", "raw-deflate"])
def test_tolerated_variants_are_still_accepted(raw, tmp_path, wire, enc):
    """Accepted before M3-R1 (urllib3 tolerates both); informational."""
    raw.reply = send_all(head("200 OK", Content_Encoding=enc, Content_Length=len(wire)), wire)
    result = get(raw.url, tmp_path / "f")
    print(result.status, result.error_code)
    assert result.status == "done"


def resumable(raw, tmp_path, second):
    """First attempt drops half way; ``second(start, send)`` answers the resume."""
    def reply(headers, send):
        if "range" not in headers:
            send(head("200 OK", Content_Length=len(BODY), ETag='"v1"') + BODY[:150_000])
        else:
            second(int(headers["range"][6:-1]), send)

    raw.reply = reply
    return get(raw.url, tmp_path / "f")


@pytest.mark.parametrize("delta", [-100, 100], ids=["short", "long"])
def test_chunked_resume_of_the_wrong_length(raw, tmp_path, delta):
    def second(start, send):
        data = BODY[start:] + b"x" * 100 if delta > 0 else BODY[start:delta]
        send(head("206 Partial", Transfer_Encoding="chunked", ETag='"v1"',
                  Content_Range=f"bytes {start}-{len(BODY) - 1}/{len(BODY)}")
             + chunked(data, 4000) + b"0\r\n\r\n")

    result = resumable(raw, tmp_path, second)
    print(result.status, result.error_code)
    assert result.status == "failed" and not (tmp_path / "f").exists()


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="needs /dev/full")
def test_full_disk_is_reported_as_disk_full(raw, tmp_path):
    course = tmp_path / "c"
    course.mkdir()
    os.symlink("/dev/full", course / "f.part")
    raw.reply = send_all(head("200 OK", Content_Length=len(BODY)), BODY)
    from coursera_app.engine import Task

    with pytest.raises(DiskError):
        run_downloads([Task(raw.url, str(course / "f"), "other", "i")], root=str(tmp_path),
                      course_dir=str(course), cancel=threading.Event())
    assert len(raw.requests) == 1


@pytest.fixture(scope="module")
def tls_dir(tmp_path_factory):
    """A throwaway certificate, generated at run time so no key is committed."""
    folder = tmp_path_factory.mktemp("tls")
    subprocess.run(  # noqa: S603
        [shutil.which("openssl"), "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
         "-keyout", str(folder / "key.pem"), "-out", str(folder / "cert.pem")],
        check=True, capture_output=True,
    )
    return folder


class Tls:
    def __init__(self, wire, clean, here):
        self.wire, self.clean = wire, clean
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(here / "cert.pem", here / "key.pem")
        self.cert = str(here / "cert.pem")
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"https://127.0.0.1:{self.sock.getsockname()[1]}/f"
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
                with self.ctx.wrap_socket(conn, server_side=True) as s:
                    s.recv(65536)
                    s.sendall(self.wire)
                    if self.clean:
                        s.unwrap()
            except (OSError, ssl.SSLError):
                if self.sock.fileno() < 0:
                    return


@pytest.mark.skipif(not shutil.which("openssl"), reason="needs the generated certificate")
@pytest.mark.parametrize(("kind", "cut", "clean"), [
    ("plain", 0, True), ("plain", 1, True), ("plain", 1, False),
    ("gzip", 0, True), ("gzip", 9, False), ("chunked", 0, True), ("chunked", 5, False),
])
def test_over_tls(tls_dir, tmp_path, monkeypatch, kind, cut, clean):
    if kind == "plain":
        wire = head("200 OK", Content_Length=len(BODY)) + BODY
    elif kind == "gzip":
        z = gzip.compress(BODY)
        wire = head("200 OK", Content_Length=len(z), Content_Encoding="gzip") + z
    else:
        wire = head("200 OK", Transfer_Encoding="chunked") + chunked(BODY, 7000) + b"0\r\n\r\n"
    server = Tls(wire[: len(wire) - cut], clean, tls_dir)
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", server.cert)
    result = get(server.url, tmp_path / "f")
    server.sock.close()
    print(result.status, result.error_code)
    if cut:
        assert result.status == "failed" and not (tmp_path / "f").exists()
    else:
        assert result.status == "done" and (tmp_path / "f").read_bytes() == BODY
