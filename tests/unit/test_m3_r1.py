"""Regression tests for the independent M3 verification findings (M3-R1).

F numbers refer to docs/reports/M3_INDEPENDENT_VERIFICATION.md on review/m3-verification.
Synthetic data and loopback servers only.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from coursera_app import cache, download_engine, engine, jobs, locks
from coursera_app.downloader import ItemResult, download_one
from coursera_app.errors import Cancelled, NetworkError
from coursera_app.services.download_service import run_downloads
from tests import fake_coursera

BODY = bytes(range(256)) * 1200
ETAG = '"v1"'
FAST = {"base_delay": 0.01, "timeout": (2, 2)}
SLUG = fake_coursera.SLUG
ROOT = str(Path(__file__).resolve().parents[2])


class Raw:
    """A loopback server whose reply bytes the test writes itself."""

    def __init__(self) -> None:
        self.reply = None  # callable(offset, send)
        self.ranges: list[int] = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}/file.bin"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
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
            offset = 0
            for line in data.decode("latin-1").split("\r\n"):
                if line.lower().startswith("range: bytes="):
                    offset = int(line.split("=")[1].rstrip("-"))
            self.ranges.append(offset)
            try:
                self.reply(offset, conn.sendall)
            except OSError:
                pass


@pytest.fixture
def raw(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    server = Raw()
    yield server
    server.sock.close()


def head(offset: int, length: int, total: int = len(BODY), **headers) -> bytes:
    lines = [f"HTTP/1.1 {'206 Partial' if offset else '200 OK'}", "Connection: close",
             f"Content-Length: {length}", f"ETag: {ETAG}"]
    if offset:
        lines.append(f"Content-Range: bytes {offset}-{total - 1}/{total}")
    lines += [f"{k.replace('_', '-')}: {v}" for k, v in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")


def paced(piece: int, pause: float, stop_after: int | None = None):
    def reply(offset, send):
        send(head(offset, len(BODY) - offset))
        end = len(BODY) if stop_after is None else min(len(BODY), offset + stop_after)
        for i in range(offset, end, piece):
            send(BODY[i : min(i + piece, end)])
            time.sleep(pause)

    return reply


def get(raw, path, **kw):
    kw = {**FAST, "cancel": threading.Event(), **kw}
    return download_one(raw.url, str(path), **kw)


# ---------- F1: concurrent downloads and on-disk size ----------


def test_second_download_of_a_course_waits_for_the_first(raw, tmp_path, monkeypatch):
    raw.reply = paced(16384, 0.03)
    target = tmp_path / "out" / "slug-a" / "video.mp4"
    task = engine.Task(raw.url, str(target), "video", "ident")
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [task])
    results = []

    def run():
        results.append(download_engine.download_course(
            cookies=[], course_slug="slug-a", output_dir=str(tmp_path / "out"),
            selected_types=["video"]))

    threads = [threading.Thread(target=run) for _ in range(2)]
    threads[0].start()
    time.sleep(0.1)
    threads[1].start()
    for t in threads:
        t.join(30)
    assert target.read_bytes() == BODY
    assert [(r["succeeded"], r["skipped"], r["failed"]) for r in results] == [(1, 0, 0), (0, 1, 0)]
    assert len(raw.ranges) == 1


def test_course_lock_holds_between_processes(tmp_path):
    course = tmp_path / "c"
    child = (
        "import sys, time\n"
        "from coursera_app.locks import course_lock\n"
        "with course_lock(sys.argv[1]):\n"
        "    print('held', flush=True)\n"
        "    time.sleep(60)\n"
    )
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", child, str(course)], stdout=subprocess.PIPE, text=True, cwd=ROOT
    )
    try:
        assert proc.stdout.readline().strip() == "held"
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        with pytest.raises(Cancelled), locks.course_lock(str(course), cancel):
            pytest.fail("the other process holds the lock")
    finally:
        proc.kill()
        proc.wait(10)
    with locks.course_lock(str(course)), locks.course_lock(str(course)):  # freed, reentrant
        pass


def test_job_waiting_for_a_busy_course_can_be_cancelled(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: pytest.fail("course is busy"))
    manager = jobs.JobManager(
        str(tmp_path / "app.db"), cookies=list, download_dir=str(tmp_path / "out")
    )
    release = threading.Event()
    held = threading.Event()

    def holder():
        with locks.course_lock(str(tmp_path / "out" / "slug-a")):
            held.set()
            release.wait(20)

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        assert held.wait(5)
        manager.start()
        job = manager.submit("slug-a", ["video"])
        time.sleep(0.3)
        assert manager.job(job)["waiting"] == "course_busy" and manager.cancel(job)
        assert manager.wait(job, 5) == "cancelled"
    finally:
        release.set()
        thread.join(5)
        assert manager.shutdown()


def test_two_direct_downloads_of_one_path_take_turns(raw, tmp_path):
    raw.reply = paced(16384, 0.03)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(get(raw, tmp_path / "f"))) for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert (tmp_path / "f").read_bytes() == BODY
    assert sorted(r.status for r in results) == ["done", "skipped"]


def test_appended_part_file_is_never_promoted(raw, tmp_path):
    raw.reply = paced(16384, 0.0)
    path = tmp_path / "f"
    once = []

    def intrude(_path, done, _total):
        if done == len(BODY) and not once:  # after our last byte, before the rename
            once.append(1)
            with open(f"{path}.part", "ab") as fh:
                fh.write(b"SECOND-WRITER")

    assert get(raw, path, on_progress=intrude).status == "done"
    assert path.read_bytes() == BODY and len(raw.ranges) == 2


# ---------- F2: slow links ----------


def test_cancel_is_prompt_and_keeps_bytes_on_a_slow_link(raw, tmp_path):
    raw.reply = paced(1024, 0.2)
    cancel = threading.Event()
    threading.Timer(1.0, cancel.set).start()
    start = time.monotonic()
    result = get(raw, tmp_path / "f", cancel=cancel)
    assert result.status == "cancelled" and time.monotonic() - start < 3
    assert os.path.getsize(tmp_path / "f.part") >= 1024


def test_drops_smaller_than_one_chunk_still_make_progress(raw, tmp_path):
    raw.reply = paced(60000, 0.0, stop_after=60000)
    for _ in range(3):
        if get(raw, tmp_path / "f").status == "done":
            break
    assert (tmp_path / "f").read_bytes() == BODY
    assert raw.ranges == sorted(set(raw.ranges))  # every request started further on


# ---------- F11: compressed replies ----------


def encoded(body: bytes, encoding: str):
    return lambda offset, send: send(head(0, len(body), Content_Encoding=encoding) + body)


@pytest.mark.parametrize(
    ("body", "encoding"),
    [
        (gzip.compress(BODY)[:200], "gzip"),
        (b"not compressed at all", "gzip"),
        (BODY, "br"),
    ],
    ids=["cut", "damaged", "unsupported"],
)
def test_bad_compressed_reply_leaves_no_final_file(raw, tmp_path, body, encoding):
    raw.reply = encoded(body, encoding)
    assert get(raw, tmp_path / "f", max_attempts=2).status == "failed"
    assert not (tmp_path / "f").exists()


def test_complete_multi_member_gzip_reply_is_decoded(raw, tmp_path):
    raw.reply = encoded(gzip.compress(BODY[:100_000]) + gzip.compress(BODY[100_000:]), "gzip")
    assert get(raw, tmp_path / "f").status == "done"
    assert (tmp_path / "f").read_bytes() == BODY


# ---------- F3, F4: the engine's own requests ----------


def test_engine_logs_no_signed_url_without_any_log_setup(
    tmp_path, course_server, loopback_cookies, monkeypatch, caplog
):
    monkeypatch.setattr(logging, "_logRecordFactory", logging.LogRecord)
    course_server.signature = "SYNTHETIC-SIG-r1"
    original = fake_coursera._Handler._json

    def extra_asset(handler, data):
        if handler.path.startswith("/api/assets.v1"):
            data["elements"].append(data["elements"][0])
        original(handler, data)

    monkeypatch.setattr(fake_coursera._Handler, "_json", extra_asset)
    engine.crawl_and_gather(
        cookies=loopback_cookies, slug=SLUG, output_dir=str(tmp_path / "out")
    )
    assert "unexpected number of assets" in caplog.text
    assert course_server.signature not in caplog.text


def test_stalled_engine_request_times_out(tmp_path, course_server, loopback_cookies, monkeypatch):
    monkeypatch.setattr(engine, "REQUEST_TIMEOUT", (1, 0.3))
    course_server.faults[f"/api/onDemandSpecializations.v1?q=slug&slug={SLUG}"] = [{"delay": 3}]
    course_server.faults["/api/onDemandSpecializations.v1"] = [{"delay": 3}]
    start = time.monotonic()
    with pytest.raises(NetworkError):
        engine.crawl_and_gather(
            cookies=loopback_cookies, slug=SLUG, output_dir=str(tmp_path / "out")
        )
    assert time.monotonic() - start < 2.5


def test_cancel_stops_a_crawl_and_caches_nothing(tmp_path, course_server, loopback_cookies):
    cancel = threading.Event()
    course_server.faults["/api/onDemandLectureVideos.v1/C1~Intro"] = [{"delay": 1}]
    threading.Timer(0.3, cancel.set).start()
    with pytest.raises(Cancelled):
        engine.crawl_and_gather(
            cookies=loopback_cookies, slug=SLUG, output_dir=str(tmp_path / "out"), cancel=cancel
        )
    assert cache.load_structure(str(tmp_path / "out" / SLUG)) is None
    assert os.listdir(tmp_path / "cookie-tmp") == []


# ---------- F5 - F10 ----------


@pytest.mark.parametrize(
    "change",
    [
        {"tasks": [{"rel": "c/a.pdf", "id": "x", "url": "http://["}]},
        {"created": 10**400},
    ],
    ids=["unparseable-url", "huge-timestamp"],
)
def test_damaged_structure_cache_is_ignored(tmp_path, change):
    record = {"version": 1, "created": time.time(), "reading": False, "pages": [], "tasks": []}
    (tmp_path / "c" / ".cache").mkdir(parents=True)
    (tmp_path / "c" / ".cache" / "structure.json").write_text(json.dumps({**record, **change}))
    assert engine._from_cache(tmp_path / "c", str(tmp_path), 3600, False) is None


def test_cancel_during_a_failing_second_crawl_stays_cancelled(tmp_path):
    cancel = threading.Event()
    task = engine.Task("u", str(tmp_path / "c" / "a.mp4"), "video", "i")

    def regather():
        cancel.set()
        raise NetworkError("synthetic")

    [result] = run_downloads(
        [task], root=str(tmp_path), course_dir=str(tmp_path / "c"), cancel=cancel,
        regather=regather, download=lambda u, p, **kw: ItemResult(p, "failed", "http_403"),
    )
    assert result.status == "cancelled"


def test_identical_waiting_job_is_not_queued_twice(tmp_path):
    manager = jobs.JobManager(
        str(tmp_path / "app.db"), cookies=list, download_dir=str(tmp_path / "out")
    )
    try:
        first = manager.submit("slug-a", ["video", "pdf"])
        assert manager.submit("slug-a", ["pdf", "video"]) == first
        assert manager.submit("slug-a", ["pdf"]) != first  # another selection still queues
        assert len(manager.jobs()) == 2
    finally:
        manager.shutdown()


def test_legacy_choices_follow_the_documented_table():
    tasks = [{"filename": n} for n in ("a.webm", "b.ipynb", "c.zip", "d.html")]

    def pick(choice):
        return [t["filename"] for t in download_engine._filter_download_tasks(tasks, [choice])]

    assert pick("video") == ["a.webm"]
    assert pick("supplement") == ["b.ipynb", "c.zip"]
    assert pick("assignment") == ["d.html"]


def test_unverified_files_are_counted_and_named(tmp_path, monkeypatch):
    target = tmp_path / "out" / "slug-a" / "v.mp4"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"only the first part")
    task = engine.Task("", str(target), "video", "i")
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [task])
    result = download_engine.download_course(
        cookies=[], course_slug="slug-a", output_dir=str(tmp_path / "out"),
        selected_types=["video"])
    assert (result["unverified"], result["unverified_files"]) == (1, ["v.mp4"])


@pytest.mark.skipif(os.name == "nt", reason="creating a symlink needs extra rights")
def test_escaping_path_stays_a_failure(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    (root / "c").mkdir(parents=True)
    outside.mkdir()
    (outside / "a.pdf").write_bytes(b"something else")
    os.symlink(outside, root / "c" / "week")
    task = engine.Task("u", str(root / "c" / "week" / "a.pdf"), "pdf", "i")
    [result] = run_downloads(
        [task], root=str(root), course_dir=str(root / "c"), cancel=threading.Event()
    )
    assert (result.status, result.error_code) == ("failed", "path_outside_output")
