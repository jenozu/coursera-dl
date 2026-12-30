"""Enrolled courses and the files of one course (roadmap 5.2)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import Field

from coursera_app.api.deps import Body, Core, require_connection
from coursera_app.errors import AuthExpired, CourseBusy
from coursera_app.services import course_service

router = APIRouter(prefix="/courses")


class Materials(Body):
    slug: str = Field(max_length=500)  # a slug or a course address


@router.get("")
def courses(core: Core, refresh: bool = False) -> dict:
    require_connection(core)
    generation = core.store.generation()
    try:
        return {"courses": core.courses.get(refresh)}
    except AuthExpired:
        core.store.mark_expired(generation)
        raise


@router.post("/materials")
def materials(body: Materials, core: Core) -> dict:
    """Read one course's structure so that files can be chosen. Downloads nothing."""
    require_connection(core)
    slug = course_service.parse_slug(body.slug)
    if not core.listing.acquire(blocking=False):
        raise CourseBusy("Another course is being read. Wait for it to finish.")
    generation = core.store.generation()
    try:
        return course_service.list_materials(
            cookies=core.store.cookies(),
            slug=slug,
            download_dir=core.manager.download_dir,
            cancel=core.stopping,
            timeout=core.manager.crawl_timeout,
        )
    except AuthExpired:
        core.store.mark_expired(generation)
        raise
    finally:
        core.listing.release()
