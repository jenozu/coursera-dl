"""Download jobs: submit, watch, cancel, pause, resume, retry (roadmap 5.3)."""

from __future__ import annotations

import contextlib
import json
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field

from coursera_app.api.deps import Body, Core, JobId, require_connection
from coursera_app.errors import CourseBusy, CourseNotFound
from coursera_app.jobs import JobError
from coursera_app.services import course_service

router = APIRouter(prefix="/downloads")

Kind = Literal["video", "subtitle", "pdf", "reading", "notebook", "other"]
FileId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Submit(Body):
    slug: str = Field(max_length=500)  # a slug or a course address
    types: list[Kind] = Field(min_length=1)
    items: list[FileId] | None = Field(default=None, max_length=20_000)
    refresh: bool = False  # read the course again first, to pick up new files


def job_view(job: dict, progress: dict) -> dict:
    """The public form of a job row."""
    entry = progress.get(job["id"], {"files": {}, "bytes_done": 0, "current": None})
    chosen = job["items_json"]
    return {
        **{k: job[k] for k in (
            "id", "slug", "title", "status", "paused", "waiting", "error_code", "error_msg",
            "created_at", "started_at", "finished_at",
        )},
        "types": json.loads(job["types_json"]),
        "selected": None if chosen is None else len(json.loads(chosen)),
        "files": entry["files"],
        "total_files": sum(entry["files"].values()),
        "bytes_done": entry["bytes_done"],
        "current": entry["current"],
    }


def job_views(core) -> list[dict]:
    progress = core.manager.progress()
    return [job_view(j, progress) for j in core.manager.jobs()]


def _job(core, job_id: int) -> dict:
    job = core.manager.job(job_id)
    if job is None:
        raise CourseNotFound("There is no such download.", hint="Refresh the page.")
    return job


@router.get("")
def list_downloads(core: Core) -> dict:
    return {"jobs": job_views(core)}


@router.get("/{job_id}")
def show(job_id: JobId, core: Core) -> dict:
    job = _job(core, job_id)
    items = [
        {k: i[k] for k in (
            "rel_path", "kind", "status", "bytes_done", "bytes_total", "error_code"
        )}
        for i in core.manager.items(job_id)
    ]
    events = [
        {k: e[k] for k in ("ts", "level", "message")} for e in core.manager.events(job_id)
    ]
    return {"job": job_view(job, core.manager.progress()), "items": items, "events": events}


@router.post("", status_code=201)
def submit(body: Submit, core: Core) -> dict:
    require_connection(core)
    slug = course_service.parse_slug(body.slug)
    if body.refresh:
        # A course being downloaded right now is read by that job; nothing to discard.
        with contextlib.suppress(CourseBusy):
            course_service.refresh_structure(slug, core.manager.download_dir)
    job_id = core.manager.submit(slug, body.types, body.items, core.courses.name(slug))
    return {"id": job_id}


def _act(core, job_id: int, action, refused: str) -> dict:
    _job(core, job_id)
    if not action(job_id):
        raise JobError(refused)
    return {"job": job_view(_job(core, job_id), core.manager.progress())}


@router.post("/{job_id}/cancel")
def cancel(job_id: JobId, core: Core) -> dict:
    return _act(core, job_id, core.manager.cancel, "This download has already finished.")


@router.post("/{job_id}/pause")
def pause(job_id: JobId, core: Core) -> dict:
    return _act(core, job_id, core.manager.pause, "Only a waiting or running download can pause.")


@router.post("/{job_id}/resume")
def resume(job_id: JobId, core: Core) -> dict:
    require_connection(core)
    return _act(core, job_id, core.manager.resume_job, "This download is not paused.")


@router.post("/{job_id}/retry", status_code=201)
def retry(job_id: JobId, core: Core) -> dict:
    require_connection(core)
    _job(core, job_id)
    return {"id": core.manager.retry_failed(job_id)}


@router.delete("/{job_id}")
def remove(job_id: JobId, core: Core) -> dict:
    """Forget a finished download. The files stay."""
    _job(core, job_id)
    if not core.manager.remove(job_id):
        raise JobError("Cancel this download before removing it.")
    return {"removed": job_id}
