"""Read Coursera cookies from Firefox, including a Firefox that is still running.

rookiepy opens ``cookies.sqlite`` as immutable, which skips the write-ahead log, so a sign-in
made since Firefox last tidied its database was invisible. It also reads only one profile. Here
the database is opened normally, every profile can be found, and only coursera.org rows are read.
"""

from __future__ import annotations

import configparser
import contextlib
import logging
import os
import shutil
import sqlite3
import sys
from collections.abc import Mapping
from pathlib import Path

from coursera_app import tmpstore
from coursera_app.errors import StorageError
from coursera_app.security import clean_cookie

try:
    import rookiepy
except ImportError:
    rookiepy = None

log = logging.getLogger("coursera_app.signin")

_QUERY = (
    "SELECT name, value, host, path, expiry, isSecure, lastAccessed, originAttributes "
    "FROM moz_cookies WHERE host = 'coursera.org' OR host LIKE '%.coursera.org'"
)


class FirefoxError(RuntimeError):
    """``reason`` is 'no_profile', 'no_cauth', 'expired' or 'unreadable'."""

    def __init__(self, reason: str, profiles: int = 0):
        super().__init__(reason)
        self.reason = reason
        self.profiles = profiles


def firefox_roots(
    env: Mapping[str, str] | None = None, platform: str = sys.platform
) -> list[Path]:
    """The folders that can hold ``profiles.ini``."""
    env = os.environ if env is None else env
    if platform == "win32":
        roaming, local = env.get("APPDATA"), env.get("LOCALAPPDATA")
        roots = [Path(base) / "Mozilla" / "Firefox" for base in (roaming, local) if base]
        if local:  # Firefox from the Microsoft Store
            roots += sorted(
                Path(local).glob("Packages/Mozilla.Firefox_*/LocalCache/Roaming/Mozilla/Firefox")
            )
        return roots
    home = Path(env.get("HOME") or os.path.expanduser("~"))
    if platform == "darwin":
        return [home / "Library" / "Application Support" / "Firefox"]
    return [
        home / ".mozilla" / "firefox",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox",
        home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox",
    ]


def find_profiles(root: Path) -> list[tuple[int, Path]]:
    """``(rank, folder)`` of profiles with cookies: 0 in use by an install, 1 default, 2 other."""
    found: dict[Path, int] = {}

    def add(folder: Path, rank: int) -> None:
        try:
            if (folder / "cookies.sqlite").is_file():
                found[folder] = min(rank, found.get(folder, rank))
        except OSError:
            pass

    ini = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        ini.read_string((root / "profiles.ini").read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, configparser.Error) as exc:
        if root.is_dir():
            log.info("Firefox: profiles.ini could not be used (%s).", type(exc).__name__)
    for name in ini.sections():
        section = ini[name]
        if name.startswith("Install") and section.get("Default"):
            add(root / section["Default"], 0)
        elif name.startswith("Profile") and section.get("Path"):
            path = Path(section["Path"])
            if section.get("IsRelative", "1") == "1":
                path = root / path
            add(path, 1 if section.get("Default") == "1" else 2)
    for folder in [*root.glob("Profiles/*"), *root.glob("*")]:
        add(folder, 2)
    return [(rank, folder) for folder, rank in found.items()]


def _query(target: str, *, uri: bool = False) -> list[tuple]:
    with contextlib.closing(sqlite3.connect(target, uri=uri, timeout=1)) as connection:
        return connection.execute(_QUERY).fetchall()


def _read_rows(database: Path) -> list[tuple]:
    wal = database.with_name(database.name + "-wal")
    # With a write-ahead log, the newest cookies are in it: read it. Without one, "immutable"
    # keeps SQLite from creating files in the browser's profile.
    mode = "mode=ro" if wal.exists() else "mode=ro&immutable=1"
    try:
        return _query(f"{database.resolve().as_uri()}?{mode}", uri=True)
    except (sqlite3.Error, ValueError) as exc:
        log.info(
            "Firefox: the database is in use (%s); reading a short-lived private copy.",
            type(exc).__name__,
        )
    # A running Firefox can hold an exclusive lock. The copy lives in the app's private,
    # crash-swept folder and is deleted as soon as the Coursera rows have been read.
    with tmpstore.staging(tmpstore.default_dir()) as folder:
        copy = os.path.join(folder.removeprefix("\\\\?\\"), "cookies.sqlite")
        shutil.copyfile(database, copy)
        if wal.exists():
            shutil.copyfile(wal, copy + "-wal")
        return _query(copy)


