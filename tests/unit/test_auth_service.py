import pytest
import requests
import responses

from coursera_app import engine, jobs
from coursera_app.errors import AuthExpired, BadResponse, NetworkError, RateLimited
from coursera_app.services import auth_service
from coursera_app.services.auth_service import SessionStore, check_session, fetch_course_slugs
from tests.fake_coursera import SLUG

pytestmark = pytest.mark.unit

URL = "https://api.coursera.org/memberships-test"  # mocked, never contacted


@pytest.fixture
def connected(monkeypatch):
    """A connected store whose checks go to a mocked address."""
    monkeypatch.setattr(auth_service, "MEMBERSHIPS_URL", URL)
    store = SessionStore()
    store._replace([{"name": "CAUTH", "value": "fake-token", "domain": ".coursera.org"}], "manual")
    return store


@responses.activate
@pytest.mark.parametrize("status", [401, 403])
def test_401_or_403_is_expired(connected, status):
    responses.get(URL, status=status)
    assert check_session(connected) == "expired"
    assert len(responses.calls) == 1


@responses.activate
@pytest.mark.parametrize(
    "failure", [requests.ConnectionError("down"), requests.ConnectTimeout(), requests.ReadTimeout()]
)
def test_connection_error_is_network_error_not_expired(connected, failure):
    """Audit M-2."""
    responses.get(URL, body=failure)
    assert check_session(connected) == "network_error"


@responses.activate
@pytest.mark.parametrize("status", [302, 429, 500, 503])
def test_other_statuses_say_nothing_about_the_sign_in(connected, status):
    responses.get(URL, status=status, headers={"Location": "https://api.coursera.org/login"})
    assert check_session(connected) == "network_error"
    assert len(responses.calls) == 1  # redirects are not followed


@responses.activate
@pytest.mark.parametrize("body", ['{"linked": {"courses.v1": []}}', "<html>unexpected</html>"])
def test_200_is_valid(connected, body):
    responses.get(URL, status=200, body=body)
    assert check_session(connected) == "valid"
    assert len(responses.calls) == 1


@responses.activate
def test_a_store_with_no_sign_in_is_expired_without_a_request():
    assert check_session(SessionStore()) == "expired"
    assert not responses.calls


@responses.activate
@pytest.mark.parametrize(("status", "expected"), [(200, "valid"), (401, "expired")])
def test_connect_runs_the_check(monkeypatch, status, expected):
    monkeypatch.setattr(auth_service, "MEMBERSHIPS_URL", URL)
    responses.get(URL, status=status, json={"linked": {"courses.v1": []}})
    store = SessionStore()
    assert store.connect_manual("fake-token") == expected
    assert store.last_check == expected and len(responses.calls) == 1


@responses.activate
def test_connect_from_browser_runs_the_check(monkeypatch):
    from coursera_app import browser_auth

    monkeypatch.setattr(auth_service, "MEMBERSHIPS_URL", URL)
    monkeypatch.setattr(
        browser_auth,
        "read_coursera_cookies_from_browser",
        lambda b: [{"name": "CAUTH", "value": "fake-token", "domain": ".coursera.org"}],
    )
    responses.get(URL, status=401)
    assert SessionStore().connect_from_browser("firefox") == "expired"


def test_a_check_of_a_replaced_sign_in_is_not_recorded(connected, monkeypatch):
    def reconnect_meanwhile(cookies, **kw):
        connected._replace([{"name": "CAUTH", "value": "new"}], "manual")
        return "expired"

    monkeypatch.setattr(auth_service, "check_cookies", reconnect_meanwhile)
    check_session(connected)
    assert connected.last_check is None


def test_cached_course_still_triggers_session_check(
    tmp_path, course_server, loopback_cookies
):
    """Audit M-2: the engine's cache must not hide an expired session."""
    manager = jobs.JobManager(
        str(tmp_path / "data" / "app.db"),
        cookies=lambda: loopback_cookies,
        download_dir=str(tmp_path / "dl"),
    )
    try:
        manager.start()
        assert manager.wait(manager.submit(SLUG, ["video"])) == "done"
        crawled = len(course_server.paths("/api/"))
        assert len(course_server.paths("/memberships")) == 1
        assert manager.wait(manager.submit(SLUG, ["video"])) == "done"
        assert len(course_server.paths("/api/")) == crawled  # served from the cache
        assert len(course_server.paths("/memberships")) == 2  # and still checked
    finally:
        assert manager.shutdown()


