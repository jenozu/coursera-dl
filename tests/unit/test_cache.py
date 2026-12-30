"""Cache refresh, JSON structure and private staging (roadmap 4.4), with the real engine."""

import json
import os
import pickle

import pytest

from coursera_app import cache, engine, tmpstore
from coursera_app.errors import AuthExpired, CourseNotFound
from coursera_app.services.course_service import refresh_structure
from tests.fake_coursera import SLUG

pytestmark = pytest.mark.integration


def _gather(tmp_path, cookies, **kw):
    return engine.crawl_and_gather(cookies=cookies, slug=SLUG, output_dir=str(tmp_path), **kw)


def _names(tasks):
    return sorted(os.path.basename(t.path) for t in tasks)


def _crawls(server):
    return len(server.paths("/api/onDemandCourseMaterials"))


def _cache_dir(tmp_path):
    return tmp_path / SLUG / ".cache"


def test_real_crawl_writes_json_only_and_reading_pages(tmp_path, course_server, loopback_cookies):
    tasks = _gather(tmp_path, loopback_cookies)
    assert _names(tasks) == ["01@.mp4", "01@.srt", "intro-slides.pdf"]
    names = sorted(p.name for p in _cache_dir(tmp_path).iterdir())
    assert names == ["download.lock", "structure.json"]
    assert not list(tmp_path.rglob("*.pkl"))
    [page] = [p for p in tmp_path.rglob("*.html") if "resource" not in p.parts]
    assert "Sample" in page.read_text(encoding="utf-8")
    assert (tmp_path / SLUG / "resource" / "katex").is_dir()


def test_selecting_no_reading_writes_no_reading_files(tmp_path, course_server, loopback_cookies):
    _gather(tmp_path, loopback_cookies, reading=False)
    assert not list(tmp_path.rglob("*.html")) and not (tmp_path / SLUG / "resource").exists()
    # asking for reading later crawls again
    _gather(tmp_path, loopback_cookies, reading=True)
    assert _crawls(course_server) == 2 and list(tmp_path.rglob("*.html"))


def test_fresh_cache_is_used_and_refresh_finds_new_lecture(
    tmp_path, course_server, loopback_cookies
):
    first = _gather(tmp_path, loopback_cookies)
    course_server.add_lecture("Extra")
    assert _names(_gather(tmp_path, loopback_cookies)) == _names(first)
    assert _crawls(course_server) == 1
    assert "extra-slides.pdf" in _names(_gather(tmp_path, loopback_cookies, refresh=True))
    assert _crawls(course_server) == 2


def test_refresh_structure_discards_the_cache(tmp_path, course_server, loopback_cookies):
    _gather(tmp_path, loopback_cookies)
    refresh_structure(SLUG, str(tmp_path))
    _gather(tmp_path, loopback_cookies)
    assert _crawls(course_server) == 2


def test_old_cache_is_gathered_again(tmp_path, course_server, loopback_cookies):
    _gather(tmp_path, loopback_cookies)
    _gather(tmp_path, loopback_cookies, max_age=0)
    assert _crawls(course_server) == 2


def test_signed_urls_are_never_stored(tmp_path, course_server, loopback_cookies):
    course_server.signature = "SECRET-SIGNATURE"
    tasks = _gather(tmp_path, loopback_cookies)
    assert any("SECRET-SIGNATURE" in t.url for t in tasks)
    stored = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert b"SECRET-SIGNATURE" not in stored and b"fake-token" not in stored
    urls = [t["url"] for t in cache.load_structure(str(tmp_path / SLUG))["tasks"]]
    assert urls == [None, None, None]
    _gather(tmp_path, loopback_cookies)  # nothing downloaded yet, so it must crawl again
    assert _crawls(course_server) == 2


class _Boom:
    """Unpickling this creates a file, proving that something unpickled it."""

    def __init__(self, marker):
        self.marker = marker

    def __reduce__(self):
        return (open, (self.marker, "w"))


def test_legacy_pickle_is_never_loaded(tmp_path, course_server, loopback_cookies):
    marker = tmp_path / "unpickled"
    _cache_dir(tmp_path).mkdir(parents=True)
    (_cache_dir(tmp_path) / "crawl.pkl").write_bytes(pickle.dumps(_Boom(str(marker))))
    (_cache_dir(tmp_path) / "gather.json").write_text('[{"url": "http://evil/x?sig=1"}]')
    tasks = _gather(tmp_path, loopback_cookies)
    assert not marker.exists() and len(tasks) == 3
    assert not (_cache_dir(tmp_path) / "crawl.pkl").exists()
    assert not (_cache_dir(tmp_path) / "gather.json").exists()


