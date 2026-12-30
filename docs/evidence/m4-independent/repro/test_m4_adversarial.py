"""Independent M4 verification: adversarial tests of the sign-in boundaries.

Synthetic cookies and the local fake server only. Each test states the behaviour M4 should have.
A strict xfail marks a defect reproduced at 45562d1; once it is fixed the test XPASSes and fails
the run, so that the marker gets removed. F-numbers refer to M4_INDEPENDENT_VERIFICATION.md.

Run from the repository root:
    python -m pytest -q -rxX -p tests.conftest docs/evidence/m4-independent/repro
"""

from __future__ import annotations

import logging
import random
import socket
import threading
import time

import pytest

from coursera_app import engine, jobs
from coursera_app.errors import CourseAccessDenied, NetworkError
from coursera_app.services import auth_service
from coursera_app.services.auth_service import SessionStore, check_session
from tests.fake_coursera import SLUG

SPEC = "/api/onDemandSpecializations.v1"
COURSE = "/api/onDemandCourses.v1"
SECRET = "SECRET-CAUTH-9f31"  # noqa: S105 - synthetic
SIGNED = "SECRET-SIGNATURE-77ab"  # noqa: S105 - synthetic


@pytest.fixture
def world(tmp_path, course_server, loopback_cookies):
    """A connected session and a manager that follows it, over the real dl_coursera crawl."""
    cookie = {**loopback_cookies[0], "value": SECRET}
    store = SessionStore()
    store._replace([cookie], "manual")
    manager = jobs.JobManager.for_session(
        store, str(tmp_path / "data" / "app.db"), download_dir=str(tmp_path / "dl")
    )
    yield course_server, store, manager, tmp_path, [cookie]
    manager.shutdown(10)


def _wait(condition, timeout=20):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


def _row(manager, job):
    j = manager.job(job)
    return j["status"], j["paused"], j["error_code"]


@pytest.mark.xfail(strict=True, reason="F2: running job fails instead of pausing")
def test_expiry_between_the_precheck_and_the_crawl_pauses_the_running_job(world):
    """Pre-check passes, then every request is refused with 401."""
    server, store, manager, _, _ = world
    server.faults["/memberships"] = [{}] + [{"status": 401}] * 20
    server.faults[SPEC] = [{"status": 401}] * 5
    server.faults[COURSE] = [{"status": 401}] * 5
    first, second = manager.submit(SLUG, ["video"]), manager.submit("other-course", ["video"])
    manager.start()
    manager.wait(first)
    manager.wait(second)
    assert _row(manager, second) == ("queued", "auth", "paused_auth")
    assert _row(manager, first) == ("queued", "auth", "paused_auth")


@pytest.mark.xfail(strict=True, reason="F1: network failure recorded as expiry")
def test_network_failure_after_a_course_refusal_does_not_expire_a_valid_session(world):
    """Sign-in is valid, one course is refused, and the confirming check gets a 503."""
    server, store, manager, _, _ = world
    server.refused = {"C1"}
    server.faults["/memberships"] = [{}, {"status": 503}]
    job, other = manager.submit(SLUG, ["video"]), manager.submit("other-course", ["video"])
    manager.start()
    manager.wait(job)
    manager.wait(other)
    assert (store.status()["state"], _row(manager, job)[1]) == ("connected", None)


def test_refused_course_with_a_working_check_fails_only_that_job(world):
    server, store, manager, _, _ = world
    server.refused = {"C1"}
    job = manager.submit(SLUG, ["video"])
    manager.start()
    assert manager.wait(job) == "failed"
    assert manager.job(job)["error_code"] == CourseAccessDenied.code
    assert store.status()["state"] == "connected"


@pytest.mark.xfail(strict=True, reason="F3: lookup failure refuses specialization")
def test_specialization_lookup_failure_does_not_refuse_the_whole_specialization(
    tmp_path, course_server, loopback_cookies
):
    """The user can open one course of two; the membership lookup gets one 503."""
    course_server.specializations["sample-spec"] = ["learning-how-to-learn", SLUG]
    course_server.refused = {"C0"}
    course_server.faults["/memberships"] = [{"status": 503}]
    try:
        tasks = engine.crawl_and_gather(
            cookies=loopback_cookies, slug="sample-spec", output_dir=str(tmp_path / "dl")
        )
    except NetworkError:
        return  # reporting the failed lookup is also correct
    assert tasks


@pytest.mark.xfail(strict=True, reason="F5: identical queued jobs")
def test_resubmitting_a_running_course_does_not_leave_two_identical_waiting_jobs(world):
    server, store, manager, _, _ = world
    again = []
    real = manager._download

    def resubmit_then_expire(url, path, **kw):
        if not again:
            again.append(manager.submit(SLUG, ["video"]))
            server.faults["/memberships"] = [{"status": 401}] * 20
            server.faults["/files/intro.mp4"] = [{"status": 403}] * 5
        return real(url, path, **kw)

    manager._download = resubmit_then_expire
    job = manager.submit(SLUG, ["video"])
    manager.start()
    _wait(lambda: again and manager.job(job)["paused"] == "auth")
    queued = [j["id"] for j in manager.jobs() if j["status"] == "queued"]
    assert len(queued) <= 1, f"identical queued jobs: {queued}"


