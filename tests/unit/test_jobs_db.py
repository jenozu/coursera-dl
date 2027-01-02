import errno
import sqlite3
import threading
import time

import pytest

from coursera_app import db, engine, jobs
from coursera_app.downloader import download_one
from coursera_app.errors import AuthExpired, BadResponse, InvalidSlug, StorageError
from coursera_app.services.download_service import summarize

pytestmark = pytest.mark.integration


class Env:
    """A job manager over a stubbed crawl; downloads go to the fake server."""

    def __init__(self, tmp_path, server, monkeypatch):
        self.tmp, self.server, self.managers = tmp_path, server, []
        self.names = ["a.mp4", "b.mp4"]
        for name in self.names:
            server.files[name] = name.encode() * 100_000
        monkeypatch.setattr(engine, "crawl", lambda c, s, o: {"slug": s})
        monkeypatch.setattr(engine, "gather_dl_tasks", self.gather)
        self.crawls = []

    def gather(self, outdir, course):
        self.crawls.append(course["slug"])
        return [
            {"url": f"{self.server.base_url}/files/{n}",
             "filename": f"{outdir}/{course['slug']}/{n}"}
            for n in self.names
        ]

    def manager(self, **kw):
        kw.setdefault("cookies", lambda: [
            {"name": "CAUTH", "value": "SECRET-CAUTH", "domain": ".coursera.org"}
        ])
        kw.setdefault("check", lambda: "valid")
        manager = jobs.JobManager(
            str(self.tmp / "data" / "app.db"), download_dir=str(self.tmp / "dl"), **kw
        )
        self.managers.append(manager)
        return manager


@pytest.fixture
def env(tmp_path, fake_coursera, monkeypatch):
    environment = Env(tmp_path, fake_coursera, monkeypatch)
    yield environment
    for manager in environment.managers:
        manager.shutdown(5)


def _wait_for(condition, timeout=10):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.01)


def test_job_moves_queued_crawling_downloading_done(env, monkeypatch):
    seen = []
    move = jobs.JobManager._move

    def spy(self, conn, job_id, to, *args, **kwargs):
        seen.append(to)
        return move(self, conn, job_id, to, *args, **kwargs)

    monkeypatch.setattr(jobs.JobManager, "_move", spy)
    m = env.manager()
    job = m.submit("c", ["video"])
    assert m.job(job)["status"] == "queued"
    m.start()
    assert m.wait(job) == "done"
    assert seen == ["crawling", "downloading", "done"]
    assert [(i["rel_path"], i["status"], i["bytes_done"]) for i in m.items(job)] == [
        ("c/a.mp4", "done", 500_000),
        ("c/b.mp4", "done", 500_000),
    ]
    assert m.job(job)["finished_at"] and m.job(job)["started_at"]
    assert [e["message"] for e in m.events(job)] == ["queued", "crawling", "downloading", "done"]


def test_illegal_transition_is_refused(env):
    m = env.manager()
    job = m.submit("c", ["video"])
    with pytest.raises(jobs.JobError), db.transaction(m.db_path) as conn:
        m._move(conn, job, "done")
    assert m.job(job)["status"] == "queued"


@pytest.mark.parametrize("status", ["crawling", "downloading"])
def test_restart_marks_running_jobs_interrupted(env, status):
    m = env.manager()
    job = m.submit("c", ["video"])
    waiting = m.submit("d", ["video"])
    with db.transaction(m.db_path) as conn:
        conn.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job))
        conn.execute(
            "INSERT INTO items (job_id, url_hash, rel_path, kind, status) "
            "VALUES (?, 'h', 'c/a.mp4', 'video', 'downloading')",
            (job,),
        )
    m.shutdown()  # stands in for the process dying: the row is still running
    again = env.manager()
    assert again.job(job)["status"] == "interrupted"
    assert [i["status"] for i in again.items(job)] == ["interrupted"]
    assert again.job(waiting)["status"] == "queued"


def test_second_manager_on_the_same_database_is_refused(env):
    m = env.manager()
    with pytest.raises(StorageError):
        env.manager()
    m.shutdown()
    env.manager()


def test_same_course_never_runs_twice_concurrently(env):
    active, peak = [], []
    lock = threading.Lock()

    def slow(url, path, **kw):
        with lock:
            active.append(path)
            peak.append(len(active))
        time.sleep(0.1)
        result = download_one(url, path, **kw)
        with lock:
            active.remove(path)
        return result

    m = env.manager(download=slow)
    first, second = m.submit("c", ["video"]), m.submit("c", ["video", "subtitle"])
    m.start()
    assert m.wait(first) == "done" and m.wait(second) == "done"
    assert max(peak) == 1
    assert [i["status"] for i in m.items(second)] == ["skipped", "skipped"]


