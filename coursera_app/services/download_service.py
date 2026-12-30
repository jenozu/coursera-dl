"""Run a task list and summarize outcomes (roadmap 1.2, 2.5, 4.1).

Summary is derived from item rows: downloaded, skipped, failed counts. A job with any failed
item is ``done_with_errors``, never plain ``done`` (audit H-1).
"""

from __future__ import annotations

import contextlib
import os
import threading
from collections.abc import Callable

from coursera_app import cache
from coursera_app.downloader import ItemResult, download_one, is_inside
from coursera_app.engine import Task, map_engine_error
from coursera_app.errors import AppError, DiskError
from coursera_app.locks import course_lock

# Failures that a freshly gathered address may fix.
_STALE = {"expired", "http_401", "http_403", "http_404", "http_410"}


def run_downloads(
    tasks: list[Task],
    *,
    root: str,
    course_dir: str,
    cancel: threading.Event,
    regather: Callable[[], list[Task]] | None = None,
    download: Callable[..., ItemResult] = download_one,
    on_start: Callable[[Task], None] | None = None,
    on_result: Callable[[Task, ItemResult], None] | None = None,
    on_progress=None,
) -> list[ItemResult]:
    """Download ``tasks`` one at a time; re-gather once for addresses that have gone stale.

    A full disk raises DiskError (every later file would fail too). Other file errors fail
    that item only. The course is locked against other downloads while this runs.
    """
    with course_lock(course_dir, cancel):
        return _run_locked(
            tasks, root, course_dir, cancel, regather, download, on_start, on_result, on_progress
        )


def _run_locked(
    tasks, root, course_dir, cancel, regather, download, on_start, on_result, on_progress
) -> list[ItemResult]:
    manifest = cache.Manifest(course_dir)

    def one(task: Task) -> ItemResult:
        if cancel.is_set():
            return ItemResult(task.path, "cancelled")
        if not is_inside(root, task.path):
            return ItemResult(task.path, "failed", "path_outside_output")
        size = manifest.size(task.path, task.url_id)
        kwargs = {"cancel": cancel, "expected_size": size, "verify_existing": size is None}
        if on_progress:
            kwargs["on_progress"] = on_progress
        try:
            result = download(task.url, task.path, **kwargs)
        except OSError as exc:
            error = map_engine_error(exc)
            if isinstance(error, DiskError):
                raise error from exc
            return ItemResult(task.path, "failed", error.code)
        if result.status in ("done", "skipped"):
            manifest.record(task.path, task.url_id)
        return result

    def finish(task: Task, result: ItemResult) -> None:
        if on_result:
            on_result(task, result)

    def run(task: Task) -> ItemResult:
        if on_start:
            on_start(task)
        result = one(task)
        finish(task, result)
        return result

    try:
        results = [run(t) for t in tasks]
        stale = [
            i for i, r in enumerate(results) if r.status == "failed" and r.error_code in _STALE
        ]
        if stale and regather and not cancel.is_set():
            try:
                fresh = {t.path: t for t in regather()}
            except AppError as exc:
                for i in stale:
                    results[i] = (
                        ItemResult(tasks[i].path, "cancelled")
                        if cancel.is_set()
                        else ItemResult(tasks[i].path, "failed", exc.code)
                    )
                    finish(tasks[i], results[i])
            else:
                for i in stale:
                    if cancel.is_set():
                        results[i] = ItemResult(tasks[i].path, "cancelled")
                        finish(tasks[i], results[i])
                    elif tasks[i].path in fresh:
                        known_bad = results[i].mismatch
                        results[i] = run(fresh[tasks[i].path])
                        results[i].mismatch |= known_bad
        # A file that was already there but could not be checked against the server is kept.
        for i, r in enumerate(results):
            path = tasks[i].path
            unchecked = manifest.size(path, tasks[i].url_id) is None
            if (
                r.status == "failed"
                and r.error_code != "path_outside_output"
                and unchecked
                and not r.mismatch
                and _non_empty(path)
            ):
                results[i] = ItemResult(path, "skipped", "unverified", attempts=r.attempts)
                finish(tasks[i], results[i])
        return results
    finally:
        with contextlib.suppress(OSError):  # only an optimisation; a full disk is reported above
            manifest.save()


def _non_empty(path: str) -> bool:
    return os.path.isfile(path) and os.path.getsize(path) > 0


def summarize(items: list[dict]) -> dict:
    """Count item outcomes.

    Each item has ``status`` (done/skipped/failed/cancelled), ``file`` and ``reason``.
    """

    def count(status: str) -> int:
        return sum(1 for i in items if i.get("status") == status)

    failed = count("failed")
    cancelled = count("cancelled")
    if cancelled:
        state = "cancelled"
    elif failed:
        state = "done_with_errors"
    else:
        state = "done"
    return {
        "downloaded": count("done"),
        "skipped": count("skipped"),
        "failed": failed,
        "cancelled": cancelled,
        # Kept files that could not be compared with the server (also counted as skipped).
        "unverified": [i.get("file", "") for i in items if i.get("reason") == "unverified"],
        "state": state,
        "failures": [
            {"file": i.get("file", ""), "reason": i.get("reason") or "error"}
            for i in items
            if i.get("status") == "failed"
        ],
    }
