"""M2-R2: cookie expiry (R2-01) and Windows temporary storage (R2-02). Synthetic data only."""

import os
import re
import time
from http.cookiejar import MozillaCookieJar

import pytest
import requests
import responses
from dl_coursera.Crawler import Crawler

from coursera_app import browser_auth, download_engine, engine, security, tmpstore
from coursera_app.errors import AuthExpired, CourseNotFound, StorageError
from coursera_app.services.auth_service import SessionStore

pytestmark = pytest.mark.unit

API = "https://api.coursera.org/api/x"


def _cookie(**kw):
    base = {"name": "CAUTH", "value": "FAKE", "domain": ".coursera.org", "path": "/"}
    return base | {"secure": True} | kw


def _manual_legacy():
    return download_engine.cookies_from_cauth("FAKE")


def _manual_store():
    store = SessionStore()
    store.connect_manual("FAKE")
    return store.cookies()


SESSION_SOURCES = {
    "manual_legacy": _manual_legacy,
    "manual_store": _manual_store,
    "browser_none": lambda: [_cookie(expires=None)],
    "browser_absent": lambda: [_cookie()],
    "browser_zero": lambda: [_cookie(expires=0)],
}


def _engine_session(cookies, tmp_path):
    """Load through dl_coursera's own loader, exactly as the crawl does."""
    path = engine.write_cookie_file(cookies, str(tmp_path))
    session = requests.Session()
    try:
        Crawler._login(session, cookies_file=path)
    finally:
        engine.remove_cookie_file(path)
    return session


def _sent(session, url):
    return session.prepare_request(requests.Request("GET", url)).headers.get("Cookie")


# R2-01


@pytest.mark.parametrize("source", SESSION_SOURCES)
def test_engine_loader_keeps_session_cookies_with_their_scope(tmp_path, source):
    session = _engine_session(SESSION_SOURCES[source](), tmp_path)
    assert _sent(session, API) == "CAUTH=FAKE"
    assert _sent(session, "http://api.coursera.org/api/x") is None
    assert _sent(session, "https://evilcoursera.org/x") is None


@pytest.mark.parametrize("source", ["manual_legacy", "browser_none"])
@responses.activate
def test_real_crawl_sends_the_session_cookie(tmp_path, source):
    """The installed dl_coursera crawl(), with HTTP mocked."""
    responses.get(re.compile(r"https://.*"), json={})
    with pytest.raises(CourseNotFound):
        engine.crawl_and_gather(
            cookies=SESSION_SOURCES[source](), slug="c", output_dir=str(tmp_path)
        )
    assert responses.calls[0].request.headers["Cookie"] == "CAUTH=FAKE"


def test_persistent_expiry_is_preserved(tmp_path):
    expires = int(time.time()) + 3600
    cookie = _cookie(path="/api", expires=expires)
    for jar in (security.cookie_jar([cookie]), _engine_session([cookie], tmp_path).cookies):
        [c] = list(jar)
        assert (c.expires, c.domain, c.path, c.secure) == (expires, ".coursera.org", "/api", True)
        assert c.is_expired(expires + 1) and not c.is_expired(expires - 1)


def test_millisecond_expiry_is_converted():
    seconds = int(time.time()) + 3600
    assert security.clean_cookie(_cookie(expires=seconds * 1000))["expires"] == seconds


def test_session_cookie_gets_no_expiry_in_the_memberships_jar():
    [c] = list(security.cookie_jar([_cookie(expires=0)]))
    assert c.expires is None


EXPIRED = [1_000_000_000, "1000000000", 1_000_000_000_000, 0.5, -1]
UNREADABLE = ["soon", float("nan"), float("inf"), [1]]


@pytest.mark.parametrize("expires", EXPIRED + UNREADABLE)
def test_expired_or_unreadable_cookie_is_never_revived(tmp_path, expires):
    cookie = _cookie(expires=expires)
    assert security.clean_cookie(cookie) is None
    assert len(security.cookie_jar([cookie])) == 0
    assert engine._netscape_line(cookie) is None
    with pytest.raises(AuthExpired):
        engine.write_cookie_file([cookie], str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_engine_loader_rejects_an_expired_line(tmp_path):
    """Guards the loader behaviour this fix relies on."""
    path = tmp_path / "c.txt"
    path.write_text(
        "# Netscape HTTP Cookie File\n.coursera.org\tTRUE\t/\tTRUE\t1000000000\tCAUTH\tFAKE\n"
    )
    jar = MozillaCookieJar()
    jar.load(str(path))
    assert len(jar) == 0


def test_browser_reader_skips_an_expired_cauth(monkeypatch):
    found = [_cookie(value="OLD", expires=1_000_000_000), _cookie(value="NEW")]
    monkeypatch.setattr(browser_auth.firefox_cookies, "read_cookies", lambda: found)
    assert browser_auth.read_cauth_from_browser("firefox") == "NEW"
    monkeypatch.setattr(browser_auth.firefox_cookies, "read_cookies", lambda: found[:1])
    with pytest.raises(browser_auth.BrowserCookieError):
        browser_auth.read_cauth_from_browser("firefox")


# R2-02


@pytest.mark.parametrize("case", ["missing", "empty", "relative", "unc", "absent", "a_file"])
def test_windows_without_usable_localappdata_fails_closed(tmp_path, case):
    (tmp_path / "file").write_text("")
    env = {
        "missing": {},
        "empty": {"LOCALAPPDATA": ""},
        "relative": {"LOCALAPPDATA": "AppData"},
        "unc": {"LOCALAPPDATA": "//server/share"},
        "absent": {"LOCALAPPDATA": str(tmp_path / "nope")},
        "a_file": {"LOCALAPPDATA": str(tmp_path / "file")},
    }[case]
    with pytest.raises(StorageError) as info:
        tmpstore.default_dir("nt", env)
    assert str(tmp_path) not in info.value.message + info.value.hint


def test_windows_with_localappdata_uses_it(tmp_path):
    expected = os.path.join(str(tmp_path), "coursera-downloader", "tmp")
    assert tmpstore.default_dir("nt", {"LOCALAPPDATA": str(tmp_path)}) == expected


def test_no_private_folder_means_nothing_is_written(monkeypatch, tmp_path):
    real = tmpstore.default_dir
    monkeypatch.setattr(tmpstore, "default_dir", lambda: real("nt", {}))
    monkeypatch.setattr(engine, "COOKIE_TMP_DIR", None)
    monkeypatch.setattr(tmpstore, "create", lambda *a: pytest.fail("must not write"))
    monkeypatch.setattr(engine, "crawl", lambda *a: pytest.fail("must not crawl"))
    with pytest.raises(StorageError):
        engine.crawl_and_gather(cookies=[_cookie()], slug="c", output_dir=str(tmp_path / "dl"))


def test_sweep_still_cleans_legacy_files_without_a_private_folder(monkeypatch):
    real = tmpstore.default_dir
    monkeypatch.setattr(tmpstore, "default_dir", lambda: real("nt", {}))
    monkeypatch.setattr(engine, "COOKIE_TMP_DIR", None)
    os.makedirs(tmpstore.LEGACY_DIR)  # redirected to tmp_path by conftest
    stale = os.path.join(tmpstore.LEGACY_DIR, "coursera_old.cookies.txt")
    with open(stale, "w") as fh:
        fh.write("synthetic")
    assert engine.sweep_cookie_files() == 1
    assert not os.path.exists(stale)
