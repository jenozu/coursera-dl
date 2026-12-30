# M2 — Backend core: implementation report

Date: 2026-12-29 · Branch: `phase-2` from `rebuild/fastapi` @ `dd85701` · Harness: master-harness 2.2.1 (unchanged)

Legend: **[V]** verified by running it in this session · **[R]** stated in repo records · **[A]** inference ·
**[X]** not available or not performed.

## 1. Summary

Tasks 7–12 are implemented and gate 13 passes. On Linux, the full suite gives **118 passed, 30 skipped** on both
Python 3.11.18 and 3.12.3, and `ruff check .` is clean [V]. Every skipped test belongs to M3 or later (section 5).
The legacy Streamlit app still reaches its logged-out screen on both Python versions (Streamlit `AppTest`) [V].
It no longer needs the legacy `coursera-dl` package or Python 3.11. Nothing was tested on Windows or against live
Coursera [X]. Two eyes-on checks are queued for the owner.

**How it was built:** the whole phase was run in a cloud session, not Claude Code on the owner's machine. The lead
followed the harness task loop (plan, build, real test run, log, done, render, commit, push), one commit per task.
It did not launch `/run-phase` subagents, and it did not call `deliver`/`merge_gate.py`: `harness.json` is
`merge: auto`, and the owner required that nothing merges without approval. Gate 13 ran through the harness's
own `run_checks.py`.

## 2. Preflight (before any code)

| Check | Result |
|---|---|
| PR #3 and PR #4 merged into `rebuild/fastapi` | yes (`5d78d7e`, `dd85701`) [V] |
| `rebuild/fastapi` = approved `dd8570172c563bc4f95a32c8786cfc7827e754ca` | yes [V] |
| GitHub default branch | `rebuild/fastapi` (API and `git ls-remote --symref`); `origin/HEAD` refreshed [V] |
| Harness version | 2.2.1 [V] |
| Tasks 1–6 done, task 7 next | yes [V] |
| Deferred M1 eyes-on checks | still marked NOT YET PERFORMED [V] |

## 3. Requirements traceability

| Task | Roadmap | Acceptance criteria (IMPROVEMENT_ROADMAP.md) | Evidence | Status |
|---|---|---|---|---|
| 7 | 2.1 | Engine exceptions map to the right typed error and message; `services/` imports no Streamlit/FastAPI | `tests/unit/test_engine_new.py`: 11-case mapping table, network ≠ expired, no-UI-import and only-engine-imports-dl_coursera AST tests | met [V] |
| 8 | 2.2 | `pip install -r requirements.txt` alone is enough; app starts on 3.11 and 3.12; memberships success/401/5xx/malformed/empty → result or typed error; no `import coursera` | `tests/unit/test_auth_service.py` (fake server + `responses`); fresh venvs from `requirements.txt` only, on 3.11.18 and 3.12.3, import the app and `AppTest` renders the logged-out screen | met on Linux [V]; Windows [X] |
| 9 | 2.3 | A fake CAUTH and a signed URL never appear in the log file | `tests/unit/test_logging_redaction.py` (message args, cookie dicts, Set-Cookie, exception text) | met [V] |
| 10 | 2.4 | Defaults, override precedence, invalid path rejected | `tests/unit/test_settings.py` (9 tests) | met [V] |
| 11 | 3.3 | Cookie file removed after success, error and cancel; stale file removed at startup; no cookie values in logs or API responses | `test_cookie_file_removed_on_success_error_and_cancel` (×3), `test_stale_cookie_files_swept_at_startup`, `SessionStore` repr test, task 9 redaction | met, with notes below [V] |
| 12 | 4.2 | Tests for `CON`, trailing dots, 300-char titles, unicode, `..`, two items with the same title | `tests/unit/test_security.py` (13-case table + length, NFC, de-dup, containment, engine integration) | met [V] |
| 13 | gate | ruff and pytest pass | `python .taskmaster/run_checks.py run --only 13` → PASS (2 commands, 9.9 s) | met [V] |

