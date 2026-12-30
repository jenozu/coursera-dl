"""Job manager, cache, secret-handling and path probes (tasks 15-18).

Tests under "findings" assert the required behaviour, so a failure is a reproduction.
"""

from __future__ import annotations

import io
import json
import logging
import os
import pickle
import random
import sqlite3
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from conftest import SECRET, head

from coursera_app import cache, db, download_engine, engine, jobs
from coursera_app.downloader import ItemResult
from coursera_app.errors import NetworkError
from coursera_app.logging_setup import setup_logging
from coursera_app.security import MAX_PATH

SLUG = "sample-course-one"
TYPES = ["video", "subtitle", "pdf"]


def child_env():
    """Let child processes import the checkout under test from any working directory."""
    root = str(Path(jobs.__file__).resolve().parents[1])
    return {**os.environ, "PYTHONPATH": root}


def manager(tmp_path, cookies, **kw):
    return jobs.JobManager(
        str(tmp_path / "data" / "app.db"),
        cookies=lambda: cookies,
        download_dir=str(tmp_path / "out"),
        **kw,
    )


def files_containing(root: Path, needle: bytes) -> list[str]:
    hits = []
    for p in root.rglob("*"):
        if p.is_file() and needle in p.read_bytes():
            hits.append(str(p.relative_to(root)))
    return hits


# ---------- controls ----------


def test_no_secret_on_disk_after_a_signed_crawl(site, tmp_path, cookies):
    site.signature = "SYNTHETIC-SIG-91ab"
    handler = setup_logging(str(tmp_path / "data" / "logs"), logging.DEBUG)
    mgr = manager(tmp_path, cookies)
    try:
        mgr.start()
        job = mgr.submit(SLUG, TYPES)
        assert mgr.wait(job) == "done", mgr.job(job)
    finally:
        mgr.shutdown()
        logging.getLogger().removeHandler(handler)
    for needle in (site.signature, SECRET):
        assert files_containing(tmp_path, needle.encode()) == []


def test_planted_pickle_is_deleted_and_never_loaded(site, tmp_path, cookies):
    marker = tmp_path / "pickle-ran"

    class Bomb:
        def __reduce__(self):
            return (Path.touch, (marker,))

    folder = tmp_path / "out" / SLUG / ".cache"
    folder.mkdir(parents=True)
    (folder / "crawl.pkl").write_bytes(pickle.dumps(Bomb()))
    engine.crawl_and_gather(cookies=cookies, slug=SLUG, output_dir=str(tmp_path / "out"))
    assert not marker.exists() and not (folder / "crawl.pkl").exists()


def test_hostile_server_names_stay_inside_and_within_limits(tmp_path):
    rng = random.Random(14)  # noqa: S311 - reproducible fuzz
    alphabet = ["..", "/", "\\", ":", "CON", "nul", " ", ".", "\x00", "é", "😀", "a" * 90, "~", "*"]
    root = tmp_path / "out"
    root.mkdir()
    staging = tmp_path / "stage"
    staging.mkdir()
    seen: set[str] = set()
    for _ in range(3000):
        name = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 8)))
        raw = {"url": "http://127.0.0.1/x", "filename": os.path.join(str(staging), "c", name)}
        try:
            task = engine._to_task(raw, str(root), seen, str(staging))
        except ValueError:  # embedded NUL: rejected, nothing written
            continue
        assert os.path.commonpath([str(root), task.path]) == str(root), name
        assert len(task.path.encode("utf-16-le")) // 2 <= MAX_PATH, name


