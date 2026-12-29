"""In-memory session store and Coursera session checks (roadmap 2.2, 3.1, 3.3).

Replaces the legacy ``coursera-dl`` ``get_session``/``list_courses``. Cookies live only in
memory. ``list_courses`` is one GET to
https://api.coursera.org/api/memberships.v1?includes=courseId,courses.v1&q=me&showHidden=true&filter=current,preEnrolled
and reads ``linked["courses.v1"][*]["slug"]``.
"""

from __future__ import annotations

from collections.abc import Sequence

import requests

from coursera_app.errors import AuthExpired, BadResponse, NetworkError, RateLimited

MEMBERSHIPS_URL = (
    "https://api.coursera.org/api/memberships.v1"
    "?includes=courseId,courses.v1&q=me&showHidden=true&filter=current,preEnrolled"
)
TIMEOUT = (10, 30)  # connect, read seconds


class SessionStore:
    """Cookies for the connected account, held in process memory only (roadmap 3.3).

    Never written to disk except as the engine's short-lived cookie file; never in repr.
    """

    def __init__(self) -> None:
        self._cookies: list[dict] = []
        self.source: str = ""

    def __repr__(self) -> str:
        return f"SessionStore(source={self.source!r}, cookies={len(self._cookies)})"

    def connect_from_browser(self, browser: str) -> None:
        from coursera_app.browser_auth import read_coursera_cookies_from_browser

        cookies = read_coursera_cookies_from_browser(browser)
        if not any(c.get("name") == "CAUTH" and c.get("value") for c in cookies):
            raise AuthExpired(f"No Coursera sign-in found in {browser}.")
        self._cookies = [dict(c) for c in cookies]
        self.source = browser

    def connect_manual(self, cauth: str) -> None:
        cauth = (cauth or "").strip()
        if not cauth:
            raise AuthExpired("A CAUTH value is required.")
        self._cookies = [
            {"name": "CAUTH", "value": cauth, "domain": ".coursera.org", "path": "/",
             "secure": True, "expires": 0}
        ]
        self.source = "manual"

    def disconnect(self) -> None:
        self._cookies = []
        self.source = ""

    def connected(self) -> bool:
        return bool(self._cookies)

    def cookies(self) -> list[dict]:
        """Copies, for the engine and the memberships call only. Never return these from the API."""
        return [dict(c) for c in self._cookies]

    def status(self) -> dict:
        raise NotImplementedError("roadmap 3.5")


def check_session(store: SessionStore) -> str:
    """Return 'valid', 'expired' or 'network_error'. Network failures are never 'expired'."""
    raise NotImplementedError("roadmap 3.1")


def fetch_course_slugs(
    cookies: Sequence[dict], *, url: str = MEMBERSHIPS_URL, timeout=TIMEOUT
) -> list[str]:
    """One memberships request; returns enrolled course slugs or raises a typed AppError."""
    jar = {
        str(c["name"]): str(c.get("value") or "")
        for c in cookies
        if c.get("name") and "coursera.org" in str(c.get("domain") or ".coursera.org")
    }
    if not jar.get("CAUTH"):
        raise AuthExpired("No CAUTH cookie is available. Connect first.")
    try:
        resp = requests.get(url, cookies=jar, timeout=timeout)
    except requests.RequestException as exc:
        raise NetworkError(
            f"Could not reach Coursera ({type(exc).__name__})."
        ) from exc
    if resp.status_code in (401, 403):
        raise AuthExpired("Coursera rejected the session.")
    if resp.status_code == 429:
        raise RateLimited("Coursera is rate limiting requests.")
    if resp.status_code != 200:
        raise NetworkError(f"Coursera returned HTTP {resp.status_code}.")
    try:
        data = resp.json()
        courses = data["linked"]["courses.v1"]
        slugs = [str(c["slug"]) for c in courses]
    except (ValueError, KeyError, TypeError) as exc:
        raise BadResponse("Coursera's course list reply had an unexpected shape.") from exc
    return slugs


def list_courses(store: SessionStore, *, url: str = MEMBERSHIPS_URL) -> list[str]:
    return fetch_course_slugs(store.cookies(), url=url)
