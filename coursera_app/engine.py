"""dl_coursera adapter: crawl + gather + classify (roadmap 2.1, 4.4, 4.5).

Only this module may import ``dl_coursera_run``. Replaces ``download_engine.py``
(kept until M7). Do NOT call the engine's ``download()``: it reads a hidden
failed-list file that overrides the selection (audit C-1).
"""

from __future__ import annotations

import contextlib
import errno
import inspect
import logging
import os
import shutil
import socket
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import dl_coursera_run
import requests
from dl_coursera import define
from dl_coursera.define import (
    BadResponseException,
    CookiesExpiredException,
    CourseNotExistExcepton,
    NotFoundExcepton,
    SpecNotExistExcepton,
)
from dl_coursera_run import crawl, gather_dl_tasks

from coursera_app import cache, netguard, tmpstore
from coursera_app.downloader import is_inside, url_id
from coursera_app.errors import (
    AppError,
    AuthExpired,
    BadResponse,
    Cancelled,
    CourseAccessDenied,
    CourseNotFound,
    DiskError,
    EngineError,
    NetworkError,
    PathTooLong,
    RateLimited,
    StorageError,
)
from coursera_app.locks import course_lock
from coursera_app.logging_setup import install_redaction
from coursera_app.security import (
    check_course_path,
    clean_cookie,
    safe_course_dir,
    safe_file_path,
    sanitize_segment,
)
from coursera_app.services import auth_service

log = logging.getLogger(__name__)

# connect, read: dl_coursera sets none of its own
REQUEST_TIMEOUT = (netguard.CONNECT_TIMEOUT, 30)
# Wall-clock limit for one course's whole crawl, however slowly bytes arrive (settings:
# crawl_timeout_minutes).
CRAWL_TIMEOUT = 15 * 60.0
_crawl_context = threading.local()


class _EngineSession(requests.Session):
    """The session dl_coursera crawls with: it always times out and stops once cancelled.

    Before crawling, dl_coursera tests the sign-in against a fixed course that the user may not
    be enrolled in (roadmap 3.2). Once it has looked up what is being downloaded, that test is
    pointed at this course, or at a course of this specialization, instead. It makes the test
    with the first session of a crawl; later sessions are left alone, because a specialization
    may really contain that fixed course.

    Its worker threads share it, so the cancel event, the course and the cookies are taken from
    the thread that creates it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.cancel = getattr(_crawl_context, "cancel", None)
        self.guard = getattr(_crawl_context, "guard", None)
        if self.guard is not None:
            self.guard.mount(self)
        # Only the first session of a crawl runs the sign-in test.
        probing = getattr(_crawl_context, "probe_pending", False)
        _crawl_context.probe_pending = False
        self.slug = getattr(_crawl_context, "slug", None) if probing else None
        self.signed_in_with = getattr(_crawl_context, "cookies", ())
        self.probe_slug = None

    def request(self, method, url, **kwargs):
        if self.cancel is not None and self.cancel.is_set():
            raise requests.ConnectionError("cancelled")
        if self.guard is not None and self.guard.reason:
            raise requests.ConnectionError(self.guard.reason)
        if self.slug:
            if url == define.URL_COURSE_1(self.slug):
                self.probe_slug = self.slug
            elif self.probe_slug and url == define.URL_COURSE_1(define.COURSE_0):
                url = define.URL_COURSE_1(self.probe_slug)
        kwargs.setdefault("timeout", REQUEST_TIMEOUT)
        response = super().request(method, url, **kwargs)
        if self.slug and url == define.URL_SPEC(self.slug):
            with netguard.cancel_scope(self.cancel):  # this may be an engine worker thread
                self.probe_slug = _specialization_course(response, self.signed_in_with)
        return response


def _specialization_course(response: requests.Response, cookies: Sequence[dict]) -> str | None:
    """A course of the specialization in ``response``, an enrolled one if there is one.

    None if the reply describes no specialization. A failed membership lookup raises, so that
    a course picked by guess is never reported as refused.
    """
    try:
        slugs = [str(c["slug"]) for c in response.json()["linked"]["courses.v1"]]
    except (ValueError, KeyError, TypeError):
        return None
    if not slugs:
        return None
    try:
        enrolled = set(auth_service.fetch_course_slugs(cookies, url=auth_service.MEMBERSHIPS_URL))
    except BadResponse:
        enrolled = set()  # HTTP 200 with an unreadable list: nothing to choose by
    return next((s for s in slugs if s in enrolled), slugs[0])


class _EngineRequests:
    """``requests`` as dl_coursera_run sees it: only Session differs, and only there."""

    Session = _EngineSession

    def __getattr__(self, name: str):
        return getattr(requests, name)


dl_coursera_run.requests = _EngineRequests()


@dataclass(frozen=True)
class Task:
    url: str  # "" when it came from the cache and was not safe to store
    path: str  # absolute, already sanitized, inside the course directory
    kind: str  # video | subtitle | pdf | reading | notebook | other
    url_id: str = ""  # secret-free identifier of the object behind url


# Content classification (roadmap 4.5): by the file name's last extension, case-insensitive.
# Anything not listed, including a name with no extension, is "other" (archives, slides,
# spreadsheets, data, code, images). The generated reading pages and the style and script files
# they need are all "reading". The engine does not gather notebook items; "notebook" applies to
# attached files only.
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
    """Map a filename to a content kind using the table above."""
    return KINDS.get(Path(filename).suffix.lower(), "other")


def select(tasks: Sequence[Task], types: Sequence[str]) -> list[Task]:
    """The tasks whose kind was asked for, in their original order. No types, no tasks."""
    wanted = set(types)
    return [t for t in tasks if t.kind in wanted]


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


def _to_task(raw: dict, output_dir: str, seen: set[str], staging: str | None = None) -> Task:
    """Re-root the engine's filename under output_dir with every segment sanitized (roadmap 4.2)."""
    base = os.path.abspath(output_dir)
    fn = os.path.abspath(raw["filename"])
    if staging and is_inside(staging, fn):
        fn, base = os.path.realpath(fn), os.path.realpath(staging)
    try:
        rel = os.path.relpath(fn, base)
    except ValueError:  # another drive on Windows: keep only the file name
        rel = os.path.basename(fn)
    parts = list(Path(rel).parts)
    if parts and parts[-1].lower().endswith((".part", ".part.json", ".part.new")):
        parts[-1] += "_"  # reserved for partial downloads
    path = safe_file_path(os.path.abspath(output_dir), parts, seen)
    return Task(url=raw["url"], path=path, kind=classify(path), url_id=url_id(raw["url"]))


