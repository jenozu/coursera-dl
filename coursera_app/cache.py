"""Per-course JSON records under ``<course>/.cache`` (roadmap 4.4).

``structure.json``: the gathered task list, so a repeat download can skip the crawl.
``manifest.json``: the size of every file this app completed, to recognise it again.

Neither holds a cookie or a signed URL: a URL with a query string or credentials is stored as
null, and using it again requires a new gather. Both files are untrusted on the way in: anything
unexpected means "no record". Nothing here reads pickle.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import time
from urllib.parse import urlsplit

VERSION = 1
MAX_AGE_SECONDS = 6 * 60 * 60
_MAX_BYTES = 20_000_000
STRUCTURE = "structure.json"
MANIFEST = "manifest.json"
# Files older versions and dl_coursera left in the download folder. Never read; they can hold
# signed URLs, so they are deleted.
LEGACY_FILES = ("crawl.pkl", "crawl.json", "gather.json", "download.dl_tasks_failed.json")


def _path(course_dir: str, name: str) -> str:
    return os.path.join(course_dir, ".cache", name)


def storable_url(url: str) -> str | None:
    """The URL if it is safe to keep on disk, else None."""
    parts = urlsplit(url)
    secret = parts.query or parts.fragment or "@" in parts.netloc
    return url if parts.scheme in ("http", "https") and not secret else None


def _read(path: str) -> dict | None:
    try:
        if os.path.getsize(path) > _MAX_BYTES:
            return None
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and data.get("version") == VERSION else None


def _write(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": VERSION, **data}, fh)
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(tmp)


def _delete(course_dir: str, names: tuple[str, ...]) -> None:
    for name in names:
        with contextlib.suppress(FileNotFoundError):
            os.remove(_path(course_dir, name))


def discard(course_dir: str) -> None:
    """Forget the cached structure (the manifest describes files on disk and stays)."""
    _delete(course_dir, (STRUCTURE, *LEGACY_FILES))


def remove_legacy(course_dir: str) -> None:
    _delete(course_dir, LEGACY_FILES)


def _rel_ok(rel: object) -> bool:
    if not isinstance(rel, str) or not rel or "\\" in rel or "\x00" in rel or os.path.isabs(rel):
        return False
    return all(p not in ("", ".", "..") and ":" not in p for p in rel.split("/"))


def load_structure(course_dir: str, *, max_age: float = MAX_AGE_SECONDS) -> dict | None:
    """``{"reading": bool, "pages": [rel], "tasks": [{"rel", "url", "id"}]}`` if fresh and valid.

    ``rel`` is relative to the download root, with "/" separators.
    """
    try:
        return _validate(_read(_path(course_dir, STRUCTURE)), max_age)
    except (ValueError, OverflowError):  # for example an unparseable URL or an absurd number
        return None


def _validate(data: dict | None, max_age: float) -> dict | None:
    if data is None:
        return None
    created, tasks, pages = data.get("created"), data.get("tasks"), data.get("pages")
    if not isinstance(created, int | float) or not 0 <= time.time() - created < max_age:
        return None
    if not isinstance(tasks, list) or not isinstance(pages, list):
        return None
    if not all(_rel_ok(p) for p in pages):
        return None
    for t in tasks:
        if not isinstance(t, dict) or not _rel_ok(t.get("rel")) or not isinstance(t.get("id"), str):
            return None
        url = t.get("url")
        if url is not None and (not isinstance(url, str) or storable_url(url) is None):
            return None
    return {"reading": data.get("reading") is True, "pages": pages, "tasks": tasks}


def save_structure(course_dir: str, *, reading: bool, pages: list[str], tasks: list[dict]) -> None:
    _write(
        _path(course_dir, STRUCTURE),
        {"created": time.time(), "reading": reading, "pages": pages, "tasks": tasks},
    )


class Manifest:
    """Sizes of completed files, keyed by path relative to the course folder."""

    def __init__(self, course_dir: str) -> None:
        self.course_dir = course_dir
        data = _read(_path(course_dir, MANIFEST))
        files = data.get("files") if data else None
        self.files: dict = files if isinstance(files, dict) else {}

    def _key(self, path: str) -> str:
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(self.course_dir))
        return rel.replace(os.sep, "/")

    def size(self, path: str, ident: str) -> int | None:
        """The recorded size of this object at this path; -1 if another object was there."""
        entry = self.files.get(self._key(path))
        if not isinstance(entry, dict) or not isinstance(entry.get("size"), int):
            return None
        return entry["size"] if entry.get("id") == ident else -1

    def record(self, path: str, ident: str) -> None:
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        self.files[self._key(path)] = {"size": size, "id": ident}

    def save(self) -> None:
        _write(_path(self.course_dir, MANIFEST), {"files": self.files})