def test_database_refuses_two_running_jobs_for_one_course(env):
    m = env.manager()
    first, second = m.submit("c", ["video"]), m.submit("c", ["video", "subtitle"])
    with db.transaction(m.db_path) as conn:
        m._move(conn, first, "crawling")
    with pytest.raises(Exception, match="UNIQUE"), db.transaction(m.db_path) as conn:
        m._move(conn, second, "crawling")


def test_summary_with_failed_item_is_done_with_errors(env):
    assert summarize([{"status": "done"}, {"status": "failed"}])["state"] == "done_with_errors"
    env.server.faults["/files/b.mp4"] = [{"status": 404}] * 2  # also after the re-gather
    m = env.manager()
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "done_with_errors"
    assert [(i["status"], i["error_code"]) for i in m.items(job)] == [
        ("done", None),
        ("failed", "http_404"),
    ]
    assert len(env.crawls) == 2  # exactly one re-gather
    retry = m.retry_failed(job)
    assert m.wait(retry) == "done"
    assert [i["status"] for i in m.items(retry)] == ["skipped", "done"]
    with pytest.raises(jobs.JobError):
        m.retry_failed(retry)


def test_cancel_during_slow_download(env):
    env.server.faults["/files/a.mp4"] = [{"trickle": 0.2}]
    m = env.manager()
    m.start()
    job = m.submit("c", ["video"])
    part = env.tmp / "dl" / "c" / "a.mp4.part"
    _wait_for(lambda: part.exists() and part.stat().st_size > 0)
    started = time.monotonic()
    assert m.cancel(job) is True
    assert m.wait(job) == "cancelled"
    assert time.monotonic() - started < 1.5
    assert [i["status"] for i in m.items(job)] == ["cancelled", "cancelled"]
    assert 0 < part.stat().st_size < 500_000
    assert m.cancel(job) is False
    before = set(threading.enumerate())
    assert m.shutdown(5) is True
    assert not [t for t in threading.enumerate() if t.name == "jobs"]
    assert threading.active_count() <= len(before)
    # a later run resumes the partial file
    again = env.manager()
    again.start()
    retry = again.retry_failed(job)
    assert again.wait(retry) == "done"
    assert any(h.get("Range") for p, h in env.server.requests if p == "/files/a.mp4")
    assert (env.tmp / "dl" / "c" / "a.mp4").read_bytes() == env.server.files["a.mp4"]


def test_cancel_queued_job(env):
    m = env.manager()
    job = m.submit("c", ["video"])
    assert m.cancel(job) is True
    assert m.job(job)["status"] == "cancelled"
    m.start()
    time.sleep(0.1)
    assert env.crawls == []


