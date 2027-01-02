# Coursera Downloader memory (short-term project state)

<!-- Rules files without a `paths:` header load at the start of every Claude Code session, so nothing needs to
     import this. HTML comments like this one are stripped before loading and cost no context. -->

**Why this file exists:** so a new session knows where things stand without re-reading the PRD, task logs or
old chats. Open `.taskmaster/` only for the task you're working on.

**Who edits it:** the phase-runner, **once at the end of each run**, in its own commit. The lead also edits it
after resolving an escalation or when the human gives a fact worth keeping. Everyone else only reads it.
Never update it per task.

**Size rules (the point of the file):**
- Max ~80 lines. Each section has a cap; when it's full, delete the least useful line before adding one.
- Replace, don't append: "Now" is overwritten every time; outdated lines are deleted, not struck through.
- Only add to "Learned" what would save a future session 5+ minutes or prevent a repeat failure.
- Details belong in `tasks.py log <id>`; this file holds one-line pointers ("see 7.3 log").

---

## Now (overwrite each time, max 6 lines)
- M4 merged (PR #8). M5, M6 and the M7 launcher/docs are on app-completion; PR to rebuild/fastapi: do NOT merge without the owner.
- Next: owner tests with docs/MANUAL_TESTING.md; then task 31 (remove Streamlit) and M8.
- Nothing has run against live Coursera. All manual checks NOT YET PERFORMED (manual-checks.md, MANUAL_TESTING.md).
- Pillow CVE-2026-137940 accepted for development only; recheck at release (39.1).
- Status page: docs/PROGRESS.md.

## Facts (stable, max 15 lines)
- Dev machine: Windows 11, PowerShell + Git Bash, Python 3.12 venv at .venv (fine since M2 removed coursera-dl).
- Local-only app: nothing is deployed; merging to main does not go live.
- GitHub default branch is rebuild/fastapi (owner, 2026-12-29) until M7 cutover; main keeps the legacy app.
  Still confirm each phase PR's base is rebuild/fastapi.
- Phase numbers equal milestone numbers (phase 3 = M3).
- Phase 8 needs the user on Windows with a real Coursera account.

## Decisions since the PRD (max 8 lines, newest first; full text in the PRD decision log)
- 2026-12-30: M3 accepted; Pillow accepted for development only; R1 and crawl deadline required before M5 acceptance.
- 2026-12-29: rebuild/fastapi is the trunk until M7; main is merged into only at cutover. PR #2 had landed on
  harness-bootstrap, so v2.2.1 reached the trunk via PR #3.
- 2026-11-16: Built with master-harness v2.2.0: lead (Opus) → phase-runner (Sonnet) → builders
  haiku → sonnet → opus. Manual checks batched per phase.

## Learned / gotchas (max 15 lines, newest first)
- Sign-in (2027-01-01): rookiepy ignored Firefox's WAL and other profiles (now firefox_cookies.py). Never call it for an App-Bound or running Edge/Brave: it bypasses ABE as admin and force-closes browsers. Diagnose: `python -m coursera_app.browser_auth`.
- dl_coursera probes a fixed course to test sign-in and makes that probe session first; engine._EngineSession redirects it.
- merge_gate.py squashes and deletes the head branch; the owner wants regular merges and branches kept: open the PR and stop.
- Engine writes scratch trees deeper than MAX_PATH: tmpstore.long_path. CI Windows has long paths on, so it proves little.
- CI uses default pull_request types: changing a PR's base starts no run, and there is no workflow_dispatch (close/reopen the PR to re-run).
- engine.py is the only dl_coursera importer (test enforces it); legacy download_engine delegates to it.
- Cookie file: tmpstore.py + winsec.py (Windows ACL, only CI can test it); engine loader drops blank/0 expiry.
- pytest default tmp (AppData\Temp\pytest-of-andel) is access-denied here; pytest.ini now sets --basetemp=.pytest_tmp.
- scripts/run.ps1 and start.cmd start the new app; scripts/demo.py runs it against the fake server.
- Legacy Streamlit: streamlit run app.py; coursera_app/download_engine.py is ruff-excluded.

## Model routing record (update counts at each close-out)
| Tier | Done first try | Escalated up | Notes |
|---|---|---|---|
| haiku | 3 | 1 | |
| sonnet | 0 | 1 | |
| opus | 1 | 0 | |
<!-- If one tier escalates on 3 tasks in a row, the phase-runner escalates to the lead, who may raise that tier's
     starting complexity in .claude/skills/next-task/SKILL.md. If haiku passes everything, give it complexity 4 too. -->

## Open questions for the human (max 5; delete once answered)
- rookiepy on Windows with Edge/Brave may need Administrator or fail on new browser encryption: unverified until phase 8, manual CAUTH is the fallback.
- Do signed asset URLs expire while queued? Design re-gathers on 403.
- Which cookies beyond CAUTH does dl_coursera need? M2 keeps the full browser set; CAUTH-only needs a live test.
- Can dl_coursera honor resolution / subtitle language? Out of v1 scope until proven.
