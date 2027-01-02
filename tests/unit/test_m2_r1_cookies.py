"""M2-R1 F01 (cookie scope) and F03 (temporary cookie isolation). Synthetic data only."""

import os
import subprocess
import sys
import threading
import time
from http.cookiejar import MozillaCookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests
import responses

from coursera_app import browser_auth, engine, security, tmpstore
from coursera_app.errors import AuthExpired, NetworkError
from coursera_app.services import auth_service

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
BAD_DOMAINS = [
    ".evilcoursera.org",
    "coursera.org.attacker.test",
    "attacker.test/coursera.org",
    "coursera.org.",
    "..coursera.org",
    "coursera.org\n",
    "",
]


def _cookie(**kw):
    return {"name": "CAUTH", "value": "FAKE", "domain": ".coursera.org", "secure": True} | kw


@pytest.mark.parametrize("domain", ["coursera.org", ".coursera.org", "api.coursera.org",
                                    ".WWW.Coursera.org"])
def test_legitimate_domains_accepted(domain):
    assert security.clean_cookie(_cookie(domain=domain))


@pytest.mark.parametrize("domain", BAD_DOMAINS)
def test_illegitimate_domains_rejected_everywhere(domain):
    cookie = _cookie(domain=domain)
    assert security.clean_cookie(cookie) is None
    assert len(security.cookie_jar([cookie])) == 0
    assert engine._netscape_line(cookie) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"value": "v\n.attacker.test\tTRUE\t/\tFALSE\t0\tx\ty"},
        {"value": "a\tb"},
        {"value": "a\rb"},
        {"value": "a\x00b"},
        {"value": "a; other=1"},
        {"value": "caf\u00e9"},
        {"value": "a\u2028b"},
        {"name": "CA\tUTH"},
        {"name": "a=b"},
        {"path": "no-slash"},
        {"path": "/a\nb"},
    ],
)
def test_malformed_fields_are_never_serialized(bad):
    assert engine._netscape_line(_cookie(**bad)) is None


def test_cookie_file_keeps_scope(tmp_path):
    path = engine.write_cookie_file(
        [_cookie(path="/api", expires=4102444800), _cookie(domain=".evilcoursera.org")],
        str(tmp_path),
    )
    jar = MozillaCookieJar()
    jar.load(path)
    engine.remove_cookie_file(path)
    [c] = list(jar)
    assert (c.domain, c.path, c.secure) == (".coursera.org", "/api", True)


def _sent_cookie(jar, url):
    return requests.Request("GET", url, cookies=jar).prepare().headers.get("Cookie")


def test_jar_honours_domain_path_and_secure():
    jar = security.cookie_jar([_cookie(path="/api"), _cookie(name="H", domain="www.coursera.org")])
    assert _sent_cookie(jar, "https://api.coursera.org/api/x") == "CAUTH=FAKE"
    assert _sent_cookie(jar, "https://api.coursera.org/other") is None
    assert _sent_cookie(jar, "http://api.coursera.org/api/x") is None
    assert _sent_cookie(jar, "https://evilcoursera.org/api/x") is None
    assert _sent_cookie(jar, "https://coursera.org.attacker.test/api/x") is None


@pytest.mark.parametrize(
    "url",
    ["http://api.coursera.org/m", "https://evilcoursera.org/m",
     "https://api.coursera.org.attacker.test/m", "https://api.coursera.org@attacker.test/m"],
)
def test_refuses_unauthorized_destination_before_any_request(monkeypatch, url):
    monkeypatch.setattr(requests, "get", lambda *a, **k: pytest.fail("must not send"))
    with pytest.raises(NetworkError):
        auth_service.fetch_course_slugs([_cookie()], url=url)


@responses.activate
def test_redirect_is_not_followed():
    responses.get("https://api.coursera.org/m", status=302,
                  headers={"Location": "https://attacker.test/steal"})
    with pytest.raises(NetworkError):
        auth_service.fetch_course_slugs([_cookie()], url="https://api.coursera.org/m")
    assert len(responses.calls) == 1


