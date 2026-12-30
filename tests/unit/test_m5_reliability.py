"""The reliability corrections that M5 required (tasks 42, 43, 44, 46) and pause (task 49)."""

from __future__ import annotations

import errno
import os
import socket
import sqlite3
import threading
import time

import pytest

from coursera_app import db, downloader, engine, jobs, locks, netguard, tmpstore
from coursera_app.errors import Cancelled, NetworkError, PathTooLong, StorageError
from coursera_app.services import auth_service

COURSE = "/api/onDemandCourses.v1"


class Server:
    """A loopback server that says nothing, or trickles a reply, until closed."""

    def __init__(self, head: bytes = b"", drip: bytes = b"", every: float = 0.1) -> None:
        self.head, self.drip, self.every = head, drip, every
        self.stop = threading.Event()
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}/x"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            while not self.stop.is_set():
                conn, _ = self.sock.accept()
                threading.Thread(target=self._talk, args=(conn,), daemon=True).start()
        except OSError:
            pass

    def _talk(self, conn):
        with conn:
            try:
                conn.recv(65536)
                conn.sendall(self.head)
                while not self.stop.wait(self.every):
                    if self.drip:
                        conn.sendall(self.drip)
            except OSError:
                pass

    def close(self):
        self.stop.set()
        self.sock.close()


@pytest.fixture
def server():
    made = []

    def make(**kw):
        made.append(Server(**kw))
        return made[-1]

    yield make
    for s in made:
        s.close()


HEAD = b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\n"
SHAPES = {
    "silent": {},
    "trickling-headers": {"head": b"HTTP/1.1 200 OK\r\nX-Slow: ", "drip": b"a"},
    "trickling-body": {"head": HEAD, "drip": b"a"},
}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("why", ["cancelled", "deadline"])
def test_guard_aborts_a_blocked_request(server, shape, why):
    url = server(**SHAPES[shape]).url
    cancel = threading.Event()
    if why == "cancelled":
        threading.Timer(0.5, cancel.set).start()
    start = time.monotonic()
    with netguard.Guard(cancel, 0.5 if why == "deadline" else None) as guard:
        with pytest.raises(Exception):  # noqa: B017 - whichever error the read ends with
            with guard.session() as session:
                reply = session.get(url, timeout=(5, 30))
                if not guard.reason:
                    return
                raise NetworkError(str(reply))
    assert guard.reason == why
    assert time.monotonic() - start < 5


@pytest.mark.parametrize("shape", SHAPES)
def test_cancel_ends_a_stuck_download_quickly(server, tmp_path, shape):
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    start = time.monotonic()
    result = downloader.download_one(
        server(**SHAPES[shape]).url, str(tmp_path / "f.mp4"), cancel=cancel
    )
    assert result.status == "cancelled" and time.monotonic() - start < 5
    assert not (tmp_path / "f.mp4").exists()


def test_a_trickling_transfer_is_dropped_and_stays_resumable(server, tmp_path, monkeypatch):
    monkeypatch.setattr(downloader, "STALL_SECONDS", 0.5)
    head = b'HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\nETag: "v1"\r\n\r\n' + b"b" * 100
    target = tmp_path / "f.mp4"
    result = downloader.download_one(
        server(head=head, drip=b"a").url, str(target), cancel=threading.Event(),
        max_attempts=1,
    )
    assert (result.status, result.error_code) == ("failed", "too_slow")
    assert os.path.getsize(f"{target}.part") >= 100 and os.path.isfile(f"{target}.part.json")


@pytest.mark.parametrize("shape", SHAPES)
def test_crawl_deadline_fails_typed_and_leaves_nothing(
    server, tmp_path, monkeypatch, cookies, shape
):
    url = server(**SHAPES[shape]).url

    def crawl(cookie_file, slug, outdir):
        with engine._EngineRequests().Session() as session:
            session.get(url)

    monkeypatch.setattr(engine, "crawl", crawl)
    start = time.monotonic()
    with pytest.raises(NetworkError, match="too long"):
        engine.crawl_and_gather(
            cookies=cookies, slug="c", output_dir=str(tmp_path / "dl"), timeout=0.5
        )
    assert time.monotonic() - start < 5
    assert not list((tmp_path / "dl").rglob("structure.json"))
    assert not list((tmp_path / "cookie-tmp").iterdir())


def test_crawl_cancel_during_a_silent_reply(server, tmp_path, monkeypatch, cookies):
    url = server().url

    def crawl(cookie_file, slug, outdir):
        with engine._EngineRequests().Session() as session:
            session.get(url)

    monkeypatch.setattr(engine, "crawl", crawl)
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(Cancelled):
        engine.crawl_and_gather(
            cookies=cookies, slug="c", output_dir=str(tmp_path / "dl"), cancel=cancel
        )
    assert time.monotonic() - start < 5
    assert not list((tmp_path / "cookie-tmp").iterdir())


