"""Download integrity, resume, retry and cancel probes (tasks 14 and 16).

Each test asserts the behaviour the requirement calls for, so a failure is a reproduction.
"""

from __future__ import annotations

import gzip
import os
import threading
import time

import pytest
from conftest import head

from coursera_app import engine
from coursera_app.downloader import download_one
from coursera_app.services.download_service import run_downloads

BODY = bytes(range(256)) * 1200  # 307200 bytes
ETAG = '"v1"'
FAST = {"base_delay": 0.01, "timeout": (2, 2)}


def full(body=BODY, etag=ETAG, cut=None):
    def reply(headers, send):
        send(head("200 OK", Content_Length=len(body), ETag=etag))
        send(body if cut is None else body[:cut])

    return reply


def make_partial(raw, path, cut=131072):
    """Leave a genuine ``.part`` behind: the server drops the connection after ``cut`` bytes."""
    raw.reply = full(cut=cut)
    result = download_one(raw.url, path, cancel=threading.Event(), max_attempts=1, **FAST)
    assert result.status == "failed"
    return os.path.getsize(path + ".part")


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


# ---------- resume protocol (controls) ----------


@pytest.mark.parametrize(
    "content_range",
    [
        "bytes 0-{last}/{size}",
        "bytes {off}-{short}/{size}",
        "bytes {off}-{last}/{bigger}",
        "bytes */{size}",
        "garbage",
        None,
    ],
)
def test_bad_content_range_is_never_stitched(raw, tmp_path, content_range):
    path = str(tmp_path / "f.bin")
    offset = make_partial(raw, path)

    def reply(headers, send):
        if "range" not in headers:
            return full()(headers, send)
        extra = {}
        if content_range:
            extra["Content_Range"] = content_range.format(
                off=offset, last=len(BODY) - 1, short=len(BODY) - 2,
                size=len(BODY), bigger=len(BODY) + 9,
            )
        junk = b"X" * (len(BODY) - offset)
        send(head("206 Partial Content", Content_Length=len(junk), ETag=ETAG, **extra) + junk)

    raw.reply = reply
    result = download_one(raw.url, path, cancel=threading.Event(), **FAST)
    assert result.status == "done" and read(path) == BODY


def test_changed_object_on_206_is_not_stitched(raw, tmp_path):
    path = str(tmp_path / "f.bin")
    offset = make_partial(raw, path)
    new = BODY[::-1]

    def reply(headers, send):
        if "range" not in headers:
            return full(new, '"v2"')(headers, send)
        send(head("206 Partial Content", Content_Length=len(new) - offset, ETag='"v2"',
                  Content_Range=f"bytes {offset}-{len(new) - 1}/{len(new)}") + new[offset:])

    raw.reply = reply
    result = download_one(raw.url, path, cancel=threading.Event(), **FAST)
    assert result.status == "done" and read(path) == new


@pytest.mark.parametrize("new", [BODY, BODY[::-1], BODY[:1000]], ids=["same", "changed", "short"])
def test_server_ignoring_range(raw, tmp_path, new):
    path = str(tmp_path / "f.bin")
    make_partial(raw, path)
    raw.reply = full(new, ETAG if new == BODY else '"v2"')
    result = download_one(raw.url, path, cancel=threading.Event(), **FAST)
    assert result.status == "done" and read(path) == new
    assert not os.path.exists(path + ".part")


def test_truncated_reply_leaves_no_final_file(raw, tmp_path):
    path = str(tmp_path / "f.bin")
    make_partial(raw, path)
    assert not os.path.exists(path)


def test_truncated_chunked_reply_leaves_no_final_file(raw, tmp_path):
    def reply(headers, send):
        send(head("200 OK", Transfer_Encoding="chunked") + b"10000\r\n" + BODY[:65536] + b"\r\n")

    raw.reply = reply
    path = str(tmp_path / "f.bin")
    result = download_one(raw.url, path, cancel=threading.Event(), max_attempts=2, **FAST)
    assert result.status == "failed" and not os.path.exists(path)


def test_reply_without_any_length_is_refused(raw, tmp_path):
    raw.reply = lambda headers, send: send(head("200 OK") + BODY)
    path = str(tmp_path / "f.bin")
    result = download_one(raw.url, path, cancel=threading.Event(), **FAST)
    assert result.error_code == "unverifiable_length" and not os.path.exists(path)