def _session_cookies(database: Path) -> list[dict]:
    """Cookies without an expiry, which Firefox keeps in its session files, not the database."""
    if rookiepy is None:
        return []
    try:
        cookies = rookiepy.firefox_based(str(database), ["coursera.org"])
    except BaseException as exc:  # a Rust panic is not an Exception
        if isinstance(exc, (KeyboardInterrupt, SystemExit, GeneratorExit)):
            raise
        log.info("Firefox: session cookies were not readable (%s).", type(exc).__name__)
        return []
    return [c for c in cookies or [] if not c.get("expires") and clean_cookie(c)]


def _has_cauth(cookies: list[dict]) -> bool:
    return any(c["name"] == "CAUTH" and c["value"] and clean_cookie(c) for c in cookies)


def _profile_cookies(folder: Path) -> tuple[list[dict], int, bool]:
    """``(cookies, last use of the sign-in, whether an expired sign-in was seen)``."""
    database = folder / "cookies.sqlite"
    contexts: dict[str, list[dict]] = {}  # the default context is "", containers have their own
    used: dict[str, int] = {}
    expired = False
    for name, value, host, path, expiry, secure, accessed, origin in _read_rows(database):
        origin = origin or ""
        if "partitionKey" in origin:  # set inside another site's page, not a sign-in
            continue
        cookie = {
            "name": name, "value": value, "domain": host, "path": path,
            "secure": bool(secure), "expires": expiry,
        }
        contexts.setdefault(origin, []).append(cookie)
        if name == "CAUTH" and value:
            if clean_cookie(cookie):
                used[origin] = max(used.get(origin, 0), accessed or 0)
            else:
                expired = True
    # One context only, so that two containers' accounts are never mixed.
    chosen = "" if "" in used else max(used, key=used.get, default="")
    cookies = contexts.get(chosen, [])
    known = {(c["name"], c["domain"], c["path"]) for c in cookies}
    cookies += [
        c for c in _session_cookies(database)
        if (c.get("name"), c.get("domain"), c.get("path")) not in known
    ]
    log.info(
        "Firefox profile '%s': %d Coursera cookie(s), sign-in cookie %s%s.",
        folder.name, len(cookies),
        "found" if _has_cauth(cookies) else "expired" if expired else "not found",
        " (in a container)" if chosen else "",
    )
    return cookies, used.get(chosen, 0), expired


def read_cookies(roots: list[Path] | None = None) -> list[dict]:
    """Coursera cookies of the profile that holds the sign-in, preferring the one in use."""
    roots = firefox_roots() if roots is None else roots
    profiles = [profile for root in roots for profile in find_profiles(root)]
    log.info("Firefox: %d profile(s) with a cookie database.", len(profiles))
    if not profiles:
        raise FirefoxError("no_profile")
    expired = unreadable = False
    for rank in sorted({rank for rank, _ in profiles}):
        signed_in: list[tuple[int, list[dict]]] = []
        for folder in [folder for r, folder in profiles if r == rank]:
            try:
                cookies, last_used, old = _profile_cookies(folder)
            except (OSError, sqlite3.Error, StorageError) as exc:
                log.warning(
                    "Firefox profile '%s' could not be read (%s).", folder.name, type(exc).__name__
                )
                unreadable = True
                continue
            expired = expired or old
            if _has_cauth(cookies):
                signed_in.append((last_used, cookies))
        if signed_in:
            return max(signed_in, key=lambda item: item[0])[1]
    reason = "unreadable" if unreadable else "expired" if expired else "no_cauth"
    raise FirefoxError(reason, len(profiles))
