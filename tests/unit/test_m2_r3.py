"""M2-R2 follow-up: what the synthetic expiry touches. Synthetic data only."""

import time

import pytest

from coursera_app import engine

pytestmark = pytest.mark.unit


def _cookie(**kw):
    base = {"name": "CAUTH", "value": "FAKE", "domain": ".coursera.org", "path": "/"}
    return base | {"secure": True} | kw


def _written_expiry(cookie, tmp_path):
    path = engine.write_cookie_file([cookie], str(tmp_path))
    try:
        with open(path, encoding="utf-8") as fh:
            return int(fh.read().splitlines()[1].split("\t")[4])
    finally:
        engine.remove_cookie_file(path)


def test_synthetic_expiry_stays_in_the_temporary_file(tmp_path):
    cookie = _cookie(expires=0)
    before = int(time.time())
    written = _written_expiry(cookie, tmp_path)
    assert before + 86400 <= written <= int(time.time()) + 86400
    assert cookie == _cookie(expires=0)
    assert not list(tmp_path.glob("*.cookies.txt"))


@pytest.mark.parametrize("delta", [60, 3600, 400 * 86400])
def test_persistent_expiry_is_never_extended(tmp_path, delta):
    expires = int(time.time()) + delta
    assert _written_expiry(_cookie(expires=expires + 0.9), tmp_path) == expires
