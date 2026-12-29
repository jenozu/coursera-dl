"""Slug validation, safe paths, host and token checks (roadmap 1.6, 4.2, 5.1)."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

from coursera_app.errors import InvalidSlug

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


_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}
MAX_PATH = 240  # stay under Windows' 260-character MAX_PATH with room for ".part"
_MIN_STEM = 8


def _split_ext(name: str) -> tuple[str, str]:
    stem, dot, ext = name.rpartition(".")
    if dot and stem and 0 < len(ext) <= 10 and " " not in ext:
        return stem, "." + ext
    return name, ""


def sanitize_segment(name: str, max_len: int = 80) -> str:
    """Make one path segment safe on Windows: separators, control chars, reserved names, length."""
    name = unicodedata.normalize("NFC", str(name))
    name = _BAD_CHARS.sub("_", name).strip().rstrip(". ")
    if not name or set(name) <= {"."}:
        return "_"
    if name.split(".")[0].rstrip(" ").upper() in _RESERVED:
        name = "_" + name
    if len(name) > max_len:
        stem, ext = _split_ext(name)
        name = stem[: max(1, max_len - len(ext))].rstrip(". ") + ext
    return name or "_"


def _shorten(path: str, excess: int) -> str:
    head, tail = os.path.split(path)
    stem, ext = _split_ext(tail)
    keep = max(_MIN_STEM, len(stem) - excess)
    return os.path.join(head, stem[:keep].rstrip(". ") + ext)


def safe_file_path(
    root: str | Path, rel_parts: list[str], seen: set[str] | None = None, max_path: int = MAX_PATH
) -> str:
    """Sanitize each segment, join under ``root``, cap the total length and de-duplicate.

    ``seen`` holds case-folded paths already handed out (Windows is case-insensitive);
    a collision becomes ``name (2).ext``, ``name (3).ext``... in call order, so it is deterministic.
    """
    root_real = os.path.realpath(root)
    path = os.path.join(root_real, *[sanitize_segment(p) for p in rel_parts] or ["_"])
    if len(path) > max_path:
        path = _shorten(path, len(path) - max_path)
    if seen is not None:
        base, n = path, 2
        while path.casefold() in seen:
            stem, ext = _split_ext(os.path.basename(base))
            path = os.path.join(os.path.dirname(base), f"{stem} ({n}){ext}")
            n += 1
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
    raise NotImplementedError("roadmap 5.1")


def new_launch_token() -> str:
    """Random per-launch token the page must send on every API call."""
    raise NotImplementedError("roadmap 5.1")