def _sanitize_structure(node, *, top: bool = True) -> None:
    """Remove path characters from server-supplied slugs and asset names before gathering."""
    if isinstance(node, dict):
        for key, value in node.items():
            named_asset = key == "name" and "url" in node
            if isinstance(value, str) and not top and (key == "slug" or named_asset):
                node[key] = sanitize_segment(value, 120)
            else:
                _sanitize_structure(value, top=False)
    elif isinstance(node, list):
        for item in node:
            _sanitize_structure(item, top=False)


def _rel(output_dir: str, path: str) -> str:
    return os.path.relpath(path, os.path.realpath(output_dir)).replace(os.sep, "/")


def _copy_pages(staging: str, slug: str, output_dir: str, seen: set[str]) -> list[str]:
    """Copy the reading files the engine generated into the course, under our path rules."""
    pages: list[str] = []
    for folder, dirs, files in os.walk(os.path.join(staging, slug)):
        dirs[:] = sorted(d for d in dirs if d != ".cache")
        for name in sorted(files):
            source = os.path.join(folder, name)
            rel = os.path.relpath(source, staging)
            target = safe_file_path(output_dir, list(Path(rel).parts), seen)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(source, target + ".part")
            os.replace(target + ".part", target)
            pages.append(_rel(output_dir, target))
    return pages


