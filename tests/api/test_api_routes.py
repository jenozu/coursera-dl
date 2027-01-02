"""Roadmap 5.2, 5.3: the whole workflow over HTTP against the fake Coursera."""

from __future__ import annotations

import os

import pytest

from coursera_app.services import library_service
from tests.fake_coursera import SLUG

pytestmark = pytest.mark.api


def submit(app, types=("video", "pdf"), **extra) -> int:
    reply = app.post("/api/downloads", {"slug": SLUG, "types": list(types), **extra})
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def code(reply) -> str:
    return reply.json()["error"]["code"]


def test_actions_need_a_connection(app):
    assert code(app.get("/api/courses")) == "auth_expired"
    reply = app.post("/api/downloads", {"slug": SLUG, "types": ["video"]})
    assert reply.status_code == 401
    assert app.get("/api/auth/status").json()["state"] == "not_connected"


def test_connect_list_courses_disconnect(app):
    app.connect()
    courses = app.get("/api/courses").json()["courses"]
    assert {"slug": SLUG, "name": "Sample Course One"} in courses
    assert app.post("/api/auth/disconnect").json()["state"] == "not_connected"


def test_browser_read_failure_is_a_typed_error(app, monkeypatch):
    from coursera_app import browser_auth

    def fail(browser):
        raise browser_auth.BrowserCookieError("Could not read Coursera cookies.")

    monkeypatch.setattr(browser_auth, "read_coursera_cookies_from_browser", fail)
    reply = app.post("/api/auth/connect", {"browser": "firefox"})
    assert (reply.status_code, code(reply)) == (400, "browser_cookies")


def test_browser_failure_reaches_the_page_with_its_reason(app, monkeypatch):
    from coursera_app import browser_auth

    def fail(browser):
        raise browser_auth.BrowserCookieError("Edge is still running.", "Close Edge.")

    monkeypatch.setattr(browser_auth, "read_coursera_cookies_from_browser", fail)
    error = app.post("/api/auth/connect", {"browser": "edge"}).json()["error"]
    assert (error["message"], error["hint"]) == ("Edge is still running.", "Close Edge.")


@pytest.mark.parametrize("slug", ["../x", "UPPER", "a/b", "https://evil.example/learn/x"])
def test_invalid_slug_returns_invalid_slug_error(app, slug):
    app.connect()
    reply = app.post("/api/downloads", {"slug": slug, "types": ["video"]})
    assert (reply.status_code, code(reply)) == (422, "invalid_slug")


def test_download_from_a_pasted_address_then_library(app):
    app.connect()
    reply = app.post(
        "/api/downloads",
        {"slug": f"https://www.coursera.org/learn/{SLUG}/home/week/1", "types": ["video", "pdf"]},
    )
    job = app.wait(reply.json()["id"])
    assert job["status"] == "done" and job["files"] == {"done": 2}
    library = app.get("/api/library").json()
    [course] = library["courses"]
    assert (course["slug"], course["files"], course["missing"]) == (SLUG, 2, 0)
    files = app.get(f"/api/library/{SLUG}").json()["files"]
    assert all(os.path.getsize(os.path.join(library["folder"], SLUG, f["path"])) for f in files)

    # A deleted file shows as missing, and downloading again fetches only that one.
    os.remove(os.path.join(library["folder"], SLUG, files[0]["path"]))
    assert app.get("/api/library").json()["courses"][0]["missing"] == 1
    again = app.wait(submit(app, refresh=True))
    assert again["files"] == {"done": 1, "skipped": 1}


def test_choose_individual_files(app):
    app.connect()
    listing = app.post("/api/courses/materials", {"slug": SLUG}).json()
    kinds = {f["kind"]: f for f in listing["files"]}
    assert {"video", "subtitle", "pdf"} <= set(kinds)
    assert app.get("/api/library").json()["courses"] == []  # listing downloads nothing
    job = app.wait(submit(app, items=[kinds["pdf"]["id"]]))
    assert job["status"] == "done" and job["total_files"] == 1 and job["selected"] == 1
    gone = app.wait(submit(app, items=["0" * 64]))
    assert (gone["status"], gone["error_code"]) == ("done_with_errors", "missing_items")


