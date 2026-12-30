"""Crawl, gather, select, download and verify against the fake server (roadmap 7.1).

The real dl_coursera crawl and gather run; only the site address points at the local server.
"""

import time

import pytest

from coursera_app.download_engine import download_course
from coursera_app.jobs import JobManager
from tests.fake_coursera import SLUG

pytestmark = pytest.mark.integration


def _manager(tmp_path, cookies):
    manager = JobManager(
        str(tmp_path / "data" / "app.db"),
        cookies=lambda: cookies,
        download_dir=str(tmp_path / "dl"),
    )
    manager.start()
    return manager


def _verify(tmp_path, server, items):
    for item in items:
        path = tmp_path / "dl" / item["rel_path"]
        lecture = "extra" if "extra" in item["rel_path"] or "/02@" in item["rel_path"] else "intro"
        assert path.read_bytes() == server.files[lecture + path.suffix], item["rel_path"]
    assert not list((tmp_path / "dl").rglob("*.part*"))


def test_crawl_gather_download_against_fake_server(tmp_path, course_server, loopback_cookies):
    """One end-to-end run under 30 seconds; files verified byte-for-byte. No live Coursera."""
    started = time.monotonic()
    course_server.signature = "first"
    manager = _manager(tmp_path, loopback_cookies)
    try:
        job = manager.submit(SLUG, ["video", "subtitle"])
        assert manager.wait(job) == "done"
        assert sorted(i["kind"] for i in manager.items(job)) == ["subtitle", "video"]
        _verify(tmp_path, course_server, manager.items(job))
        assert not list((tmp_path / "dl").rglob("*.pdf"))
        assert not list((tmp_path / "dl").rglob("*.html"))

        second = manager.submit(SLUG, ["pdf", "reading"])
        assert manager.wait(second) == "done"
        _verify(tmp_path, course_server, manager.items(second))
        assert list((tmp_path / "dl").rglob("*.pdf")) and list((tmp_path / "dl").rglob("*.html"))
    finally:
        assert manager.shutdown()
    assert time.monotonic() - started < 30


def test_cancel_restart_resume_and_expired_addresses(tmp_path, course_server, loopback_cookies):
    video = bytes(range(256)) * 4000
    course_server.files["intro.mp4"] = video
    course_server.faults["/files/intro.mp4"] = [{"trickle": 0.2}]
    manager = _manager(tmp_path, loopback_cookies)
    job = manager.submit(SLUG, ["video", "subtitle", "pdf"])
    deadline = time.monotonic() + 10
    while not any(p.stat().st_size for p in (tmp_path / "dl").rglob("*.mp4.part")):
        assert time.monotonic() < deadline
        time.sleep(0.01)
    manager.cancel(job)
    assert manager.wait(job) == "cancelled"
    assert manager.shutdown()

    # A new process: the cached addresses are used for the first try, then expire.
    course_server.signature = "rotated"
    course_server.faults["/files/intro.pdf"] = [{"status": 503}]
    manager = _manager(tmp_path, loopback_cookies)
    try:
        assert manager.job(job)["status"] == "cancelled"
        retry = manager.retry_failed(job)
        assert manager.wait(retry) == "done"
        _verify(tmp_path, course_server, manager.items(retry))
    finally:
        assert manager.shutdown()
    assert any(
        h.get("Range")
        for p, h in course_server.requests
        if "intro.mp4" in p and "Signature=rotated" in p
    )


def test_cached_unsigned_address_expires_and_is_gathered_again(
    tmp_path, course_server, loopback_cookies
):
    manager = _manager(tmp_path, loopback_cookies)
    try:
        assert manager.wait(manager.submit(SLUG, ["subtitle"])) == "done"
        course_server.signature = "now-required"  # the cached, unsigned addresses get 403
        job = manager.submit(SLUG, ["video"])
        assert manager.wait(job) == "done"
        _verify(tmp_path, course_server, manager.items(job))
    finally:
        assert manager.shutdown()
    assert len(course_server.paths("/api/onDemandCourseMaterials")) == 2


def test_permanent_failure_is_reported_and_others_complete(
    tmp_path, course_server, loopback_cookies
):
    del course_server.files["intro.srt"]
    manager = _manager(tmp_path, loopback_cookies)
    try:
        job = manager.submit(SLUG, ["video", "subtitle"])
        assert manager.wait(job) == "done_with_errors"
        assert {i["kind"]: i["status"] for i in manager.items(job)} == {
            "video": "done",
            "subtitle": "failed",
        }
    finally:
        assert manager.shutdown()


def test_partly_unreadable_course_is_never_reported_as_complete(
    tmp_path, course_server, loopback_cookies
):
    route = "/api/onDemandLectureVideos.v1/C1~Intro"
    course_server.faults[route] = [{"status": 500}] * 3
    manager = _manager(tmp_path, loopback_cookies)
    try:
        job = manager.submit(SLUG, ["video"])
        assert manager.wait(job) == "done_with_errors"
        assert manager.job(job)["error_code"] == "partial_course"
        course_server.faults[route] = [{"status": 500}] * 3
        legacy = download_course(
            cookies=loopback_cookies,
            course_slug=SLUG,
            output_dir=str(tmp_path / "legacy"),
            selected_types=["video"],
        )
        assert legacy["failed"] == 1
        retry = manager.retry_failed(job)
        assert manager.wait(retry) == "done" and len(manager.items(retry)) == 1
    finally:
        assert manager.shutdown()
