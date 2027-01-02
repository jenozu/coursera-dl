"""In-memory session store and Coursera session checks (roadmap 2.2, 3.1, 3.3).

Replaces the legacy ``coursera-dl`` ``get_session``/``list_courses``. Cookies live only in
memory. ``list_courses`` is one GET to
https://api.coursera.org/api/memberships.v1?includes=courseId,courses.v1&q=me&showHidden=true&filter=current,preEnrolled
and reads ``linked["courses.v1"][*]["slug"]``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from urllib.parse import urlsplit

import requests

from coursera_app import netguard, security
from coursera_app.errors import AppError, AuthExpired, BadResponse, NetworkError, RateLimited

log = logging.getLogger(__name__)
signin_log = logging.getLogger("coursera_app.signin")

MEMBERSHIPS_URL = (
    "https://api.coursera.org/api/memberships.v1"
    "?includes=courseId,courses.v1&q=me&showHidden=true&filter=current,preEnrolled"
)
TIMEOUT = (netguard.CONNECT_TIMEOUT, 30)  # connect, read seconds
CHECK_DEADLINE = 45.0  # wall-clock limit for the whole memberships reply
# Tests and the demo, which talk to the loopback fake server, override these two; nothing else does.
_SCHEME = "https"
_MANUAL_DOMAIN = ".coursera.org"


class SessionStore:
    """Cookies for the connected account, held in process memory only (roadmap 3.3).

    Never written to disk except as the engine's short-lived cookie file; never in repr.
    """

    def __init__(self) -> None:
        self._cookies: list[dict] = []
        self.source: str = ""
        self.last_check: str | None = None  # 'valid' | 'expired' | 'network_error'
        self.detail: dict | None = None  # why the last check failed; no cookie values
        self._generation = 0  # which sign-in a check belongs to
        self._lock = threading.Lock()
        self._listeners: list[Callable[[], object]] = []

    def __repr__(self) -> str:
        return f"SessionStore(source={self.source!r}, cookies={len(self._cookies)})"

    def connect_from_browser(self, browser: str) -> str:
        """Read the browser's Coursera cookies and check them. Returns the check result."""
        from coursera_app.browser_auth import read_coursera_cookies_from_browser

        cookies = read_coursera_cookies_from_browser(browser)
        valid = [dict(c) for c in cookies if security.clean_cookie(c)]
        if not any(c["name"] == "CAUTH" and c.get("value") for c in valid):
            raise AuthExpired(f"No Coursera sign-in found in {browser}.")
        self._replace(valid, browser)
        return check_session(self)

    def connect_manual(self, cauth: str) -> str:
        """Use a pasted CAUTH value and check it. Returns the check result."""
        cauth = (cauth or "").strip()
        if not cauth:
            raise AuthExpired("A CAUTH value is required.")
        cookie = {"name": "CAUTH", "value": cauth, "domain": _MANUAL_DOMAIN, "path": "/",
                  "secure": _SCHEME == "https", "expires": 0}
        if not security.clean_cookie(cookie):
            raise AuthExpired("That CAUTH value contains characters a cookie cannot hold.")
        signin_log.info("Using a pasted CAUTH value.")
        self._replace([cookie], "manual")
        return check_session(self)

    def disconnect(self) -> None:
        self._replace([], "")

    def connected(self) -> bool:
        return bool(self._cookies)

    def cookies(self) -> list[dict]:
        """Copies, for the engine and the memberships call only. Never return these from the API."""
        return [dict(c) for c in self._cookies]

    def status(self) -> dict:
        """State for the header (roadmap 3.5). Holds no cookie value.

        ``state`` is 'not_connected', 'connected' or 'expired'. ``last_check`` tells whether a
        connected sign-in has been verified: it may be None or 'network_error'.
        """
        with self._lock:
            if not self._cookies:
                state = "not_connected"
            else:
                state = "expired" if self.last_check == "expired" else "connected"
            return {"state": state, "source": self.source, "last_check": self.last_check}

    def on_valid(self, callback: Callable[[], object]) -> None:
        """Call ``callback`` when a check first finds the current sign-in valid."""
        self._listeners.append(callback)

    def generation(self) -> int:
        """Changes with every connect and disconnect."""
        return self._generation

    def mark_expired(self, generation: int) -> None:
        """Coursera refused this sign-in somewhere other than in a check."""
        with self._lock:
            if self._cookies and generation == self._generation:
                self.last_check = "expired"

    def _replace(self, cookies: list[dict], source: str) -> None:
        with self._lock:
            self._generation += 1
            self._cookies, self.source, self.last_check = cookies, source, None
            self.detail = None

    def _snapshot(self) -> tuple[int, list[dict]]:
        with self._lock:
            return self._generation, self.cookies()

    def _record(self, result: str, generation: int) -> None:
        with self._lock:
            if generation != self._generation or not self._cookies:
                return  # reconnected or disconnected while the check was running
            previous, self.last_check = self.last_check, result
        if result == "valid" and previous != "valid":
            for callback in self._listeners:
                try:
                    callback()
                except Exception as exc:  # noqa: BLE001 - a listener must not undo a sign-in
                    log.error("A reconnect action failed (%s).", type(exc).__name__)
                    with self._lock:
                        if generation == self._generation and self.last_check == "valid":
                            self.last_check = None  # so that the next valid check tries again


