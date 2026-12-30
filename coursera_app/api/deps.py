"""Shared pieces of the routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Path, Request
from pydantic import BaseModel, ConfigDict

from coursera_app.errors import AuthExpired


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _core(request: Request):
    return request.app.state.core


Core = Annotated[object, Depends(_core)]  # coursera_app.main.AppState
JobId = Annotated[int, Path(ge=1, le=2**62)]


def require_connection(core) -> None:
    if not core.store.connected():
        raise AuthExpired("Connect to Coursera first.")
