"""Downloaded courses on disk (roadmap 6.1, 6.3)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import Field

from coursera_app.api.deps import Body, Core
from coursera_app.services import library_service

router = APIRouter(prefix="/library")


class OpenFolder(Body):
    slug: str | None = Field(default=None, max_length=128)  # None: the download folder itself


@router.get("")
def library(core: Core) -> dict:
    folder = core.manager.download_dir
    return {
        "folder": folder,
        "disk": library_service.disk_space(folder),
        "courses": library_service.list_library(folder),
    }


@router.post("/open")
def open_folder(body: OpenFolder, core: Core) -> dict:
    library_service.open_folder(core.manager.download_dir, body.slug)
    return {"opened": True}


@router.get("/{slug}")
def course(slug: str, core: Core) -> dict:
    return {"slug": slug, "files": library_service.course_files(core.manager.download_dir, slug)}