def test_sigkill_mid_download_then_restart_and_resume(raw, tmp_path, cookies):
    body = bytes(range(256)) * 2000

    def reply(headers, send):
        offset = int(headers.get("range", "bytes=0-")[6:-1])
        extra = {}
        if offset:
            extra["Content_Range"] = f"bytes {offset}-{len(body) - 1}/{len(body)}"
        send(head("206 Partial Content" if offset else "200 OK",
                  Content_Length=len(body) - offset, ETag='"k"', **extra))
        for i in range(offset, len(body), 32768):
            send(body[i : i + 32768])
            time.sleep(0.2)

    raw.reply = reply
    child = textwrap.dedent(
        """
        import sys, time
        from coursera_app import engine, jobs
        url, base = sys.argv[1], sys.argv[2]
        engine.COOKIE_TMP_DIR = base + "/cookie-tmp"
        task = engine.Task(url, base + "/out/slug-a/v.mp4", "video", "id")
        engine.crawl_and_gather = lambda **kw: [task]
        m = jobs.JobManager(base + "/data/app.db", cookies=lambda: [], download_dir=base + "/out")
        m.start()
        m.submit("slug-a", ["video"])
        time.sleep(60)
        """
    )
    proc = subprocess.Popen([sys.executable, "-c", child, raw.url, str(tmp_path)], env=child_env())  # noqa: S603
    part = tmp_path / "out" / "slug-a" / "v.mp4.part"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and not (part.exists() and part.stat().st_size > 100000):
        time.sleep(0.05)
    proc.kill()
    proc.wait(10)
    kept = part.stat().st_size
    mgr = manager(tmp_path, cookies)
    try:
        assert mgr.job(1)["status"] == "interrupted"
        assert {i["status"] for i in mgr.items(1)} == {"interrupted"}
        task = engine.Task(raw.url, str(tmp_path / "out" / "slug-a" / "v.mp4"), "video", "id")
        engine_crawl, engine.crawl_and_gather = engine.crawl_and_gather, lambda **kw: [task]
        try:
            mgr.start()
            again = mgr.retry_failed(1)
            assert mgr.wait(again) == "done"
        finally:
            engine.crawl_and_gather = engine_crawl
    finally:
        mgr.shutdown()
    assert (tmp_path / "out" / "slug-a" / "v.mp4").read_bytes() == body
    assert raw.requests[-1]["range"] == f"bytes={kept}-"


def test_sigkill_mid_crawl_is_swept_at_next_start(tmp_path, cookies):
    child = textwrap.dedent(
        """
        import sys, time
        from coursera_app import engine
        base = sys.argv[1]
        engine.COOKIE_TMP_DIR = base + "/cookie-tmp"
        def stuck(cookie_file, slug, outdir):
            open(outdir + "/signed.txt", "w").write("Signature=SYNTHETIC")
            print("ready", flush=True)
            time.sleep(60)
        engine._call_crawl = stuck
        c = [{"name": "CAUTH", "value": "SYNTHETIC", "domain": ".coursera.org"}]
        engine.crawl_and_gather(cookies=c, slug="slug-a", output_dir=base + "/out")
        """
    )
    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", child, str(tmp_path)],
        stdout=subprocess.PIPE, text=True, env=child_env(),
    )
    assert proc.stdout.readline().strip() == "ready"
    proc.kill()
    proc.wait(10)
    assert os.listdir(tmp_path / "cookie-tmp")
    manager(tmp_path, cookies).shutdown()
    assert os.listdir(tmp_path / "cookie-tmp") == []


def test_database_refuses_bad_status_and_second_running_job(tmp_path, cookies):
    manager(tmp_path, cookies).shutdown()
    path = str(tmp_path / "data" / "app.db")
    with pytest.raises(sqlite3.IntegrityError), db.transaction(path) as conn:
        conn.execute("INSERT INTO jobs (slug, types_json, status) VALUES ('a', '[]', 'bogus')")
    with pytest.raises(sqlite3.IntegrityError), db.transaction(path) as conn:
        for status in ("crawling", "downloading"):
            conn.execute(
                "INSERT INTO jobs (slug, types_json, status) VALUES ('a', '[]', ?)", (status,)
            )


def test_failed_item_write_does_not_wedge_the_queue(tmp_path, cookies, monkeypatch):
    task = engine.Task("u", str(tmp_path / "out" / "slug-a" / "v.mp4"), "video", "i")
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [task])
    mgr = manager(tmp_path, cookies, download=lambda url, p, **kw: ItemResult(p, "BOGUS"))
    try:
        mgr.start()
        first = mgr.submit("slug-a", ["video"])
        assert mgr.wait(first) == "failed"
        second = mgr.submit("slug-a", ["video"])
        assert mgr.wait(second) == "failed"
    finally:
        mgr.shutdown()


# ---------- findings ----------


@pytest.mark.parametrize(
    "change",
    [
        {"tasks": [{"rel": "c/a.pdf", "id": "x", "url": "http://["}]},
        {"created": 10**400},
    ],
    ids=["unparseable-url", "huge-timestamp"],
)
def test_corrupt_structure_cache_means_no_record(tmp_path, change):
    record = {"version": 1, "created": time.time(), "reading": False, "pages": [], "tasks": []}
    course = tmp_path / "c"
    (course / ".cache").mkdir(parents=True)
    (course / ".cache" / "structure.json").write_text(json.dumps({**record, **change}))
    assert cache.load_structure(str(course)) is None


