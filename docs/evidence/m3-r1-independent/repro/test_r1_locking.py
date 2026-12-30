"""M3-R1 challenge probes: course and file locking. Synthetic data and loopback only.

Each test asserts the behaviour a user needs; a failure is a reproduction.
"""

from __future__ import annotations

import errno
import os
import random
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import head

from coursera_app import download_engine, engine, jobs, locks
from coursera_app.downloader import ItemResult, download_one
from coursera_app.errors import AppError, Cancelled
from coursera_app.services import course_service
from coursera_app.services.download_service import run_downloads

BODY = bytes(range(256)) * 1200
ETAG = '"v1"'
posix = pytest.mark.skipif(os.name == "nt", reason="uses POSIX signals")


def serve(piece=8192, pause=0.02):
    def reply(headers, send):
        start = int(headers.get("range", "bytes=0-")[6:].rstrip("-"))
        extra = {"Content_Range": f"bytes {start}-{len(BODY) - 1}/{len(BODY)}"} if start else {}
        send(head("206 Partial" if start else "200 OK", Content_Length=len(BODY) - start,
                  ETag=ETAG, **extra))
        for i in range(start, len(BODY), piece):
            send(BODY[i : i + piece])
            time.sleep(pause)

    return reply


CHILD = """
import sys, time
from coursera_app import download_engine, engine
url, out = sys.argv[1], sys.argv[2]
task = engine.Task(url, out + "/slug-a/video.mp4", "video", "ident")
engine.crawl_and_gather = lambda **kw: [task]
print("start", flush=True)
r = download_engine.download_course(cookies=[], course_slug="slug-a", output_dir=out,
                                    selected_types=["video"])
print(r["succeeded"], r["skipped"], r["failed"], flush=True)
"""


