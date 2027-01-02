"""Sign-in status, connect and disconnect (roadmap 5.2). No response holds a cookie value."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import Field, SecretStr, model_validator

from coursera_app.api.deps import Body, Core
from coursera_app.errors import BrowserCookies
from coursera_app.services import auth_service

router = APIRouter(prefix="/auth")


class Connect(Body):
    browser: Literal["firefox", "edge", "brave"] | None = None
    cauth: SecretStr | None = Field(default=None, max_length=8192)

    @model_validator(mode="after")
    def one_source(self):
        if (self.browser is None) == (self.cauth is None):
            raise ValueError("give either a browser or a CAUTH value")
        return self


def status_of(core) -> dict:
    paused = sum(1 for j in core.manager.jobs() if j["paused"] == "auth")
    return {**core.store.status(), "paused_jobs": paused}


@router.get("/status")
def status(core: Core) -> dict:
    return status_of(core)


@router.post("/connect")
def connect(body: Connect, core: Core) -> dict:
    if body.cauth is not None:
        result = core.store.connect_manual(body.cauth.get_secret_value())
    else:
        # Imported here: it needs rookiepy, which only this action uses.
        from coursera_app.browser_auth import BrowserCookieError

        try:
            result = core.store.connect_from_browser(body.browser)
        except BrowserCookieError as exc:
            raise BrowserCookies(exc.message, hint=exc.hint or None) from exc
    return {**status_of(core), "result": result, "detail": core.store.detail}


@router.post("/check")
def check(core: Core) -> dict:
    """Check the sign-in now; a good answer resumes jobs that were paused for it."""
    result = auth_service.check_session(core.store) if core.store.connected() else None
    return {**status_of(core), "result": result, "detail": core.store.detail}


@router.post("/disconnect")
def disconnect(core: Core) -> dict:
    core.store.disconnect()
    return status_of(core)
