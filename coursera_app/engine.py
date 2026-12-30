"""dl_coursera adapter: crawl + gather + classify (roadmap 2.1, 4.4, 4.5).

Only this module may import ``dl_coursera_run``. Replaces ``download_engine.py``
(kept until M7). Do NOT call the engine's ``download()``: it reads a hidden
failed-list file that overrides the selection (audit C-1).
"""

from __future__ import annotations

import contextlib
import errno
import inspect
import os
import socket
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import requests
from dl_coursera.define import (
    BadResponseException,
    CookiesExpiredException,
    CourseNotExistExcepton,
    NotFoundExcepton,
    SpecNotExistExcepton,
)
from dl_coursera_run import crawl, gather_dl_tasks

from coursera_app import tmpstore
from coursera_app.errors import (
    AppError,
    AuthExpired,
    BadResponse,
    CourseNotFound,
    DiskError,
    EngineError,
    NetworkError,
    PathTooLong,
    RateLimited,
    StorageError,
)
from coursera_app.security import (
    check_course_path,
    clean_cookie,
    safe_course_dir,
    safe_file_path,
)


@dataclass(frozen=True)
class Task:
    url: str
    path: str  # absolute, already sanitized, inside the course directory
    kind: str  # video | subtitle | pdf | reading | notebook | other


# Explicit extension table (roadmap 4.5 tightens and tests it; task 18).
KINDS = {
    ".mp4": "video",
    ".webm": "video",
    ".srt": "subtitle",
    ".vtt": "subtitle",
    ".pdf": "pdf",
    ".html": "reading",
    ".htm": "reading",
    ".ipynb": "notebook",
}


def classify(filename: str) -> str:
    """Map a filename to a content kind using an explicit, documented extension table."""
    return KINDS.get(Path(filename).suffix.lower(), "other")


def select(tasks: Sequence[Task], types: Sequence[str]) -> list[Task]:
    raise NotImplementedError("roadmap 4.5")


_DISK_ERRNOS = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
_DISK_WINERRORS = {39, 112}  # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL


def map_engine_error(exc: BaseException) -> AppError:
    """Translate an engine, network or disk exception into a typed AppError (roadmap 2.1)."""
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, CookiesExpiredException):
        return AuthExpired("Your Coursera session has expired.")
    if isinstance(exc, (NotFoundExcepton, CourseNotExistExcepton, SpecNotExistExcepton)):
        return CourseNotFound(f"Course not found: {getattr(exc, 'slug', '')}".strip())
    if isinstance(exc, BadResponseException):
        return BadResponse("Coursera returned an unexpected reply.")
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        if exc.response.status_code == 429:
            return RateLimited("Coursera is rate limiting requests.")
        if exc.response.status_code in (401, 403):
            return AuthExpired("Coursera rejected the session.")
        return NetworkError(f"Coursera returned HTTP {exc.response.status_code}.")
    if isinstance(exc, requests.exceptions.JSONDecodeError):
        return BadResponse("Coursera returned a reply that is not valid JSON.")
    if isinstance(exc, requests.RequestException):
        return NetworkError(f"Network problem while talking to Coursera ({type(exc).__name__}).")
    if isinstance(exc, (ConnectionError, TimeoutError, socket.gaierror)):
        return NetworkError(f"Network problem while talking to Coursera ({type(exc).__name__}).")
    if isinstance(exc, OSError):
        # Fixed messages only: str(exc) can carry local paths.
        if exc.errno in _DISK_ERRNOS or getattr(exc, "winerror", None) in _DISK_WINERRORS:
            return DiskError("The download disk is full.")
        if isinstance(exc, PermissionError):
            return StorageError("Permission was denied while writing files.")
        if exc.errno == errno.ENAMETOOLONG:
            return PathTooLong("A file path is too long for this system.")
        return StorageError(f"A file or folder could not be written ({type(exc).__name__}).")
    return EngineError(f"The download engine failed ({type(exc).__name__}).")


# The engine's loader (MozillaCookieJar.load with defaults) drops an expiry of 0 as expired and
# a blank one as discardable, so a session cookie is given this long in the temporary file only.
_SESSION_COOKIE_SECONDS = 24 * 60 * 60


