"""Slug validation, safe paths, host and token checks (roadmap 1.6, 4.2, 5.1)."""

from __future__ import annotations

import math
import os
import re
import secrets
import time
import unicodedata
from pathlib import Path

import requests

from coursera_app.errors import InvalidSlug, PathTooLong

_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,127}")


def validate_slug(slug: str) -> str:
    """Return the slug if it matches ``^[a-z0-9][a-z0-9-]{0,127}$``, else raise InvalidSlug."""
    if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
        raise InvalidSlug(f"Invalid course slug: {slug!r}")
    return slug


def safe_course_dir(download_root: str | Path, slug: str) -> Path:
    """Return the resolved course directory, guaranteed to be inside ``download_root``."""
    validate_slug(slug)
    root = os.path.realpath(download_root)
    target = os.path.realpath(os.path.join(root, slug))
    try:
        inside = os.path.commonpath([root, target]) == root
    except ValueError:  # different drives on Windows
        inside = False
    if not inside:
        raise InvalidSlug(f"Course directory escapes the download root: {slug!r}")
    return Path(target)


COOKIE_DOMAIN = "coursera.org"
_HOSTNAME = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*")
_COOKIE_NAME = re.compile(r"[!-:<>-~]+")  # printable ASCII without space, ';' and '='
_COOKIE_VALUE = re.compile(r"[ -:<-~]*")  # printable ASCII without ';'
_COOKIE_PATH = re.compile(r"/[ -:<-~]*")


def is_allowed_domain(domain: str) -> bool:
    """True for coursera.org or a subdomain of it (a leading dot is allowed), nothing else."""
    host = str(domain).lower().removeprefix(".")
    if not _HOSTNAME.fullmatch(host):
        return False
    return host == COOKIE_DOMAIN or host.endswith("." + COOKIE_DOMAIN)


def _expiry(raw: object) -> int | None:
    """Unix seconds; 0 for a session cookie; None if the cookie is expired or unreadable."""
    if raw is None or raw == "":
        return 0
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value):
        return None
    if value == 0:
        return 0
    if value > 1e11:  # milliseconds (Firefox 142+); as seconds this would be past year 5000
        value /= 1000
    if value <= time.time():
        return None
    return int(value)


def clean_cookie(cookie: dict) -> dict | None:
    """Return the validated, scoped form of a cookie, or None if it must not be used.

    A cookie with no ``domain`` key gets ``.coursera.org`` (the manual CAUTH shape).
    """
    name = str(cookie.get("name") or "")
    value = str(cookie.get("value") or "")
    domain = str(cookie.get("domain", ".coursera.org") or "")
    path = str(cookie.get("path") or "/")
    if not (
        _COOKIE_NAME.fullmatch(name)
        and _COOKIE_VALUE.fullmatch(value)
        and _COOKIE_PATH.fullmatch(path)
        and is_allowed_domain(domain)
    ):
        return None
    expires = _expiry(cookie.get("expires"))
    if expires is None:
        return None
    return {
        "name": name,
        "value": value,
        "domain": domain.lower(),
        "path": path,
        "secure": bool(cookie.get("secure")),
        "expires": expires,
    }


def cookie_jar(cookies) -> requests.cookies.RequestsCookieJar:
    """A requests jar that keeps each cookie's domain, path and secure restrictions."""
    jar = requests.cookies.RequestsCookieJar()
    for c in filter(None, map(clean_cookie, cookies)):
        jar.set_cookie(
            requests.cookies.create_cookie(
                c["name"],
                c["value"],
                domain=c["domain"],
                path=c["path"],
                secure=c["secure"],
                expires=c["expires"] or None,
            )
        )
    return jar


_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{p}{i}" for p in ("COM", "LPT") for i in "123456789\u00b9\u00b2\u00b3"
}
MAX_PATH = 240  # stay under Windows' 260-character MAX_PATH with room for ".part"
_MIN_STEM = 8
_MIN_DIR = 16
_FILE_RESERVE = 40  # room that shortened folders leave for the file name
_CACHE_RESERVE = len("/.cache/download.dl_tasks_failed.json")  # engine metadata under a course


