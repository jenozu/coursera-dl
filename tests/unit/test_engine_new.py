import ast
from pathlib import Path

import pytest
import requests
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
    CourseNotFound,
    DiskError,
    EngineError,
    InvalidSlug,
    NetworkError,
    RateLimited,
)

pytestmark = pytest.mark.unit

APP = Path(__file__).resolve().parents[2] / "coursera_app"


@pytest.mark.skip(reason="roadmap 4.5 (task 18)")
@pytest.mark.parametrize("name", ["a.mp4", "a.srt", "a.pdf", "a.html", "a.ipynb", "noext"])
def test_classify_table(name):
    """Each extension maps to the documented kind; extensionless is 'other'."""


@pytest.mark.skip(reason="roadmap 4.4 / 4.5 (tasks 17-19)")
def test_second_run_downloads_new_selection():
    """Run 1 videos, run 2 PDFs on the same course: both sets exist (audit C-1)."""


@pytest.mark.skip(reason="roadmap 4.4 / 4.5 (tasks 17-19)")
def test_stale_failed_list_file_is_ignored():
    """A leftover download.dl_tasks_failed.json has no effect on selection."""


@pytest.mark.skip(reason="roadmap 4.5 (task 18)")
def test_selecting_only_video_writes_no_reading_html():
    """Or the behavior is explicitly documented and surfaced in the UI (audit M-7)."""


@pytest.mark.skip(reason="roadmap 3.3 (task 11)")
def test_cookie_file_removed_on_success_error_and_cancel():
    """The temp cookie file never survives a job."""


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
