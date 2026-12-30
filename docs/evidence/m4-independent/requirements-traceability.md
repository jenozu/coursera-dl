# M4 independent verification: requirements traceability

Checkpoint `45562d1`. "Tests" are the suite's unless marked **IV** (`repro/`). F-numbers are findings in
`docs/reports/M4_INDEPENDENT_VERIFICATION.md`. Nothing here was checked against live Coursera.

## Task 21: typed session check (roadmap 3.1)

| Requirement | Code | Evidence | Result |
|---|---|---|---|
| `valid` / `expired` / `network_error` | `auth_service.check_cookies` | suite + **IV** status matrix | Met |
| 200 is `valid` | same | suite; **IV** | Met; unreadable 200 also `valid` (F6) |
| 401 and 403 are `expired` | `fetch_course_slugs` | suite; **IV** | Met |
| Connection errors, timeouts, 302, 429, 5xx are `network_error` | same | suite; **IV** | Met |
| Check before every job, cached courses included | `jobs.JobManager._run` | `test_cached_course_still_triggers_session_check` | Met |
| Check on connect and on demand | `SessionStore.connect_*`, `check_session` | suite | Met |
| **A network failure never expires the session** | `engine._gather_locked` | **IV** | **Not met on the engine-refusal path (F1)** |
| No credential exposure | `auth_service`, `jobs`, `engine` | suite; **IV** secrets test | Met |

## Task 22: canary independence (roadmap 3.2)

| Requirement | Evidence | Result |
|---|---|---|
| Unrelated probe course cannot expire a valid session | `test_refused_probe_course_does_not_expire_the_session`; base comparison | Met |
| Genuine expiry is propagated | suite; **IV** matrix | Met at the sign-in test and materials; earlier refusals misreported (F2) |
| `CookiesExpiredException` maps to `AuthExpired`, no `cookies.txt` wording | suite | Met |
| Engine exceptions map to application errors | suite; code read of `map_engine_error` | Met |
| Specializations | suite; **IV** | Met when the membership lookup works (F3) |
| Legacy Streamlit path keeps working | AppTest render; **IV** legacy download | Works; behaviour change F4 |
| No authentication bypass | code read of `_EngineSession` | Met: only the probe URL's slug changes, same session, cookies and host |

## Task 23: lifecycle states (roadmap 3.5, backend)

| Requirement | Evidence | Result |
|---|---|---|
| Expiry mid-queue marks remaining jobs `paused: auth` | suite; **IV** | Met |
| The job running at expiry is paused | suite; **IV** matrix | Partly (F2) |
| They run after reconnect | suite; **IV** | Met |
| Failed or invalid reconnect does not resume | **IV** | Met (unreadable 200 excepted, F6) |
| Concurrent sign-in changes | suite; **IV** 25-seed stress | No race or stuck job found |
| Cancel works while paused and during checks | suite; **IV** | Met; older narrow window (F7) |
| Existing databases keep jobs and constraints (no migration) | **IV** upgrade run; `schema.sql` unchanged | Met |
| Restart recovery of paused jobs | **IV** | Met |
| Duplicate jobs and invalid transitions prevented | suite; **IV** | Transitions met; duplicate waiting jobs possible (F5) |

## Task 48: Pillow

| Acceptance step (from the task) | Result |
|---|---|
| 1. Run the audit, check for newer Pillow, record | Done by implementer; repeated here |
| 2. Upgrade if a fixed release exists | None on PyPI on 2026-12-30 |
| 3. Otherwise the owner accepts again in writing | **Outstanding** (no comment or review on PR #8) |
| 4. No `ImageMath` use | Confirmed: `app.py`, `coursera_app`, `dl_coursera`, `streamlit` |

## Task 24: gate

| Check | Result |
|---|---|
| ruff and pytest at `45562d1` | PASS (gate script, verifier) |
| Hosted CI, 4 matrix cells, push and PR runs | tests and ruff pass; audit fails on Pillow |

## Regression boundaries

| Boundary | Evidence | Result |
|---|---|---|
| M2 temporary credential protection | `tmpstore.py`, `winsec.py` unchanged; Windows tests in CI | No regression |
| Cookie expiry handling | `security.py` unchanged; **IV** | No regression |
| Redaction | `logging_setup.py` unchanged; **IV** secrets test | No regression |
| M3 cross-process lock | `locks.py` unchanged; suite | No regression |
| Integrity and atomic promotion | `downloader.py`, `cache.py` unchanged; suite | No regression |
| Cancel and restart recovery | suite; **IV** | No regression from M4 |
| Dependencies, schema, CI workflow | no diff | Unchanged |
| Harness | only `.claude/rules/memory.md` (project state) changed; version 2.2.1 | Harness code unchanged |

## Carried forward, unchanged

- **Manual checks: nine, all NOT YET PERFORMED** (4 M1, 2 M2, 3 M3). `manual-checks.md` has no diff.
- **M5 gate:** tasks 42 (no-lock filesystems) and 43 (crawl deadline; also bounds the session check), then 44.
- **Later:** task 46 (M6), task 47 (M8), task 39.1 (Pillow before release), the safe-logging items on task 25,
  the 3.5 header and one-click reconnect (M6), and the other entries in `M3_ACCEPTANCE.md` section 8.
