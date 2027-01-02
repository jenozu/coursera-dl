"""Browser sign-in on synthetic Firefox, Edge and Brave profiles. No real browser data."""

import contextlib
import json
import logging
import os
import sqlite3
import time
from pathlib import Path

import pytest
import requests
import responses

from coursera_app import browser_auth, firefox_cookies, logging_setup, tmpstore
from coursera_app.browser_auth import BrowserCookieError
from coursera_app.services import auth_service

pytestmark = pytest.mark.unit

SECRET = "FAKE-CAUTH-abcdefghijklmnopqrstuvwxyz0123456789"
LATER = int(time.time()) + 86400


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    for variable in ("LOCALAPPDATA", "APPDATA", "HOME"):
        monkeypatch.setenv(variable, str(tmp_path / "env"))
    monkeypatch.setattr(tmpstore, "default_dir", lambda *a, **k: str(tmp_path / "private"))


@pytest.fixture(autouse=True)
def _restore_logging():
    """``main`` adds a terminal handler; it must not outlive the test's captured stderr."""
    root, ours = logging.getLogger(), logging.getLogger("coursera_app")
    handlers, level = list(root.handlers), ours.level
    yield
    for handler in [h for h in root.handlers if h not in handlers]:
        if type(handler) is logging.StreamHandler:
            root.removeHandler(handler)
    ours.setLevel(level)


@pytest.fixture
def firefox(monkeypatch, tmp_path):
    """A synthetic Firefox folder; returns a function that adds a profile to it."""
    root = tmp_path / "Firefox"
    root.mkdir()
    monkeypatch.setattr(firefox_cookies, "firefox_roots", lambda: [root])
    open_connections = []

    def profile(name, cookies=(), *, running=False, exclusive=False, ini=None):
        folder = root / name
        folder.mkdir()
        con = sqlite3.connect(folder / "cookies.sqlite")
        if exclusive:
            con.execute("PRAGMA locking_mode=EXCLUSIVE")
        if running or exclusive:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute(
            "CREATE TABLE moz_cookies(name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER,"
            " isSecure INTEGER, lastAccessed INTEGER, originAttributes TEXT,"
            " isHttpOnly INTEGER DEFAULT 1, sameSite INTEGER DEFAULT 0)"
        )
        con.commit()
        if running or exclusive:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for c in cookies:
            con.execute(
                "INSERT INTO moz_cookies(name,value,host,path,expiry,isSecure,lastAccessed,"
                "originAttributes) VALUES(?,?,?,?,?,1,?,?)",
                (c.get("name", "CAUTH"), c.get("value", SECRET), c.get("host", ".coursera.org"),
                 "/", c.get("expiry", LATER), c.get("used", 1), c.get("origin", "")),
            )
        con.commit()
        if running or exclusive:
            open_connections.append(con)
        else:
            con.close()
        if ini:
            (root / "profiles.ini").write_text(ini, encoding="utf-8")
        return folder

    profile.root = root
    yield profile
    for con in open_connections:
        con.close()


def _values():
    return [c["value"] for c in browser_auth.read_coursera_cookies_from_browser("firefox")]


def _reason(browser="firefox"):
    with pytest.raises(BrowserCookieError) as info:
        browser_auth.read_coursera_cookies_from_browser(browser)
    return info.value.reason


def test_sign_in_still_in_the_write_ahead_log_is_found(firefox):
    folder = firefox("a.default", [{}], running=True)
    assert (folder / "cookies.sqlite-wal").stat().st_size > 0
    assert _values() == [SECRET]


def test_locked_database_is_read_from_a_copy_that_is_removed(firefox, tmp_path):
    firefox("a.default", [{}], exclusive=True)
    assert _values() == [SECRET]
    assert list((tmp_path / "private").iterdir()) == []


def test_a_closed_profile_gets_no_new_files(firefox):
    folder = firefox("a.default", [{}])
    assert _values() == [SECRET]
    assert os.listdir(folder) == ["cookies.sqlite"]


def test_other_sites_and_lookalikes_are_not_read(firefox):
    firefox("a.default", [{}, {"name": "X", "value": "no", "host": ".evilcoursera.org"},
                          {"name": "Y", "value": "no", "host": ".example.com"}])
    assert _values() == [SECRET]


