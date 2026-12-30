import errno
import hashlib
import threading
import time

import pytest

from coursera_app import downloader
from coursera_app.downloader import download_one, url_id

pytestmark = pytest.mark.integration

BODY = b"".join(hashlib.sha256(bytes([i % 256, i // 256])).digest() for i in range(10_000))
ROUTE = "/files/big.bin"


@pytest.fixture
def srv(fake_coursera):
    fake_coursera.files["big.bin"] = BODY
    return fake_coursera


def _get(srv, tmp_path, route=ROUTE, **kw):
    kw.setdefault("cancel", threading.Event())
    kw.setdefault("base_delay", 0.01)
    return download_one(srv.base_url + route, str(tmp_path / "out.bin"), **kw)


def _leftovers(tmp_path):
    return sorted(p.name for p in tmp_path.glob("out.bin.part*"))


def _ranges(srv):
    return [h.get("Range") for _, h in srv.requests]


def test_success_writes_final_file_and_no_part_file(srv, tmp_path):
    assert _get(srv, tmp_path).status == "done"
    assert (tmp_path / "out.bin").read_bytes() == BODY
    assert _leftovers(tmp_path) == []


def test_http_500_three_times_is_reported_failed(srv, tmp_path):
    r = _get(srv, tmp_path, "/status/500", max_attempts=3)
    assert (r.status, r.error_code, r.attempts) == ("failed", "http_500", 3)


def test_existing_complete_file_is_skipped(srv, tmp_path):
    (tmp_path / "out.bin").write_bytes(b"x")
    assert _get(srv, tmp_path).status == "skipped"
    assert srv.requests == []


@pytest.mark.parametrize("code", [400, 401, 403, 404, 410])
def test_permanent_errors_are_not_retried(srv, tmp_path, code):
    r = _get(srv, tmp_path, f"/status/{code}", max_attempts=5)
    assert (r.status, r.error_code, len(srv.requests)) == ("failed", f"http_{code}", 1)


def test_429_retry_after_waits_then_succeeds(srv, tmp_path):
    srv.faults[ROUTE] = [{"status": 429, "headers": {"Retry-After": "0.4"}}]
    started = time.monotonic()
    r = _get(srv, tmp_path)
    assert (r.status, r.attempts) == ("done", 2)
    assert time.monotonic() - started >= 0.4


def test_retry_after_longer_than_the_limit_is_not_retried_early(srv, tmp_path):
    srv.faults[ROUTE] = [{"status": 429, "headers": {"Retry-After": "3600"}}]
    r = _get(srv, tmp_path)
    assert (r.status, r.error_code, len(srv.requests)) == ("failed", "rate_limited", 1)


def test_5xx_then_success(srv, tmp_path):
    srv.faults[ROUTE] = [{"status": 503}, {"status": 502}]
    assert _get(srv, tmp_path).status == "done"


def test_backoff_grows_and_is_bounded_with_jitter(srv, tmp_path, monkeypatch):
    waits = []
    cancel = threading.Event()
    monkeypatch.setattr(cancel, "wait", waits.append)
    monkeypatch.setattr(downloader, "MAX_DELAY", 3.0)
    _get(srv, tmp_path, "/status/500", cancel=cancel, max_attempts=5, base_delay=1.0)
    for wait, ceiling in zip(waits, [1, 2, 3, 3], strict=True):
        assert ceiling / 2 <= wait <= ceiling


def test_mid_body_disconnect_then_resume_completes(srv, tmp_path):
    srv.faults[ROUTE] = [{"drop": 200_000}]
    r = _get(srv, tmp_path)
    assert (r.status, r.attempts) == ("done", 2)
    assert (tmp_path / "out.bin").read_bytes() == BODY
    first, second = _ranges(srv)
    assert first is None and int(second.removeprefix("bytes=").rstrip("-")) > 0


def test_resume_in_a_later_run(srv, tmp_path):
    srv.faults[ROUTE] = [{"drop": 200_000}]
    assert _get(srv, tmp_path, max_attempts=1).status == "failed"
    assert not (tmp_path / "out.bin").exists()
    size = (tmp_path / "out.bin.part").stat().st_size
    assert 0 < size <= 200_000
    assert _get(srv, tmp_path).status == "done"
    assert _ranges(srv)[-1] == f"bytes={size}-"
    assert (tmp_path / "out.bin").read_bytes() == BODY


def _partial(srv, tmp_path):
    srv.faults[ROUTE] = [{"drop": 200_000}]
    _get(srv, tmp_path, max_attempts=1)
    return (tmp_path / "out.bin.part").read_bytes()


@pytest.mark.parametrize(
    "bad", ["bytes 0-1/2", f"bytes 0-{len(BODY) - 1}/{len(BODY)}", "bytes */9", "junk"]
)
def test_wrong_content_range_writes_nothing_then_restarts(srv, tmp_path, bad):
    before = _partial(srv, tmp_path)
    srv.faults[ROUTE] = [{"content_range": bad}]
    r = _get(srv, tmp_path, max_attempts=1)
    assert (r.status, r.error_code) == ("failed", "bad_range")
    assert (tmp_path / "out.bin.part").read_bytes() == before
    assert _get(srv, tmp_path).status == "done"
    assert _ranges(srv)[-1] is None
    assert (tmp_path / "out.bin").read_bytes() == BODY


def test_server_ignoring_range_does_not_damage_the_partial_file(srv, tmp_path):
    before = _partial(srv, tmp_path)
    srv.faults[ROUTE] = [{"ignore_range": True, "drop": 70_000}]  # a shorter second attempt
    assert _get(srv, tmp_path, max_attempts=1).status == "failed"
    assert (tmp_path / "out.bin.part").read_bytes() == before
    assert not (tmp_path / "out.bin.part.new").exists()
    srv.faults[ROUTE] = [{"ignore_range": True}]
    assert _get(srv, tmp_path).status == "done"
    assert (tmp_path / "out.bin").read_bytes() == BODY
    assert _leftovers(tmp_path) == []


def test_changed_object_is_not_stitched_to_old_bytes(srv, tmp_path):
    _partial(srv, tmp_path)
    srv.files["big.bin"] = changed = BODY[::-1]
    assert _get(srv, tmp_path).status == "done"  # If-Range no longer matches: full reply
    assert (tmp_path / "out.bin").read_bytes() == changed


def test_partial_file_of_another_url_is_not_resumed(srv, tmp_path):
    _partial(srv, tmp_path)
    srv.files["other.bin"] = BODY[::-1]
    assert _get(srv, tmp_path, "/files/other.bin").status == "done"
    assert _ranges(srv)[-1] is None
    assert (tmp_path / "out.bin").read_bytes() == BODY[::-1]


def test_partial_file_without_record_is_restarted(srv, tmp_path):
    (tmp_path / "out.bin.part").write_bytes(b"left by an older version")
    assert _get(srv, tmp_path).status == "done"
    assert (tmp_path / "out.bin").read_bytes() == BODY


def test_complete_partial_file_is_promoted_without_a_request(srv, tmp_path):
    part = tmp_path / "out.bin.part"
    part.write_bytes(BODY)
    meta = f'{{"id": "{url_id(srv.base_url + ROUTE)}", "total": {len(BODY)}}}'
    (tmp_path / "out.bin.part.json").write_text(meta)
    assert _get(srv, tmp_path).status == "done"
    assert srv.requests == []


def test_truncated_body_never_gets_the_final_name(srv, tmp_path):
    srv.faults[ROUTE] = [{"drop": 100_000, "ignore_range": True}] * 4
    r = _get(srv, tmp_path)
    assert r.status == "failed" and r.error_code in ("network_error", "incomplete")
    assert not (tmp_path / "out.bin").exists()


def test_reply_without_length_is_refused(srv, tmp_path):
    srv.faults[ROUTE] = [{"no_length": True}]
    r = _get(srv, tmp_path)
    assert (r.status, r.error_code) == ("failed", "unverifiable_length")
    assert not (tmp_path / "out.bin").exists()


def test_slow_server_triggers_timeout_and_retry(srv, tmp_path):
    srv.faults[ROUTE] = [{"delay": 0.6}]
    r = _get(srv, tmp_path, timeout=(1, 0.2))
    assert (r.status, r.attempts) == ("done", 2)


def test_timeout_every_time_is_reported(srv, tmp_path):
    srv.faults[ROUTE] = [{"delay": 0.5}] * 2
    r = _get(srv, tmp_path, timeout=(1, 0.1), max_attempts=2)
    assert (r.status, r.error_code) == ("failed", "timeout")


def test_cancel_returns_within_one_chunk_and_keeps_part_file(srv, tmp_path):
    srv.faults[ROUTE] = [{"trickle": 0.1}]  # the whole body would take about 0.5 s
    cancel, seen = threading.Event(), []

    def progress(path, done, total):
        seen.append(done)
        cancel.set()

    r = _get(srv, tmp_path, cancel=cancel, on_progress=progress)
    assert r.status == "cancelled" and len(seen) == 1
    assert 0 < (tmp_path / "out.bin.part").stat().st_size < len(BODY)
    assert not (tmp_path / "out.bin").exists()
    assert _get(srv, tmp_path).status == "done"
    assert (tmp_path / "out.bin").read_bytes() == BODY


def test_cancel_interrupts_a_retry_wait(srv, tmp_path):
    srv.faults[ROUTE] = [{"status": 429, "headers": {"Retry-After": "60"}}]
    cancel = threading.Event()
    timer = threading.Timer(0.3, cancel.set)
    timer.start()
    started = time.monotonic()
    assert _get(srv, tmp_path, cancel=cancel).status == "cancelled"
    assert time.monotonic() - started < 5


@pytest.mark.parametrize("size", [0, 1, 123])
def test_existing_file_of_the_wrong_size_is_replaced(srv, tmp_path, size):
    (tmp_path / "out.bin").write_bytes(b"x" * size)
    assert _get(srv, tmp_path, verify_existing=True).status == "done"
    assert (tmp_path / "out.bin").read_bytes() == BODY


def test_existing_file_matching_the_server_length_is_skipped(srv, tmp_path):
    (tmp_path / "out.bin").write_bytes(BODY)
    assert _get(srv, tmp_path, verify_existing=True).status == "skipped"


def test_existing_file_survives_a_failed_replacement(srv, tmp_path):
    (tmp_path / "out.bin").write_bytes(b"old")
    assert _get(srv, tmp_path, "/status/404", verify_existing=True).status == "failed"
    assert (tmp_path / "out.bin").read_bytes() == b"old"


def test_disk_full_is_raised_and_leaves_no_final_file(srv, tmp_path, monkeypatch):
    def full(*args):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(downloader.os, "replace", full)
    with pytest.raises(OSError):
        _get(srv, tmp_path)
    assert not (tmp_path / "out.bin").exists()
    assert (tmp_path / "out.bin.part").read_bytes() == BODY


def test_url_id_ignores_signatures_and_credentials_only():
    base = url_id("https://h/a.mp4?Expires=1&Signature=s&Key-Pair-Id=k")
    assert base == url_id("https://user:pw@h/a.mp4?Expires=2&Signature=t&Key-Pair-Id=k")
    assert url_id("https://h/a?id=1") != url_id("https://h/a?id=2")
    subtitle = "https://h/api/subtitleAssetProxy.v1/x?expiry={}&hmac={}"
    assert url_id(subtitle.format(1, "a")) == url_id(subtitle.format(2, "b"))


@pytest.mark.parametrize("kept", [100_000, 200_000])
def test_partial_file_without_validator_is_not_resumed(srv, tmp_path, kept):
    (tmp_path / "out.bin.part").write_bytes(b"A" * kept)
    meta = f'{{"id": "{url_id(srv.base_url + ROUTE)}", "total": {len(BODY)}, "validator": null}}'
    (tmp_path / "out.bin.part.json").write_text(meta)
    assert _get(srv, tmp_path).status == "done"
    assert _ranges(srv) == [None]
    assert (tmp_path / "out.bin").read_bytes() == BODY


def test_known_size_mismatch_is_carried_on_the_result(srv, tmp_path):
    (tmp_path / "out.bin").write_bytes(b"x" * 10)
    srv.faults[ROUTE] = [{"drop": 100_000}, {"status": 500}]
    r = _get(srv, tmp_path, verify_existing=True, max_attempts=2)
    assert r.status == "failed" and r.mismatch
    assert (tmp_path / "out.bin").read_bytes() == b"x" * 10