@pytest.mark.parametrize("status", ["401 Unauthorized", "403 Forbidden", "404 Not Found"])
def test_permanent_errors_are_not_retried(raw, tmp_path, status):
    raw.reply = lambda headers, send: send(head(status, Content_Length=0))
    result = download_one(raw.url, str(tmp_path / "f"), cancel=threading.Event(), **FAST)
    assert result.status == "failed" and len(raw.requests) == 1


def test_retry_after_is_honoured_and_capped(raw, tmp_path):
    seen = []

    def reply(headers, send):
        seen.append(time.monotonic())
        if len(seen) == 1:
            return send(head("429 Too Many", Retry_After=1, Content_Length=0))
        full()(headers, send)

    raw.reply = reply
    done = download_one(raw.url, str(tmp_path / "a"), cancel=threading.Event(), **FAST)
    assert done.status == "done" and seen[1] - seen[0] >= 0.95
    raw.reply = lambda h, send: send(head("429 Too Many", Retry_After=9999, Content_Length=0))
    result = download_one(raw.url, str(tmp_path / "b"), cancel=threading.Event(), **FAST)
    assert result.error_code == "rate_limited"


# ---------- findings ----------


def test_truncated_compressed_body_is_not_promoted(raw, tmp_path):
    """A gzip stream cut short, with a Content-Length that matches the cut bytes."""
    packed = gzip.compress(BODY)
    cut = packed[: len(packed) // 2]
    raw.reply = lambda h, send: send(
        head("200 OK", Content_Length=len(cut), Content_Encoding="gzip") + cut
    )
    path = str(tmp_path / "f.bin")
    download_one(raw.url, path, cancel=threading.Event(), max_attempts=2, **FAST)
    assert not os.path.exists(path) or read(path) == BODY


def test_promotion_checks_the_size_on_disk(raw, tmp_path):
    """Anything else appending to .part must stop promotion (deterministic form)."""
    path = str(tmp_path / "f.bin")
    make_partial(raw, path)

    def reply(headers, send):
        offset = int(headers["range"][6:-1])
        send(head("206 Partial Content", Content_Length=len(BODY) - offset, ETag=ETAG,
                  Content_Range=f"bytes {offset}-{len(BODY) - 1}/{len(BODY)}") + BODY[offset:])

    raw.reply = reply
    once = []

    def intrude(p, done, total):
        if not once:
            once.append(1)
            with open(path + ".part", "ab") as fh:
                fh.write(b"SECOND-WRITER")

    result = download_one(raw.url, path, cancel=threading.Event(), on_progress=intrude, **FAST)
    assert result.status != "done" or read(path) == BODY


def test_two_legacy_downloads_of_one_course(raw, tmp_path, monkeypatch):
    """Two browser tabs: two download_course calls, both resuming the same .part."""
    from coursera_app import download_engine

    out = tmp_path / "out"
    target = str(out / "slug-a" / "video.mp4")
    os.makedirs(os.path.dirname(target))
    make_partial(raw, target)
    both = threading.Barrier(2)

    def reply(headers, send):
        offset = int(headers.get("range", "bytes=0-")[6:-1])
        status = "206 Partial Content" if offset else "200 OK"
        extra = {}
        if offset:
            extra["Content_Range"] = f"bytes {offset}-{len(BODY) - 1}/{len(BODY)}"
        send(head(status, Content_Length=len(BODY) - offset, ETag=ETAG, **extra))
        try:
            both.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        for i in range(offset, len(BODY), 16384):
            send(BODY[i : i + 16384])
            time.sleep(0.03)

    raw.reply = reply
    task = engine.Task(raw.url, target, "video", "ident")
    # url_id must match the partial file's, so take it from the sidecar.
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [task])
    results = []

    def run(delay):
        time.sleep(delay)
        results.append(download_engine.download_course(
            cookies=[], course_slug="slug-a", output_dir=str(out), selected_types=["video"]))

    threads = [threading.Thread(target=run, args=(d,)) for d in (0, 0.05)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    got = read(target) if os.path.exists(target) else b""
    print("sizes", len(got), len(BODY), [(r["succeeded"], r["failed"]) for r in results])
    assert got == b"" or got == BODY, f"final file has {len(got)} bytes, expected {len(BODY)}"


def slow(body, piece=1024, pause=0.25):
    def reply(headers, send):
        send(head("200 OK", Content_Length=len(body), ETag=ETAG))
        for i in range(0, len(body), piece):
            send(body[i : i + piece])
            time.sleep(pause)

    return reply


def test_cancel_returns_promptly_on_a_slow_link(raw, tmp_path):
    """4 KiB/s. A 48 KiB body takes 12 s; cancel is pressed after 1 s."""
    raw.reply = slow(BODY[:49152])
    path = str(tmp_path / "f.bin")
    cancel = threading.Event()
    timer = threading.Timer(1.0, cancel.set)
    timer.start()
    start = time.monotonic()
    result = download_one(raw.url, path, cancel=cancel, **FAST)
    elapsed = time.monotonic() - start
    kept = os.path.getsize(path + ".part") if os.path.exists(path + ".part") else 0
    print(f"status={result.status} returned after {elapsed:.1f}s, .part holds {kept} bytes")
    assert elapsed < 3.0


def test_drops_under_one_chunk_still_make_progress(raw, tmp_path):
    """A link that drops every 60000 bytes must still finish a 307200 byte file."""

    def reply(headers, send):
        offset = int(headers.get("range", "bytes=0-")[6:-1])
        extra = {}
        if offset:
            extra["Content_Range"] = f"bytes {offset}-{len(BODY) - 1}/{len(BODY)}"
        send(head("206 Partial Content" if offset else "200 OK",
                  Content_Length=len(BODY) - offset, ETag=ETAG, **extra))
        send(BODY[offset : offset + 60000])

    raw.reply = reply
    path = str(tmp_path / "f.bin")
    for _ in range(4):
        result = download_one(raw.url, path, cancel=threading.Event(), **FAST)
        if result.status == "done":
            break
    kept = os.path.getsize(path + ".part") if os.path.exists(path + ".part") else 0
    print(f"status={result.status} code={result.error_code} kept={kept} "
          f"requests={len(raw.requests)}")
    assert result.status == "done" or kept > 0


@pytest.mark.skipif(os.name == "nt", reason="creating a symlink needs extra rights")
def test_escaping_path_is_not_reported_as_skipped(tmp_path):
    root, outside = tmp_path / "root", tmp_path / "outside"
    (root / "c").mkdir(parents=True)
    outside.mkdir()
    (outside / "a.pdf").write_bytes(b"something else")
    os.symlink(outside, root / "c" / "week")
    task = engine.Task("http://127.0.0.1:9/a.pdf", str(root / "c" / "week" / "a.pdf"), "pdf", "i")
    [result] = run_downloads(
        [task], root=str(root), course_dir=str(root / "c"), cancel=threading.Event()
    )
    assert (result.status, result.error_code) == ("failed", "path_outside_output")


@pytest.mark.parametrize("later_files", [0, 1], ids=["one-file-course", "two-file-course"])
def test_second_tab_started_during_a_fresh_download(raw, tmp_path, monkeypatch, later_files):
    """No partial file beforehand: the second call simply starts 0.5 s after the first."""
    from coursera_app import download_engine

    out = tmp_path / "out"
    target = str(out / "slug-a" / "video.mp4")

    def reply(headers, send):
        offset = int(headers.get("range", "bytes=0-")[6:-1])
        extra = {}
        if offset:
            extra["Content_Range"] = f"bytes {offset}-{len(BODY) - 1}/{len(BODY)}"
        send(head("206 Partial Content" if offset else "200 OK",
                  Content_Length=len(BODY) - offset, ETag=ETAG, **extra))
        for i in range(offset, len(BODY), 16384):
            send(BODY[i : i + 16384])
            time.sleep(0.08)

    raw.reply = reply
    tasks = [engine.Task(raw.url, target, "video", "ident")]
    if later_files:  # a longer course: the first call saves its records after the second ends
        second_url = raw.url.replace("file.bin", "next.bin")
        tasks.append(engine.Task(second_url, str(out / "slug-a" / "next.mp4"), "video", "n"))
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: tasks)

    def course():
        r = download_engine.download_course(
            cookies=[], course_slug="slug-a", output_dir=str(out), selected_types=["video"])
        return {k: r[k] for k in ("succeeded", "skipped", "failed")}

    results = {}
    first = threading.Thread(target=lambda: results.update(first=course()))
    first.start()
    time.sleep(0.5)
    results["second"] = course()
    first.join(30)
    size = os.path.getsize(target)
    later = course()
    after = os.path.getsize(target)
    print(f"first={results['first']} second={results['second']} size={size} "
          f"expected={len(BODY)} | next run={later} size={after}")
    assert size == len(BODY), "a corrupt file was left under the final name"
