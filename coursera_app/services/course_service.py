"""Course listing and structure refresh (roadmap 2.2, 4.4)."""

from __future__ import annotations

from coursera_app import cache
from coursera_app.security import safe_course_dir


def refresh_structure(slug: str, download_dir: str) -> None:
    """Discard cached crawl/gather data for one course."""
    cache.discard(str(safe_course_dir(download_dir, slug)))
