"""Adapter around the maintained dl_coursera download engine."""

from __future__ import annotations

import os
import threading
from collections.abc import Sequence
from pathlib import Path

from coursera_app import engine
from coursera_app.downloader import ItemResult, download_one
from coursera_app.errors import DiskError
from coursera_app.services.download_service import summarize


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


def _filter_download_tasks(tasks: Sequence[dict], selected_types: Sequence[str]) -> list[dict]:
    """Filter downloadable resources using filename extensions.

    HTML reading material is generated locally during the gather stage and is
    therefore not part of this URL-download task list.
    """

    selected = set(selected_types or [])
    if not selected or "all" in selected:
        return list(tasks)

    video_exts = {".mp4"}
    subtitle_exts = {".srt", ".vtt"}
    pdf_exts = {".pdf"}
    assignment_exts = {".html", ".htm"}

    filtered = []
    for task in tasks:
        ext = Path(task.get("filename", "")).suffix.lower()

        keep = (
            ("video" in selected and ext in video_exts)
            or ("subtitle" in selected and ext in subtitle_exts)
            or ("pdf" in selected and ext in pdf_exts)
            or ("assignment" in selected and ext in assignment_exts)
            or (
                "supplement" in selected
                and ext not in video_exts | subtitle_exts | pdf_exts | assignment_exts
            )
        )
        if keep:
            filtered.append(task)

    return filtered


def download_course(
    *,
    cookies: Sequence[dict],
    course_slug: str,
    output_dir: str,
    selected_types: Sequence[str],
) -> dict:
    """Crawl (via engine.py) and download one enrolled Coursera course.

    Raises typed ``coursera_app.errors.AppError`` subclasses (roadmap 2.1); no blanket
    ``DownloadEngineError(str(exc))`` wrapping.
    """
    try:
        os.makedirs(output_dir, exist_ok=True)
    except OSError as exc:
        raise engine.map_engine_error(exc) from exc
    tasks = engine.crawl_and_gather(cookies=cookies, slug=course_slug, output_dir=output_dir)
    raw = [{"url": t.url, "filename": t.path} for t in tasks]
    filtered_tasks = _filter_download_tasks(raw, selected_types)

    # Own the download step: never call dl_coursera_run.download(), which replaces
    # our task list with its stale download.dl_tasks_failed.json (audit C-1).
    root = os.path.realpath(output_dir)
    cancel = threading.Event()
    results: list[ItemResult] = []
    for task in filtered_tasks:
        target = os.path.realpath(task["filename"])
        try:
            inside = os.path.commonpath([root, target]) == root
        except ValueError:  # different drives on Windows
            inside = False
        if not inside:
            results.append(ItemResult(task["filename"], "failed", "path_outside_output"))
            continue
        try:
            results.append(download_one(task["url"], target, cancel=cancel))
        except OSError as exc:
            error = engine.map_engine_error(exc)
            if isinstance(error, DiskError):  # every later file would fail too
                raise error from exc
            results.append(ItemResult(target, "failed", error.code))

    summary = summarize(
        [{"status": r.status, "file": os.path.basename(r.path), "reason": r.error_code} for r in results]
    )
    return {
        "course_slug": course_slug,
        "total_tasks": len(tasks),
        "selected_tasks": len(filtered_tasks),
        "succeeded": summary["downloaded"],
        "skipped": summary["skipped"],
        "failed": summary["failed"],
        "failures": summary["failures"],
        "output_dir": os.path.abspath(output_dir),
    }
