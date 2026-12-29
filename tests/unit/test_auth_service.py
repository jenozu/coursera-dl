import pytest
import requests
import responses

from coursera_app.errors import AuthExpired, BadResponse, NetworkError, RateLimited
from coursera_app.services.auth_service import fetch_course_slugs

pytestmark = pytest.mark.unit

URL = "https://api.coursera.test/memberships"


@pytest.mark.skip(reason="roadmap 3.1 (task 21)")
def test_401_or_403_is_expired():
    """check_session returns 'expired'."""


@pytest.mark.skip(reason="roadmap 3.1 (task 21)")
def test_connection_error_is_network_error_not_expired():
    """Audit M-2."""


@pytest.mark.skip(reason="roadmap 3.1 (task 21)")
def test_200_is_valid():
    """check_session returns 'valid'."""


@pytest.mark.skip(reason="roadmap 3.1 (task 21)")
def test_cached_course_still_triggers_session_check():
    """Audit M-2: the engine's cache must not hide an expired session."""


def test_list_courses_success_against_fake_server(fake_coursera, cookies):
    slugs = fetch_course_slugs(cookies, url=f"{fake_coursera.base_url}/memberships")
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
    real_get = requests.get

    def spy(url, **kw):
        seen.update(kw)
        return real_get(url, **kw)

    monkeypatch.setattr(requests, "get", spy)
    responses.get(URL, json={"linked": {"courses.v1": []}})
    fetch_course_slugs(cookies, url=URL)
    assert seen["timeout"] and seen["cookies"]["CAUTH"] == "fake-token"


def test_no_legacy_coursera_import_anywhere():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    for f in [*root.joinpath("coursera_app").rglob("*.py"), root / "app.py"]:
        text = f.read_text(encoding="utf-8")
        assert "import coursera\n" not in text and "from coursera." not in text, f