def spawn(code, *args):
    import coursera_app

    env = {**os.environ, "NO_PROXY": "127.0.0.1",
           "PYTHONPATH": str(Path(coursera_app.__file__).parents[1])}
    return subprocess.Popen([sys.executable, "-c", code, *args], env=env,  # noqa: S603
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def wait_for(predicate, seconds=10):
    end = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


@pytest.mark.parametrize("gap", [0.0, 0.1, 0.4])
def test_two_processes_one_course(raw, tmp_path, gap):
    raw.reply = serve()
    out = str(tmp_path / "out")
    first = spawn(CHILD, raw.url, out)
    time.sleep(gap)
    second = spawn(CHILD, raw.url, out)
    lines = []
    for p in (first, second):
        stdout, stderr = p.communicate(timeout=60)
        assert p.returncode == 0, stderr
        lines.append(stdout.split("\n")[1])
    assert Path(out, "slug-a", "video.mp4").read_bytes() == BODY
    assert sorted(lines) == ["0 1 0", "1 0 0"] and len(raw.requests) == 1


@posix
def test_killed_holder_releases_and_the_waiter_resumes(raw, tmp_path):
    raw.reply = serve(pause=0.05)
    out = str(tmp_path / "out")
    part = Path(out, "slug-a", "video.mp4.part")
    first = spawn(CHILD, raw.url, out)
    wait_for(lambda: part.exists() and part.stat().st_size > 30000)
    second = spawn(CHILD, raw.url, out)
    time.sleep(0.8)
    assert second.poll() is None, "the second process did not wait"
    first.send_signal(signal.SIGKILL)
    first.wait(10)
    stdout, stderr = second.communicate(timeout=60)
    assert second.returncode == 0, stderr
    assert stdout.split("\n")[1] == "1 0 0"
    assert Path(out, "slug-a", "video.mp4").read_bytes() == BODY
    assert "range" in raw.requests[-1]


@posix
def test_frozen_holder_is_waited_for_and_the_wait_can_be_cancelled(tmp_path):
    course = str(tmp_path / "c")
    holder = spawn("import sys,time\nfrom coursera_app.locks import course_lock\n"
                   "with course_lock(sys.argv[1]):\n print('held',flush=True); time.sleep(60)\n",
                   course)
    try:
        assert holder.stdout.readline().strip() == "held"
        holder.send_signal(signal.SIGSTOP)
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        start = time.monotonic()
        with pytest.raises(Cancelled):
            run_downloads([], root=str(tmp_path), course_dir=course, cancel=cancel)
        assert time.monotonic() - start < 2
    finally:
        holder.kill()
        holder.wait(10)
    with locks.course_lock(course):
        pass


@posix
def test_child_started_by_a_holder_does_not_keep_the_lock(tmp_path):
    course = str(tmp_path / "c")
    holder = spawn(
        "import subprocess,sys,time\nfrom coursera_app.locks import course_lock\n"
        "with course_lock(sys.argv[1]):\n"
        " p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(20)'],"
        "close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        " print(p.pid,flush=True); time.sleep(60)\n", course)
    child = int(holder.stdout.readline())
    holder.kill()
    holder.wait(10)
    try:
        cancel = threading.Event()
        threading.Timer(2, cancel.set).start()
        with locks.course_lock(course, cancel):
            pass
    finally:
        os.kill(child, signal.SIGKILL)


def test_job_manager_and_legacy_app_on_one_course(raw, tmp_path, monkeypatch):
    raw.reply = serve()
    out = str(tmp_path / "out")
    target = Path(out, "slug-a", "video.mp4")
    task = engine.Task(raw.url, str(target), "video", "ident")
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: [task])
    manager = jobs.JobManager(str(tmp_path / "app.db"), cookies=list, download_dir=out)
    legacy = []
    thread = threading.Thread(target=lambda: legacy.append(download_engine.download_course(
        cookies=[], course_slug="slug-a", output_dir=out, selected_types=["video"])))
    try:
        manager.start()
        job = manager.submit("slug-a", ["video"])
        thread.start()
        assert manager.wait(job, 30) == "done"
        thread.join(30)
        assert target.read_bytes() == BODY and len(raw.requests) == 1
    finally:
        assert manager.shutdown()


def test_shutdown_while_a_job_waits_for_the_course(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "crawl_and_gather", lambda **kw: pytest.fail("course is busy"))
    manager = jobs.JobManager(str(tmp_path / "app.db"), cookies=list,
                              download_dir=str(tmp_path / "out"))
    held, release = threading.Event(), threading.Event()

    def holder():
        with locks.course_lock(str(tmp_path / "out" / "slug-a")):
            held.set()
            release.wait(30)

    thread = threading.Thread(target=holder)
    thread.start()
    try:
        held.wait(5)
        manager.start()
        job = manager.submit("slug-a", ["video"])
        other = manager.submit("slug-b", ["video"])
        time.sleep(0.4)
        statuses = manager.job(job)["status"], manager.job(other)["status"]
        print("while waiting: {} | other: {}".format(*statuses))
        start = time.monotonic()
        assert manager.shutdown(10) and time.monotonic() - start < 3
        assert manager.job(job)["status"] == "interrupted"
    finally:
        release.set()
        thread.join(5)


def test_refresh_waits_for_a_running_download(tmp_path):
    course = tmp_path / "out" / "slug-a"
    (course / ".cache").mkdir(parents=True)
    held, release = threading.Event(), threading.Event()

    def holder():
        with locks.course_lock(str(course)):
            held.set()
            release.wait(30)

    t = threading.Thread(target=holder)
    t.start()
    held.wait(5)
    r = threading.Thread(target=course_service.refresh_structure,
                         args=("slug-a", str(tmp_path / "out")))
    r.start()
    time.sleep(0.5)
    assert r.is_alive()
    release.set()
    r.join(5)
    t.join(5)
    assert not r.is_alive() and (course / ".cache" / "download.lock").exists()


def test_stress_mixed_callers_never_deadlock_or_corrupt(raw, tmp_path):
    raw.reply = serve(piece=32768, pause=0.001)
    root = str(tmp_path / "out")
    errors, done = [], []

    def worker(n):
        rnd = random.Random(n)  # noqa: S311
        for _ in range(8):
            slug = rnd.choice(["a", "b"])
            course = os.path.join(root, slug)
            path = os.path.join(course, rnd.choice(["x.bin", "y.bin"]))
            cancel = threading.Event()
            if rnd.random() < 0.3:
                threading.Timer(rnd.random() * 0.1, cancel.set).start()
            task = engine.Task(raw.url, path, "other", "i")
            try:
                kind = rnd.choice(["run", "direct", "refresh", "regather"])
                if kind == "run":
                    run_downloads([task], root=root, course_dir=course, cancel=cancel)
                elif kind == "direct":
                    download_one(raw.url, path, cancel=cancel, base_delay=0.01)
                elif kind == "refresh":
                    course_service.refresh_structure(slug, root)
                else:
                    calls = []

                    def dl(u, p, calls=calls, **kw):
                        calls.append(1)
                        if len(calls) == 1 and not os.path.exists(p):
                            return ItemResult(p, "failed", "http_403")
                        return download_one(u, p, **kw)

                    def regather(course=course, task=task, cancel=cancel):
                        with locks.course_lock(course, cancel):  # as crawl_and_gather does
                            return [task]

                    run_downloads([task], root=root, course_dir=course, cancel=cancel,
                                  regather=regather, download=dl)
            except Cancelled:
                pass
            except Exception as exc:  # noqa: BLE001
                errors.append(repr(exc))
        done.append(n)

    threads = [threading.Thread(target=worker, args=(n,), daemon=True) for n in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(90)
    assert len(done) == 12, "deadlock or stall"
    assert not errors, errors[:3]
    for f in Path(root).rglob("*.bin"):
        assert f.read_bytes() == BODY, f
    for slug in "ab":  # nothing is left locked
        cancel = threading.Event()
        threading.Timer(2, cancel.set).start()
        with locks.course_lock(os.path.join(root, slug), cancel):
            pass


def test_unwritable_lock_location_fails_instead_of_hanging(tmp_path):
    course = tmp_path / "out" / "slug-a"
    course.mkdir(parents=True)
    (course / ".cache").write_text("a file where the folder should be")
    with pytest.raises(AppError) as info:
        download_engine.download_course(cookies=[], course_slug="slug-a",
                                        output_dir=str(tmp_path / "out"), selected_types=["video"])
    print("typed:", info.value.code)


@posix
@pytest.mark.parametrize("code", [errno.ENOLCK, errno.EOPNOTSUPP])
def test_filesystem_without_locks_does_not_wait_forever(tmp_path, monkeypatch, code):
    import fcntl

    def unsupported(*_a):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(fcntl, "flock", unsupported)
    cancel = threading.Event()
    threading.Timer(3, cancel.set).start()
    try:
        with locks.course_lock(str(tmp_path / "c"), cancel):
            pass
    except Cancelled:
        pytest.fail("waited until cancelled as if another download held the lock")
    except (AppError, OSError):
        pass  # an immediate error would be fine