def test_the_profile_of_a_second_install_is_found(firefox):
    firefox("old.default")
    firefox("new.default-release", [{}],
            ini="[InstallA]\nDefault=old.default\n\n[InstallB]\nDefault=new.default-release\n")
    assert _values() == [SECRET]


def test_the_profile_in_use_wins_and_others_are_a_fallback(firefox):
    firefox("work", [{"value": "OTHER", "used": 99}])
    main = firefox("main", [{"value": "MAIN"}], ini="[InstallA]\nDefault=main\n\n"
                   "[Profile0]\nPath=work\nIsRelative=1\n")
    assert _values() == ["MAIN"]
    with contextlib.closing(sqlite3.connect(main / "cookies.sqlite")) as con:
        con.execute("DELETE FROM moz_cookies")
        con.commit()
    assert _values() == ["OTHER"]


def test_containers_are_not_mixed_and_partitioned_cookies_are_ignored(firefox):
    firefox("a.default", [
        {"value": "PARTITIONED", "origin": "^partitionKey=%28https%2Cexample.com%29", "used": 9},
        {"value": "OLDER", "origin": "^userContextId=1", "used": 1},
        {"value": "NEWER", "origin": "^userContextId=2", "used": 2},
    ])
    assert _values() == ["NEWER"]


def test_millisecond_expiry_of_newer_firefox_is_accepted(firefox):
    firefox("a.default", [{"expiry": LATER * 1000}])
    assert _values() == [SECRET]


@pytest.mark.parametrize(
    ("cookies", "reason"),
    [([{"expiry": 1_000_000_000}], "expired"), ([{"name": "other"}], "no_cauth")],
)
def test_why_there_is_no_sign_in(firefox, cookies, reason):
    firefox("a.default", cookies)
    assert _reason() == reason


def test_no_firefox_profile(firefox):
    assert _reason() == "no_profile"


def test_damaged_database(firefox):
    folder = firefox("a.default", [{}])
    (folder / "cookies.sqlite").write_bytes(b"not a database" * 100)
    assert _reason() == "unreadable"


def test_damaged_session_file_does_not_stop_the_sign_in(firefox):
    folder = firefox("a.default", [{}])
    (folder / "sessionstore-backups").mkdir()
    (folder / "sessionstore-backups" / "recovery.jsonlz4").write_bytes(b"abc")  # rookiepy panics
    assert _values() == [SECRET]


def test_session_cookies_are_still_read(firefox):
    folder = firefox("a.default", [{}])
    session = {"host": ".coursera.org", "name": "S", "value": "session", "path": "/"}
    (folder / "sessionstore.js").write_text(
        json.dumps({"windows": [{"cookies": [session]}]}), encoding="utf-8"
    )
    assert _values() == [SECRET, "session"]


def test_windows_locations_include_the_store_version(tmp_path):
    store = tmp_path / "L/Packages/Mozilla.Firefox_x/LocalCache/Roaming/Mozilla/Firefox"
    store.mkdir(parents=True)
    env = {"APPDATA": str(tmp_path / "R"), "LOCALAPPDATA": str(tmp_path / "L")}
    assert firefox_cookies.firefox_roots(env, "win32") == [
        tmp_path / "R/Mozilla/Firefox", tmp_path / "L/Mozilla/Firefox", store,
    ]


# Edge and Brave


def _chromium_profile(tmp_path, browser, os_crypt):
    folder = browser_auth._CHROMIUM[browser][0]
    user_data = tmp_path / "env" / folder / "User Data"
    (user_data / "Default" / "Network").mkdir(parents=True)
    (user_data / "Default" / "Network" / "Cookies").write_bytes(b"")
    (user_data / "Local State").write_text(json.dumps({"os_crypt": os_crypt}), encoding="utf-8")


def _must_not_read(monkeypatch, browser):
    monkeypatch.setattr(
        browser_auth.rookiepy, browser, lambda d: pytest.fail("the reader must not run")
    )


@pytest.mark.parametrize("browser", ["edge", "brave"])
def test_app_bound_encryption_is_not_bypassed(monkeypatch, tmp_path, browser):
    _chromium_profile(tmp_path, browser, {"app_bound_encrypted_key": "QVBQQg=="})
    _must_not_read(monkeypatch, browser)
    with pytest.raises(BrowserCookieError, match="App-Bound") as info:
        browser_auth.read_coursera_cookies_from_browser(browser)
    assert "CAUTH" in info.value.hint and "do not run it as Administrator" in info.value.hint


