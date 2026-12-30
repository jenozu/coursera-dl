"""The recent activity log."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query

from coursera_app.api.deps import Core

router = APIRouter(prefix="/logs")


@router.get("")
def logs(
    core: Core,
    level: Literal["info", "error"] | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict:
    events = core.manager.recent_events(limit=5000)
    if level:
        events = [e for e in events if e["level"] == level]
    return {"events": events[-limit:]}