def test_redirect_to_other_loopback_host_receives_nothing(loopback_cookies):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):  # noqa: N802
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/steal")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with pytest.raises(NetworkError):
            auth_service.fetch_course_slugs(
                loopback_cookies, url=f"http://127.0.0.1:{server.server_port}/m"
            )
    finally:
        server.shutdown()
        server.server_close()
    assert hits == ["/m"]


def test_browser_reader_drops_lookalike_domains(monkeypatch):
    found = [_cookie(value="EVIL", domain=".evilcoursera.org"), _cookie(value="GOOD")]
    monkeypatch.setattr(browser_auth.firefox_cookies, "read_cookies", lambda: found)
    assert browser_auth.read_cauth_from_browser("firefox") == "GOOD"
    store = auth_service.SessionStore()
    store.connect_from_browser("firefox")
    assert [c["value"] for c in store.cookies()] == ["GOOD"]


def test_manual_cauth_with_control_characters_is_rejected():
    with pytest.raises(AuthExpired) as info:
        auth_service.SessionStore().connect_manual("FAKE\nInjected: 1")
    assert "FAKE" not in info.value.message


# F03


def test_sweep_keeps_another_owners_active_file(tmp_path):
    active = engine.write_cookie_file([_cookie()], str(tmp_path))
    assert engine.sweep_cookie_files(str(tmp_path)) == 0
    assert os.path.exists(active)
    engine.remove_cookie_file(active)
    assert list(tmp_path.iterdir()) == []


def test_sweep_across_processes(tmp_path):
    """A second process holds a file: kept while it lives, swept after it is killed."""
    code = (
        "import sys, time; from coursera_app import tmpstore; "
        "print(tmpstore.create('synthetic', sys.argv[1]), flush=True); time.sleep(60)"
    )
    child = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, stdout=subprocess.PIPE, text=True
    )
    try:
        path = child.stdout.readline().strip()
        assert tmpstore.sweep(str(tmp_path)) == 0 and os.path.exists(path)
    finally:
        child.kill()
        child.wait(timeout=10)
    assert tmpstore.sweep(str(tmp_path)) == 1
    assert list(tmp_path.iterdir()) == []


def test_orphan_lock_is_swept_only_when_old(tmp_path):
    lock = tmp_path / "coursera_x.lock"
    lock.write_text("")
    tmpstore.sweep(str(tmp_path))
    assert lock.exists()
    old = time.time() - 7200
    os.utime(lock, (old, old))
    tmpstore.sweep(str(tmp_path))
    assert not lock.exists()


def test_failed_delete_scrubs_content_and_is_retried(monkeypatch, tmp_path, caplog):
    path = engine.write_cookie_file([_cookie(value="FAKESECRET")], str(tmp_path))
    real_remove = os.remove

    def deny(target):
        if target == path:
            raise PermissionError(13, "denied", target)
        real_remove(target)

    monkeypatch.setattr(os, "remove", deny)
    engine.remove_cookie_file(path)  # must not raise
    assert Path(path).read_text() == ""
    assert "FAKESECRET" not in caplog.text and str(tmp_path) not in caplog.text
    monkeypatch.setattr(os, "remove", real_remove)
    assert engine.sweep_cookie_files(str(tmp_path)) == 1
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_posix_directory_and_file_are_owner_only(tmp_path):
    directory = tmp_path / "t"
    directory.mkdir(mode=0o755)
    path = engine.write_cookie_file([_cookie()], str(directory))
    assert directory.stat().st_mode & 0o777 == 0o700
    assert os.stat(path).st_mode & 0o777 == 0o600
    engine.remove_cookie_file(path)


@pytest.mark.skipif(os.name != "nt", reason="Windows ACLs; runs on the Windows CI jobs")
def test_windows_default_location_has_no_broad_acl(monkeypatch):
    """Checks the inherited ACL of a real file under LOCALAPPDATA."""
    monkeypatch.setattr(engine, "COOKIE_TMP_DIR", tmpstore.default_dir())
    path = engine.write_cookie_file([_cookie()])
    try:
        acl = subprocess.run(  # noqa: S603, S607
            ["icacls", path], capture_output=True, text=True, check=True
        ).stdout
    finally:
        engine.remove_cookie_file(path)
    for broad in ("Everyone:", "BUILTIN\\Users:", "Authenticated Users:"):
        assert broad not in acl