class _PartialCrawl(logging.Handler):
    """dl_coursera gives up on a failed request and returns what it has; notice that."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.thread = threading.get_ident()
        self.seen = False

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread == self.thread and str(record.msg).startswith("#Failed:"):
            self.seen = True


def _from_cache(
    course_dir: Path, output_dir: str, max_age: float, reading: bool
) -> list[Task] | None:
    """Cached tasks, only if every one of them can be used without crawling again."""
    data = cache.load_structure(str(course_dir), max_age=max_age)
    if data is None or (reading and not data["reading"]):
        return None
    root = os.path.realpath(output_dir)
    manifest = cache.Manifest(str(course_dir))
    if reading and not all(os.path.isfile(os.path.join(root, p)) for p in data["pages"]):
        return None
    tasks = []
    for entry in data["tasks"]:
        path = os.path.join(root, *entry["rel"].split("/"))
        if not is_inside(str(course_dir), path):
            return None
        size = manifest.size(path, entry["id"])
        complete = os.path.isfile(path) and os.path.getsize(path) == size
        if entry["url"] is None and not complete:
            return None
        tasks.append(Task(entry["url"] or "", path, classify(path), entry["id"]))
    return tasks


def crawl_and_gather(
    *,
    cookies: Sequence[dict],
    slug: str,
    output_dir: str,
    refresh: bool = False,
    tmp_dir: str | None = None,
    reading: bool = True,
    max_age: float = cache.MAX_AGE_SECONDS,
    on_partial: Callable[[], None] | None = None,
    cancel: threading.Event | None = None,
    timeout: float | None = None,
) -> list[Task]:
    """Return the download tasks for a course and, if ``reading``, write its reading pages.

    A fresh enough JSON cache is used unless ``refresh``. Otherwise the engine crawls into a new
    private folder, so it never loads a pickle from the download folder, and what it writes there
    is copied out through our path rules. Temporary files are deleted in every outcome. Every
    failure leaves as a typed AppError. ``on_partial`` is called if the engine gave up on part
    of the course, so the returned list is incomplete. The course is locked while this runs, and
    ``cancel`` aborts the crawl, including a request in flight; so does ``timeout`` seconds
    of wall-clock time (default ``CRAWL_TIMEOUT``), which raises a retryable NetworkError.
    """
    install_redaction()  # dl_coursera logs whole asset records, signed URLs included
    try:
        course_dir = safe_course_dir(output_dir, slug)
        check_course_path(course_dir)
        with course_lock(str(course_dir), cancel):
            return _gather_locked(
                cookies, slug, output_dir, course_dir, refresh, tmp_dir, reading, max_age,
                on_partial, cancel, CRAWL_TIMEOUT if timeout is None else timeout,
            )
    except Exception as exc:  # noqa: BLE001 - every exception leaves typed
        raise map_engine_error(exc) from exc


def _gather_locked(
    cookies, slug, output_dir, course_dir, refresh, tmp_dir, reading, max_age, on_partial,
    cancel, timeout,
) -> list[Task]:
    cookie_file = None
    try:
        if not any(_netscape_line(c) for c in cookies):
            raise AuthExpired("No Coursera cookies are available. Connect first.")
        os.makedirs(os.path.join(course_dir, ".cache"), exist_ok=True)
        cache.remove_legacy(str(course_dir))
        if not refresh:
            cached = _from_cache(course_dir, output_dir, max_age, reading)
            if cached is not None:
                return cached
        cache.discard(str(course_dir))
        cookie_file = write_cookie_file(cookies, tmp_dir)
        with tmpstore.staging(os.path.dirname(cookie_file)) as staging:
            # dl_coursera writes <outdir>/<slug>/.cache/crawl.pkl but does not create the folder.
            os.makedirs(os.path.join(staging, slug, ".cache"))
            watch = _PartialCrawl()
            logging.getLogger().addHandler(watch)
            _crawl_context.cancel, _crawl_context.slug = cancel, slug
            _crawl_context.cookies, _crawl_context.probe_pending = cookies, True
            guard = netguard.Guard(cancel, timeout)
            _crawl_context.guard = guard
            try:
                with guard:
                    course = _call_crawl(cookie_file, slug, staging)
            except Exception as exc:
                # Our own check decides whether the sign-in expired (roadmap 3.2). A refusal
                # while it is valid is about this course, not the session, and a check that
                # could not be made says nothing about the sign-in either.
                refused = isinstance(map_engine_error(exc), AuthExpired)
                cancelled = cancel is not None and cancel.is_set()
                if refused and not cancelled:
                    checked = auth_service.check_cookies(cookies)
                    if checked == "valid":
                        raise CourseAccessDenied(
                            "Coursera refused access to this course, "
                            "although your sign-in is valid."
                        ) from exc
                    if checked == "network_error":
                        raise NetworkError(
                            "Coursera refused a request and your sign-in could not be checked."
                        ) from exc
                raise
            finally:
                _crawl_context.cancel = _crawl_context.slug = _crawl_context.guard = None
                _crawl_context.cookies, _crawl_context.probe_pending = (), False
                logging.getLogger().removeHandler(watch)
                if cancel is not None and cancel.is_set():
                    raise Cancelled("The crawl was cancelled.")
                if guard.reason == "deadline":
                    raise NetworkError("Reading the course took too long and was stopped.")
            _sanitize_structure(course)
            seen: set[str] = set()
            tasks = [
                _to_task(raw, output_dir, seen, staging)
                for raw in gather_dl_tasks(staging, course)
            ]
            pages = _copy_pages(staging, slug, output_dir, seen) if reading else []
        if watch.seen:
            log.warning("Part of the course could not be read; its structure is not cached.")
            if on_partial:
                on_partial()
        else:
            records = [
                {"rel": _rel(output_dir, t.path), "url": cache.storable_url(t.url), "id": t.url_id}
                for t in tasks
            ]
            cache.save_structure(str(course_dir), reading=reading, pages=pages, tasks=records)
        return tasks
    finally:
        if cookie_file:
            remove_cookie_file(cookie_file)
