"""Roadmap 5.1: the request guards of the local server."""

from __future__ import annotations

import logging

import pytest
import requests

from coursera_app.logging_setup import RedactingFormatter

pytestmark = pytest.mark.api


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1", "127.0.0.1:1", "localhost.evil:80"])
def test_wrong_host_header_is_400(app, host):
    """DNS-rebinding defence."""
    for path in ("/", "/api/auth/status"):
        assert app.get(path, headers={"Host": host}).status_code == 400


def test_localhost_name_is_accepted(app):
    port = app.base.rsplit(":", 1)[1]
    assert app.get("/api/auth/status", headers={"Host": f"localhost:{port}"}).status_code == 200


@pytest.mark.parametrize(
    "path",
    ["/api/auth/status", "/api/courses", "/api/downloads", "/api/settings", "/api/events",
     "/api/logs", "/api/library"],
)
def test_missing_or_wrong_token_is_401(app, path):
    assert requests.get(app.base + path, timeout=5).status_code == 401
    wrong = {"Authorization": "Bearer nope"}
    assert requests.get(app.base + path, headers=wrong, timeout=5).status_code == 401
    assert requests.get(f"{app.base}{path}?token={app.token}", timeout=5).status_code == 401


def test_cross_origin_post_is_403(app):
    """No CORS; a foreign Origin is rejected even with the token."""
    for origin in ("https://evil.example", "null", "http://127.0.0.1:1"):
        reply = app.post("/api/auth/disconnect", headers={"Origin": origin})
        assert reply.status_code == 403
        assert "access-control-allow-origin" not in reply.headers
    assert app.post("/api/auth/disconnect", headers={"Origin": app.base}).status_code == 200


def test_preflight_gets_no_cors_headers(app):
    reply = requests.options(
        app.base + "/api/downloads",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        timeout=5,
    )
    assert reply.status_code == 403
    assert not [h for h in reply.headers if h.lower().startswith("access-control")]


def test_a_form_post_is_refused(app):
    reply = app.http.post(app.base + "/api/auth/disconnect", data={"a": "b"}, timeout=5)
    assert reply.status_code == 415


def test_an_oversized_body_is_refused(app):
    reply = app.post("/api/downloads", {"slug": "a" * 2_100_000, "types": ["video"]})
    assert reply.status_code == 413


@pytest.mark.parametrize("path", ["/", "/app.js", "/api/auth/status", "/nothing-here"])
def test_security_headers_present(app, path):
    headers = app.get(path).headers
    assert headers["content-security-policy"].startswith("default-src 'self'")
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize(
    "path", ["/docs", "/redoc", "/openapi.json", "/../run.py", "/%2e%2e/run.py"]
)
def test_no_docs_and_no_files_outside_web(app, path):
    assert app.get(path).status_code == 404


def test_no_response_or_file_contains_the_sign_in_value(app, tmp_path, caplog):
    secret = "SECRET-CAUTH-4d1c"  # noqa: S105 - synthetic
    seen = []
    with caplog.at_level(logging.DEBUG):
        seen.append(app.post("/api/auth/connect", {"cauth": secret}).text)
        # Rejected requests must not echo their input either.
        seen.append(app.post("/api/auth/connect", {"cauth": secret, "browser": "edge"}).text)
        seen.append(app.post("/api/auth/connect", {"cauth": [secret]}).text)
        seen.append(app.post("/api/auth/connect", {"cauth": secret, "extra": secret}).text)
        job = app.post("/api/downloads", {"slug": "sample-course-one", "types": ["video"]})
        app.wait(job.json()["id"])
        for path in ("/api/auth/status", "/api/courses", "/api/downloads", "/api/logs",
                     f"/api/downloads/{job.json()['id']}", "/api/settings", "/api/library"):
            seen.append(app.get(path).text)
    seen.append(caplog.text)
    for file in (tmp_path / "data").rglob("*"):
        if file.is_file():
            try:
                seen.append(file.read_bytes().decode("latin-1"))
            except PermissionError:  # Windows: the running app holds its lock file
                assert file.suffix == ".lock"
    assert not [s[:200] for s in seen if secret in s]


def test_formatter_redacts_extra_fields():
    record = logging.LogRecord("x", logging.INFO, "f", 1, "request", None, None)
    record.__dict__["detail"] = "CAUTH=abc123 https://x.test/v.mp4?Signature=s3cr3t"
    line = RedactingFormatter("%(message)s %(detail)s").format(record)
    assert "abc123" not in line and "s3cr3t" not in line


def test_there_is_no_option_to_listen_elsewhere():
    import run

    with pytest.raises(SystemExit):
        run.main(["--host", "0.0.0.0"])  # noqa: S104
    sock = run.bind(0)
    try:
        assert sock.getsockname()[0] == "127.0.0.1"
    finally:
        sock.close()