def _netscape_line(cookie: dict) -> str | None:
    c = clean_cookie(cookie)
    if c is None:
        return None
    return "\t".join(
        [
            c["domain"],
            "TRUE" if c["domain"].startswith(".") else "FALSE",
            c["path"],
            "TRUE" if c["secure"] else "FALSE",
            str(c["expires"] or int(time.time()) + _SESSION_COOKIE_SECONDS),
            c["name"],
            c["value"],
        ]
    )


COOKIE_TMP_DIR: str | None = None  # None: tmpstore.default_dir(), resolved at each use


def write_cookie_file(cookies: Iterable[dict], tmp_dir: str | None = None) -> str:
    """Write the engine's Netscape cookie file to private temporary storage (roadmap 3.3).

    All valid coursera.org cookies are kept: the full browser set was added on purpose
    (commit 4207d8d). Trying CAUTH only needs a live check (M8), see the M2 report.
    Release the file with ``remove_cookie_file``.
    """
    lines = [line for c in cookies if (line := _netscape_line(c))]
    if not lines:
        raise AuthExpired("No Coursera cookies are available. Connect first.")
    text = "# Netscape HTTP Cookie File\n" + "\n".join(lines) + "\n"
    return tmpstore.create(text, tmp_dir or COOKIE_TMP_DIR or tmpstore.default_dir())


def remove_cookie_file(path: str) -> None:
    tmpstore.remove(path)


def sweep_cookie_files(tmp_dir: str | None = None) -> int:
    """Delete stale cookie files (never another running instance's). Returns how many."""
    if tmp_dir:
        dirs = {tmp_dir}
    else:
        dirs = {tmpstore.LEGACY_DIR}  # only ever deleted from; older versions wrote here
        with contextlib.suppress(StorageError):  # no private folder: nothing of ours is there
            dirs.add(COOKIE_TMP_DIR or tmpstore.default_dir())
    return sum(tmpstore.sweep(d) for d in dirs)


def _call_crawl(cookie_file: str, slug: str, output_dir: str):
    # dl_coursera 1.0.1 has crawl(cookies, slug, outdir); newer sources add a 4th flag.
    n = len(inspect.signature(crawl).parameters)
    if n == 3:
        return crawl(cookie_file, slug, output_dir)
    if n >= 4:
        return crawl(cookie_file, slug, output_dir, False)
    raise EngineError(f"Unsupported dl_coursera crawl() signature: {inspect.signature(crawl)}")


def _to_task(raw: dict, output_dir: str, seen: set[str]) -> Task:
    """Re-root the engine's filename under output_dir with every segment sanitized (roadmap 4.2)."""
    out = os.path.abspath(output_dir)
    fn = os.path.abspath(raw["filename"])
    try:
        rel = os.path.relpath(fn, out)
    except ValueError:  # another drive on Windows: keep only the file name
        rel = os.path.basename(fn)
    path = safe_file_path(out, list(Path(rel).parts), seen)
    return Task(url=raw["url"], path=path, kind=classify(path))


def crawl_and_gather(
    *,
    cookies: Sequence[dict],
    slug: str,
    output_dir: str,
    refresh: bool = False,
    tmp_dir: str | None = None,
) -> list[Task]:
    """Validate slug, write the cookie file, crawl, gather, delete the cookie file in finally.

    ``refresh`` is accepted for the API; cache refresh is roadmap 4.4 (task 17).
    Every failure leaves as a typed AppError.
    """
    cookie_file = None
    try:
        course_dir = safe_course_dir(output_dir, slug)
        check_course_path(course_dir)
        cookie_file = write_cookie_file(cookies, tmp_dir)
        # dl_coursera writes <outdir>/<slug>/.cache/crawl.pkl but does not create the folder.
        os.makedirs(os.path.join(course_dir, ".cache"), exist_ok=True)
        course = _call_crawl(cookie_file, slug, output_dir)
        seen: set[str] = set()
        return [_to_task(raw, output_dir, seen) for raw in gather_dl_tasks(output_dir, course)]
    except Exception as exc:  # noqa: BLE001 - every exception leaves typed
        raise map_engine_error(exc) from exc
    finally:
        if cookie_file:
            remove_cookie_file(cookie_file)
