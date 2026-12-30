import ast
import os
from pathlib import Path

import pytest
import requests
from dl_coursera import define
from dl_coursera.define import (
    BadResponseException,
    CookiesExpiredException,
    CourseNotExistExcepton,
    NotFoundExcepton,
)

from coursera_app import engine
from coursera_app.errors import (
    AuthExpired,
    BadResponse,
    CourseAccessDenied,
    CourseNotFound,
    DiskError,
    EngineError,
    InvalidSlug,
    NetworkError,
    RateLimited,
)
from coursera_app.services import auth_service
from tests.fake_coursera import SLUG

pytestmark = pytest.mark.unit

APP = Path(__file__).resolve().parents[2] / "coursera_app"


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("a.mp4", "video"), ("a.webm", "video"), ("A.MP4", "video"),
        ("a.srt", "subtitle"), ("a.vtt", "subtitle"), ("a.pdf", "pdf"),
        ("a.html", "reading"), ("a.htm", "reading"), ("a.ipynb", "notebook"),
        ("a.zip", "other"), ("a.pptx", "other"), ("a.mp4.exe", "other"),
        ("noext", "other"), (".pdf", "other"), ("a.", "other"),
    ],
)
def test_classify_table(name, kind):
    """Each extension maps to the documented kind; extensionless is 'other'."""
    assert engine.classify(name) == kind


def test_select_keeps_order_and_only_asked_kinds():
    tasks = [engine.Task("u", n, engine.classify(n)) for n in ["b.pdf", "a.mp4", "c.zip", "a.pdf"]]
    assert [t.path for t in engine.select(tasks, ["pdf"])] == ["b.pdf", "a.pdf"]
    assert [t.path for t in engine.select(tasks, ["other", "video"])] == ["a.mp4", "c.zip"]
    assert engine.select(tasks, []) == []


class _Cancelled(BaseException):
    """Stands in for a job cancel that unwinds the crawl (real cancel arrives with task 16)."""


@pytest.mark.parametrize("outcome", ["success", "error", "cancel"])
def test_cookie_file_removed_on_success_error_and_cancel(monkeypatch, tmp_path, cookies, outcome):
    """The temp cookie file never survives a job."""
    tmp_dir = tmp_path / "data" / "tmp"
    seen = {}

    def crawl(cookie_file, slug, outdir):
        seen["file"] = cookie_file
        seen["mode"] = os.stat(cookie_file).st_mode & 0o777
        seen["inside"] = os.path.dirname(cookie_file) == str(tmp_dir)
        if outcome == "error":
            raise requests.ConnectionError()
        if outcome == "cancel":
            raise _Cancelled()
        return {"slug": slug}

    _patch_engine(monkeypatch, crawl)
    expected = {"success": None, "error": NetworkError, "cancel": _Cancelled}[outcome]
    if expected:
        with pytest.raises(expected):
            engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(tmp_path / "dl"),
                                    tmp_dir=str(tmp_dir))
    else:
        engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(tmp_path / "dl"),
                                tmp_dir=str(tmp_dir))
    assert seen["inside"]
    if os.name == "posix":
        assert seen["mode"] == 0o600
    assert not os.path.exists(seen["file"])
    assert list(tmp_dir.iterdir()) == []  # no cookie file and no lock file


def test_stale_cookie_files_swept_at_startup(tmp_path):
    tmp_dir = tmp_path / "tmp"
    tmp_dir.mkdir()
    (tmp_dir / "coursera_abc.cookies.txt").write_text("CAUTH")
    (tmp_dir / "keep.txt").write_text("x")
    assert engine.sweep_cookie_files(str(tmp_dir)) == 1
    assert [p.name for p in tmp_dir.iterdir()] == ["keep.txt"]
    assert engine.sweep_cookie_files(str(tmp_path / "missing")) == 0


