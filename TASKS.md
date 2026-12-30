# Coursera Downloader task checklist

Generated from `.taskmaster/tasks/tasks.json` (the source of truth). Never edit by hand; regenerate with
`python .taskmaster/render_tasks_md.py`.

**Progress: 39/49 tasks done.**

## Phase 0 - Prep

- [x] **1. Adopt master-harness and finish M0 repo prep**\
  Harness installed; README/MASTER_PLAN corrected, CI green, fake server and fixtures in place (roadmap 1.5, 1.4, 7.1).\
  _Test:_ python -m pytest -q tests/unit/test_fake_server.py

## Phase 1 - Critical fixes

- [x] **2. Own the download step in downloader.py (roadmap 1.1, C-1, H-1)** _(after 1)_\
  Stop calling dl_coursera_run.download(); our downloader returns per-item results done/skipped/failed and ignores the engine failed-list file.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_downloader.py tests/test_download_engine.py
- [x] **3. Report download outcomes in the Streamlit UI (roadmap 1.2)** _(after 2)_\
  Replace 'Finished' with 'Downloaded X, skipped Y, failed Z' and list failed files with reasons; rename download_tasks to selected_tasks.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests
- [x] **4. Bind Streamlit to localhost, disable usage stats (roadmap 1.3, H-2)** _(after 1)_\
  Commit .streamlit/config.toml (address 127.0.0.1, gatherUsageStats=false), make scripts/run.ps1 use it, document it.\
  _Test:_ Start app as scripts/run.ps1 does and confirm the log shows no Network URL; .venv/Scripts/python.exe -m pytest -q tests
- [x] **5. Validate course slugs and constrain output paths (roadmap 1.6, M-6)** _(after 1)_\
  validate_slug() (^[a-z0-9][a-z0-9-]{0,127}$) plus resolved-path containment, called from download_course().\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_security.py
- [x] **6. Phase 1 gate: ruff and pytest pass** _(after 2, 3, 4, 5)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>

## Phase 2 - Backend core

- [x] **7. Engine adapter, services layer and typed errors (roadmap 2.1)** _(after 6)_\
  Move crawl/gather into engine.py, services/ with no Streamlit/FastAPI imports, errors.py hierarchy (AuthExpired, CourseNotFound, NetworkError, DiskError, RateLimited).\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_engine_new.py tests/unit/test_errors.py
- [x] **8. Remove legacy coursera-dl; list courses via memberships endpoint (roadmap 2.2, M-1)** _(after 7)_\
  One requests call with timeouts, status handling and JSON-shape checks; delete coursera-dl from setup, README and requirements.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_auth_service.py
- [x] **9. Logging with secret redaction (roadmap 2.3)** _(after 7)_\
  Rotating file log in data/logs/ with a filter masking CAUTH, cookie values and signed-URL query strings.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_logging_redaction.py
- [x] **10. Settings module (roadmap 2.4)** _(after 7)_\
  JSON settings data/settings.json (download dir, default types), COURSERA_DOWNLOAD_DIR override, validate directory is writable.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_settings.py
- [x] **11. Minimize and protect cookies (roadmap 3.3)** _(after 7)_\
  Cookies in memory only, CAUTH-only first; temp cookie file under data/tmp with 0600, removed after success, error and cancel, swept at startup.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_auth_service.py tests/unit/test_security.py
- [x] **12. Safe Windows-safe file naming (roadmap 4.2)** _(after 7)_\
  Sanitize every path segment (reserved names, trailing dots, control chars), cap lengths, contain under root, de-duplicate.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit
