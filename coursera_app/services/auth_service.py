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
    def connect_from_browser(self, browser: str) -> None:
        raise NotImplementedError("roadmap 3.3")

    def connect_manual(self, cauth: str) -> None:
        raise NotImplementedError("roadmap 3.3")

    def disconnect(self) -> None:
        raise NotImplementedError("roadmap 3.3")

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


def list_courses(store: SessionStore) -> list[str]:
    return fetch_course_slugs(store.cookies())
