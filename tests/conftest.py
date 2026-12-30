from __future__ import annotations

from urllib.parse import urlsplit

import pytest
import requests

from tests.fake_coursera import FakeCoursera


@pytest.fixture
def fake_coursera():
    """Local HTTP server standing in for Coursera. Never touches the real site."""
    server = FakeCoursera()
    server.start()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(autouse=True)
def _no_outside_requests(monkeypatch):
    """No test reaches another machine: an unmocked request fails as if the network were down."""
    send = requests.adapters.HTTPAdapter.send

    def local_only(self, request, *args, **kwargs):
        if urlsplit(request.url).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise requests.ConnectionError("tests must not leave this machine")
        return send(self, request, *args, **kwargs)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", local_only)


@pytest.fixture(autouse=True)
def _isolated_cookie_dir(monkeypatch, tmp_path):
    """No test writes to, or sweeps, the real temporary cookie folder."""
    from coursera_app import engine, tmpstore

    monkeypatch.setattr(engine, "COOKIE_TMP_DIR", str(tmp_path / "cookie-tmp"))
    monkeypatch.setattr(tmpstore, "LEGACY_DIR", str(tmp_path / "cookie-legacy"))


@pytest.fixture
def loopback_cookies(monkeypatch):
    """Cookies for the fake server. Only this test-time patch lets 127.0.0.1 over http."""
    from coursera_app import security
    from coursera_app.services import auth_service

    monkeypatch.setattr(security, "COOKIE_DOMAIN", "127.0.0.1")
    monkeypatch.setattr(auth_service, "_SCHEME", "http")
    return [{"domain": "127.0.0.1", "path": "/", "name": "CAUTH", "value": "fake-token"}]


@pytest.fixture
def cookies():
    return [
        {
            "domain": ".coursera.org",
            "path": "/",
            "secure": True,
            "expires": 0,
            "name": "CAUTH",
            "value": "fake-token",
        }
    ]


@pytest.fixture
def course_server(fake_coursera, monkeypatch, loopback_cookies):
    """The fake server standing in for the whole site, so the real dl_coursera crawl runs."""
    from dl_coursera import Crawler, define

    from coursera_app.services import auth_service

    monkeypatch.setattr(define, "URL_ROOT", fake_coursera.base_url)
    monkeypatch.setattr(Crawler, "URL_ROOT", fake_coursera.base_url)
    monkeypatch.setattr(auth_service, "MEMBERSHIPS_URL", f"{fake_coursera.base_url}/memberships")
    fake_coursera.add_lecture("Intro")
    return fake_coursera