## 4. What changed

- **`coursera_app/engine.py`:** the only module importing `dl_coursera` (a test enforces this). Holds crawl and
  gather (with detection of the 3- or 4-argument `crawl()` signature), the cookie file, `map_engine_error` and
  `classify` (an extension table). `select()` is left for roadmap 4.5 (task 18). Every failure leaves as a typed
  `AppError`; there is no more `DownloadEngineError(str(exc))`.
- **`coursera_app/errors.py`:** adds `BadResponse`, `EngineError` and `SettingsError`.
- **`coursera_app/download_engine.py`** (legacy): delegates crawl and gather to `engine.py` and keeps M1's own
  download loop. Counts now come from `services/download_service.summarize`.
- **`app.py`** (legacy):
  - Shows a typed error's message and hint. This also fixes the uncaught `InvalidSlug` traceback from the parking lot.
  - Sweeps leftover cookie files once per server process.
  - Its startup message no longer asks for Python 3.11.
- **`coursera_app/auth.py`** (legacy): rebuilt on `services/auth_service.fetch_course_slugs`. One
  `requests.get` to `memberships.v1` with a (10, 30) s timeout and status and JSON-shape checks.
- **`services/auth_service.py`:** `SessionStore` keeps cookies in memory only, hands out copies, and shows only a
  count in its repr. `list_courses(store)` is implemented; `check_session` stays for roadmap 3.1 (task 21) and
  `status()` for 3.5.
- **`logging_setup.py`:**
  - Redaction covers CAUTH in several forms, Cookie/Set-Cookie headers, cookie-dict values, the full query string
    of every http(s) URL, and exception text.
  - `setup_logging` adds one rotating `data/logs/app.log` (1 MB × 3) and is safe to call twice. It is **not yet
    wired** into any entry point; `main.py` gets it in M5.
- **`settings.py`:** loads defaults, then `data/settings.json`, then the `COURSERA_DOWNLOAD_DIR` override. Saving
  checks that the download folder can be created and written to, and writes atomically.
- **`security.py`:** `sanitize_segment` and `safe_file_path` (segment cap 80, total path cap 240, case-insensitive
  de-duplication as "name (2).ext", containment check). `engine.py` sends every task path through them.
- **Dependencies (removal only):**
  - Removed `coursera-dl` (and the `--no-deps` step in `setup.ps1`).
  - Removed `six`, `urllib3`, `pyasn1`, `keyring`, `configargparse` and `attrs`.
  - Removed `beautifulsoup4` from our list, because `dl-coursera` already requires it.
  - The README now says Python 3.11 or 3.12.
- **Records:** Taskmaster (task logs, statuses, `TASKS.md`), `MASTER_PLAN.md` (M2 status, "Sanitize filenames"
  ticked), the `CLAUDE.md` M2 tick, memory, manual checks, human checklist (the default-branch decision is
  recorded as done) and the parking lot.

## 5. Test evidence

Environment: Linux cloud workspace, CPython 3.11.18 and 3.12.3, full `requirements-dev.txt`. The fake server
and fixtures are synthetic only; no live Coursera, no Windows.

| Command | Result |
|---|---|
| `python -m ruff check .` (3.11 and 3.12) | All checks passed |
| `python -m pytest -q` (3.12) | 118 passed, 30 skipped |
| `python -m pytest -q` (3.11) | 118 passed, 30 skipped |
| `python .taskmaster/run_checks.py run --only 13` | 1st run FAIL (ruff missing: my local `.venv` shim pointed at system Python); 2nd run PASS after fixing the shim. Both runs are logged on task 13. |
| Fresh venv + `pip install -r requirements.txt` only, 3.11 and 3.12 | imports OK; no `coursera` module loaded |
| Streamlit `AppTest` of `app.py`, 3.11 and 3.12 | no exception; logged-out info message shown |
| `pip-audit -r requirements.txt` | 1 advisory: `pillow 13.0.0` CVE-2026-137940, no fixed version listed (pulled in by Streamlit, not by M2) |

