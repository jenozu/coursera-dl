"""FastAPI application factory and request security (roadmap 5.1).

Every request must carry an allowed ``Host`` (DNS-rebinding defence) and, if it names an
``Origin``, our own. Every ``/api`` request needs the per-launch token. There is no CORS, and
the interactive API docs are off because they load scripts from a CDN.
"""

from __future__ import annotations

import contextlib
import hmac
import logging
import mimetypes
import os
import threading
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from coursera_app import security
from coursera_app.api import auth, courses, downloads, events, library, logs, settings
from coursera_app.errors import AppError
from coursera_app.jobs import JobError, JobManager
from coursera_app.services.auth_service import SessionStore
from coursera_app.services.course_service import CourseList
from coursera_app.settings import load_settings

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).with_name("web")
MAX_BODY = 2_000_000  # a selection of thousands of files fits comfortably
_HEADERS = [
    (b"content-security-policy",
     b"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]


# Windows takes these from the registry, where .js is often "text/plain", which nosniff blocks.
for _type, _ext in (("text/javascript", ".js"), ("text/css", ".css"), ("image/svg+xml", ".svg")):
    mimetypes.add_type(_type, _ext)


def error_body(code: str, message: str, hint: str = "") -> dict:
    return {"error": {"code": code, "message": message, "hint": hint}}


class LocalOnly:
    """Plain ASGI middleware, so that the event stream is not buffered."""

    def __init__(self, app, *, token: str, port: int) -> None:
        self.app, self.port = app, port
        self._bearer = f"Bearer {token}".encode()
        self._origins = {f"http://127.0.0.1:{port}".encode(), f"http://localhost:{port}".encode()}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})

        async def secured(message):
            if message["type"] == "http.response.start":
                names = {name for name, _ in _HEADERS}
                kept = [h for h in message.get("headers", []) if h[0].lower() not in names]
                message = {**message, "headers": kept + _HEADERS}
            await send(message)

        refusal = self._refusal(scope)
        if refusal:
            status, code, text = refusal
            response = JSONResponse(error_body(code, text), status_code=status)
            return await response(scope, receive, secured)
        return await self.app(scope, receive, secured)

    def _refusal(self, scope) -> tuple[int, str, str] | None:
        headers: dict[bytes, list[bytes]] = {}
        for name, value in scope["headers"]:
            headers.setdefault(name.lower(), []).append(value)
        hosts = headers.get(b"host", [])
        if len(hosts) != 1 or not security.is_allowed_host(hosts[0].decode("latin-1"), self.port):
            return 400, "bad_host", "This address is not allowed."
        if any(origin not in self._origins for origin in headers.get(b"origin", [])):
            return 403, "bad_origin", "Requests from other sites are not allowed."
        path = scope["path"]
        if path != "/api" and not path.startswith("/api/"):
            return None
        given = headers.get(b"authorization", [b""])[0]
        if not hmac.compare_digest(given, self._bearer):
            return 401, "bad_token", "Open the app from the link in its launcher window."
        if scope["method"] in ("POST", "PUT", "PATCH", "DELETE"):
            kind = headers.get(b"content-type", [b""])[0].split(b";")[0].strip().lower()
            if kind != b"application/json":
                return 415, "bad_content_type", "Send JSON."
            length = headers.get(b"content-length", [b""])[0]
            if b"transfer-encoding" in headers or (length and not length.isdigit()):
                return 411, "length_required", "State the length of the request."
            if length and int(length) > MAX_BODY:
                return 413, "too_large", "The request is too large."
        return None


class AppState:
    """What the routes share."""

    def __init__(self, data_dir: str, store: SessionStore | None, manager_options: dict) -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.settings_path = Path(self.data_dir) / "settings.json"
        self.store = store or SessionStore()
        self.courses = CourseList(self.store)
        self.stopping = threading.Event()  # also cancels a course listing in progress
        self.listing = threading.Lock()  # one course listing at a time
        current = load_settings(self.settings_path)
        self.manager = JobManager.for_session(
            self.store,
            os.path.join(self.data_dir, "app.db"),
            download_dir=os.path.abspath(os.path.expanduser(current.download_dir)),
            crawl_timeout=current.crawl_timeout_minutes * 60,
            **manager_options,
        )


def _install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return JSONResponse(exc.to_dict(), status_code=exc.status)

    @app.exception_handler(JobError)
    async def job_error(_: Request, exc: JobError):
        return JSONResponse(error_body("invalid_state", str(exc)), status_code=409)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError):
        # Never echo the input back: it may be a sign-in value.
        fields = sorted({str(e["loc"][-1]) for e in exc.errors() if e.get("loc")})
        return JSONResponse(
            error_body("invalid_request", "The request was not understood.", ", ".join(fields)),
            status_code=422,
        )

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return JSONResponse(error_body("not_found", str(exc.detail)), status_code=exc.status_code)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception):
        log.error("A request failed (%s).", type(exc).__name__)
        return JSONResponse(
            error_body("internal", "Something went wrong.", "See data/logs/app.log."),
            status_code=500,
        )


def create_app(
    *,
    token: str,
    port: int,
    data_dir: str = "data",
    store: SessionStore | None = None,
    **manager_options,
) -> FastAPI:
    """The app for one launch. The job worker runs for as long as the app does."""
    state = AppState(data_dir, store, manager_options)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        state.stopping.clear()
        state.manager.start()
        try:
            yield
        finally:
            state.stopping.set()
            state.manager.shutdown()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.core = state
    app.add_middleware(LocalOnly, token=token, port=port)
    _install_error_handlers(app)
    for module in (auth, courses, downloads, events, library, logs, settings):
        app.include_router(module.router, prefix="/api")
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
