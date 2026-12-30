"""Course listing and structure refresh (roadmap 2.2, 4.4)."""

from __future__ import annotations

import os

from coursera_app import cache
from coursera_app.locks import course_lock
from coursera_app.security import safe_course_dir


def refresh_structure(slug: str, download_dir: str) -> None:
    """Discard cached crawl/gather data for one course."""
    course_dir = str(safe_course_dir(download_dir, slug))
    if os.path.isdir(course_dir):
        with course_lock(course_dir):
            cache.discard(course_dir)