def _record(rel="x/a.mp4", url="http://h/a.mp4"):
    return {"rel": rel, "url": url, "id": "i"}


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{not json",
        b"\x80\x04K\x01.",
        b"[]",
        b"[" * 100_000,
        json.dumps({"version": 99}).encode(),
        json.dumps({"version": 1, "created": "now", "tasks": [], "pages": []}).encode(),
        "rel:../../etc/passwd",
        "rel:/etc/passwd",
        "rel:other-course/a.mp4",
        "url:http://h/a?Signature=x",
        "url:file:///etc/passwd",
    ],
)
def test_bad_cache_is_ignored_and_rebuilt(tmp_path, course_server, loopback_cookies, content):
    _gather(tmp_path, loopback_cookies)
    path = _cache_dir(tmp_path) / "structure.json"
    if isinstance(content, str):
        data = json.loads(path.read_text())
        key, value = content.split(":", 1)
        data["tasks"][0][key] = value
        content = json.dumps(data).encode()
    path.write_bytes(content)
    assert len(_gather(tmp_path, loopback_cookies)) == 3
    assert _crawls(course_server) == 2


def test_partly_failed_crawl_is_not_cached(tmp_path, course_server, loopback_cookies):
    course_server.faults["/api/onDemandLectureVideos.v1/C1~Intro"] = [{"status": 500}] * 3
    tasks = _gather(tmp_path, loopback_cookies)
    assert "01@.mp4" not in _names(tasks)
    assert not (_cache_dir(tmp_path) / "structure.json").exists()
    assert "01@.mp4" in _names(_gather(tmp_path, loopback_cookies))


@pytest.mark.parametrize("fault", [{"status": 503}, {"delay": 0}])
def test_scratch_folder_and_cookie_file_are_always_removed(
    tmp_path, course_server, loopback_cookies, fault
):
    if "status" in fault:
        course_server.faults["/api/onDemandCourses.v1"] = [fault]
        with pytest.raises(CourseNotFound):
            _gather(tmp_path, loopback_cookies)
    else:
        _gather(tmp_path, loopback_cookies)
    assert list((tmp_path / "cookie-tmp").iterdir()) == []


def test_crawl_needs_a_cookie_even_with_a_cache(tmp_path, course_server, loopback_cookies):
    _gather(tmp_path, loopback_cookies)
    with pytest.raises(AuthExpired):
        _gather(tmp_path, [])


def test_hostile_slugs_cannot_write_outside_the_course(tmp_path, monkeypatch, cookies):
    """Reading files the engine generates now follow the application's path rules."""
    out = tmp_path / "dl"
    course = {
        "type": "Course",
        "slug": "c",
        "references": [
            {"id": "r", "slug": "../../../../escape", "name": "n", "type": "CourseReference",
             "item": {"type": "CML", "html": "<p>x</p>", "assets": []}}
        ],
        "modules": [],
    }
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: course)
    engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(out))
    pages = [p for p in tmp_path.rglob("*escape*")]
    assert pages and all(out / "c" in p.parents for p in pages)


def test_stale_scratch_folder_is_swept_but_a_live_one_is_not(tmp_path):
    directory = tmp_path / "private"
    directory.mkdir()
    stale = directory / "coursera_dead.stage"
    (stale / "c" / ".cache").mkdir(parents=True)
    (stale / "c" / ".cache" / "crawl.pkl").write_bytes(b"signed urls")
    with tmpstore.staging(str(directory)) as live:
        assert tmpstore.sweep(str(directory)) == 1
        assert os.path.isdir(live) and not stale.exists()
    assert list(directory.iterdir()) == []


def test_engine_can_write_very_deep_trees_in_the_scratch_folder(tmp_path, monkeypatch, cookies):
    """On Windows the scratch tree exceeds 260 characters before our shortening applies."""
    long = "x" * 110
    slug = "c" * 100  # not shortened by the engine: the scratch path passes 260 on any machine
    course = {
        "type": "Course",
        "slug": slug,
        "references": [],
        "modules": [{"slug": long, "lessons": [{"slug": long, "items": [{
            "type": "Supplement", "slug": long, "name": "Deep",
            "items": [{"type": "CML", "html": "<p>deep</p>", "assets": []}],
        }]}]}],
    }
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: course)
    engine.crawl_and_gather(cookies=cookies, slug=slug, output_dir=str(tmp_path / "dl"))
    pages = list((tmp_path / "dl").rglob("01@*.html"))
    assert len(pages) == 1 and "deep" in pages[0].read_text(encoding="utf-8")
    assert list((tmp_path / "cookie-tmp").iterdir()) == []
