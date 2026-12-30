"""M4-R1: findings F1 and F2 of the independent M4 verification, at job level."""

from __future__ import annotations

import pytest

from coursera_app import jobs
from coursera_app.services.auth_service import SessionStore
from tests.fake_coursera import SLUG

SPEC = "/api/onDemandSpecializations.v1"
COURSE = "/api/onDemandCourses.v1"


@pytest.fixture
def world(tmp_path, course_server, loopback_cookies):
    store = SessionStore()
    store._replace(loopback_cookies, "manual")
    manager = jobs.JobManager.for_session(
        store, str(tmp_path / "data" / "app.db"), download_dir=str(tmp_path / "dl")
    )
    yield course_server, store, manager
    manager.shutdown(10)


def test_network_failure_after_a_course_refusal_leaves_the_session_alone(world):
    server, store, manager = world
    server.refused = {"C1"}
    server.faults["/memberships"] = [{}, {"status": 503}]
    job = manager.submit(SLUG, ["video"])
    manager.start()
    assert manager.wait(job) == "failed"
    assert manager.job(job)["error_code"] == "network"
    assert store.status()["state"] == "connected"


def test_expiry_during_the_crawl_pauses_the_running_job(world):
    server, store, manager = world
    server.faults["/memberships"] = [{}] + [{"status": 401}] * 20
    server.faults[SPEC] = [{"status": 401}] * 5
    server.faults[COURSE] = [{"status": 401}] * 5
    first, second = manager.submit(SLUG, ["video"]), manager.submit("other-course", ["video"])
    manager.start()
    manager.wait(first)
    manager.wait(second)
    assert [manager.job(j)["paused"] for j in (first, second)] == ["auth", "auth"]
    assert store.status()["state"] == "expired"