def check_cookies(
    cookies: Sequence[dict],
    *,
    url: str | None = None,
    on_error: Callable[[AppError], object] | None = None,
) -> str:
    """One authenticated request: 'valid', 'expired' or 'network_error' (roadmap 3.1).

    Network failures are never 'expired'. Rate limiting and server errors say nothing about
    the sign-in, so they are 'network_error' too.
    """
    try:
        fetch_course_slugs(cookies, url=url or MEMBERSHIPS_URL)
    except BadResponse:
        signin_log.info("Sign-in check: accepted, but the course list was unreadable.")
        return "valid"  # HTTP 200: the sign-in was accepted, only the course list is unreadable
    except AppError as exc:
        result = "expired" if isinstance(exc, AuthExpired) else "network_error"
        signin_log.warning("Sign-in check: %s. %s", result, exc.message)
        if on_error:
            on_error(exc)
        return result
    signin_log.info("Sign-in check: valid.")
    return "valid"


def check_session(store: SessionStore, *, url: str | None = None) -> str:
    """Check the store's sign-in now and remember the result."""
    generation, cookies = store._snapshot()
    errors: list[AppError] = []
    result = check_cookies(cookies, url=url, on_error=errors.append)
    if generation == store.generation():
        store.detail = (
            {"message": errors[0].message, "hint": errors[0].hint} if errors else None
        )
    if not netguard.cancelled():  # an aborted check says nothing
        store._record(result, generation)
    return result


def _connection_hint(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.SSLError):
        return ("The secure connection could not be verified. Antivirus HTTPS scanning or a "
                "proxy can cause this; also check the computer's date and time.")
    if isinstance(exc, requests.exceptions.ProxyError):
        return "Check the Windows proxy settings and any HTTPS_PROXY variable."
    return NetworkError.hint


def fetch_courses(
    cookies: Sequence[dict], *, url: str = MEMBERSHIPS_URL, timeout=TIMEOUT
) -> list[dict]:
    """One memberships request: ``[{"slug", "name"}]`` of enrolled courses, or a typed AppError.

    Cookies keep their domain, path and secure scope, and redirects are not followed.
    """
    jar = security.cookie_jar(cookies)
    if not any(c.name == "CAUTH" and c.value for c in jar):
        raise AuthExpired("No usable CAUTH cookie is available. Connect first.")
    target = urlsplit(url)
    if target.scheme != _SCHEME or not security.is_allowed_domain(target.hostname or ""):
        raise NetworkError("Refusing to send Coursera cookies to an unexpected address.")
    try:
        with (
            netguard.Guard(netguard.current_cancel(), CHECK_DEADLINE) as guard,
            guard.session() as session,
        ):
            resp = session.get(
                url, cookies=jar, timeout=timeout, allow_redirects=False
            )
    except (requests.RequestException, OSError) as exc:
        raise NetworkError(
            f"Could not reach Coursera ({type(exc).__name__}).",
            hint=_connection_hint(exc),
        ) from exc
    if guard.reason:  # the reply may be cut short
        raise NetworkError("Coursera took too long to reply.")
    if resp.status_code == 401:
        raise AuthExpired(
            "Coursera rejected the session (HTTP 401).",
            hint="Sign out of coursera.org, sign in again, then reconnect.",
        )
    if resp.status_code == 403:
        raise AuthExpired(
            "Coursera rejected the session (HTTP 403).",
            hint="Sign in at coursera.org again. If the site works in your browser but this "
            "keeps happening, Coursera is refusing requests from this app.",
        )
    if resp.status_code == 429:
        raise RateLimited("Coursera is rate limiting requests.")
    if resp.status_code != 200:
        raise NetworkError(f"Coursera returned HTTP {resp.status_code}.")
    try:
        data = resp.json()
        courses = [
            {"slug": str(c["slug"]), "name": str(c.get("name") or c["slug"])}
            for c in data["linked"]["courses.v1"]
        ]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise BadResponse("Coursera's course list reply had an unexpected shape.") from exc
    return courses


def fetch_course_slugs(
    cookies: Sequence[dict], *, url: str = MEMBERSHIPS_URL, timeout=TIMEOUT
) -> list[str]:
    return [c["slug"] for c in fetch_courses(cookies, url=url, timeout=timeout)]


def list_courses(store: SessionStore, *, url: str = MEMBERSHIPS_URL) -> list[str]:
    return fetch_course_slugs(store.cookies(), url=url)