def test_cancel_during_crawl_cleans_up_temporary_files(env, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def crawl(cookie_file, slug, outdir):
        entered.set()
        release.wait(5)
        return {"slug": slug}

    monkeypatch.setattr(engine, "crawl", crawl)
    m = env.manager()
    m.start()
    job = m.submit("c", ["video"])
    assert entered.wait(5)
    m.cancel(job)
    release.set()
    assert m.wait(job) == "cancelled"
    assert m.items(job) == [] and env.server.paths() == []
    assert list((env.tmp / "cookie-tmp").iterdir()) == []


def test_shutdown_while_running_marks_interrupted(env):
    env.server.faults["/files/a.mp4"] = [{"trickle": 0.2}]
    m = env.manager()
    m.start()
    job = m.submit("c", ["video"])
    _wait_for(lambda: env.server.paths() != [])
    assert m.shutdown(10) is True
    assert env.manager().job(job)["status"] == "interrupted"


def test_disk_full_fails_the_job(env):
    def full(url, path, **kw):
        raise OSError(errno.ENOSPC, "No space left on device")

    m = env.manager(download=full)
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "failed"
    assert m.job(job)["error_code"] == "disk_full"
    assert [i["status"] for i in m.items(job)] == ["failed", "failed"]


# roadmap 3.5: an expired sign-in pauses the queue instead of failing it


class Sign:
    """A sign-in whose state the test controls, standing in for the session check."""

    def __init__(self, ok=True):
        self.ok, self.checks = ok, 0

    def check(self):
        self.checks += 1
        return "valid" if self.ok else "expired"


def _states(manager):
    return [(j["status"], j["paused"]) for j in manager.jobs()]


def test_expiry_mid_queue_pauses_the_remaining_jobs_and_they_run_after_resume(env):
    sign, expired = Sign(), []

    def expire_during_first_job(url, path, **kw):
        if not expired:
            expired.append(True)
            sign.ok = False  # the first job's signed addresses still work
        return download_one(url, path, **kw)

    m = env.manager(check=sign.check, download=expire_during_first_job)
    ids = [m.submit(slug, ["video"]) for slug in ("one", "two", "three")]
    m.start()
    assert m.wait(ids[0]) == "done"
    assert m.wait(ids[1]) == "queued" and m.wait(ids[2]) == "queued"
    assert _states(m) == [("done", None), ("queued", "auth"), ("queued", "auth")]
    assert m.job(ids[1])["error_code"] == "paused_auth" and m.job(ids[1])["finished_at"] is None
    assert [e["message"] for e in m.events(ids[2])] == ["queued", "paused: auth"]
    time.sleep(0.2)
    assert sign.checks == 2 and env.crawls == ["one"]  # nothing more is attempted while paused

    sign.ok = True
    assert m.resume() == 2
    assert m.wait(ids[1]) == "done" and m.wait(ids[2]) == "done"
    assert _states(m) == [("done", None)] * 3
    assert m.job(ids[1])["error_code"] is None


@pytest.mark.parametrize("where", ["cookies", "crawl"])
def test_expiry_raised_by_the_cookies_or_the_crawl_pauses(env, monkeypatch, where):
    state = {"ok": False}
    real_gather = engine.crawl_and_gather

    def cookies():
        if where == "cookies" and not state["ok"]:
            raise AuthExpired("Your Coursera session has expired.")
        return [{"name": "CAUTH", "value": "v", "domain": ".coursera.org"}]

    def gather(**kw):
        if where == "crawl" and not state["ok"]:
            raise AuthExpired("Your Coursera session has expired.")
        return real_gather(**kw)

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    expired = []
    m = env.manager(cookies=cookies, on_auth_expired=lambda _: expired.append(True))
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "queued" and m.job(job)["paused"] == "auth" and expired == [True]
    state["ok"] = True
    m.resume()
    assert m.wait(job) == "done"


def test_expiry_while_refreshing_addresses_pauses_and_keeps_finished_files(env, monkeypatch):
    state = {"ok": True, "armed": True}
    real_gather = engine.crawl_and_gather

    def gather(**kw):
        if kw["refresh"] and not state["ok"]:
            raise AuthExpired("Your Coursera session has expired.")
        return real_gather(**kw)

    def second_file_refused(url, path, **kw):
        if path.endswith("b.mp4") and state["armed"]:
            state["ok"] = state["armed"] = False
            env.server.faults["/files/b.mp4"] = [{"status": 403}]
        return download_one(url, path, **kw)

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    m = env.manager(download=second_file_refused)
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "queued" and m.job(job)["paused"] == "auth"
    assert [(i["status"], i["error_code"]) for i in m.items(job)] == [
        ("done", None), ("queued", None)
    ]
    state["ok"] = True
    m.resume()
    assert m.wait(job) == "done"
    assert [i["status"] for i in m.items(job)] == ["skipped", "done"]


def test_cancelling_a_paused_job_settles_its_unfinished_items(env):
    def refused(url, path, **kw):
        raise AuthExpired("Your Coursera session has expired.")

    m = env.manager(download=refused)
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "queued" and m.job(job)["paused"] == "auth"
    assert [i["status"] for i in m.items(job)] == ["queued", "queued"]
    assert m.cancel(job)
    assert [i["status"] for i in m.items(job)] == ["cancelled", "cancelled"]


def test_partly_read_refresh_with_an_expired_sign_in_pauses(env, monkeypatch):
    sign = Sign()
    real_gather = engine.crawl_and_gather

    def gather(**kw):
        if not kw["refresh"]:
            return real_gather(**kw)
        sign.ok = False  # expired during the refresh: the engine returns less, without raising
        kw["on_partial"]()
        return []

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    env.server.faults["/files/b.mp4"] = [{"status": 403}]
    m = env.manager(check=sign.check)
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "queued" and m.job(job)["paused"] == "auth"


def test_failed_refresh_with_an_expired_sign_in_pauses(env, monkeypatch):
    sign = Sign()
    real_gather = engine.crawl_and_gather

    def gather(**kw):
        if not kw["refresh"]:
            return real_gather(**kw)
        sign.ok = False
        raise BadResponse("Coursera returned an unexpected reply.")

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    env.server.faults["/files/b.mp4"] = [{"status": 403}]
    m = env.manager(check=sign.check)
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "queued" and m.job(job)["paused"] == "auth"


def test_cancel_during_the_check_after_a_failed_download_is_honoured(env):
    checks = []

    def check():
        checks.append(1)
        if len(checks) == 2:  # the check that follows the failed file
            assert m.cancel(job)
        return "valid"

    env.server.faults["/files/b.mp4"] = [{"status": 404}] * 2
    m = env.manager(check=check)
    job = m.submit("c", ["video"])
    m.start()
    assert m.wait(job) == "cancelled" and len(checks) == 2


def test_partly_read_course_with_an_expired_sign_in_pauses(env, monkeypatch):
    sign = Sign()

    def gather(**kw):
        sign.ok = False
        kw["on_partial"]()
        return []

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    m = env.manager(check=sign.check)
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "queued" and m.job(job)["paused"] == "auth"


def test_reconnect_while_the_old_sign_in_is_failing_does_not_strand_the_job(env, monkeypatch):
    real_gather = engine.crawl_and_gather
    attempts = []

    def gather(**kw):
        attempts.append(1)
        if len(attempts) == 1:
            m.resume()  # the user reconnects while this crawl is still using the old cookies
            raise AuthExpired("Your Coursera session has expired.")
        return real_gather(**kw)

    monkeypatch.setattr(engine, "crawl_and_gather", gather)
    m = env.manager()
    job = m.submit("c", ["video"])
    m.start()
    _wait_for(lambda: m.job(job)["status"] == "done")
    assert len(attempts) == 2


def test_paused_job_survives_a_restart_and_can_be_cancelled(env):
    sign = Sign(ok=False)
    m = env.manager(check=sign.check)
    m.start()
    first, second = m.submit("c", ["video"]), m.submit("d", ["video"])
    assert m.wait(first) == "queued" and m.wait(second) == "queued"
    assert m.submit("c", ["video"]) == first  # not queued twice
    with pytest.raises(jobs.JobError):
        m.retry_failed(first)
    m.shutdown()

    again = env.manager(check=sign.check)
    assert _states(again) == [("queued", "auth")] * 2
    assert again.cancel(second) and again.job(second)["status"] == "cancelled"
    assert again.job(second)["error_code"] is None and again.job(second)["paused"] is None
    again.start()
    sign.ok = True
    assert again.resume() == 1
    assert again.wait(first) == "done"


def test_no_secret_reaches_the_database(env):
    env.names = ["a.mp4?Signature=SECRET-SIG&Key-Pair-Id=SECRET-KEY"]
    env.server.files["a.mp4"] = b"x" * 10
    original = env.gather

    def gather(outdir, course):
        tasks = original(outdir, course)
        for t in tasks:
            t["filename"] = t["filename"].split("?")[0]
        return tasks

    engine.gather_dl_tasks = gather  # restored by the env fixture's monkeypatch
    m = env.manager()
    m.start()
    assert m.wait(m.submit("c", ["video"])) == "done"
    m.shutdown()
    stored = b"".join(p.read_bytes() for p in (env.tmp / "data").iterdir() if p.is_file())
    stored += b"".join(p.read_bytes() for p in (env.tmp / "dl").rglob("*") if p.is_file())
    assert b"SECRET" not in stored


@pytest.mark.parametrize(
    ("slug", "types", "error"),
    [("../x", ["video"], InvalidSlug), ("c", [], jobs.JobError), ("c", ["nope"], jobs.JobError)],
)
def test_bad_submissions_are_refused(env, slug, types, error):
    m = env.manager()
    with pytest.raises(error):
        m.submit(slug, types)
    assert m.jobs() == []


def test_file_known_to_be_truncated_is_reported_failed(env):
    target = env.tmp / "dl" / "c" / "a.mp4"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"x" * 10)
    env.server.faults["/files/a.mp4"] = [{"drop": 100_000}] + [{"status": 500}] * 3
    m = env.manager(download=lambda u, p, **kw: download_one(u, p, base_delay=0.01, **kw))
    m.start()
    job = m.submit("c", ["video"])
    assert m.wait(job) == "done_with_errors"
    assert m.items(job)[0]["status"] == "failed"


def test_lost_final_write_does_not_block_the_queue(env, monkeypatch):
    end = jobs.JobManager._end
    failures = [sqlite3.OperationalError("disk I/O error") for _ in range(2)]

    def flaky(self, *args, **kw):
        if failures:
            raise failures.pop()
        return end(self, *args, **kw)

    monkeypatch.setattr(jobs.JobManager, "_end", flaky)
    m = env.manager()
    first = m.submit("c", ["video"])
    second = m.submit("c", ["video", "subtitle"])
    other = m.submit("d", ["video"])
    m.start()
    assert m.wait(other) == "done"
    assert [m.job(j)["status"] for j in (first, second)] == ["interrupted", "done"]
