"""Coursera session helpers for the legacy Streamlit app (kept until M7).

Course listing goes through ``services.auth_service`` (memberships endpoint, roadmap 2.2);
the legacy ``coursera-dl`` package is no longer used.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from coursera_app.errors import AppError
from coursera_app.services.auth_service import fetch_course_slugs


class CourseraAuthenticationError(RuntimeError):
    """Raised when Coursera authentication is missing, invalid, expired, or unreachable."""


@dataclass
class CourseraConnection:
    """Cookies for one connected Coursera account, kept in memory only."""

    cookies: list[dict] = field(default_factory=list, repr=False)


def connect_with_cauth(cauth: str) -> CourseraConnection:
    """Create an in-memory connection from a CAUTH cookie value."""

    cauth = (cauth or "").strip()
    if not cauth:
        raise CourseraAuthenticationError("A Coursera CAUTH cookie is required.")
    return CourseraConnection(
        cookies=[{"name": "CAUTH", "value": cauth, "domain": ".coursera.org", "path": "/",
                  "secure": True}]
    )


def list_courses(connection: CourseraConnection) -> list[str]:
    """Return enrolled course slugs; typed errors become one message with a hint."""

    try:
        return fetch_course_slugs(connection.cookies)
    except AppError as exc:
        raise CourseraAuthenticationError(f"{exc.message} {exc.hint}".strip()) from exc
