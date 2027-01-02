"""Launcher (roadmap 5.1, 8.2): start the app on 127.0.0.1 and open the browser.

The server only ever listens on this computer; there is no option to change that. The link it
opens carries the launch token after ``#``, which a browser never sends to any server.
"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def bind(port: int) -> socket.socket:
    """A listening socket on the loopback address, on ``port`` or else any free one."""
    for candidate in (port, 0):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":  # on Windows this would let two programs share the port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, candidate))
        except OSError:
            sock.close()
            continue
        sock.listen(128)
        return sock
    raise OSError("No local port is free.")


def serve(sock: socket.socket, *, open_browser: bool, data_dir: str = "data", **options) -> int:
    """Run the app on ``sock`` until Ctrl+C."""
    import uvicorn

    from coursera_app.errors import AppError
    from coursera_app.logging_setup import add_console_logging, setup_logging
    from coursera_app.main import create_app
    from coursera_app.security import new_launch_token

    setup_logging(os.path.join(data_dir, "logs"))
    add_console_logging()
    port = sock.getsockname()[1]
    token = new_launch_token()
    try:
        app = create_app(token=token, port=port, data_dir=data_dir, **options)
    except AppError as exc:
        print(f"Cannot start: {exc.message}")
        print("If the app is already open, use its window; it shows the link.")
        return 1

    # No access log, and uvicorn's messages go through our redacting handlers.
    server = uvicorn.Server(
        uvicorn.Config(
            app, log_config=None, access_log=False, server_header=False,
            timeout_graceful_shutdown=3,
        )
    )
    link = f"http://{HOST}:{port}/#token={token}"

    def announce() -> None:
        while not server.started and not server.should_exit:
            time.sleep(0.1)
        if server.should_exit:
            return
        print("\nCoursera Downloader is running. Open this link if your browser did not:\n")
        print(f"    {link}\n")
        print("Keep this window open while you use the app. Press Ctrl+C here to stop it.\n")
        if open_browser:
            webbrowser.open(link)

    threading.Thread(target=announce, daemon=True).start()
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass
    print("Stopped.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Coursera Downloader (this computer only).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="preferred local port")
    parser.add_argument("--no-browser", action="store_true", help="only print the link")
    args = parser.parse_args(argv)
    os.chdir(ROOT)  # data/ and downloads/ live beside the app
    try:
        import uvicorn  # noqa: F401

        import coursera_app.main  # noqa: F401
    except ImportError as exc:
        print(f"Cannot start: {exc}. Run scripts\\setup.ps1 first.")
        return 1
    logging.getLogger("uvicorn").setLevel(logging.WARNING)
    return serve(bind(args.port), open_browser=not args.no_browser)


if __name__ == "__main__":
    sys.exit(main())
