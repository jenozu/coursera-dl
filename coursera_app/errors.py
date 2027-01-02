"""Typed application errors with stable codes (roadmap 2.1).

The API returns ``{"error": {"code", "message", "hint"}}`` built from these.
"""

from __future__ import annotations


class AppError(Exception):
    code = "error"
    status = 500
    hint = ""

    def __init__(self, message: str = "", *, hint: str | None = None):
        super().__init__(message or self.code)
        self.message = message or self.code
        if hint is not None:
            self.hint = hint

    def to_dict(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "hint": self.hint}}


class AuthExpired(AppError):
    code = "auth_expired"
    status = 401
    hint = "Sign in to coursera.org in your browser, then reconnect."


class CourseAccessDenied(AppError):
    code = "course_access_denied"
    status = 403
    hint = "Check that your account is enrolled in this course and can open it on coursera.org."


class CourseNotFound(AppError):
    code = "course_not_found"
    status = 404
    hint = "Check the course slug and that your account is enrolled."


class NetworkError(AppError):
    code = "network"
    status = 502
    hint = "Check your internet connection and try again."


class DiskError(AppError):
    code = "disk_full"
    status = 507
    hint = "Free disk space or choose another download folder."


class RateLimited(AppError):
    code = "rate_limited"
    status = 429
    hint = "Coursera asked us to slow down. The job will retry later."


class InvalidSlug(AppError):
    code = "invalid_slug"
    status = 422
    hint = "Slugs contain only lowercase letters, digits and hyphens."


class BadResponse(AppError):
    code = "bad_response"
    status = 502
    hint = "Coursera sent a reply this app does not understand. Try again later."


class EngineError(AppError):
    code = "engine_error"
    status = 500
    hint = "The course could not be read. See the log for details."


class StorageError(AppError):
    code = "storage_error"
    status = 500
    hint = "Check folder permissions or choose another download folder."


class PathTooLong(AppError):
    code = "path_too_long"
    status = 422
    hint = "Choose a download folder with a shorter path."


class Cancelled(AppError):
    code = "cancelled"
    status = 409
    hint = "Start the download again when you are ready."


class CourseBusy(AppError):
    code = "course_busy"
    status = 409
    hint = "It starts by itself when the other download of this course has finished."


class BrowserCookies(AppError):
    code = "browser_cookies"
    status = 400
    hint = "Sign in to coursera.org in that browser and close it, or paste the CAUTH value."


class SettingsError(AppError):
    code = "invalid_settings"
    status = 422
    hint = "Choose a download folder that exists or can be created and is writable."
