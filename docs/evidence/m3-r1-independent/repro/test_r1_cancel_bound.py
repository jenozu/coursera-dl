"""M3-R1: the disclosed worst case for cancel on a silent server, with the real timeouts."""

import threading
import time

import pytest
from conftest import head

from coursera_app.downloader import download_one


@pytest.mark.parametrize("stall", ["before-headers", "mid-body"])
def test_cancel_on_a_silent_server_returns_within_the_read_timeout(raw, tmp_path, stall):
    def reply(headers, send):
        if stall == "mid-body":
            send(head("200 OK", Content_Length=1000) + b"x" * 100)
        time.sleep(45)

    raw.reply = reply
    cancel, at = threading.Event(), []
    threading.Timer(1, lambda: (at.append(time.monotonic()), cancel.set())).start()
    result = download_one(raw.url, str(tmp_path / "f"), cancel=cancel)
    waited = time.monotonic() - at[0]
    print(f"{stall}: {result.status}, {waited:.1f}s after cancel")
    assert result.status == "cancelled" and waited < 40 and not (tmp_path / "f").exists()