def test_cancel_stays_cancelled_when_the_second_crawl_fails(tmp_path, cookies, monkeypatch):
    task = engine.Task("u", str(tmp_path / "out" / "slug-a" / "v.mp4"), "video", "i")
    mgr = manager(
        tmp_path, cookies, download=lambda u, p, **kw: ItemResult(p, "failed", "http_403")
    )

    def crawl(**kw):
        if not kw["refresh"]:
            return [task]
        assert mgr.cancel(1) is True
        raise NetworkError("synthetic")

    monkeypatch.setattr(engine, "crawl_and_gather", crawl)
    try:
        mgr.start()
        job = mgr.submit("slug-a", ["video"])
        assert mgr.wait(job) == "cancelled", mgr.job(job)["status"]
    finally:
        mgr.shutdown()


def test_one_course_has_one_waiting_job(tmp_path, cookies):
    mgr = manager(tmp_path, cookies)  # not started: both stay queued
    try:
        mgr.submit("slug-a", ["video"])
        try:
            mgr.submit("slug-a", ["video"])
        except jobs.JobError:
            pass
        assert len([j for j in mgr.jobs() if j["status"] == "queued"]) == 1
    finally:
        mgr.shutdown()


def test_engine_warning_does_not_print_a_signed_url(site, tmp_path, cookies, monkeypatch):
    """The app never calls install_redaction, so this is what reaches the console."""
    from tests import fake_coursera

    # Another probe calls setup_logging, which redacts process-wide: start as the app does.
    monkeypatch.setattr(logging, "_logRecordFactory", logging.LogRecord)

    site.signature = "SYNTHETIC-SIG-44cd"
    original = fake_coursera._Handler._json

    def extra_asset(handler, data):
        if handler.path.startswith("/api/assets.v1"):
            data["elements"].append(data["elements"][0])
        original(handler, data)

    out = io.StringIO()
    handler = logging.StreamHandler(out)
    logging.getLogger().addHandler(handler)
    fake_coursera._Handler._json = extra_asset
    try:
        engine.crawl_and_gather(cookies=cookies, slug=SLUG, output_dir=str(tmp_path / "out"))
    finally:
        fake_coursera._Handler._json = original
        logging.getLogger().removeHandler(handler)
    assert "unexpected number of assets" in out.getvalue(), out.getvalue()[:500]
    assert site.signature not in out.getvalue()


def test_legacy_videos_choice_matches_the_documented_table():
    """README and engine.KINDS list .webm under Videos."""
    assert engine.classify("a.webm") == "video"
    picked = download_engine._filter_download_tasks([{"filename": "a.webm"}], ["video"])
    assert picked == [{"filename": "a.webm"}]


def test_unverified_files_are_visible_in_the_legacy_summary(raw, tmp_path, monkeypatch):
    """A cut-off file from the old downloader, and a server that now answers 500."""
    target = tmp_path / "out" / "slug-a" / "v.mp4"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"only the first part")
    raw.reply = lambda h, send: send(head("500 Oops", Content_Length=0, Retry_After=0))
    task = engine.Task(raw.url, str(target), "video", "i")
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [task])
    result = download_engine.download_course(
        cookies=[], course_slug="slug-a", output_dir=str(tmp_path / "out"),
        selected_types=["video"])
    del result["output_dir"]  # the temporary folder is named after this test
    print(result)
    assert result["failed"] or "unverified" in str(result)


def test_corrupt_cache_recovers_on_the_next_run(site, tmp_path, cookies):
    """One bad value in structure.json must not fail every later download of the course."""
    out = str(tmp_path / "out")
    engine.crawl_and_gather(cookies=cookies, slug=SLUG, output_dir=out)
    path = tmp_path / "out" / SLUG / ".cache" / "structure.json"
    data = json.loads(path.read_text())
    data["tasks"][0]["url"] = "http://["
    path.write_text(json.dumps(data))
    errors = []
    for _ in range(2):
        try:
            engine.crawl_and_gather(cookies=cookies, slug=SLUG, output_dir=out)
        except Exception as exc:  # noqa: BLE001 - recording what the user would see
            errors.append(type(exc).__name__)
    assert errors == []
