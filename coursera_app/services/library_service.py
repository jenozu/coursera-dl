"""What has been downloaded, read from each course's manifest (roadmap 6.1, 6.3).

Only folders that hold a manifest written by this app are listed, and only the files it names.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

from coursera_app import cache
from coursera_app.downloader import is_inside
from coursera_app.errors import CourseNotFound, InvalidSlug, StorageError
from coursera_app.security import safe_course_dir, validate_slug


def _manifest_path(course_dir: str) -> str:
    return os.path.join(course_dir, ".cache", cache.MANIFEST)


def _course_dir(download_dir: str, slug: str) -> str:
    course_dir = str(safe_course_dir(download_dir, slug))
    if not os.path.isfile(_manifest_path(course_dir)):
        raise CourseNotFound(f"Nothing has been downloaded for {slug}.")
    return course_dir


def _files(course_dir: str) -> list[dict]:
    """``[{"path", "size", "missing"}]``; missing also covers a file whose size has changed."""
    out = []
    for rel, entry in sorted(cache.Manifest(course_dir).files.items()):
        if not isinstance(entry, dict) or not isinstance(entry.get("size"), int):
            continue
        path = os.path.join(course_dir, *str(rel).split("/"))
        if not is_inside(course_dir, path):
            continue
        try:
            missing = os.path.getsize(path) != entry["size"]
        except OSError:
            missing = True
        out.append({"path": rel, "size": entry["size"], "missing": missing})
    return out


def list_library(download_dir: str) -> list[dict]:
    courses = []
    try:
        names = sorted(os.listdir(download_dir))
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise StorageError("The download folder cannot be read.") from exc
    for name in names:
        try:
            course_dir = _course_dir(download_dir, validate_slug(name))
            updated = os.path.getmtime(_manifest_path(course_dir))
        except (InvalidSlug, CourseNotFound, OSError):
            continue
        files = _files(course_dir)
        present = [f for f in files if not f["missing"]]
        courses.append(
            {
                "slug": name,
                "files": len(files),
                "missing": len(files) - len(present),
                "size": sum(f["size"] for f in present),
                "updated": updated,
            }
        )
    return courses


def course_files(download_dir: str, slug: str) -> list[dict]:
    return _files(_course_dir(download_dir, slug))


def disk_space(download_dir: str) -> dict | None:
    """Free and total bytes of the disk the download folder is (or would be) on."""
    path = os.path.abspath(download_dir)
    while not os.path.isdir(path) and os.path.dirname(path) != path:
        path = os.path.dirname(path)
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {"free": usage.free, "total": usage.total}


def open_folder(download_dir: str, slug: str | None = None) -> None:
    """Show the download folder, or one course in it, in the file manager.

    Takes a course slug, never a path.
    """
    if slug is None:
        folder = os.path.abspath(download_dir)
        os.makedirs(folder, exist_ok=True)
    else:
        folder = str(safe_course_dir(download_dir, slug))
        if not os.path.isdir(folder):
            raise CourseNotFound(f"There is no folder for {slug} yet.")
    try:
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606 - a folder inside the download folder
        else:
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen(  # noqa: S603 - fixed program, one argument, no shell
                [opener, folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
    except OSError as exc:
        raise StorageError("The folder could not be opened.") from exc
