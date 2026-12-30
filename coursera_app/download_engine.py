"""Adapter around the maintained dl_coursera download engine."""

from __future__ import annotations

import os
import threading
from collections.abc import Sequence

from coursera_app import engine
from coursera_app.downloader import download_one
from coursera_app.locks import course_lock
from coursera_app.security import check_course_path, safe_course_dir
from coursera_app.services.download_service import run_downloads, summarize


class DownloadEngineError(RuntimeError):
    """Raised when crawling or downloading a course fails."""


def cookies_from_cauth(cauth: str) -> list[dict]:
    """Create the minimal cookie set used for manual CAUTH fallback."""

    cauth = (cauth or "").strip()
    if not cauth:
        raise DownloadEngineError("A CAUTH value is required.")

    return [
        {
            "domain": ".coursera.org",
            "path": "/",
            "secure": True,
            "expires": 0,
            "name": "CAUTH",
            "value": cauth,
        }
    ]


def _wants_reading(selected_types: Sequence[str]) -> bool:
    """Reading pages are written only for "Assignments / HTML" (or everything)."""
    selected = set(selected_types or [])
    return not selected or bool(selected & {"all", "assignment"})


def _filter_download_tasks(tasks: Sequence[dict], selected_types: Sequence[str]) -> list[dict]:
    """Filter downloadable resources using filename extensions.

    HTML reading material is generated locally during the gather stage and is
    therefore not part of this URL-download task list (see ``_wants_reading``).
    """

    selected = set(selected_types or [])
    if not selected or "all" in selected:
        return list(tasks)

    groups = {"reading": "assignment", "other": "supplement", "notebook": "supplement"}

    def group(task: dict) -> str:
        kind = engine.classify(task.get("filename", ""))
        return groups.get(kind, kind)

    return [task for task in tasks if group(task) in selected]


def download_course(
    *,
    cookies: Sequence[dict],
    course_slug: str,
    output_dir: str,
    selected_types: Sequence[str],
) -> dict:
    """Crawl (via engine.py) and download one enrolled Coursera course.

    A second call for the same course waits for the first to finish.

    Raises typed ``coursera_app.errors.AppError`` subclasses (roadmap 2.1); no blanket
    ``DownloadEngineError(str(exc))`` wrapping.
    """
    try:
        os.makedirs(output_dir, exist_ok=True)
    except OSError as exc:
        raise engine.map_engine_error(exc) from exc
    course_dir = safe_course_dir(output_dir, course_slug)
    check_course_path(course_dir)
    try:
        with course_lock(str(course_dir)):
            return _download_course(
                cookies, course_slug, output_dir, selected_types, str(course_dir)
            )
    except OSError as exc:
        raise engine.map_engine_error(exc) from exc


def _download_course(cookies, course_slug, output_dir, selected_types, course_dir) -> dict:
    partial = threading.Event()

    def gather(refresh: bool = False):
        return engine.crawl_and_gather(
            cookies=cookies,
            slug=course_slug,
            output_dir=output_dir,
            refresh=refresh,
            reading=_wants_reading(selected_types),
            on_partial=partial.set,
        )

    tasks = gather()
    by_path = {t.path: t for t in tasks}
    filtered = _filter_download_tasks([{"filename": t.path} for t in tasks], selected_types)

    # Own the download step: never call dl_coursera_run.download(), which replaces
    # our task list with its stale download.dl_tasks_failed.json (audit C-1).
    results = run_downloads(
        [by_path[f["filename"]] for f in filtered],
        root=os.path.realpath(output_dir),
        course_dir=course_dir,
        cancel=threading.Event(),
        regather=lambda: gather(refresh=True),
        download=download_one,
    )

    items = [
        {"status": r.status, "file": os.path.basename(r.path), "reason": r.error_code}
        for r in results
    ]
    if partial.is_set():
        items.append(
            {"status": "failed", "file": "(course structure)", "reason": "partly_unreadable"}
        )
    summary = summarize(items)
    return {
        "course_slug": course_slug,
        "total_tasks": len(tasks),
        "selected_tasks": len(filtered),
        "succeeded": summary["downloaded"],
        "skipped": summary["skipped"],
        "failed": summary["failed"],
        "failures": summary["failures"],
        "unverified": len(summary["unverified"]),
        "unverified_files": summary["unverified"],
        "output_dir": os.path.abspath(output_dir),
    }