def test_list_courses_success_against_fake_server(fake_coursera, loopback_cookies):
    slugs = fetch_course_slugs(loopback_cookies, url=f"{fake_coursera.base_url}/memberships")
    assert slugs == ["sample-course-one", "sample-course-two"]


def test_list_courses_without_cauth_cookie_is_expired(fake_coursera):
    other = [{"name": "OTHER", "value": "x", "domain": ".coursera.org"}]
    with pytest.raises(AuthExpired):
        fetch_course_slugs(other, url=f"{fake_coursera.base_url}/memberships")


@responses.activate
@pytest.mark.parametrize(
    ("status", "expected"), [(401, AuthExpired), (403, AuthExpired), (429, RateLimited),
                             (500, NetworkError), (503, NetworkError)]
)
def test_list_courses_status_codes_map_to_typed_errors(cookies, status, expected):
    responses.get(URL, status=status, body="{}")
    with pytest.raises(expected):
        fetch_course_slugs(cookies, url=URL)


@responses.activate
@pytest.mark.parametrize(
    "case", ["empty", "malformed_json", "missing_linked_key", "slug_missing", "not_a_list"]
)
def test_list_courses_bad_replies_raise_typed_error(cookies, case):
    """No raw KeyError reaches callers."""
    body = {
        "empty": "",
        "malformed_json": "{not json",
        "missing_linked_key": '{"elements": []}',
        "slug_missing": '{"linked": {"courses.v1": [{"name": "x"}]}}',
        "not_a_list": '{"linked": {"courses.v1": 5}}',
    }[case]
    responses.get(URL, status=200, body=body)
    with pytest.raises(BadResponse):
        fetch_course_slugs(cookies, url=URL)


@responses.activate
def test_empty_enrolment_returns_empty_list(cookies):
    responses.get(URL, status=200, json={"linked": {"courses.v1": []}})
    assert fetch_course_slugs(cookies, url=URL) == []


@responses.activate
def test_connection_error_is_network_error(cookies):
    responses.get(URL, body=requests.ConnectionError("down"))
    with pytest.raises(NetworkError):
        fetch_course_slugs(cookies, url=URL)


@responses.activate
def test_request_uses_timeout_and_sends_cauth(cookies, monkeypatch):
    seen = {}
    real_get = requests.Session.get

    def spy(self, url, **kw):
        seen.update(kw)
        return real_get(self, url, **kw)

    monkeypatch.setattr(requests.Session, "get", spy)
    responses.get(URL, json={"linked": {"courses.v1": []}})
    fetch_course_slugs(cookies, url=URL)
    assert seen["timeout"] and seen["cookies"].get("CAUTH") == "fake-token"


def test_no_legacy_coursera_import_anywhere():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for f in [*root.joinpath("coursera_app").rglob("*.py"), root / "app.py"]:
        text = f.read_text(encoding="utf-8")
        assert "import coursera\n" not in text and "from coursera." not in text, f


# roadmap 3.3: cookies in memory only
def test_session_store_keeps_cookies_out_of_repr_and_disconnect_clears():
    from coursera_app.services.auth_service import SessionStore

    store = SessionStore()
    store.connect_manual("  fake-token  ")
    assert store.connected() and store.cookies()[0]["value"] == "fake-token"
    assert "fake-token" not in repr(store)
    store.cookies()[0]["value"] = "tampered"
    assert store.cookies()[0]["value"] == "fake-token"
    store.disconnect()
    assert not store.connected() and store.cookies() == []


def test_session_store_rejects_empty_cauth():
    from coursera_app.services.auth_service import SessionStore

    with pytest.raises(AuthExpired):
        SessionStore().connect_manual("  ")


def test_session_store_browser_without_cauth_is_rejected(monkeypatch):
    from coursera_app import browser_auth
    from coursera_app.services.auth_service import SessionStore

    monkeypatch.setattr(
        browser_auth, "read_coursera_cookies_from_browser", lambda b: [{"name": "x", "value": "1"}]
    )
    with pytest.raises(AuthExpired):
        SessionStore().connect_from_browser("firefox")


