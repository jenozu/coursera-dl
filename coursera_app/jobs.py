"""In-process job manager (roadmap 2.5, 4.3).

One worker thread, one job at a time, a ``threading.Event`` per job for cancel.

    queued -> crawling -> downloading -> done | done_with_errors
    queued | crawling | downloading -> cancelled
    crawling | downloading -> failed | interrupted
    crawling | downloading -> queued, paused: the sign-in expired (roadmap 3.5)

A waiting job is a ``queued`` row; its ``error_code`` says why it waits:

* ``paused_auth``: the sign-in expired. The worker passes over it until ``resume``; an expiry
  holds the running job and every waiting one instead of failing them. ``paused == "auth"``.
* ``paused_user``: the user paused it, until ``resume_job``. ``paused == "user"``. Partial files
  stay on disk, so the download continues where it stopped.
* ``course_busy``: another download holds the course folder. Other jobs keep running and this
  one is tried again shortly. ``waiting == "course_busy"``.

On startup, jobs left in ``crawling``/``downloading`` become ``interrupted``. Queued jobs stay
queued until ``start``. Cookies are asked for when a job runs and are never written here; no
URL is stored. A second manager on the same database is refused.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from collections.abc import Callable, Sequence

from coursera_app import db, engine, netguard, tmpstore
from coursera_app.downloader import ItemResult, download_one, url_id
from coursera_app.errors import AppError, AuthExpired, CourseBusy, StorageError
from coursera_app.locks import course_lock
from coursera_app.logging_setup import redact
from coursera_app.security import check_course_path, safe_course_dir, validate_slug
from coursera_app.services import auth_service
from coursera_app.services.download_service import run_downloads, summarize
from coursera_app.settings import KNOWN_TYPES

log = logging.getLogger(__name__)

TRANSITIONS = {
    "queued": {"crawling", "cancelled"},
    "crawling": {"downloading", "queued", "failed", "cancelled", "interrupted"},
    "downloading": {"done", "done_with_errors", "queued", "failed", "cancelled", "interrupted"},
}
RUNNING = ("crawling", "downloading")
RETRYABLE = ("done_with_errors", "failed", "cancelled", "interrupted")
PAUSED = "paused_auth"  # error_code of a queued job held until the user reconnects
PAUSED_USER = "paused_user"  # held until the user resumes it
_PAUSED_MESSAGE = "Your Coursera session has expired. Reconnect to continue."
_BUSY_RETRY = 2.0  # seconds between tries for a course another download is using
_JOB_SQL = (
    "SELECT *, CASE WHEN status = 'queued' AND error_code = 'paused_auth' THEN 'auth' "
    "WHEN status = 'queued' AND error_code = 'paused_user' THEN 'user' END AS paused, "
    "CASE WHEN status = 'queued' AND error_code = 'course_busy' THEN 'course_busy' END "
    "AS waiting FROM jobs"
)
_MAX_EVENTS = 5000
_PROGRESS_SECONDS = 0.5


class JobError(ValueError):
    """The request does not fit the job's current state."""