def test_pause_resume_keeps_the_partial_file(app, tmp_path):
    app.connect()
    app.course_server.faults["/files/intro.mp4"] = [{"trickle": 0.2}]
    job = submit(app, types=["video"])
    part = tmp_path / "downloads" / SLUG
    app.wait(job, "downloading")
    _wait(lambda: any(p.stat().st_size for p in part.rglob("*.part")))
    assert app.post(f"/api/downloads/{job}/pause").status_code == 200
    paused = app.wait(job, "user")
    assert paused["status"] == "queued" and paused["files"] == {"queued": 1}
    assert list(part.rglob("*.part"))  # kept for the resume
    assert app.post(f"/api/downloads/{job}/resume").status_code == 200
    assert app.wait(job)["status"] == "done"
    assert not list(part.rglob("*.part"))
    ranges = [h.get("Range") for p, h in app.course_server.requests if p.endswith("intro.mp4")]
    assert ranges[-1] and ranges[-1].startswith("bytes=")


def test_cancel_running_then_retry(app):
    app.connect()
    app.course_server.faults["/files/intro.mp4"] = [{"trickle": 0.5}]
    job = submit(app, types=["video"])
    app.wait(job, "downloading")
    assert app.post(f"/api/downloads/{job}/cancel").status_code == 200
    assert app.wait(job)["status"] == "cancelled"
    assert code(app.post(f"/api/downloads/{job}/cancel")) == "invalid_state"
    again = app.post(f"/api/downloads/{job}/retry").json()["id"]
    assert app.wait(again)["status"] == "done"


def test_expired_session_pauses_and_reconnect_resumes(app):
    app.connect()
    app.course_server.faults["/memberships"] = [{"status": 401}]
    job = submit(app)
    app.wait(job, "auth")
    assert app.get("/api/auth/status").json() | {"source": "manual"} == {
        "state": "expired", "source": "manual", "last_check": "expired", "paused_jobs": 1,
    }
    app.connect()
    assert app.wait(job)["status"] == "done"


def test_history_can_be_cleared_without_deleting_files(app, tmp_path):
    app.connect()
    job = submit(app)
    app.wait(job)
    assert app.delete(f"/api/downloads/{job}").status_code == 200
    assert app.get("/api/downloads").json()["jobs"] == []
    assert app.get("/api/library").json()["courses"][0]["files"] == 2
    assert app.delete(f"/api/downloads/{job}").status_code == 404


def test_settings_change_the_download_folder(app, tmp_path):
    app.connect()
    target = tmp_path / "elsewhere"
    reply = app.put("/api/settings", {"download_dir": str(target), "default_types": ["pdf"]})
    assert reply.status_code == 200 and reply.json()["default_types"] == ["pdf"]
    app.wait(submit(app, types=["pdf"]))
    assert list(target.rglob("*.pdf"))
    assert code(app.put("/api/settings", {"download_dir": "relative/path"})) == "invalid_settings"
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    assert code(app.put("/api/settings", {"download_dir": str(blocker)})) == "invalid_settings"


def test_open_folder_takes_only_a_known_slug(app, monkeypatch):
    opened = []
    monkeypatch.setattr(library_service.subprocess, "Popen", lambda args, **kw: opened.append(args))
    monkeypatch.setattr(library_service.sys, "platform", "linux")
    assert app.post("/api/library/open", {"slug": "../.."}).status_code == 422
    assert app.post("/api/library/open", {"slug": "not-there"}).status_code == 404
    assert app.post("/api/library/open").status_code == 200
    assert len(opened) == 1


def test_sse_snapshot_then_delta(app):
    """A connecting client gets a snapshot, then job.updated while a download runs."""
    app.connect()
    stream = app.stream()
    name, data = next(stream)
    assert name == "snapshot" and data["jobs"] == [] and data["auth"]["state"] == "connected"
    job = submit(app)
    seen = []
    done = False
    for name, data in stream:
        seen.append(name)
        done = done or (name == "job.updated" and data["id"] == job and data["status"] == "done")
        if done and "log" in seen:
            break
    stream.close()
    reconnected = app.stream()
    name, data = next(reconnected)
    assert name == "snapshot" and data["jobs"][0]["status"] == "done"
    reconnected.close()


def _wait(condition, timeout=15):
    import time

    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.05)
