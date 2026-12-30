"""Demo mode: the real app against a pretend Coursera on this computer.

For trying every screen without an account or a network. Nothing here talks to Coursera: the
addresses are redirected to the test suite's fake server, and everything is written to a
``demo-data`` folder that can be deleted afterwards. The redirections live only in this script.

    python scripts/demo.py
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# The same address every time, so that downloads can be resumed after a restart.
FAKE_PORT = 8769


def start_fake():
    """Point the app and the engine at a local fake server and fill it with sample files."""
    from dl_coursera import Crawler, define

    from coursera_app import browser_auth, security
    from coursera_app.services import auth_service
    from tests.fake_coursera import FakeCoursera

    try:
        server = FakeCoursera(FAKE_PORT)
    except OSError:  # taken: another demo is running
        server = FakeCoursera()
    server.start()
    define.URL_ROOT = Crawler.URL_ROOT = server.base_url
    auth_service.MEMBERSHIPS_URL = f"{server.base_url}/memberships"
    auth_service._SCHEME, auth_service._MANUAL_DOMAIN = "http", "127.0.0.1"
    security.COOKIE_DOMAIN = "127.0.0.1"

    def no_browser_cookies(browser):
        raise browser_auth.BrowserCookieError(
            "Demo mode does not read your browser. Paste the word demo as the CAUTH value."
        )

    browser_auth.read_coursera_cookies_from_browser = no_browser_cookies
    for name in ("Welcome", "Basics", "Practice"):
        server.add_lecture(name, video_size=8_000_000)
        # Served slowly, the first time, so that progress, pause and cancel can be seen.
        server.faults[f"/files/{name.lower()}.mp4"] = [{"trickle": 0.15}]
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Try the app against a pretend Coursera.")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    os.environ["COURSERA_DOWNLOAD_DIR"] = str(ROOT / "demo-data" / "downloads")

    import run

    server = start_fake()
    print("DEMO MODE: no real Coursera. To connect, open Connection, then")
    print('"paste the CAUTH value", and type:  demo')
    print("Sample Course Two is missing on purpose, to show what a failure looks like.")
    try:
        return run.serve(
            run.bind(args.port), open_browser=not args.no_browser, data_dir="demo-data"
        )
    finally:
        server.stop()


if __name__ == "__main__":
    sys.exit(main())
