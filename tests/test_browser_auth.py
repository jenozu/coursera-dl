import pytest

from coursera_app.browser_auth import (
    BrowserCookieError,
    SUPPORTED_BROWSERS,
    read_cauth_from_browser,
)


@pytest.fixture(autouse=True)
def _no_real_browser_profiles(monkeypatch, tmp_path):
    for variable in ("LOCALAPPDATA", "APPDATA"):
        monkeypatch.setenv(variable, str(tmp_path))


def _patch_reader(monkeypatch, browser, cookies):
    if browser == "firefox":
        monkeypatch.setattr(
            "coursera_app.browser_auth.firefox_cookies.read_cookies", lambda: cookies
        )
    else:
        monkeypatch.setattr(f"coursera_app.browser_auth.rookiepy.{browser}", lambda domains: cookies)


@pytest.mark.parametrize("browser", SUPPORTED_BROWSERS)
def test_reads_cauth_from_supported_browser(monkeypatch, browser):
    _patch_reader(
        monkeypatch,
        browser,
        [{"name": "OTHER", "value": "x"}, {"name": "CAUTH", "value": "test-token"}],
    )

    assert read_cauth_from_browser(browser) == "test-token"


def test_rejects_unsupported_browser():
    with pytest.raises(BrowserCookieError):
        read_cauth_from_browser("chrome")


def test_reports_missing_cauth(monkeypatch):
    _patch_reader(monkeypatch, "firefox", [{"name": "OTHER", "value": "x"}])

    with pytest.raises(BrowserCookieError, match="No Coursera CAUTH"):
        read_cauth_from_browser("firefox")
