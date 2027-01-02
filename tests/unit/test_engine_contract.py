"""The parts of the pinned dl_coursera that the adapter relies on (roadmap 8.4).

A new dl_coursera version that renames or re-shapes one of them fails here, not mid-download.
"""

from __future__ import annotations

import inspect
from importlib import metadata

import dl_coursera_run
from dl_coursera import define

from scripts import check_engine


def test_pinned_version():
    assert metadata.version("dl_coursera") == "1.0.1"


def test_crawl_and_gather_signatures():
    assert list(inspect.signature(dl_coursera_run.crawl).parameters) == [
        "cookies_file", "slug", "outdir",
    ]
    assert list(inspect.signature(dl_coursera_run.gather_dl_tasks).parameters) == ["outdir", "soc"]


def test_names_the_adapter_patches_or_catches():
    assert hasattr(dl_coursera_run, "requests")  # replaced by the adapter's session factory
    urls = define.URL_COURSE_1("a"), define.URL_SPEC("a"), define.URL_COURSE_1(define.COURSE_0)
    for url in urls:
        assert url.startswith("https://")
    for name in (
        "BadResponseException", "CookiesExpiredException", "CourseNotExistExcepton",
        "NotFoundExcepton", "SpecNotExistExcepton",
    ):
        assert issubclass(getattr(define, name), Exception)


def test_check_script_passes():
    assert check_engine.main() == 0