class JobManager:
    def __init__(
        self,
        db_path: str = "data/app.db",
        *,
        cookies: Callable[[], Sequence[dict]],
        download_dir: str,
        max_age: float | None = None,
        download: Callable[..., ItemResult] = download_one,
        check: Callable[[], str] | None = None,
        sign_in: Callable[[], object] | None = None,
        on_auth_expired: Callable[[object], object] | None = None,
        crawl_timeout: float | None = None,
    ) -> None:
        self.db_path = os.path.abspath(db_path)
        self.download_dir = os.path.abspath(download_dir)
        self._cookies = cookies
        # Every job checks the sign-in first; 'valid', 'expired' or 'network_error'.
        self._check = check or (lambda: auth_service.check_cookies(self._cookies()))
        self._max_age = engine.cache.MAX_AGE_SECONDS if max_age is None else max_age
        # ``sign_in`` names the current sign-in; ``on_auth_expired`` is told which one failed.
        self._sign_in = sign_in or (lambda: None)
        self._on_auth_expired = on_auth_expired
        self._resumes = 0  # counts reconnects, to spot a failure from an earlier sign-in
        self._download = download
        self.crawl_timeout = crawl_timeout
        self._pausing: int | None = None  # the running job the user asked to pause
        self._busy: dict[int, float] = {}  # job waiting for its course -> when to try again
        self._mutex = threading.Lock()  # guards claiming, cancelling and _current
        self._current: tuple[int, threading.Event] | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock_fd: int | None = os.open(self.db_path + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                locked = tmpstore._try_lock(self._lock_fd)
            except OSError as exc:
                raise StorageError(
                    f"File locking does not work in {os.path.dirname(self.db_path)}."
                ) from exc
            if not locked:
                raise StorageError("Another copy of the app is already using this database.")
            db.connect(self.db_path).close()
            self._recover()
            engine.sweep_cookie_files()
        except BaseException:
            self._release()
            raise

    @classmethod
    def for_session(
        cls, store: auth_service.SessionStore, db_path: str = "data/app.db", **kwargs
    ) -> JobManager:
        """A manager that follows one session: reconnecting resumes the paused jobs."""
        manager = cls(
            db_path,
            cookies=store.cookies,
            check=lambda: auth_service.check_session(store),
            sign_in=store.generation,
            on_auth_expired=store.mark_expired,
            **kwargs,
        )
        store.on_valid(manager.resume)
        if store.status()["last_check"] == "valid":
            manager.resume()
        return manager

    # ---------- public ----------

    def start(self) -> None:
        if self._lock_fd is None:
            raise JobError("This job manager has been shut down.")
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="jobs", daemon=True)
            self._thread.start()

    def submit(
        self,
        slug: str,
        types: list[str],
        items: Sequence[str] | None = None,
        title: str | None = None,
    ) -> int:
        """Queue a job. The same course and selection already waiting is returned, not repeated.

        ``items`` limits the job to those files (``url_id`` values from a materials listing).
        """
        validate_slug(slug)
        wanted = sorted(set(types))
        if not wanted or set(wanted) - KNOWN_TYPES:
            raise JobError(f"Choose at least one of: {', '.join(sorted(KNOWN_TYPES))}")
        if items is not None and not items:
            raise JobError("Choose at least one file.")
        chosen = None if items is None else json.dumps(sorted(set(items)))
        with db.transaction(self.db_path) as conn:
            waiting = conn.execute(
                "SELECT id FROM jobs WHERE status = 'queued' AND slug = ? AND types_json = ? "
                "AND items_json IS ?",
                (slug, json.dumps(wanted), chosen),
            ).fetchone()
            if waiting:
                return waiting["id"]
            job_id = conn.execute(
                "INSERT INTO jobs (slug, types_json, items_json, title) VALUES (?, ?, ?, ?)",
                (slug, json.dumps(wanted), chosen, title),
            ).lastrowid
            self._event(conn, job_id, "info", "queued")
        self._wake.set()
        return job_id

    def cancel(self, job_id: int) -> bool:
        """Cancel a queued or running job. False if there was nothing left to cancel."""
        with self._mutex:
            if self._current and self._current[0] == job_id:
                self._pausing = None  # a cancel overrides a pause still being carried out
                self._current[1].set()
                return True
            with db.transaction(self.db_path) as conn:
                row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if row is None or row["status"] != "queued":
                    return False
                conn.execute(  # a paused job may already have items
                    "UPDATE items SET status = 'cancelled' WHERE job_id = ? AND status = 'queued'",
                    (job_id,),
                )
                self._move(conn, job_id, "cancelled")
        return True

    def pause(self, job_id: int) -> bool:
        """Hold a queued or running job until ``resume_job``. False if it cannot be paused."""
        with self._mutex:
            if self._current and self._current[0] == job_id:
                if self._current[1].is_set():
                    return self._pausing == job_id  # already being cancelled or paused
                self._pausing = job_id
                self._current[1].set()
                return True
            with db.transaction(self.db_path) as conn:
                row = conn.execute(
                    "SELECT status, error_code FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if row is None or row["status"] != "queued":
                    return False
                if row["error_code"] != PAUSED_USER:
                    conn.execute(
                        "UPDATE jobs SET error_code = ?, error_msg = NULL WHERE id = ?",
                        (PAUSED_USER, job_id),
                    )
                    self._event(conn, job_id, "info", "paused")
        return True

    def resume_job(self, job_id: int) -> bool:
        """Put a paused job back in the queue. False if it was not paused."""
        with self._mutex:
            with db.transaction(self.db_path) as conn:
                changed = conn.execute(
                    "UPDATE jobs SET error_code = NULL, error_msg = NULL WHERE id = ? "
                    "AND status = 'queued' AND error_code IN (?, ?)",
                    (job_id, PAUSED_USER, PAUSED),
                ).rowcount
                if changed:
                    self._event(conn, job_id, "info", "resumed")
        self._wake.set()
        return bool(changed)

    def remove(self, job_id: int) -> bool:
        """Drop a finished job from the history. Downloaded files are not touched."""
        with self._mutex, db.transaction(self.db_path) as conn:
            return bool(
                conn.execute(
                    "DELETE FROM jobs WHERE id = ? AND status NOT IN "
                    "('queued', 'crawling', 'downloading')",
                    (job_id,),
                ).rowcount
            )

    def resume(self) -> int:
        """Put the jobs paused for sign-in back in the queue. Returns how many."""
        with self._mutex:
            if self._lock_fd is None:  # shut down: the database is no longer ours
                return 0
            self._resumes += 1
            with db.transaction(self.db_path) as conn:
                rows = conn.execute(
                    "SELECT id FROM jobs WHERE status = 'queued' AND error_code = ?", (PAUSED,)
                ).fetchall()
                for row in rows:
                    conn.execute(
                        "UPDATE jobs SET error_code = NULL, error_msg = NULL WHERE id = ?",
                        (row["id"],),
                    )
                    self._event(conn, row["id"], "info", "resumed")
        self._wake.set()
        return len(rows)

    def retry_failed(self, job_id: int) -> int:
        """Queue the same course and selection again; files already complete are skipped."""
        job = self.job(job_id)
        if job is None or job["status"] not in RETRYABLE:
            raise JobError("Only a finished job with something left to do can be retried.")
        chosen = None if job["items_json"] is None else json.loads(job["items_json"])
        return self.submit(job["slug"], json.loads(job["types_json"]), chosen, job["title"])

    def shutdown(self, timeout: float = 45.0) -> bool:
        """Stop the worker; a running job becomes ``interrupted``. False if it did not stop."""
        self._stop.set()
        with self._mutex:
            if self._current:
                self._current[1].set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                log.warning("The job worker is still busy; the database stays locked.")
                return False
        self._release()
        return True

    def job(self, job_id: int) -> dict | None:
        rows = self._query(f"{_JOB_SQL} WHERE id = ?", (job_id,))
        return rows[0] if rows else None

    def jobs(self) -> list[dict]:
        return self._query(f"{_JOB_SQL} ORDER BY id")

    def busy(self) -> bool:
        """True while a job is running."""
        with self._mutex:
            return self._current is not None

    def progress(self) -> dict[int, dict]:
        """Per job: how many files in each item status, bytes received, and the file in hand."""
        out: dict[int, dict] = {}
        for row in self._query(
            "SELECT job_id, status, COUNT(*) AS n, SUM(bytes_done) AS done FROM items "
            "GROUP BY job_id, status"
        ):
            entry = out.setdefault(row["job_id"], {"files": {}, "bytes_done": 0, "current": None})
            entry["files"][row["status"]] = row["n"]
            entry["bytes_done"] += row["done"] or 0
        for row in self._query(
            "SELECT job_id, rel_path, bytes_done, bytes_total FROM items "
            "WHERE status = 'downloading'"
        ):
            out[row["job_id"]]["current"] = {
                "path": row["rel_path"],
                "bytes_done": row["bytes_done"],
                "bytes_total": row["bytes_total"],
            }
        return out

    def recent_events(self, after: int = 0, limit: int = 200) -> list[dict]:
        """The newest events with an id above ``after``, oldest first."""
        rows = self._query(
            "SELECT * FROM events WHERE id > ? ORDER BY id DESC LIMIT ?", (after, limit)
        )
        return rows[::-1]

    def items(self, job_id: int) -> list[dict]:
        return self._query("SELECT * FROM items WHERE job_id = ? ORDER BY id", (job_id,))

    def events(self, job_id: int) -> list[dict]:
        return self._query("SELECT * FROM events WHERE job_id = ? ORDER BY id", (job_id,))

    def wait(self, job_id: int, timeout: float = 30.0) -> str:
        """Block until the job is paused, or neither queued nor running; return its status."""
        deadline = time.monotonic() + timeout
        while True:
            job = self.job(job_id)
            status = job["status"]
            waiting = status in ("queued", *RUNNING) and not job["paused"]
            if not waiting or time.monotonic() > deadline:
                return status
            time.sleep(0.02)

    # ---------- storage ----------

    def _release(self) -> None:
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    def _query(self, sql: str, args: tuple = ()) -> list[dict]:
        conn = db.open_connection(self.db_path)
        try:
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()

    def _event(self, conn: sqlite3.Connection, job_id: int, level: str, message: str) -> None:
        last = conn.execute(
            "INSERT INTO events (level, job_id, message) VALUES (?, ?, ?)",
            (level, job_id, redact(message)),
        ).lastrowid
        conn.execute("DELETE FROM events WHERE id <= ?", (last - _MAX_EVENTS,))

    def _move(
        self,
        conn: sqlite3.Connection,
        job_id: int,
        to: str,
        code: str | None = None,
        message: str | None = None,
        *,
        quiet: bool = False,
    ) -> None:
        old = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()["status"]
        if to not in TRANSITIONS.get(old, ()):
            raise JobError(f"A job cannot go from {old} to {to}.")
        conn.execute(
            "UPDATE jobs SET status = ?, error_code = ?, error_msg = ?, "
            "started_at = CASE WHEN ? = 'crawling' THEN datetime('now') ELSE started_at END, "
            "finished_at = CASE WHEN ? THEN datetime('now') END WHERE id = ?",
            (to, code, redact(message) if message else None, to, to not in TRANSITIONS, job_id),
        )
        if quiet:
            return
        event = {PAUSED: "paused: auth", PAUSED_USER: "paused"}.get(code, code or to)
        self._event(conn, job_id, "error" if to == "failed" else "info", event)

    def _pause(
        self, job_id: int, cancel: threading.Event, resumes: int, sign_in: object
    ) -> None:
        """The sign-in expired: hold this job and every waiting one until it is renewed."""
        with self._mutex:
            if cancel.is_set():
                self._halt(job_id)
                return
            # A reconnect since this job began: it failed with the old sign-in, so run it again.
            hold = resumes == self._resumes and sign_in == self._sign_in()
            with db.transaction(self.db_path) as conn:
                conn.execute(
                    "UPDATE items SET status = 'queued', error_code = NULL WHERE job_id = ? "
                    "AND (status IN ('queued', 'downloading') OR error_code = 'auth_expired')",
                    (job_id,),
                )
                self._move(conn, job_id, "queued", PAUSED if hold else None,
                           _PAUSED_MESSAGE if hold else None)
                self._drop_repeats(conn, job_id)
                others = conn.execute(
                    "SELECT id FROM jobs WHERE status = 'queued' AND error_code IS NULL "
                    "AND id != ?",
                    (job_id,),
                ).fetchall()
                for row in others if hold else []:
                    conn.execute(
                        "UPDATE jobs SET error_code = ?, error_msg = ? WHERE id = ?",
                        (PAUSED, _PAUSED_MESSAGE, row["id"]),
                    )
                    self._event(conn, row["id"], "info", "paused: auth")
            self._current = None  # a later cancel acts on the queued row
            if hold and self._on_auth_expired:
                self._on_auth_expired(sign_in)

    def _drop_repeats(self, conn: sqlite3.Connection, job_id: int) -> None:
        """Cancel waiting jobs that repeat ``job_id``, which is now waiting again itself."""
        rows = conn.execute(
            "SELECT other.id FROM jobs AS this JOIN jobs AS other ON other.slug = this.slug "
            "AND other.types_json = this.types_json AND other.items_json IS this.items_json "
            "WHERE this.id = ? AND other.id != this.id AND other.status = 'queued'",
            (job_id,),
        ).fetchall()
        for row in rows:
            self._move(conn, row["id"], "cancelled")

    def _halt(self, job_id: int) -> None:
        """Settle a job whose cancel event is set. The caller holds the mutex."""
        if self._pausing == job_id:  # also when the app is closing: it stays paused
            self._pausing = None
            with db.transaction(self.db_path) as conn:
                conn.execute(
                    "UPDATE items SET status = 'queued', error_code = NULL WHERE job_id = ? "
                    "AND status IN ('queued', 'downloading', 'cancelled', 'interrupted')",
                    (job_id,),
                )
                self._move(conn, job_id, "queued", PAUSED_USER)
                self._drop_repeats(conn, job_id)
        else:
            self._end(job_id, "interrupted" if self._stop.is_set() else "cancelled")

    def _finish(
        self,
        job_id: int,
        cancel: threading.Event,
        to: str,
        code: str | None = None,
        message: str | None = None,
    ) -> None:
        """Record the outcome, unless a cancel or pause was accepted first."""
        with self._mutex:
            if cancel.is_set():
                self._halt(job_id)
            else:
                self._end(job_id, to, code, message)
            self._current = None  # from here a cancel acts on the stored row, and finds it final

    def _end(self, job_id: int, to: str, code: str | None = None, message: str | None = None):
        """Move to a final state and settle every item that had not finished."""
        item_status = to if to in ("cancelled", "interrupted") else "failed"
        with db.transaction(self.db_path) as conn:
            conn.execute(
                "UPDATE items SET status = ?, error_code = ? "
                "WHERE job_id = ? AND status IN ('queued', 'downloading')",
                (item_status, code, job_id),
            )
            self._move(conn, job_id, to, code, message)

    def _recover(self) -> None:
        with db.transaction(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE status IN ('crawling', 'downloading')"
            ).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE items SET status = 'interrupted' "
                    "WHERE job_id = ? AND status IN ('queued', 'downloading')",
                    (row["id"],),
                )
                self._move(conn, row["id"], "interrupted")

    # ---------- worker ----------

    def _claim(self) -> tuple[dict, threading.Event] | None:
        with self._mutex:
            if self._stop.is_set():
                return None
            # Only this thread runs jobs, so a row still "running" here lost its final write.
            self._recover()
            now = time.monotonic()
            with db.transaction(self.db_path) as conn:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE status = 'queued' "
                    "AND (error_code IS NULL OR error_code = 'course_busy') ORDER BY id"
                ).fetchall()
                row = next((r for r in rows if self._busy.get(r["id"], 0) <= now), None)
                if row is None:
                    return None
                self._move(conn, row["id"], "crawling", quiet=row["id"] in self._busy)
            cancel = threading.Event()
            self._current = (row["id"], cancel)
            self._pausing = None
            return dict(row), cancel

    def _wait_for_course(self, job: dict, cancel: threading.Event) -> None:
        """Another download holds the course folder: let other jobs go first."""
        job_id = job["id"]
        with self._mutex:
            if cancel.is_set():
                self._halt(job_id)
            else:
                first = job_id not in self._busy
                self._busy[job_id] = time.monotonic() + _BUSY_RETRY
                message = f"Another download is using the folder of {job['slug']}."
                with db.transaction(self.db_path) as conn:
                    self._move(conn, job_id, "queued", "course_busy", message, quiet=not first)
            self._current = None

    def _work(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                claimed = self._claim()
                if claimed:
                    self._run(*claimed)
                    continue
            except Exception as exc:  # noqa: BLE001 - the worker must survive a database error
                log.error("The job worker hit an error (%s).", type(exc).__name__)
                self._stop.wait(1)
            finally:
                with self._mutex:
                    self._current = None
            self._wake.wait(1)

    def _run(self, job: dict, cancel: threading.Event) -> None:
        job_id = job["id"]
        resumes, sign_in = self._resumes, self._sign_in()
        download_dir = self.download_dir  # fixed for the whole job
        try:
            os.makedirs(download_dir, exist_ok=True)
            course_dir = str(safe_course_dir(download_dir, job["slug"]))
            check_course_path(course_dir)  # before any lock file or folder is made
            with (
                netguard.cancel_scope(cancel),
                course_lock(course_dir, cancel, wait=False),  # held from crawl to last file
            ):
                self._busy.pop(job_id, None)
                # Before every job, cached or not. 'network_error' says nothing about the
                # sign-in, so the job goes on and reports whatever the network does.
                if not cancel.is_set():
                    if self._check() == "expired":
                        raise AuthExpired("Your Coursera session has expired.")
                    resumes = self._resumes  # this check may itself have resumed the queue
                self._download_job(job, cancel, download_dir)
        except CourseBusy:
            self._wait_for_course(job, cancel)
        except Exception as exc:  # noqa: BLE001 - every failure ends the job, typed
            error = engine.map_engine_error(exc)
            if not isinstance(exc, AppError):
                log.error("Job %s failed (%s).", job_id, type(exc).__name__)
            # An expiry can surface as some other failure, so ask once before blaming the job.
            expired = isinstance(error, AuthExpired) or (
                not cancel.is_set() and self._expired()
            )
            if expired and not cancel.is_set():
                self._pause(job_id, cancel, resumes, sign_in)
            else:
                self._finish(job_id, cancel, "failed", error.code, error.message)

    def _expired(self) -> bool:
        """One sign-in check. False unless it says the sign-in expired, also if it fails."""
        try:
            return self._check() == "expired"
        except Exception as exc:  # noqa: BLE001 - the job's own error must still be recorded
            log.error("The sign-in check failed (%s).", type(exc).__name__)
            return False

    def _download_job(self, job: dict, cancel: threading.Event, download_dir: str) -> None:
        job_id, slug = job["id"], job["slug"]
        types = json.loads(job["types_json"])
        chosen = None if job["items_json"] is None else set(json.loads(job["items_json"]))

        partial = threading.Event()

        def gather(refresh: bool = False):
            options = {} if self.crawl_timeout is None else {"timeout": self.crawl_timeout}
            tasks = engine.select(
                engine.crawl_and_gather(
                    cookies=self._cookies(),
                    slug=slug,
                    output_dir=download_dir,
                    refresh=refresh,
                    reading="reading" in types,
                    max_age=self._max_age,
                    on_partial=partial.set,
                    cancel=cancel,
                    **options,
                ),
                types,
            )
            return tasks if chosen is None else [t for t in tasks if t.url_id in chosen]

        tasks = gather()
        if cancel.is_set():
            self._finish(job_id, cancel, "cancelled")
            return
        # The engine gives up quietly on refused requests: an expiry during the crawl looks
        # like a partly read course.
        if partial.is_set() and self._check() == "expired":
            raise AuthExpired("Your Coursera session has expired.")
        root = os.path.realpath(download_dir)
        rel = {t.path: os.path.relpath(t.path, root).replace(os.sep, "/") for t in tasks}
        with db.transaction(self.db_path) as conn:
            conn.execute("DELETE FROM items WHERE job_id = ?", (job_id,))  # from before a pause
            conn.executemany(
                "INSERT INTO items (job_id, url_hash, rel_path, kind) VALUES (?, ?, ?, ?)",
                [(job_id, t.url_id or url_id(t.url), rel[t.path], t.kind) for t in tasks],
            )
            self._move(conn, job_id, "downloading")

        written = {"at": 0.0}
        paths = {t.path: rel[t.path] for t in tasks}

        def on_start(task) -> None:
            with db.transaction(self.db_path) as conn:
                conn.execute(
                    "UPDATE items SET status = 'downloading' WHERE job_id = ? AND rel_path = ?",
                    (job_id, paths[task.path]),
                )

        def on_progress(path: str, done: int, total: int | None) -> None:
            if time.monotonic() - written["at"] < _PROGRESS_SECONDS:
                return
            written["at"] = time.monotonic()
            with db.transaction(self.db_path) as conn:
                conn.execute(
                    "UPDATE items SET bytes_done = ?, bytes_total = ? "
                    "WHERE job_id = ? AND rel_path = ?",
                    (done, total, job_id, paths[path]),
                )

        def on_result(task, result: ItemResult) -> None:
            status = result.status
            if status == "cancelled" and self._stop.is_set():
                status = "interrupted"
            with db.transaction(self.db_path) as conn:
                conn.execute(
                    "UPDATE items SET status = ?, error_code = ?, bytes_done = ?, "
                    "attempts = attempts + ? WHERE job_id = ? AND rel_path = ?",
                    (status, result.error_code, result.bytes_done, result.attempts,
                     job_id, paths[task.path]),
                )

        results = run_downloads(
            tasks,
            root=root,
            course_dir=str(safe_course_dir(download_dir, slug)),
            cancel=cancel,
            regather=lambda: gather(refresh=True),
            download=self._download,
            on_start=on_start,
            on_result=on_result,
            on_progress=on_progress,
        )
        state = summarize([{"status": r.status} for r in results])["state"]
        if state != "cancelled":
            if any(r.error_code == AuthExpired.code for r in results) or (
                (partial.is_set() or state == "done_with_errors") and self._check() == "expired"
            ):
                # The sign-in expired while fresh addresses were being asked for.
                raise AuthExpired("Your Coursera session has expired.")
        if partial.is_set():
            self._finish(job_id, cancel, "done_with_errors", "partial_course",
                         "Part of the course could not be read. Retry to fetch the rest.")
        elif chosen is not None and chosen - {t.url_id for t in tasks}:
            self._finish(job_id, cancel, "done_with_errors", "missing_items",
                         "Some chosen files are no longer in the course.")
        else:
            self._finish(job_id, cancel, state)