def test_cookie_file_default_location(monkeypatch, tmp_path):
    """data/tmp, except on Windows where the per-user LOCALAPPDATA folder is used."""
    from coursera_app import tmpstore

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    expected = os.path.join("data", "tmp")
    if os.name == "nt":
        expected = os.path.join(str(tmp_path), "coursera-downloader", "tmp")
    assert tmpstore.default_dir() == expected


def _http_error(status):
    resp = requests.Response()
    resp.status_code = status
    return requests.HTTPError(response=resp)


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (CookiesExpiredException(), AuthExpired),
        (NotFoundExcepton("x"), CourseNotFound),
        (CourseNotExistExcepton("x"), CourseNotFound),
        (BadResponseException({}), BadResponse),
        (requests.ConnectionError(), NetworkError),
        (requests.Timeout(), NetworkError),
        (_http_error(429), RateLimited),
        (_http_error(401), AuthExpired),
        (_http_error(503), NetworkError),
        (OSError(28, "No space left on device"), DiskError),
        (KeyError("elements"), EngineError),
    ],
)
def test_engine_exceptions_map_to_typed_errors(exc, expected):
    """CookiesExpiredException -> AuthExpired, NotFoundExcepton -> CourseNotFound,
    requests errors -> NetworkError."""
    err = engine.map_engine_error(exc)
    assert type(err) is expected
    assert err.message and err.hint


def test_network_error_is_never_reported_as_expired():
    assert not isinstance(engine.map_engine_error(requests.ConnectionError()), AuthExpired)


def _patch_engine(monkeypatch, crawl):
    monkeypatch.setattr(engine, "crawl", crawl)
    monkeypatch.setattr(engine, "gather_dl_tasks", lambda o, c: [])


def test_crawl_and_gather_raises_typed_error_not_wrapper(monkeypatch, tmp_path, cookies):
    def crawl(c, s, o):
        raise CookiesExpiredException()

    _patch_engine(monkeypatch, crawl)
    monkeypatch.setattr(auth_service, "check_cookies", lambda c: "expired")
    with pytest.raises(AuthExpired) as info:
        engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(tmp_path))
    assert "fake-token" not in str(info.value)


def test_crawl_and_gather_rejects_bad_slug_before_crawl(monkeypatch, tmp_path, cookies):
    _patch_engine(monkeypatch, lambda *a: pytest.fail("crawl must not run"))
    with pytest.raises(InvalidSlug):
        engine.crawl_and_gather(cookies=cookies, slug="../x", output_dir=str(tmp_path))


def test_crawl_and_gather_returns_classified_tasks(monkeypatch, tmp_path, cookies):
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: {"slug": s})
    monkeypatch.setattr(
        engine,
        "gather_dl_tasks",
        lambda o, c: [{"url": "http://x/v", "filename": str(tmp_path / "c" / "a.mp4")}],
    )
    [task] = engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(tmp_path))
    assert task.kind == "video" and task.path.endswith("a.mp4")


def _imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_services_and_engine_import_no_ui_framework():
    files = [*(APP / "services").glob("*.py"), APP / "engine.py"]
    for f in files:
        assert not _imports(f) & {"streamlit", "fastapi", "starlette"}, f.name


def test_only_engine_imports_dl_coursera():
    for f in APP.rglob("*.py"):
        if f.name != "engine.py":
            assert not _imports(f) & {"dl_coursera", "dl_coursera_run"}, f.name


# roadmap 3.2: our own check is authoritative


def _gather(tmp_path, cookies, slug=SLUG):
    return engine.crawl_and_gather(cookies=cookies, slug=slug, output_dir=str(tmp_path / "dl"))


def _no_cookie_file_wording(error):
    shown = f"{error} {error.to_dict()}".lower()
    assert "cookies.txt" not in shown and "fake-token" not in shown


def test_refused_probe_course_does_not_expire_the_session(
    tmp_path, course_server, loopback_cookies
):
    """The engine's own probe course is refused; the course being downloaded is not."""
    course_server.refused = {"C0"}
    assert _gather(tmp_path, loopback_cookies)
    assert not [p for p in course_server.paths("/api/") if "learning-how-to-learn" in p]


