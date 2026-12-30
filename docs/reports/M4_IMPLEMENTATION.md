# M4: auth hardening — implementation report

Date: 2026-12-30. Branch `phase-4`, base `rebuild/fastapi` at `ebc8c06`. Last code commit: `aa924d6`.
Status: **implemented, not accepted.** Awaiting independent verification and the owner's decision on Pillow.

## Checkpoint and preflight
- The first preflight stopped: the M3 acceptance records (PR #7) were not on the trunk.
- With the owner's approval, PR #7 was merged with a regular merge commit, `ebc8c06`. Its tree matched the PR head.
- Preflight after the merge: harness 2.2.1, next task 21, ruff clean, 356 passed / 20 skipped (Linux).

## What changed

| Task | Commit | Change |
|---|---|---|
| 21 (roadmap 3.1) | 52824cd | `check_session()` returns `valid`, `expired` or `network_error` from one memberships request. It runs on connect and before every job, and can be called on demand. |
| 22 (3.2) | 8334d52 | The engine's sign-in test is pointed at the course (or a course of the specialization) being downloaded. An engine "expired" is overruled by our own check and becomes `course_access_denied`. |
| 23 (3.5) | 5d42985 | An expired session pauses the queue (`paused: auth`) instead of failing jobs; reconnecting resumes them. |
| review fixes | 207b564, 48b30e6, aa924d6 | See `docs/evidence/m4/review.md`. |
| 48 | 0b588cf | Pillow reassessment recorded. No dependency change. |

No change to `requirements.txt`, `schema.sql`, the CI workflow, the harness, `app.py` or `coursera_app/auth.py`.

## Design decisions to check
- **No migration.** A paused job is `status='queued'` with `error_code='paused_auth'`. The "one running job per
  course" index is unchanged.
- **`network_error` does not stop a job.** It runs, and fails or pauses on what it then finds.
- **An unreadable 200 reply counts as `valid`**, as the roadmap's "200 means valid" says.
- **The probe redirect depends on dl_coursera 1.0.1** making the probe session first in each crawl.
- **Paused jobs do not poll.** If resuming fails, the next check retries it; until one runs, the status can read
  `connected` while jobs are paused. M5 should allow for this.
- **M5 must build the queue with `JobManager.for_session(store)`** to get reconnect-and-resume.
- **The legacy app shares `engine.py`**, so the task 22 change applies to its downloads too. It does not use
  `SessionStore` or the job queue, so it has no pre-download session check.
- **Test safety:** `tests/conftest.py` now refuses any non-loopback HTTP request.

## Items carried into task 21
- **24-hour expiry on session cookies: kept.** It exists only in the temporary cookie file, which is rebuilt for
  each crawl and then deleted. The in-memory cookie stays a session cookie (covered by a test), so the stamp
  cannot extend the sign-in.
- **Windows test for the scratch folder's access list: added** and run by the Windows CI jobs.

## Commands and results
Local: Linux, Python 3.12.

| Command | Result |
|---|---|
| `python -m ruff check .` | passed |
| `python -m pytest -q` | 398 passed, 17 skipped |
| job, auth, engine, M3-R1 and integration tests, 20 runs | 146 passed each time |
| `python .taskmaster/run_checks.py run --only 24` | PASS (run before aa924d6; suite rerun after it) |
| `streamlit.testing` AppTest of `app.py` | renders, 0 exceptions, 0 errors |

The gate script expects `.venv/Scripts/python.exe`. On this Linux machine that was a two-line, gitignored shell
wrapper around another venv. Windows was not exercised locally.

New tests were checked against the source without the matching change: task 22's probe test failed with the
rewrite disabled; the round 1 fixes gave 6 failures; the round 2 and round 3 fixes each made their new tests fail.
One round 1 test variant (old sign-in, check result `valid`) also passed without its fix.

## CI (run 52814864601, `aa924d6`, success)

| Job | Tests | Ruff | `pip_audit` |
|---|---|---|---|
| Ubuntu, 3.11 and 3.12 | 398 passed, 17 skipped | passed | 1 known vulnerability |
| Windows, 3.11 and 3.12 | 405 passed, 10 skipped | passed | 1 known vulnerability |

Baseline at `963f6ad`: Ubuntu 356/20, Windows 362/14. **The audit step is `continue-on-error`, so a green run does
not mean a clean audit.**

## Audit output

```
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
------ ------- --------------- ------------
pillow 13.0.0  CVE-2026-137940
```

No fixed release existed on 2026-12-30. Details: `docs/evidence/m4/pillow-audit.md`. **Task 48 stays open** until
the owner accepts the advisory again in writing.

## Not verified
- Nothing ran against live Coursera or with real credentials. In particular, it is unknown whether Coursera
  refuses the engine's fixed course to accounts not enrolled in it, or what an expired session really returns.
- Nothing ran on the owner's Windows machine or through a real browser cookie import.
- **The nine manual checks were not performed.**
- The legacy app was only rendered; no download was driven through its UI.
- The session check is bounded per read, not overall, so a trickling reply can hold it (task 43).

## Handoff for the independent verifier
1. Check out `phase-4`; compare with `ebc8c06`. Run ruff and pytest on Windows and, if possible, Linux.
2. Acceptance (roadmap 3.1, 3.2, 3.5): 401/403 → `expired`; connection error or timeout → `network_error`; 200 →
   `valid`; a job on a cached course still checks; an engine `CookiesExpiredException` gives the app's own
   guidance with no mention of `cookies.txt`; a refused probe course causes no false "expired"; expiry mid-queue
   pauses the remaining jobs and they run after reconnect.
3. Look hardest at: `_EngineSession` in `engine.py` (cookies, request rewriting), `_pause` / `_run` /
   `_download_job` in `jobs.py` (races), and `SessionStore` generations in `auth_service.py`.
4. Confirm no cookie, CAUTH value or signed query string reaches logs, the database or an API result.
5. `aa924d6` has had no review.

## M4-R1 corrections (2026-12-30)
Findings F1, F2 and F3 of `M4_INDEPENDENT_VERIFICATION.md` (branch `review/m4-verification`) are corrected.
- **F1:** an engine refusal is `auth_expired` only if the confirming check says `expired`; an unreachable check is
  `network` and leaves the session and queue alone.
- **F2:** any other job failure asks the check once and pauses the queue if the sign-in expired.
- **F3:** a failed specialization membership lookup raises its own error instead of probing a guessed course.

Targeted check: the verifier's reproductions for F1-F3 now XPASS (their strict markers fail); F5 and F7 still
XFAIL as expected. Ruff clean; 401 passed, 17 skipped on Linux with Python 3.11 and 3.12.

**Pillow (task 48):** on 2026-12-30 the owner accepted CVE-2026-137940 for continued development. Reassess before
final release (task 39.1).

**Carried forward:** F4 (live check, M8), F5 and F7 (handled with the M5 cancel API), F6 (practical testing).