Baseline before M2 was 38 passed and 40 skipped; after M2 it is 118 passed and 30 skipped. Every test that passed
before still passes; legacy `tests/test_download_engine.py` only had its monkeypatch targets moved to `engine`.
Remaining skips: roadmap 4.1/4.3 (4), 4.4/4.5 (8), 2.5 jobs (4), 3.1 (4), 5.1–5.3 (8), 7.1 end-to-end (1), all
M3 or later. CI for the PR is reported in the PR, not here.

## 6. Unresolved risks and deviations

1. **The memberships reply shape is unverified live.** Listing reads `linked["courses.v1"][*].slug`, as the stub
   documented. If the real reply differs, the legacy app shows "unexpected shape" instead of courses. This is
   eyes-on check M2-1.
2. **CAUTH-only cookie file not tried** (roadmap 3.3 wording). The full coursera.org browser set is kept because
   commit `4207d8d` added it on purpose. Recorded in the parking lot and the memory open questions; needs a live
   test (M8).
3. **0600 is a POSIX permission.** On Windows the cookie file relies on the per-user folder's permissions; it
   lives a few seconds and is swept at startup. [A]
4. **Sanitized paths can differ from earlier saves.** A file saved before M2 under a name that sanitizing now
   changes would be downloaded again instead of skipped. Ordinary titles are unchanged. [A]
5. **Logging is not wired yet,** so the legacy app writes no log file. Planned for `main.py` in M5.
6. **The cookie sweep runs once per Streamlit process.** Two app processes against the same `data/tmp` could
   delete each other's in-flight cookie file. That's unlikely for a single local user. [A]
7. **`pillow` advisory.** Transitive, no fix version listed yet; CI runs `pip-audit` as non-blocking.
8. **Windows unverified.** CI's Windows jobs and the two eyes-on checks are the evidence still to come.

## 7. Manual verification queue (none performed)

- M1 (4, unchanged): task 3 failure-path UI; task 4 LAN refusal; task 1 fresh install; the legacy Python version
  check. Task 8 and this report now suggest the Python check should pass on 3.12.
- M2 (2, new): the legacy app lists your courses through the memberships endpoint; one small download on Windows
  leaves `data\tmp` empty.

## 8. M3 handoff

M3 (Download engine): task 14 fetch loop (14.1 `.part`/atomic rename/skip, 14.2 Range resume and size check,
14.3 backoff/Retry-After/no retry on 401/403/404/timeouts) → 15 job manager + SQLite → 16 cancel → 17 cache
refresh as JSON, 18 classification and `select()` (can run alongside 17) → 19 end-to-end against the fake server
→ gate 20. Starting points from M2:

- `engine.Task` already carries a sanitized, contained `path` and a `kind`. Task 18 must make `select()` and the
  `classify` table tested, and un-skip `test_classify_table`.
- `engine.crawl_and_gather(refresh=...)` accepts the flag; task 17 implements it.
- `services/download_service.summarize` already returns `state` (`done` / `done_with_errors` / `cancelled`) for jobs.
- `downloader.download_one` still has no Range resume (M1 note), so task 14 builds on it.

Prompt for the next session (Claude Code on Windows):

```
Resume jenozu/coursera-dl at M3 after the owner merges the phase-2 PR into rebuild/fastapi.
Read CLAUDE.md, .claude/rules/memory.md, docs/reports/M2_IMPLEMENTATION.md.
Preflight: git fetch; git remote set-head origin -a (expect rebuild/fastapi); confirm the merge SHA and
HARNESS_VERSION 2.2.1; tasks.py next = 14. Run .\scripts\dev.ps1 once on Windows and report counts.
Then branch phase-3 from rebuild/fastapi and run /run-phase 3. Before merge_gate, confirm the PR base is
rebuild/fastapi; the owner merges (do not let the gate auto-merge unless the owner says so).
Do not perform or tick eyes-on checks. No live Coursera. Keep harness 2.2.1.
```