def test_refused_course_with_a_valid_sign_in_is_not_expired(
    tmp_path, course_server, loopback_cookies
):
    course_server.refused = {"C1"}
    with pytest.raises(CourseAccessDenied) as info:
        _gather(tmp_path, loopback_cookies)
    _no_cookie_file_wording(info.value)


def test_refused_course_with_an_expired_sign_in_is_expired(
    tmp_path, course_server, loopback_cookies
):
    course_server.refused = {"C1"}
    course_server.faults["/memberships"] = [{"status": 401}]
    with pytest.raises(AuthExpired) as info:
        _gather(tmp_path, loopback_cookies)
    assert info.value.hint == "Sign in to coursera.org in your browser, then reconnect."
    _no_cookie_file_wording(info.value)


@pytest.mark.parametrize("failure", [CookiesExpiredException(), _http_error(403)])
def test_engine_refusal_is_overruled_by_a_valid_check(monkeypatch, tmp_path, cookies, failure):
    def crawl(c, s, o):
        raise failure

    _patch_engine(monkeypatch, crawl)
    monkeypatch.setattr(auth_service, "check_cookies", lambda c: "valid")
    with pytest.raises(CourseAccessDenied):
        engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(tmp_path))


@pytest.mark.parametrize(
    ("result", "expected"), [("expired", AuthExpired), ("network_error", NetworkError)]
)
def test_engine_refusal_is_expiry_only_if_the_check_says_so(
    monkeypatch, tmp_path, cookies, result, expected
):
    def crawl(c, s, o):
        raise CookiesExpiredException()

    _patch_engine(monkeypatch, crawl)
    monkeypatch.setattr(auth_service, "check_cookies", lambda c: result)
    with pytest.raises(expected) as info:
        engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(tmp_path))
    _no_cookie_file_wording(info.value)


def test_specialization_probe_uses_an_enrolled_course_of_it(
    tmp_path, course_server, loopback_cookies
):
    course_server.specializations["sample-spec"] = ["not-enrolled", SLUG]
    course_server.refused = {"C0"}
    assert _gather(tmp_path, loopback_cookies, slug="sample-spec")
    lookups = [p for p in course_server.paths("/api/onDemandCourses.v1")]
    assert f"slug={SLUG}&" in lookups[0]  # the probe, before the crawl itself
    assert not [p for p in lookups if "learning-how-to-learn" in p]


def test_specialization_keeps_a_course_that_is_also_the_probe_course(
    tmp_path, course_server, loopback_cookies
):
    course_server.specializations["sample-spec"] = [SLUG, "learning-how-to-learn"]
    partial = []
    engine.crawl_and_gather(
        cookies=loopback_cookies, slug="sample-spec", output_dir=str(tmp_path / "dl"),
        on_partial=lambda: partial.append(True),
    )
    assert not partial
    assert [p for p in course_server.paths("/api/") if "slug=learning-how-to-learn&" in p]
    assert len(course_server.paths("/memberships")) == 1


def test_probe_is_left_alone_until_the_course_has_been_looked_up(monkeypatch):
    """Nothing is known about the download yet, so there is nothing to point the probe at."""
    sent = []
    monkeypatch.setattr(requests.Session, "request", lambda self, m, url, **kw: sent.append(url))
    monkeypatch.setattr(engine._crawl_context, "slug", "some-specialization", raising=False)
    monkeypatch.setattr(engine._crawl_context, "probe_pending", True, raising=False)
    engine._EngineSession().get(define.URL_COURSE_1(define.COURSE_0))
    assert sent == [define.URL_COURSE_1(define.COURSE_0)]


def test_failed_specialization_lookup_surfaces_its_own_error(
    tmp_path, course_server, loopback_cookies
):
    course_server.specializations["sample-spec"] = ["learning-how-to-learn", SLUG]
    course_server.refused = {"C0"}
    course_server.faults["/memberships"] = [{"status": 503}]
    with pytest.raises(NetworkError):
        _gather(tmp_path, loopback_cookies, slug="sample-spec")