def test_list_courses_uses_store_cookies(fake_coursera, loopback_cookies):
    from coursera_app.services.auth_service import SessionStore, list_courses

    store = SessionStore()
    store._cookies = loopback_cookies  # connect_manual scopes to .coursera.org only
    slugs = list_courses(store, url=f"{fake_coursera.base_url}/memberships")
    assert slugs == ["sample-course-one", "sample-course-two"]


# roadmap 3.5: states, and reconnecting a session that jobs follow


@responses.activate
def test_status_follows_the_session_and_holds_no_cookie(monkeypatch):
    monkeypatch.setattr(auth_service, "MEMBERSHIPS_URL", URL)
    for status in (200, 401):
        responses.add(responses.GET, URL, status=status, json={"linked": {"courses.v1": []}})
    store = SessionStore()
    assert store.status() == {"state": "not_connected", "source": "", "last_check": None}
    store.connect_manual("fake-token")
    assert store.status() == {"state": "connected", "source": "manual", "last_check": "valid"}
    assert check_session(store) == "expired"
    assert store.status()["state"] == "expired" and "fake-token" not in str(store.status())
    store.disconnect()
    assert check_session(store) == "expired"
    assert store.status()["state"] == "not_connected"


@responses.activate
def test_a_failed_reconnect_action_is_tried_again_at_the_next_valid_check(connected):
    responses.get(URL, json={"linked": {"courses.v1": []}})
    calls = []

    def fails_once():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("database is locked")

    connected.on_valid(fails_once)
    assert check_session(connected) == "valid" and connected.status()["state"] == "connected"
    assert check_session(connected) == "valid" and check_session(connected) == "valid"
    assert len(calls) == 2  # retried once it failed, then left alone


def test_paused_jobs_run_after_reconnecting_the_session(tmp_path, course_server, loopback_cookies):
    """Real crawl, check and downloads against the fake server; nothing calls resume by hand."""
    from coursera_app import browser_auth

    store = SessionStore()
    course_server.faults["/memberships"] = [{"status": 200}, {"status": 401}]
    reader = pytest.MonkeyPatch()
    reader.setattr(browser_auth, "read_coursera_cookies_from_browser", lambda b: loopback_cookies)
    manager = None
    try:
        store.connect_from_browser("firefox")
        manager = jobs.JobManager.for_session(
            store, str(tmp_path / "data" / "app.db"), download_dir=str(tmp_path / "dl")
        )
        first = manager.submit(SLUG, ["video"])
        second = manager.submit(SLUG, ["subtitle"])
        manager.start()
        assert manager.wait(first) == "queued" and manager.wait(second) == "queued"
        assert [j["paused"] for j in manager.jobs()] == ["auth", "auth"]
        assert store.status()["state"] == "expired"
        assert not course_server.paths("/files/")

        assert store.connect_from_browser("firefox") == "valid"
        assert manager.wait(first) == "done" and manager.wait(second) == "done"
        assert store.status()["state"] == "connected"
    finally:
        reader.undo()
        if manager:
            assert manager.shutdown()


@pytest.mark.parametrize("new_check", ["valid", "network_error"])
def test_a_job_failing_on_the_old_sign_in_leaves_the_new_one_alone(
    tmp_path, monkeypatch, new_check
):
    monkeypatch.setattr(auth_service, "check_cookies", lambda c, **kw: results[0])
    results, attempts = ["valid"], []
    store = SessionStore()
    store.connect_manual("old-token")

    def gather(**kw):
        attempts.append(1)
        if len(attempts) == 1:
            results[0] = new_check
            store.connect_manual("new-token")  # while the crawl still holds the old cookies
            raise AuthExpired("Your Coursera session has expired.")
        return []

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    manager = jobs.JobManager.for_session(
        store, str(tmp_path / "app.db"), download_dir=str(tmp_path / "dl")
    )
    try:
        job = manager.submit(SLUG, ["video"])
        manager.start()
        assert manager.wait(job) == "done" and len(attempts) == 2
        assert store.status()["state"] == "connected"
    finally:
        assert manager.shutdown()