@pytest.mark.parametrize("browser", ["edge", "brave"])
def test_a_running_browser_is_left_alone(monkeypatch, tmp_path, browser):
    _chromium_profile(tmp_path, browser, {"encrypted_key": "x"})
    _must_not_read(monkeypatch, browser)
    monkeypatch.setattr(browser_auth, "_is_running", lambda exe: True)
    assert _reason(browser) == "browser_running"


def test_a_closed_browser_without_app_bound_key_is_read(monkeypatch, tmp_path):
    _chromium_profile(tmp_path, "edge", {"encrypted_key": "x"})
    monkeypatch.setattr(browser_auth, "_is_running", lambda exe: False)
    monkeypatch.setattr(
        browser_auth.rookiepy, "edge", lambda d: [{"name": "CAUTH", "value": SECRET}]
    )
    assert browser_auth.read_cauth_from_browser("edge") == SECRET


class _Panic(BaseException):
    """Stands in for pyo3_runtime.PanicException."""


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (RuntimeError("can be decrypted only when running as admin due to appbound"), "app_bound"),
        (RuntimeError("can't find cookies file"), "no_profile"),
        (RuntimeError("decrypt_encrypted_value failed"), "decrypt_failed"),
        (_Panic("range start index 8 out of range"), "read_failed"),
    ],
)
def test_reader_failures_are_explained(monkeypatch, error, reason):
    def fail(domains):
        raise error

    monkeypatch.setattr(browser_auth.rookiepy, "edge", fail)
    assert _reason("edge") == reason


@pytest.mark.skipif(os.name != "nt", reason="tasklist; runs on the Windows CI jobs")
def test_windows_process_check():
    assert browser_auth._is_running("python.exe")
    assert not browser_auth._is_running("no-such-program-here.exe")


def test_an_unexpected_failure_is_still_explained(monkeypatch):
    def fail():
        raise KeyError(SECRET)

    monkeypatch.setattr(firefox_cookies, "read_cookies", fail)
    with pytest.raises(BrowserCookieError, match="unexpectedly \\(KeyError\\)") as info:
        browser_auth.read_coursera_cookies_from_browser("firefox")
    assert SECRET not in str(info.value)


# Diagnostics


def test_diagnostics_never_hold_values_or_user_names(firefox, caplog, capsys, monkeypatch):
    caplog.set_level(logging.INFO)
    firefox("a.default", [{}])
    assert browser_auth.main(["firefox"]) == 0

    def fail(domains):
        raise RuntimeError(rf"C:\Users\Jane Doe\AppData\x CAUTH={SECRET} token {SECRET}")

    monkeypatch.setattr(browser_auth.rookiepy, "edge", fail)
    assert browser_auth.main(["edge"]) == 1
    out, err = capsys.readouterr()
    everything = out + err + caplog.text
    assert "a.default" in everything and "<user>" in everything
    assert SECRET not in everything and "Jane" not in everything


def test_launcher_window_shows_sign_in_steps_only(capsys):
    root = logging.getLogger()
    level = root.level
    handler = logging_setup.add_console_logging()
    try:
        root.setLevel(logging.INFO)
        logging.getLogger("coursera_app.signin").info("signin step")
        logging.getLogger("coursera_app.other").info("other info")
    finally:
        root.removeHandler(handler)
        root.setLevel(level)
    err = capsys.readouterr().err
    assert "signin step" in err and "other info" not in err


URL = "https://api.coursera.org/m"


@responses.activate
@pytest.mark.parametrize(
    ("reply", "result", "text"),
    [
        ({"status": 401}, "expired", "HTTP 401"),
        ({"status": 403}, "expired", "HTTP 403"),
        ({"status": 503}, "network_error", "HTTP 503"),
        ({"body": requests.exceptions.SSLError("x")}, "network_error", "SSLError"),
    ],
)
def test_a_failed_check_says_why(monkeypatch, reply, result, text):
    monkeypatch.setattr(auth_service, "MEMBERSHIPS_URL", URL)
    responses.get(URL, **reply)
    store = auth_service.SessionStore()
    assert store.connect_manual("fake") == result
    assert text in store.detail["message"] and store.detail["hint"]
    store.disconnect()
    assert store.detail is None


def test_firefox_reader_does_not_follow_a_missing_root(tmp_path):
    assert firefox_cookies.find_profiles(Path(tmp_path / "missing")) == []