def test_session_check_has_an_overall_limit(server, monkeypatch, loopback_cookies):
    monkeypatch.setattr(auth_service, "CHECK_DEADLINE", 0.5)
    url = server(**SHAPES["trickling-body"]).url
    start = time.monotonic()
    assert auth_service.check_cookies(loopback_cookies, url=url) == "network_error"
    assert time.monotonic() - start < 5


def _no_locking(monkeypatch, number):
    def fail(*args):
        raise OSError(number, os.strerror(number))

    if os.name == "nt":
        import msvcrt

        monkeypatch.setattr(msvcrt, "locking", fail)
    else:
        import fcntl

        monkeypatch.setattr(fcntl, "flock", fail)


@pytest.mark.parametrize("number", [errno.ENOLCK, errno.EOPNOTSUPP])
def test_a_folder_that_cannot_lock_fails_at_once(tmp_path, monkeypatch, number):
    _no_locking(monkeypatch, number)
    closed = []
    real_close = os.close
    monkeypatch.setattr(os, "close", lambda fd: (closed.append(fd), real_close(fd)))
    start = time.monotonic()
    with pytest.raises(StorageError, match="course"), locks.course_lock(str(tmp_path / "course")):
        pass
    assert time.monotonic() - start < 2 and closed
    with pytest.raises(StorageError):
        tmpstore.create("x", str(tmp_path / "private"))
    with pytest.raises(StorageError):
        jobs.JobManager(str(tmp_path / "app.db"), cookies=list, download_dir=str(tmp_path / "o"))


def _manager(tmp_path, **kw):
    return jobs.JobManager(
        str(tmp_path / "app.db"), cookies=list, download_dir=str(tmp_path / "out"),
        check=lambda: "valid", **kw,
    )


def test_path_is_checked_before_the_course_lock(tmp_path, monkeypatch):
    def too_long(path):
        raise PathTooLong("too deep")

    monkeypatch.setattr(jobs, "check_course_path", too_long)
    manager = _manager(tmp_path)
    try:
        job = manager.submit("slug-a", ["video"])
        manager.start()
        assert manager.wait(job) == "failed"
        assert manager.job(job)["error_code"] == "path_too_long"
        assert not (tmp_path / "out" / "slug-a").exists()
    finally:
        manager.shutdown()


def test_a_busy_course_does_not_hold_back_other_courses(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_BUSY_RETRY", 0.1)
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [])
    release, held = threading.Event(), threading.Event()

    def holder():
        with locks.course_lock(str(tmp_path / "out" / "slug-a")):
            held.set()
            release.wait(20)

    thread = threading.Thread(target=holder)
    thread.start()
    manager = _manager(tmp_path)
    try:
        assert held.wait(5)
        busy, other = manager.submit("slug-a", ["video"]), manager.submit("slug-b", ["video"])
        manager.start()
        assert manager.wait(other, 5) == "done"
        assert manager.job(busy)["waiting"] == "course_busy"
        time.sleep(0.5)  # many retries
        assert [e["message"] for e in manager.events(busy)] == ["queued", "crawling", "course_busy"]
        release.set()
        assert manager.wait(busy, 5) == "done"
    finally:
        release.set()
        thread.join(5)
        manager.shutdown()


def test_paused_by_the_user_stays_paused_over_restart_and_reconnect(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [])
    manager = _manager(tmp_path)
    job = manager.submit("slug-a", ["video"])
    assert manager.pause(job) and manager.job(job)["paused"] == "user"
    assert manager.shutdown()
    again = _manager(tmp_path)
    try:
        again.start()
        again.resume()  # what a reconnect does: only sign-in pauses are lifted
        time.sleep(0.3)
        assert again.job(job)["paused"] == "user"
        assert again.resume_job(job) and again.wait(job) == "done"
        assert not again.pause(job) and not again.resume_job(job)
    finally:
        again.shutdown()


def test_a_database_from_before_file_selection_gains_the_column(tmp_path):
    path = str(tmp_path / "app.db")
    old = db.SCHEMA_PATH.read_text(encoding="utf-8")
    start = old.index("    error_msg   TEXT,")
    end = old.index(");", start)
    with sqlite3.connect(path) as conn:
        conn.executescript(old[:start] + "    error_msg   TEXT\n" + old[end:])
        conn.execute("INSERT INTO jobs (slug, types_json) VALUES ('a', '[]')")
    conn = db.connect(path)
    try:
        assert conn.execute("SELECT items_json FROM jobs").fetchone()["items_json"] is None
    finally:
        conn.close()