@pytest.mark.xfail(strict=True, reason="F7: pre-existing cancel window")
def test_cancel_that_returns_true_never_ends_done(world, monkeypatch):
    """A cancel landing after the last check but before the final write."""
    server, store, manager, _, _ = world
    answers = []
    real_end = jobs.JobManager._end

    def cancel_first(self, job_id, to, *args):
        if to == "done":
            answers.append(self.cancel(job_id))
        return real_end(self, job_id, to, *args)

    monkeypatch.setattr(jobs.JobManager, "_end", cancel_first)
    job = manager.submit(SLUG, ["video"])
    manager.start()
    status = manager.wait(job)
    assert not (answers == [True] and status == "done"), "cancel() returned True, job is done"


# ---------- the session check itself (task 21) ----------


@pytest.mark.parametrize(
    ("status", "expected"),
    [(200, "valid"), (401, "expired"), (403, "expired"), (302, "network_error"),
     (404, "network_error"), (429, "network_error"), (500, "network_error"),
     (503, "network_error")],
)
def test_status_classification_over_a_real_socket(
    fake_coursera, loopback_cookies, status, expected
):
    url = f"{fake_coursera.base_url}/status/{status}"
    assert auth_service.check_cookies(loopback_cookies, url=url) == expected


def test_refused_connection_and_read_timeout_are_network_errors(
    fake_coursera, loopback_cookies, monkeypatch
):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    closed = f"http://127.0.0.1:{port}/memberships"
    assert auth_service.check_cookies(loopback_cookies, url=closed) == "network_error"
    real = auth_service.fetch_course_slugs
    monkeypatch.setattr(
        auth_service, "fetch_course_slugs", lambda c, **k: real(c, timeout=0.2, **k)
    )
    fake_coursera.faults["/memberships"] = [{"delay": 1}]
    slow = f"{fake_coursera.base_url}/memberships"
    assert auth_service.check_cookies(loopback_cookies, url=slow) == "network_error"


@pytest.mark.parametrize(
    ("expires", "expected", "sent"),
    [(0, "valid", 1), (None, "valid", 1), (4_102_444_800, "valid", 1),
     (4_102_444_800_000, "valid", 1), (1_000_000_000, "expired", 0), ("junk", "expired", 0)],
)
def test_session_and_persistent_cookie_expiry(
    fake_coursera, loopback_cookies, expires, expected, sent
):
    cookie = [{**loopback_cookies[0], "expires": expires}]
    url = f"{fake_coursera.base_url}/memberships"
    assert auth_service.check_cookies(cookie, url=url) == expected
    assert len(fake_coursera.requests) == sent


# ---------- the three-line correction (aa924d6) ----------


@pytest.mark.parametrize("answer", ["valid", "network_error", "expired"])
@pytest.mark.parametrize("trigger", ["failed_file", "partial_course"])
def test_cancel_during_a_later_check_is_honoured(world, trigger, answer):
    server, store, manager, _, _ = world
    calls = []

    def check():
        calls.append(1)
        if len(calls) == 1:
            return "valid"
        assert manager.cancel(job)
        return answer

    manager._check = check
    if trigger == "failed_file":
        server.faults["/files/intro.mp4"] = [{"status": 404}] * 5
    else:
        server.faults["/api/onDemandSupplements.v1/C1~S1"] = [{"status": 500}] * 5
    job = manager.submit(SLUG, ["video"])
    manager.start()
    assert manager.wait(job) == "cancelled"
    assert len(calls) >= 2
    assert not [i for i in manager.items(job) if i["status"] in ("queued", "downloading")]


# ---------- lifecycle ----------


def test_reconnect_resumes_only_when_the_new_sign_in_checks_valid(world):
    server, store, manager, _, cookies = world
    server.faults["/memberships"] = [{"status": 401}]
    job = manager.submit(SLUG, ["video"])
    manager.start()
    manager.wait(job)
    assert manager.job(job)["paused"] == "auth"
    for status in (401, 503, 302):
        server.faults["/memberships"] = [{"status": status}]
        store._replace(cookies, "manual")
        check_session(store)
        assert manager.job(job)["paused"] == "auth", status
    store.disconnect()
    check_session(store)
    assert manager.job(job)["paused"] == "auth"
    store._replace(cookies, "manual")
    assert check_session(store) == "valid"
    assert manager.wait(job) == "done"


