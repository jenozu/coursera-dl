"""M2-R1 F04: typed errors at the filesystem boundary. Synthetic data only."""

import errno
import os

import pytest

from coursera_app import download_engine, engine
from coursera_app.errors import DiskError, PathTooLong, StorageError

pytestmark = pytest.mark.unit


def test_too_deep_download_folder_fails_before_crawl(monkeypatch, tmp_path, cookies):
    monkeypatch.setattr(engine, "crawl", lambda *a: pytest.fail("crawl must not run"))
    deep = os.path.join(str(tmp_path), *["x" * 50] * 5)
    with pytest.raises(PathTooLong):
        engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=deep)


# F04


def _crawl(cookies, tmp_path, **kw):
    kw.setdefault("output_dir", str(tmp_path / "dl"))
    return engine.crawl_and_gather(cookies=cookies, slug="c", **kw)


@pytest.fixture
def quiet_engine(monkeypatch):
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: {})
    monkeypatch.setattr(engine, "gather_dl_tasks", lambda o, c: [])


def _raiser(code):
    def fail(*args, **kwargs):
        raise OSError(code, "boom", "/private/path")

    return fail


CASES = [(errno.ENOSPC, DiskError), (errno.EACCES, StorageError), (errno.EROFS, StorageError)]


@pytest.mark.parametrize(("code", "expected"), CASES)
@pytest.mark.parametrize("target", ["tmpstore.create", "os.makedirs"])
def test_engine_filesystem_failures_are_typed(
    monkeypatch, tmp_path, cookies, quiet_engine, target, code, expected
):
    if target == "tmpstore.create":
        monkeypatch.setattr(engine.tmpstore, "create", _raiser(code))
    else:
        monkeypatch.setattr(os, "makedirs", _raiser(code))
    with pytest.raises(expected) as info:
        _crawl(cookies, tmp_path)
    assert "/private/path" not in str(info.value)


def test_failed_cookie_write_leaves_no_file(monkeypatch, tmp_path, cookies, quiet_engine):
    monkeypatch.setattr(os, "fdopen", _raiser(errno.ENOSPC))
    with pytest.raises(DiskError):
        _crawl(cookies, tmp_path, tmp_dir=str(tmp_path / "t"))
    assert list((tmp_path / "t").iterdir()) == []


def test_directory_blocked_by_a_file_is_typed(tmp_path, cookies, quiet_engine):
    blocker = tmp_path / "file"
    blocker.write_text("")
    with pytest.raises(StorageError):
        _crawl(cookies, tmp_path, tmp_dir=str(blocker / "x"))
    with pytest.raises(StorageError):
        download_engine.download_course(
            cookies=cookies, course_slug="c", output_dir=str(blocker / "x"), selected_types=[]
        )


def _two_tasks(monkeypatch, tmp_path):
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: {})
    monkeypatch.setattr(
        engine,
        "gather_dl_tasks",
        lambda o, c: [{"url": "http://127.0.0.1/x", "filename": str(tmp_path / "c" / n)}
                      for n in ("a.mp4", "b.mp4")],
    )


def test_download_disk_full_stops_the_course(monkeypatch, tmp_path, cookies):
    _two_tasks(monkeypatch, tmp_path)
    monkeypatch.setattr(download_engine, "download_one", _raiser(errno.ENOSPC))
    with pytest.raises(DiskError):
        download_engine.download_course(
            cookies=cookies, course_slug="c", output_dir=str(tmp_path), selected_types=[]
        )


def test_download_permission_error_is_reported_per_item(monkeypatch, tmp_path, cookies):
    _two_tasks(monkeypatch, tmp_path)
    monkeypatch.setattr(download_engine, "download_one", _raiser(errno.EACCES))
    result = download_engine.download_course(
        cookies=cookies, course_slug="c", output_dir=str(tmp_path), selected_types=[]
    )
    assert result["failed"] == 2
    assert {f["reason"] for f in result["failures"]} == {"storage_error"}