def _units(text: str) -> int:
    """Length as Windows counts it: UTF-16 code units (an emoji counts as two)."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _truncate(text: str, units: int) -> str:
    """Cut to at most ``units`` UTF-16 units without splitting a character."""
    used = 0
    for i, ch in enumerate(text):
        used += _units(ch)
        if used > units:
            return text[:i]
    return text


def _split_ext(name: str) -> tuple[str, str]:
    stem, dot, ext = name.rpartition(".")
    if dot and stem and 0 < len(ext) <= 10 and " " not in ext:
        return stem, "." + ext
    return name, ""


def _is_reserved(name: str) -> bool:
    return name.split(".")[0].rstrip(" ").upper() in _RESERVED


def _fit(name: str, max_len: int) -> str:
    """Cap a clean segment, keeping its extension, and keep it off the reserved names."""
    if _units(name) > max_len:
        stem, ext = _split_ext(name)
        name = _truncate(stem, max(1, max_len - _units(ext))).rstrip(". ") + ext
    if _is_reserved(name):  # checked after cutting: a cut can expose a reserved name
        stem, ext = _split_ext("_" + name)
        name = _truncate(stem, max(1, max_len - _units(ext))).rstrip(". ") + ext
    return name or "_"


def sanitize_segment(name: str, max_len: int = 80) -> str:
    """Make one path segment safe on Windows: separators, control chars, reserved names, length."""
    name = unicodedata.normalize("NFC", str(name))
    name = _BAD_CHARS.sub("_", name).strip().rstrip(". ")
    if not name or set(name) <= {"."}:
        return "_"
    return _fit(name, max_len)


def check_course_path(course_dir: str | Path) -> None:
    """Fail early when the download folder is too deep to hold a course at all."""
    if _units(str(course_dir)) + _CACHE_RESERVE > MAX_PATH:
        raise PathTooLong("The download folder path is too long for this course.")


def safe_file_path(
    root: str | Path, rel_parts: list[str], seen: set[str] | None = None, max_path: int = MAX_PATH
) -> str:
    """Sanitize each segment, join under ``root``, and de-duplicate within ``max_path``.

    The returned path is never longer than ``max_path`` UTF-16 units; if that cannot be done,
    PathTooLong is raised. Long folder names are shortened by a rule that ignores the file name,
    so files from one folder stay together. ``seen`` holds case-folded paths already handed out
    (Windows is case-insensitive); a collision becomes ``name (2).ext``, ``name (3).ext``... in
    call order, so it is deterministic.
    """
    root_real = os.path.realpath(root)
    *dirs, name = [sanitize_segment(p) for p in rel_parts] or ["_"]
    for cap in range(80, _MIN_DIR - 1, -1):
        parent = os.path.join(root_real, *[_fit(d, cap) for d in dirs])
        if _units(parent) + 1 + _FILE_RESERVE <= max_path:
            break
    stem, ext = _split_ext(name)
    n = 1
    while True:
        suffix = f" ({n})" if n > 1 else ""
        room = max_path - _units(os.path.join(parent, "")) - _units(suffix + ext)
        if room < min(_units(stem), _MIN_STEM):
            raise PathTooLong("A course file path would be too long for Windows.")
        short = stem if _units(stem) <= room else _truncate(stem, room).rstrip(". ") or "_"
        if _is_reserved(short + suffix + ext):
            short = _truncate("_" + short, room)
        path = os.path.join(parent, short + suffix + ext)
        if seen is None or path.casefold() not in seen:
            break
        n += 1
    if seen is not None:
        seen.add(path.casefold())
    try:
        inside = os.path.commonpath([root_real, os.path.realpath(path)]) == root_real
    except ValueError:
        inside = False
    if not inside:
        raise InvalidSlug(f"File path escapes the download folder: {os.path.basename(path)!r}")
    return path


def is_allowed_host(host_header: str, port: int) -> bool:
    """True only for 127.0.0.1:<port> or localhost:<port> (DNS-rebinding defence)."""
    return host_header.lower() in (f"127.0.0.1:{port}", f"localhost:{port}")


def new_launch_token() -> str:
    """Random per-launch token the page must send on every API call."""
    return secrets.token_urlsafe(32)