- [x] **13. Phase 2 gate: ruff and pytest pass** _(after 7, 8, 9, 10, 11, 12)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>
- [x] **40. M2-R1: bounded security and reliability corrections (PR #5)** _(after 13)_\
  Findings F01-F05 from docs/reports/M2_R1_ASSIGNMENT.md\
  _Test:_ pytest and ruff pass; independent verification of M2-R1 passes
- [x] **41. M2-R2: residual corrections (cookie expiry, Windows temp fallback, advisories)** _(after 13)_\
  Findings R2-01..R2-03 on top of M2-R1 (task 40)\
  _Test:_ pytest and ruff pass; independent verification passes

## Phase 3 - Download engine

- [x] **14. Robust fetch loop (roadmap 4.1)** _(after 13)_\
  Timeouts, .part streaming with atomic rename, skip complete files, Range resume, size check, backoff with jitter, Retry-After on 429, no retry on 401/403/404.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_downloader.py
  - [x] 14.1 Streaming to .part, atomic rename, skip complete files
  - [x] 14.2 Range resume and Content-Length size check
  - [x] 14.3 Backoff with jitter, Retry-After on 429, no retry on 401/403/404, timeouts
- [x] **15. Job manager and SQLite schema (roadmap 2.5)** _(after 14)_\
  jobs.py worker thread with cancel Event and status transitions; db.py jobs/items/events; running jobs become interrupted at startup; one job per course.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_jobs_db.py
- [x] **16. Cancel and cleanup (roadmap 4.3)** _(after 15)_\
  Cancel exits between chunks, leaves .part for resume, marks items cancelled, no threads left.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_jobs_db.py tests/unit/test_downloader.py
- [x] **17. Cache refresh with JSON structure (roadmap 4.4)** _(after 13)_\
  Refresh discards cached structure; store JSON not pickle; re-gather stale tasks.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_engine_new.py
- [x] **18. Tighten content-type classification (roadmap 4.5)** _(after 13)_\
  Explicit documented extension table: video, subtitle, pdf, reading/html, other.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_engine_new.py
- [x] **19. End-to-end test against the fake server** _(after 15, 16, 17, 18)_\
  crawl, gather, download, verify files in under 30 s.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/integration
- [x] **20. Phase 3 gate: ruff and pytest pass** _(after 14, 15, 16, 17, 18, 19)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>

## Phase 4 - Auth hardening

- [x] **21. Typed session check (roadmap 3.1, M-2)** _(after 20)_\
  check_session() returns valid | expired | network_error; run on connect, before each job, on demand, also for cached courses.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_auth_service.py
- [x] **22. Drop dependence on the engine canary course (roadmap 3.2)** _(after 21)_\
  Map engine CookiesExpiredException to AuthExpired with the app's own guidance (no cookies.txt mention).\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_auth_service.py tests/unit/test_engine_new.py
- [x] **23. Backend session lifecycle states (roadmap 3.5)** _(after 21)_\
  Expiry mid-queue marks remaining jobs paused:auth and they run after reconnect. UI part is in phase 6.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_jobs_db.py tests/unit/test_auth_service.py
- [x] **24. Phase 4 gate: ruff and pytest pass** _(after 21, 22, 23)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>
- [x] **48. Reassess the Pillow advisory before closing M4** _(after 21, 22, 23)_\
  pillow 13.0.0, CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9, comes in only through streamlit (used by the legacy app). No fixed release on PyPI on 2026-12-30. Owner accepted it on 2026-12-30 for continued development only. Never suppress: no --ignore-vuln, keep the CI audit step.\
  _Test:_ .venv/Scripts/python.exe -m pip_audit -r requirements.txt output recorded; grep -rn ImageMath app.py coursera_app finds nothing

## Phase 5 - API

- [x] **25. FastAPI shell and security middleware (roadmap 5.1)** _(after 24)_\
  create_app(); Host allowlist, per-launch token, Origin check, no CORS, CSP and nosniff; run.py binds 127.0.0.1 and opens the browser with the token.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/api/test_api_security.py
- [x] **26. Auth and course routes (roadmap 5.2)** _(after 25)_\
  GET /api/auth/status, POST /api/auth/connect, /disconnect, GET /api/courses with typed error bodies; no cookie values in responses.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/api
- [x] **27. Download and settings routes plus SSE (roadmap 5.3)** _(after 25)_\
  POST/GET /api/downloads, cancel, retry, GET/PUT /api/settings, GET /api/events snapshot then deltas; invalid slug returns invalid_slug.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/api
- [x] **28. Phase 5 gate: ruff and pytest pass** _(after 25, 26, 27)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>
- [x] **42. M3 residual R1: fail when the filesystem cannot lock (required before M5 acceptance)** _(after 24)_\
  The course and file locks treat every OSError as 'another download holds it', so on a filesystem without locking support a download waits forever with no message.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_m3_r1.py plus new fault-injection tests for ENOLCK and EOPNOTSUPP (model: test_filesystem_without_locks_does_not_wait_forever in docs/evidence/m3-r1-independent/repro on review/m3-verification)
- [x] **43. M3 residual R2: overall crawl deadline and bounded cancel (required before M5 acceptance)** _(after 24)_\
  A server that trickles bytes can hold a crawl request without limit and delay cancel until the reply ends; a download has no total time ceiling.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q: local trickling-server and silent-server tests with short injected timeouts for deadline, cancel bound, no cache written and cookie file removed
- [x] **44. M3 residual R5: check the course path before taking the course lock** _(after 24)_\
  JobManager takes the course lock before check_course_path, so a too-deep path on Windows without long paths may report storage_error instead of path_too_long.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_jobs_db.py tests/unit/test_m3_r1.py with a test that forces check_course_path to fail
- [x] **45. M5 acceptance conditions: R1 and R2 closed** _(after 28, 42, 43)_\
  Owner condition (2026-12-30): M5 is not accepted until the lock-support fix (task 42) and the crawl deadline (task 43) are done.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>
- [x] **49. Pause and resume downloads; choose individual files (owner scope 2026-12-30)**\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_m5_reliability.py tests/api

## Phase 6 - Web UI

- [x] **29. Static single-page UI (roadmap 5.4)** _(after 28)_\
  Header auth status, Add Course, Downloads (active/queued/history), Log panel, Settings; plain HTML/CSS/JS, no CDN, 360 px to desktop, keyboard accessible, SSE progress.\
  _Test:_ See subtasks; manual checklist in .taskmaster/docs/manual-checks.md
  - [x] 29.1 Page shell, auth status header, add-course panel and course list
  - [x] 29.2 Downloads list with SSE progress, cancel and retry, history and log panel
  - [x] 29.3 Settings panel, responsive layout (360 px), keyboard and accessibility pass
- [x] **30. Phase 6 gate: ruff and pytest pass** _(after 29)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>
- [x] **46. M3 residual R3: show a waiting state when a course is busy** _(after 28)_\
  A job waiting for a busy course shows 'crawling' and holds back jobs for other courses; a second legacy tab waits with no message.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests/unit/test_jobs_db.py tests/api with a held course lock; UI message checked by hand or in the phase 6 manual checks

## Phase 7 - Cutover and docs

- [ ] **31. Remove Streamlit and legacy files (roadmap 5.5)** _(after 30)_\
  Delete app.py, auth.py, download_engine.py, streamlit from requirements, Streamlit lines from README and .gitignore.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q tests; grep -ri streamlit requirements.txt coursera_app run.py returns nothing
- [ ] **32. CI matrix and 80% coverage (roadmap 7.3, 7.2)** _(after 31)_\
  CI green on Windows and Linux, Python 3.11 and 3.12 with ruff, pytest, pip-audit; coverage of coursera_app excluding web at least 80%.\
  _Test:_ .venv/Scripts/python.exe -m pytest -q --cov=coursera_app
- [ ] **33. Engine contract test (roadmap 8.4)** _(after 32)_\
  Test that imports dl_coursera_run and asserts the functions and signatures the adapter uses; run by scripts/check_engine.py and CI.\
  _Test:_ .venv/Scripts/python.exe scripts/check_engine.py
- [ ] **34. Final README and docs/ARCHITECTURE.md (roadmap 7.4)** _(after 31)_\
  README: install, run, authenticate, troubleshoot, security notes; ARCHITECTURE.md condensed from the recommendation; tick MASTER_PLAN.\
  _Test:_ Run every command in the README against the fake setup.
- [ ] **35. Phase 7 gate: ruff and pytest pass** _(after 31, 32, 33, 34)_\
  Free script gate before the phase PR.\
  _Test:_ python .taskmaster/run_checks.py run --only <id>

## Phase 8 - Live verification and release

- [ ] **36. Live per-browser verification on Windows (roadmap 3.4)** **[HUMAN]** _(after 35)_\
  Firefox, Edge, Brave, logged in/out, browser open/closed, admin or not; manual CAUTH fallback; record table in README.\
  _Test:_ Browser x condition table committed.
- [ ] **37. Live end-to-end checklist on one enrolled course (roadmap 8.1)** **[HUMAN]** _(after 36)_\
  Complete docs/LIVE_CHECKLIST.md: connect, list, download, repeat download, cancel, resume; sign off.\
  _Test:_ Signed-off checklist in docs/.
- [ ] **38. Launcher (roadmap 8.2)** _(after 37)_\
  scripts/run.ps1 and run.bat create the venv on first run, start the server, open the browser.\
  _Test:_ Fresh clone: double-click run.bat launches the app.
- [ ] **39. Versioning and release (roadmap 8.3)** _(after 37)_\
  __version__, CHANGELOG, tagged release with zip, upgrade notes including pinning dl-coursera.\
  _Test:_ Tag builds an artifact; upgrade notes read cleanly.
  - [ ] 39.1 Reassess the Pillow advisory before the final release
- [ ] **47. M3 residual R4: decide on non-conforming compressed replies from live evidence** _(after 37)_\
  Raw deflate and zero-padded gzip replies are refused. Only a server that ignores Accept-Encoding: identity would send them.\
  _Test:_ Task 37 results logged; if code changes, .venv/Scripts/python.exe -m pytest -q tests/unit/test_m3_r1.py plus a test for the new variant
