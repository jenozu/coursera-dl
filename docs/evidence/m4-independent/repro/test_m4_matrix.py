"""Independent M4 verification: records what each boundary does today (run with -s)."""

from __future__ import annotations

import pytest

from coursera_app import download_engine, jobs
from coursera_app.errors import AppError
from coursera_app.services.auth_service import SessionStore, check_session
from tests.fake_coursera import SLUG

SPEC = "/api/onDemandSpecializations.v1"
COURSE = "/api/onDemandCourses.v1"
REFS = "/api/onDemandReferences.v1/"
MATERIALS = "/api/onDemandCourseMaterials.v2/"
NO = {"status": 401}

EXPIRY_POINTS = {
    "lookup and every later request": {SPEC: [NO] * 5, COURSE: [NO] * 5},
    "engine's sign-in test, course request": {COURSE: [{}] + [NO] * 5},
    "engine's sign-in test, references request": {REFS: [NO] * 9},
    "course materials": {MATERIALS: [NO] * 5},
}


def _world(tmp_path, cookies):
    store = SessionStore()
    store._replace(cookies, "manual")
    manager = jobs.JobManager.for_session(
        store, str(tmp_path / "data" / "app.db"), download_dir=str(tmp_path / "dl")
    )
    return store, manager


def _show(manager, store, ids):
    for i in ids:
        j = manager.job(i)
        print(f"    job {i}: {j['status']} paused={j['paused']} code={j['error_code']}")
    print(f"    session: {store.status()['state']}")


@pytest.mark.parametrize("name", EXPIRY_POINTS)
def test_expiry_after_the_precheck(name, tmp_path, course_server, loopback_cookies):
    course_server.faults.update({k: list(v) for k, v in EXPIRY_POINTS[name].items()})
    course_server.faults["/memberships"] = [{}] + [NO] * 20
    store, manager = _world(tmp_path, loopback_cookies)
    ids = [manager.submit(SLUG, ["video"]), manager.submit("other-course", ["video"])]
    manager.start()
    for i in ids:
        manager.wait(i)
    print(f"\n[expiry at: {name}]")
    _show(manager, store, ids)
    manager.shutdown(10)


def test_recovery_after_a_false_expiry(tmp_path, course_server, loopback_cookies):
    course_server.refused = {"C1"}
    course_server.faults["/memberships"] = [{}, {"status": 503}]
    store, manager = _world(tmp_path, loopback_cookies)
    job = manager.submit(SLUG, ["video"])
    manager.start()
    manager.wait(job)
    print("\n[after refusal + 503]")
    _show(manager, store, [job])
    print("    on-demand check:", check_session(store))
    manager.wait(job)
    _show(manager, store, [job])
    manager.shutdown(10)


def test_unreadable_200_resumes_paused_jobs(tmp_path, course_server, loopback_cookies):
    """A captive portal answers every request with 200 and a page that is not JSON."""
    course_server.faults["/memberships"] = [NO]
    store, manager = _world(tmp_path, loopback_cookies)
    ids = [manager.submit(SLUG, ["video"])]
    manager.start()
    manager.wait(ids[0])

    def portal(handler, url, fault):
        handler._send(200, b"<html>Sign in to this network</html>", "text/html")

    handler = course_server._httpd.RequestHandlerClass
    real, handler._route = handler._route, portal
    try:
        store._replace(loopback_cookies, "manual")
        print("\n[portal] check says:", check_session(store))
        manager.wait(ids[0])
        _show(manager, store, ids)
    finally:
        handler._route = real
        manager.shutdown(10)


@pytest.mark.parametrize("refused", [set(), {"C0"}, {"C1"}])
def test_legacy_download(refused, tmp_path, course_server, loopback_cookies):
    course_server.refused = refused
    try:
        out = download_engine.download_course(
            cookies=loopback_cookies, course_slug=SLUG,
            output_dir=str(tmp_path / "dl"), selected_types=["video", "pdf"],
        )
        shown = {k: out[k] for k in ("succeeded", "skipped", "failed")}
    except AppError as exc:
        shown = f"{type(exc).__name__}: {exc.message} {exc.hint}"
    print(f"\n[legacy, refused={sorted(refused)}] {shown}")
