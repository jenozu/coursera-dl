"""M3-R1 challenge probes: the engine's requests, cancellation and M2 protections.

FakeCoursera plus the real dl_coursera crawl; synthetic cookie values only.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import pytest
import requests
from conftest import SECRET

from coursera_app import cache, engine, jobs, logging_setup
from coursera_app.errors import AppError, Cancelled
from tests import fake_coursera

SLUG = fake_coursera.SLUG
VIDEOS = "/api/onDemandLectureVideos.v1/C1~Intro"


def crawl(cookies, tmp_path, name="out", **kw):
    return engine.crawl_and_gather(cookies=cookies, slug=SLUG,
                                   output_dir=str(tmp_path / name), **kw)


def secret_files(*roots):
    hits = []
    for root in roots:
        for f in Path(root).rglob("*"):
            if f.is_file() and SECRET.encode() in f.read_bytes():
                hits.append(str(f))
    return hits


def leftovers(tmp_path):
    folder = tmp_path / "cookie-tmp"
    return os.listdir(folder) if folder.exists() else []


def test_every_engine_request_has_a_timeout_and_others_are_untouched(
    tmp_path, site, cookies, monkeypatch
):
    seen = []
    send = requests.Session.send

    def record(self, request, **kw):
        seen.append((type(self).__name__, kw.get("timeout")))
        return send(self, request, **kw)

    monkeypatch.setattr(requests.Session, "send", record)
    assert crawl(cookies, tmp_path)
    assert len(seen) == len(site.requests)
    assert {s for s in seen} == {("_EngineSession", (10, 30))}
    assert requests.Session.__name__ == "Session"


def trickle(monkeypatch, path, pause):
    original = fake_coursera._Handler._send

    def slow(handler, status, body, ctype="application/json", headers=None):
        if not handler.path.startswith(path):
            return original(handler, status, body, ctype, headers)
        handler.send_response(status)
        handler.send_header("Content-Length", str(len(body)))
        handler.end_headers()
        for i in range(0, len(body), max(1, len(body) // 20)):
            handler.wfile.write(body[i : i + max(1, len(body) // 20)])
            handler.wfile.flush()
            time.sleep(pause)

    monkeypatch.setattr(fake_coursera._Handler, "_send", slow)


@pytest.mark.parametrize("pause", [0.1, 0.2])
def test_residual_trickling_reply_outlasts_the_timeout_and_cancel(
    tmp_path, site, cookies, monkeypatch, pause
):
    """The disclosed F4 residual: how long after cancel a trickled reply holds the crawl."""
    monkeypatch.setattr(engine, "REQUEST_TIMEOUT", (1, 0.5))
    trickle(monkeypatch, VIDEOS, pause)
    cancel = threading.Event()
    cancelled_at = []

    def stop():
        cancelled_at.append(time.monotonic())
        cancel.set()

    threading.Timer(0.5, stop).start()
    with pytest.raises(Cancelled):
        crawl(cookies, tmp_path, cancel=cancel)
    print(f"reply took ~{20 * pause:.0f}s with a 0.5s read timeout; "
          f"cancel honoured {time.monotonic() - cancelled_at[0]:.1f}s after it was set")
    assert leftovers(tmp_path) == [] and not secret_files(tmp_path / "out")


def test_cancel_with_the_real_timeout_on_a_silent_server(tmp_path, site, cookies):
    """No patching: a mid-crawl request that never answers, then Cancel."""
    site.faults[VIDEOS] = [{"delay": 45}]
    cancel = threading.Event()
    threading.Timer(1, cancel.set).start()
    start = time.monotonic()
    with pytest.raises(Cancelled):
        crawl(cookies, tmp_path, cancel=cancel)
    print(f"cancelled crawl returned after {time.monotonic() - start:.1f}s")
    assert time.monotonic() - start < 40 and leftovers(tmp_path) == []
    assert cache.load_structure(str(tmp_path / "out" / SLUG)) is None


def test_one_timeout_mid_crawl_is_retried(tmp_path, site, cookies, monkeypatch):
    monkeypatch.setattr(engine, "REQUEST_TIMEOUT", (1, 0.3))
    site.faults[VIDEOS] = [{"delay": 1}]
    partial = []
    tasks = crawl(cookies, tmp_path, on_partial=lambda: partial.append(1))
    assert not partial and any(t.kind == "video" for t in tasks)


def test_persistent_timeout_is_a_partial_course_and_not_cached(
    tmp_path, site, cookies, monkeypatch
):
    monkeypatch.setattr(engine, "REQUEST_TIMEOUT", (1, 0.3))
    site.faults[VIDEOS] = [{"delay": 1}] * 3
    partial = []
    crawl(cookies, tmp_path, on_partial=lambda: partial.append(1))
    assert partial and cache.load_structure(str(tmp_path / "out" / SLUG)) is None
    assert leftovers(tmp_path) == []


def test_cancel_in_one_thread_does_not_cancel_another(tmp_path, site, cookies):
    site.faults[VIDEOS] = [{"delay": 0.5}, {"delay": 0.5}]
    cancel = threading.Event()
    outcome = {}

    def run(name, event):
        try:
            outcome[name] = len(crawl(cookies, tmp_path, name, cancel=event))
        except AppError as exc:
            outcome[name] = exc.code

    threads = [threading.Thread(target=run, args=("a", cancel)),
               threading.Thread(target=run, args=("b", None))]
    for t in threads:
        t.start()
    threading.Timer(0.3, cancel.set).start()
    for t in threads:
        t.join(60)
    print(outcome)
    assert outcome["a"] == "cancelled" and isinstance(outcome["b"], int) and outcome["b"] > 0


@pytest.mark.parametrize("fail", ["ok", "http500", "timeout", "cancel"])
def test_m2_no_secret_survives_any_outcome(tmp_path, site, cookies, monkeypatch, caplog, fail):
    monkeypatch.setattr(logging, "_logRecordFactory", logging.LogRecord)
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(engine, "REQUEST_TIMEOUT", (1, 0.3))
    site.signature = "SYNTHETIC-SIG-77"
    cancel = threading.Event()
    if fail == "http500":
        site.faults[VIDEOS] = [{"status": 500}] * 3
    if fail == "timeout":
        site.faults[VIDEOS] = [{"delay": 1}] * 3
    if fail == "cancel":
        site.faults[VIDEOS] = [{"delay": 0.2}]
        threading.Timer(0.1, cancel.set).start()
    try:
        crawl(cookies, tmp_path, cancel=cancel)
    except AppError as exc:
        print(exc.code, exc.message)
    assert leftovers(tmp_path) == []
    assert not secret_files(tmp_path / "out")
    assert SECRET not in caplog.text and site.signature not in caplog.text


def test_m2_job_database_and_lock_file_hold_no_secret(tmp_path, site, cookies):
    site.signature = "SYNTHETIC-SIG-77"
    manager = jobs.JobManager(str(tmp_path / "db" / "app.db"), cookies=lambda: cookies,
                              download_dir=str(tmp_path / "out"))
    try:
        manager.start()
        job = manager.submit(SLUG, ["video", "pdf", "subtitle", "reading"])
        print(manager.wait(job, 60))
    finally:
        manager.shutdown()
    assert not secret_files(tmp_path / "out", tmp_path / "db")
    signed = [f for f in (tmp_path / "db").rglob("*") if f.is_file()
              and b"SYNTHETIC-SIG-77" in f.read_bytes()]
    assert not signed
    assert (tmp_path / "out" / SLUG / ".cache" / "download.lock").stat().st_size == 0
    assert leftovers(tmp_path) == []


def test_redaction_install_stays_single_after_many_crawls():
    for _ in range(5000):
        logging_setup.install_redaction()
    record = logging.getLogRecordFactory()("n", 20, "p", 1, "Signature=abc", (), None)
    assert "abc" not in record.getMessage()
