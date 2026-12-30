"""Live progress as Server-Sent Events: a snapshot, then what changed (roadmap 5.3).

The page reads the stream with ``fetch``, so the token travels in a header, never in the URL.
"""

from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from coursera_app.api.auth import status_of
from coursera_app.api.deps import Core
from coursera_app.api.downloads import job_views

router = APIRouter()

INTERVAL = 0.5
HEARTBEAT = 15.0


def _message(name: str, data) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


class _Changes:
    """What this client has been told, so that only differences are sent."""

    def __init__(self, core) -> None:
        self.core = core
        self.jobs: dict[int, dict] = {}
        self.auth: dict | None = None
        self.last_event = 0

    def read(self) -> list[tuple[str, object]]:
        first = self.auth is None
        out: list[tuple[str, object]] = []
        jobs = {j["id"]: j for j in job_views(self.core)}
        auth = status_of(self.core)
        events = self.core.manager.recent_events(self.last_event)
        if events:
            self.last_event = events[-1]["id"]
        if first:
            out.append(("snapshot", {"jobs": list(jobs.values()), "auth": auth}))
        else:
            out += [("job.updated", j) for i, j in jobs.items() if self.jobs.get(i) != j]
            out += [("job.removed", {"id": i}) for i in self.jobs if i not in jobs]
            if auth != self.auth:
                out.append(("auth.changed", auth))
            out += [("log", e) for e in events]
        self.jobs, self.auth = jobs, auth
        return out


@router.get("/events")
async def events(request: Request, core: Core) -> StreamingResponse:
    async def stream():
        changes = _Changes(core)
        quiet_since = time.monotonic()
        while not core.stopping.is_set() and not await request.is_disconnected():
            messages = await run_in_threadpool(changes.read)
            for name, data in messages:
                yield _message(name, data)
            if messages:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since >= HEARTBEAT:
                yield ": still here\n\n"
                quiet_since = time.monotonic()
            await asyncio.sleep(INTERVAL)

    return StreamingResponse(stream(), media_type="text/event-stream")
