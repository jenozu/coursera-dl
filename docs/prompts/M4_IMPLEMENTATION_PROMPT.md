# M4 — Auth hardening: implementation assignment

You are implementing milestone M4 of https://github.com/jenozu/coursera-dl, a local-first course downloader
(Python, Windows, `127.0.0.1` only). This prompt is self-contained; you have no memory of earlier sessions.

## State you start from

- Trunk and default branch: `rebuild/fastapi`. `main` keeps the legacy app until M7; do not touch it.
- M3 is accepted and complete: PR #6, merge commit `963f6adc8a84480c89bc91cc24a4d158edc2bb7f`.
  Acceptance record: `docs/reports/M3_ACCEPTANCE.md`.
- Harness: Master Harness v2.2.1 (`.claude/HARNESS_VERSION`). Do not upgrade or edit it.
- The legacy Streamlit app (`app.py`) is still the only user interface. `JobManager` is not wired to a UI until M5.
- Test baseline at `963f6ad` (CI): Ubuntu 356 passed / 20 skipped; Windows 362 passed / 14 skipped; ruff clean.

## Preflight (stop and report if anything differs)

1. `git fetch`; confirm the default branch is `rebuild/fastapi` and that `963f6ad` is an ancestor of its head.
2. Confirm `docs/reports/M3_ACCEPTANCE.md` and this file exist on `rebuild/fastapi` (the records PR was merged).
3. Confirm the harness version is 2.2.1 and `python .taskmaster/tasks.py next` returns **21**.
4. Run `ruff check .` and `pytest -q -rs` and record the counts.
5. Create branch `phase-4` from `rebuild/fastapi`.

## Read first

`CLAUDE.md`, `AGENTS.md`, `.claude/rules/*.md`, `docs/reports/M3_ACCEPTANCE.md`, `tasks.py show` for 21, 22, 23,
24 and 48, and roadmap items 3.1, 3.2 and 3.5 in `docs/audit/IMPROVEMENT_ROADMAP.md` (grep them).

## Scope: tasks 21, 22, 23, 48 and gate 24

**Task 21 — typed session check (roadmap 3.1).** `check_session()` makes one authenticated request and returns
`valid`, `expired` or `network_error`. A network failure is never `expired`. It runs on connect, before each job
and on demand.
Accept when: mocked 401/403 gives `expired`; connection error or timeout gives `network_error`; 200 gives `valid`;
a job on a cached course still triggers the check.

**Task 22 — no dependence on the engine's canary course (3.2).** Our own check is authoritative.
Accept when: the engine raising `CookiesExpiredException` maps to `AuthExpired` with this app's own guidance, with
no mention of `cookies.txt`, and an unrelated probe course cannot cause a false "expired".

**Task 23 — session lifecycle states, backend only (3.5).** The UI part is phase 6.
Accept when: a simulated expiry mid-queue marks the remaining jobs `paused: auth` instead of failing them, and
they run after reconnect.

**Task 48 — reassess Pillow before M4 closes.** Run `pip_audit -r requirements.txt` and look for a newer
release. If a fix exists, apply it. If not, ask the owner to accept it again in writing. Never suppress it.

**Gate 24:** `python .taskmaster/run_checks.py run --only 24`.

## Things to check before designing

- Tests for 3.1 already exist, skipped, in `tests/unit/test_auth_service.py`. Un-skip them first.
- `services/auth_service.py` has stubs: `check_session` and `SessionStore.status` raise `NotImplementedError`.
- `engine.map_engine_error` already maps `CookiesExpiredException`; verify the message, hint and canary behaviour.
- `coursera_app/schema.sql` restricts job `status` with a `CHECK` that has no paused state, and uses
  `CREATE TABLE IF NOT EXISTS`, so an existing database will not pick up a changed constraint. Plan and test a
  migration that keeps existing jobs, or another design that needs none. Keep the "one running job per course" index.
- Carried in (logged on task 21): the 24-hour expiry given to session cookies, and a Windows CI test for the
  scratch folder's access list. Resolve each or say why not.

## Rules

- Never contact live Coursera or use real credentials. Use synthetic cookies, mocked HTTP, `tests/fake_coursera.py`
  and `tests/fixtures/sample_course/`.
- Never store, log or return cookies, CAUTH values or signed-URL query strings. Do not bypass authentication.
- No new dependency. No front-end work. No M5 work (tasks 42–45 stay open).
- Keep the legacy app working. Keep M2 credential protection and M3 download integrity intact.
- Do not suppress a vulnerability, delete a branch, force-push or change repository settings.
- Do not mark any manual check as performed. Nine are outstanding (`.taskmaster/docs/manual-checks.md`).
- Commit per task, `M4: <what> (roadmap <id>)`, log on the task, and render `TASKS.md`.

## How to work and finish

Work the tasks yourself using the `AGENTS.md` loop. **Do not run `/run-phase`, the `deliver` skill or
`merge_gate.py`:** the harness is set to merge automatically, and its gate squashes and deletes the branch. Run the
read-only reviewer agent on tasks flagged `review` and on the risky paths listed in `CLAUDE.md`; that does not
replace independent verification.

Finish by writing `docs/reports/M4_IMPLEMENTATION.md` (what changed, commands and results, Windows and Linux CI
counts, the audit output, what was not verified, and a handoff for an independent verifier). Update memory and
the Taskmaster records, but do not tick M4. Push `phase-4`, open a PR into `rebuild/fastapi`, check the CI job
logs including the audit step, then **stop and wait for the owner**. Do not merge and do not begin M5.
Claim only the tests you actually ran.
