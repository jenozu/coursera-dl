"""Download folder, default content types and the course reading limit (roadmap 5.3)."""

from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from coursera_app.api.deps import Body, Core
from coursera_app.errors import SettingsError
from coursera_app.jobs import JobError
from coursera_app.services import library_service
from coursera_app.settings import ENV_DOWNLOAD_DIR, load_settings, save_settings

router = APIRouter(prefix="/settings")

Kind = Literal["video", "subtitle", "pdf", "reading", "notebook", "other"]


class Update(Body):
    download_dir: str | None = Field(default=None, max_length=1000)
    default_types: list[Kind] | None = None
    crawl_timeout_minutes: int | None = Field(default=None, ge=1, le=240)


def _view(core) -> dict:
    current = load_settings(core.settings_path)
    folder = core.manager.download_dir
    return {
        "download_dir": folder,
        "download_dir_locked": bool((os.environ.get(ENV_DOWNLOAD_DIR) or "").strip()),
        "default_types": current.default_types,
        "crawl_timeout_minutes": current.crawl_timeout_minutes,
        "disk": library_service.disk_space(folder),
    }


@router.get("")
def read(core: Core) -> dict:
    return _view(core)


@router.put("")
def write(body: Update, core: Core) -> dict:
    stored = load_settings(core.settings_path, env={})  # never write the override to the file
    folder = None
    if body.download_dir is not None:
        folder = os.path.expanduser(body.download_dir.strip().strip('"'))
        if os.path.abspath(folder) != core.manager.download_dir:
            if (os.environ.get(ENV_DOWNLOAD_DIR) or "").strip():
                raise SettingsError(f"The folder is set by {ENV_DOWNLOAD_DIR}.")
            if not os.path.isabs(folder):
                raise SettingsError("Give the full path of the folder.")
            if core.manager.busy():
                raise JobError("Pause or cancel the running download before changing the folder.")
            stored.download_dir = folder
        else:
            folder = None
    if body.default_types is not None:
        stored.default_types = list(dict.fromkeys(body.default_types))
    if body.crawl_timeout_minutes is not None:
        stored.crawl_timeout_minutes = body.crawl_timeout_minutes
    save_settings(stored, core.settings_path)  # also checks that the folder is writable
    if folder is not None:
        core.manager.download_dir = os.path.abspath(folder)
    core.manager.crawl_timeout = stored.crawl_timeout_minutes * 60
    return _view(core)
