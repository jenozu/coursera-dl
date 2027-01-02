"""Browser-cookie authentication for Coursera.

Diagnostics go to the ``coursera_app.signin`` logger (terminal and data/logs/app.log). They name
browsers, profile folders and counts, never a cookie value or a user name.

Nothing here gets around a browser's own protection: a browser that encrypts its cookies for
itself is refused with an explanation, and a running browser is never closed.

``python -m coursera_app.browser_auth`` reports what each browser allows, without contacting
Coursera.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import subprocess
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import List

from coursera_app import firefox_cookies
from coursera_app.logging_setup import redact
from coursera_app.security import clean_cookie

try:
    import rookiepy
except ImportError:  # a blocked or broken native module; Firefox still works without it
    rookiepy = None


log = logging.getLogger("coursera_app.signin")
logging.getLogger("rookie").setLevel(logging.WARNING)  # its INFO lines hold full user paths

SUPPORTED_BROWSERS = ("firefox", "edge", "brave")

_OTHER_WAY = "Use Firefox (sign in at coursera.org there first), or paste the CAUTH value."
_CHROMIUM = {
    "edge": ("Microsoft/Edge", "msedge.exe"),
    "brave": ("BraveSoftware/Brave-Browser", "brave.exe"),
}


class BrowserCookieError(RuntimeError):
    """Raised when Coursera cookies cannot be read from a browser."""

    def __init__(self, message: str, hint: str = "", reason: str = "read_failed"):
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.reason = reason

    def __str__(self) -> str:
        return f"{self.message} {self.hint}".strip()


def sanitize(exc: BaseException) -> str:
    """One line about a failure, without user names, secrets or long tokens."""
    text = next((line.strip() for line in str(exc).splitlines() if line.strip()), "")
    text = re.sub(
        r"(?i)([a-z]:[\\/]+users[\\/]+|/home/|/users/)[^\\/:\"'\r\n]+", r"\1<user>", text
    )
    text = re.sub(r"[A-Za-z0-9+_=%.\-]{32,}", "***", redact(text))
    return f"{type(exc).__name__}: {text[:200]}"


def _find_cauth(cookies: Iterable[dict]) -> str:
    for cookie in cookies:
        if cookie.get("name") == "CAUTH" and cookie.get("value"):
            return str(cookie["value"])
    raise BrowserCookieError(
        "No Coursera CAUTH cookie was found. "
        "Make sure you are logged in to coursera.org in the selected browser.",
        reason="no_cauth",
    )


def _no_sign_in(where: str, expired: bool) -> BrowserCookieError:
    name = where.split()[0]
    if expired:
        return BrowserCookieError(
            f"The Coursera sign-in saved in {where} has expired.",
            f"Sign in at coursera.org in {name} again, then connect.",
            "expired",
        )
    return BrowserCookieError(
        f"No Coursera CAUTH cookie was found in {where}.",
        f"Sign in at coursera.org in {name} (not in a private window), then connect. "
        "If you are signed in with a different browser, choose that one or paste the CAUTH value.",
        "no_cauth",
    )


def _read_firefox() -> List[dict]:
    try:
        return firefox_cookies.read_cookies()
    except firefox_cookies.FirefoxError as exc:
        if exc.reason == "no_profile":
            raise BrowserCookieError(
                "No Firefox profile was found on this computer.",
                "Install Firefox and sign in at coursera.org, or paste the CAUTH value.",
                "no_profile",
            ) from exc
        if exc.reason == "unreadable":
            raise BrowserCookieError(
                "Firefox's cookie database could not be read.",
                "Close Firefox completely and try again, or paste the CAUTH value.",
                "unreadable",
            ) from exc
        raise _no_sign_in(
            f"Firefox ({exc.profiles} profile(s) checked)", exc.reason == "expired"
        ) from exc


def _local_state(folder: str, env: Mapping[str, str]) -> Path | None:
    """The ``Local State`` file of the profile rookiepy would read (same search order)."""
    profiles = ("Default/Cookies", "Default/Network/Cookies",
                "Profile */Cookies", "Profile */Network/Cookies")
    for variable in ("LOCALAPPDATA", "APPDATA"):
        base = env.get(variable)
        if not base:
            continue
        for pattern in profiles:
            for channel in ("", "-beta", "-dev", "-nightly"):
                user_data = Path(base) / (folder + channel) / "User Data"
                if next(user_data.glob(pattern), None):
                    return user_data / "Local State"
    return None


def _is_app_bound(local_state: Path) -> bool:
    try:
        state = json.loads(local_state.read_text(encoding="utf-8", errors="replace"))
        return bool(state["os_crypt"].get("app_bound_encrypted_key"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def _is_running(executable: str) -> bool:
    """True if the program runs, or if that cannot be told."""
    if os.name != "nt":
        return False
    tasklist = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe")
    try:
        result = subprocess.run(
            [tasklist, "/FI", f"IMAGENAME eq {executable}", "/NH", "/FO", "CSV"],
            capture_output=True, text=True, errors="replace", timeout=15, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Could not check for a running browser (%s).", type(exc).__name__)
        return True
    return f'"{executable}"' in result.stdout.lower()


def _app_bound_error(name: str) -> BrowserCookieError:
    return BrowserCookieError(
        f"{name} encrypts its cookies so that only {name} can read them (App-Bound Encryption).",
        "This app does not bypass that protection, so do not run it as Administrator for this. "
        + _OTHER_WAY,
        "app_bound",
    )


def _check_chromium(browser: str) -> None:
    """Refuse, before rookiepy runs, what it could only do by weakening or closing the browser.

    With administrator rights rookiepy defeats App-Bound Encryption, and when the cookie file is
    in use it force-closes the program that holds it.
    """
    folder, executable = _CHROMIUM[browser]
    local_state = _local_state(folder, os.environ)
    if local_state is None:
        return  # no profile: rookiepy reports that and touches nothing
    name = browser.title()
    if _is_app_bound(local_state):
        raise _app_bound_error(name)
    if _is_running(executable):
        raise BrowserCookieError(
            f"{name} is still running, so its cookies were not read.",
            f"Close every {name} window and its background process (see Task Manager), then "
            "try again. " + _OTHER_WAY,
            "browser_running",
        )


def _read_chromium(browser: str) -> List[dict]:
    name = browser.title()
    _check_chromium(browser)
    if rookiepy is None:
        raise BrowserCookieError(
            "The part of the app that reads this browser could not be loaded.",
            "Run start.cmd again to repair the installation. " + _OTHER_WAY,
            "library_missing",
        )
    try:
        reader = rookiepy.edge if browser == "edge" else rookiepy.brave
        return reader(["coursera.org"]) or []
    except BaseException as exc:  # a Rust panic is not an Exception
        if isinstance(exc, (KeyboardInterrupt, SystemExit, GeneratorExit)):
            raise
        log.warning("%s: the cookie reader failed (%s).", name, sanitize(exc))
        detail = str(exc).lower()
        if "appbound" in detail or "as admin" in detail:
            raise _app_bound_error(name) from exc
        if "find cookies" in detail:
            raise BrowserCookieError(
                f"No {name} profile with cookies was found on this computer.",
                _OTHER_WAY,
                "no_profile",
            ) from exc
        if "decrypt" in detail:
            raise BrowserCookieError(
                f"{name}'s cookies could not be decrypted.", _OTHER_WAY, "decrypt_failed"
            ) from exc
        raise BrowserCookieError(
            f"Could not read Coursera cookies from {name}.",
            f"Close {name} completely and try again. " + _OTHER_WAY,
        ) from exc


def _is_admin() -> bool:
    if os.name != "nt":
        return False
    import ctypes

    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def read_coursera_cookies_from_browser(browser: str) -> List[dict]:
    """Read Coursera cookies from a supported local browser."""

    browser = browser.strip().lower()
    if browser not in SUPPORTED_BROWSERS:
        raise BrowserCookieError(
            f"Unsupported browser: {browser}. "
            f"Choose one of: {', '.join(SUPPORTED_BROWSERS)}.",
            reason="unsupported",
        )

    log.info(
        "Reading the %s sign-in (%s %s, Python %s, administrator: %s).",
        browser, platform.system(), platform.release(), platform.python_version(),
        "yes" if _is_admin() else "no",
    )
    try:
        found = _read_firefox() if browser == "firefox" else _read_chromium(browser)
        # rookiepy's domain filter matches substrings, so check every domain here.
        cookies = [c for c in found if clean_cookie(c)]
        if not any(c.get("name") == "CAUTH" and c.get("value") for c in cookies):
            expired = any(
                c.get("name") == "CAUTH" and clean_cookie({**c, "expires": 0}) for c in found
            )
            raise _no_sign_in(browser.title(), expired)
    except BrowserCookieError as exc:
        log.warning("Sign-in not read from %s [%s]: %s", browser, exc.reason, exc)
        raise
    except Exception as exc:
        log.warning("Sign-in not read from %s [unexpected]: %s", browser, sanitize(exc))
        raise BrowserCookieError(
            f"Reading {browser.title()} failed unexpectedly ({type(exc).__name__}).",
            "The launcher window has the details. You can paste the CAUTH value instead.",
        ) from exc
    log.info("Found a Coursera sign-in in %s (%d cookie(s)).", browser, len(cookies))
    return cookies


def read_cauth_from_browser(browser: str) -> str:
    """Read only the Coursera CAUTH cookie from a supported browser."""

    return _find_cauth(read_coursera_cookies_from_browser(browser))


def main(argv: List[str] | None = None) -> int:
    from coursera_app.logging_setup import add_console_logging

    add_console_logging(logging.INFO)
    logging.getLogger("coursera_app").setLevel(logging.INFO)
    found_any = False
    for browser in (argv if argv is not None else sys.argv[1:]) or ["firefox", "edge"]:
        try:
            count = len(read_coursera_cookies_from_browser(browser))
        except BrowserCookieError as exc:
            print(f"{browser}: NOT READABLE. {exc}")
        else:
            found_any = True
            print(f"{browser}: OK, sign-in found ({count} Coursera cookies). "
                  "Not checked with Coursera.")
    return 0 if found_any else 1


if __name__ == "__main__":
    sys.exit(main())
