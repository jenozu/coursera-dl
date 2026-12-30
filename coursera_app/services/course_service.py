"""Course listing, materials listing and structure refresh (roadmap 2.2, 4.4, 5.2)."""

from __future__ import annotations

import os
import re
import threading
from urllib.parse import urlsplit

from coursera_app import cache, engine
from coursera_app.errors import CourseBusy, InvalidSlug
from coursera_app.locks import course_lock
from coursera_app.security import (
    check_course_path,
    safe_course_dir,
    validate_slug,
)
from coursera_app.services import auth_service

_COURSE_PATH = re.compile(r"/(?:learn|specializations|projects)/([^/]+)(?:/.*)?")


def parse_slug(text: str) -> str:
    """A slug, or the slug in a pasted coursera.org course or specialization address."""
    text = str(text).strip()
    if text.lower().startswith(("https://", "http://")):
        parts = urlsplit(text)
        match = _COURSE_PATH.fullmatch(parts.path)
        host = (parts.hostname or "").lower()
        if not match or not (host == "coursera.org" or host.endswith(".coursera.org")):
            raise InvalidSlug("That is not a Coursera course address.")
        text = match[1]
    return validate_slug(text)


def refresh_structure(slug: str, download_dir: str) -> None:
    """Discard cached crawl/gather data for one course (CourseBusy if it is being downloaded)."""
    course_dir = str(safe_course_dir(download_dir, slug))
    if os.path.isdir(course_dir):
        with course_lock(course_dir, wait=False):
            cache.discard(course_dir)


class CourseList:
    """The enrolled courses, fetched once per sign-in."""

    def __init__(self, store: auth_service.SessionStore) -> None:
        self.store = store
        self._lock = threading.Lock()
        self._cached: tuple[int, list[dict]] | None = None

    def get(self, refresh: bool = False) -> list[dict]:
        with self._lock:
            generation = self.store.generation()
            if not refresh and self._cached and self._cached[0] == generation:
                return self._cached[1]
            courses = auth_service.fetch_courses(
                self.store.cookies(), url=auth_service.MEMBERSHIPS_URL
            )
            courses.sort(key=lambda c: c["name"].casefold())
            self._cached = (generation, courses)
            return courses

    def name(self, slug: str) -> str | None:
        """The course's title if it has been listed; no request is made."""
        cached = self._cached
        return next((c["name"] for c in cached[1] if c["slug"] == slug), None) if cached else None


def list_materials(
    *,
    cookies: list[dict],
    slug: str,
    download_dir: str,
    cancel: threading.Event,
    timeout: float | None = None,
) -> dict:
    """The files of one course, for choosing from. Downloads no file.

    ``{"slug", "partial", "files": [{"id", "path", "kind"}]}``; ``path`` is inside the course.
    """
    validate_slug(slug)
    course_dir = str(safe_course_dir(download_dir, slug))
    check_course_path(course_dir)
    partial = threading.Event()
    try:
        with course_lock(course_dir, cancel, wait=False):
            tasks = engine.crawl_and_gather(
                cookies=cookies,
                slug=slug,
                output_dir=download_dir,
                refresh=True,
                reading=False,  # reading pages are written by the download itself
                on_partial=partial.set,
                cancel=cancel,
                timeout=timeout,
            )
    except CourseBusy as exc:
        raise CourseBusy("This course is being downloaded right now.") from exc
    root = os.path.realpath(course_dir)
    files = [
        {
            "id": t.url_id,
            "path": os.path.relpath(t.path, root).replace(os.sep, "/"),
            "kind": t.kind,
        }
        for t in tasks
    ]
    return {"slug": slug, "partial": partial.is_set(), "files": files}