def test_paused_jobs_survive_a_restart_and_run_after_reconnect(world):
    server, store, manager, tmp_path, cookies = world
    server.faults["/memberships"] = [{"status": 401}]
    job = manager.submit(SLUG, ["video"])
    manager.start()
    manager.wait(job)
    assert manager.shutdown(10)
    fresh = SessionStore()
    again = jobs.JobManager.for_session(
        fresh, str(tmp_path / "data" / "app.db"), download_dir=str(tmp_path / "dl")
    )
    try:
        again.start()
        time.sleep(0.3)
        assert again.job(job)["paused"] == "auth"
        fresh._replace(cookies, "manual")
        check_session(fresh)
        assert again.wait(job) == "done"
    finally:
        again.shutdown(10)


def test_secrets_stay_out_of_the_database_logs_and_results(world, caplog):
    server, store, manager, tmp_path, cookies = world
    caplog.set_level(logging.DEBUG)
    server.signature = SIGNED
    server.refused = {"C1"}
    denied = manager.submit(SLUG, ["video"])
    manager.start()
    manager.wait(denied)
    server.refused = set()
    server.faults["/files/intro.mp4"] = [{"status": 403}] * 5
    server.faults["/memberships"] = [{}] + [{"status": 401}] * 3
    stale = manager.submit(SLUG, ["video", "pdf"])
    manager.wait(stale)
    # the run must really have carried the secrets and taken both error paths
    assert any(SIGNED in p for p, _ in server.requests)
    assert any(SECRET in h.get("Cookie", "") for _, h in server.requests)
    assert manager.job(denied)["error_code"] == CourseAccessDenied.code
    assert "paused: auth" in [e["message"] for e in manager.events(stale)]
    shown = [repr(store), repr(store.status()), repr(manager.jobs())]
    shown += [repr(manager.items(i)) + repr(manager.events(i)) for i in (denied, stale)]
    shown.append(caplog.text)
    for path in (tmp_path / "data").iterdir():
        shown.append(path.read_bytes().decode("latin-1"))
    for secret in (SECRET, SIGNED):
        assert not [s[:80] for s in shown if secret in s], secret


@pytest.mark.parametrize("seed", range(25))
def test_random_reconnects_cancels_and_expiries_leave_no_stuck_job(tmp_path, monkeypatch, seed):
    """Invariants: no deadlock, no job left running, and a final good reconnect drains all."""
    rng = random.Random(seed)  # noqa: S311 - reproducible chaos, not security
    alive = {"ok": True}
    monkeypatch.setattr(
        auth_service, "check_cookies",
        lambda c, **k: "expired" if not c or not alive["ok"]
        else rng.choice(["valid", "valid", "valid", "network_error"]),
    )
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: {"slug": s})
    monkeypatch.setattr(engine, "gather_dl_tasks", lambda o, c: [
        {"url": "http://127.0.0.1:9/a.mp4", "filename": f"{o}/{c['slug']}/a.mp4"}
    ])
    from coursera_app.downloader import ItemResult

    def download(url, path, **kw):
        time.sleep(rng.random() / 200)
        return ItemResult(path, "done")

    cookie = [{"name": "CAUTH", "value": "x", "domain": ".coursera.org"}]
    store = SessionStore()
    store._replace(cookie, "manual")
    manager = jobs.JobManager.for_session(
        store, str(tmp_path / "app.db"), download_dir=str(tmp_path / "dl"), download=download
    )
    ids, stop = [], threading.Event()

    def chaos():
        while not stop.is_set():
            action = rng.choice(["check", "reconnect", "disconnect", "expire", "heal", "cancel"])
            if action == "check":
                check_session(store)
            elif action == "reconnect":
                store._replace(cookie, "manual")
                check_session(store)
            elif action == "disconnect":
                store.disconnect()
            elif action == "expire":
                alive["ok"] = False
            elif action == "heal":
                alive["ok"] = True
            elif ids and rng.random() < 0.3:
                manager.cancel(rng.choice(ids))
            time.sleep(rng.random() / 100)

    thread = threading.Thread(target=chaos, daemon=True)
    try:
        manager.start()
        thread.start()
        for n in range(12):
            ids.append(manager.submit(f"course-{n % 8}", ["video"]))
            time.sleep(rng.random() / 50)
        time.sleep(0.3)
        stop.set()
        thread.join(10)
        assert not thread.is_alive(), "deadlock"
        alive["ok"] = True
        monkeypatch.setattr(auth_service, "check_cookies", lambda c, **k: "valid")
        store._replace(cookie, "manual")
        check_session(store)
        final = ("done", "cancelled")
        _wait(lambda: all(j["status"] in final for j in manager.jobs()))
        seen = [e["message"] for i in ids for e in manager.events(i)]
        print(f"seed {seed}: paused={seen.count('paused: auth')} resumed={seen.count('resumed')} "
              f"cancelled={seen.count('cancelled')} done={seen.count('done')}")
    finally:
        stop.set()
        manager.shutdown(10)
