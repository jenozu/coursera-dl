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
- M1 merged into rebuild/fastapi 2026-12-29 (PR #3, merge 5d78d7e, owner-merged; post-merge CI run 52588806450 green).
- Next: phase 2 (Backend core), task 7 first. Run `/run-phase 2` from a branch off rebuild/fastapi.
- In progress: none. Blocker before phase 2: owner decision on PR targeting (see human-checklist).
- Manual checks waiting: 4 deferred M1 eyes-on checks in .taskmaster/docs/manual-checks.md (not passed yet).
- Report: docs/reports/M1_RECONCILIATION.md.

## Facts (stable, max 15 lines)
- Dev machine: Windows 11, PowerShell + Git Bash, Python 3.12 venv at .venv.
- Local-only app: nothing is deployed; merging to main does not go live.
- Default branch: main (legacy app). Integration branch for the rebuild: rebuild/fastapi; phase PRs target it, not main.
- deliver opens PRs with base=<default branch>; until the owner changes that, check every phase PR's base.
- Phase numbers equal milestone numbers (phase 3 = M3).
- Phase 8 needs the user on Windows with a real Coursera account.

## Decisions since the PRD (max 8 lines, newest first; full text in the PRD decision log)
- 2026-12-29: rebuild/fastapi is the trunk until M7; main is merged into only at cutover. PR #2 had landed on
  harness-bootstrap, so v2.2.1 reached the trunk via PR #3.
- 2026-11-16: Built with master-harness v2.2.0: lead (Opus) → phase-runner (Sonnet) → builders
  haiku → sonnet → opus. Manual checks batched per phase.

## Learned / gotchas (max 15 lines, newest first)
- CI uses default pull_request types: changing a PR's base starts no run, and there is no workflow_dispatch (close/reopen the PR to re-run).
- README says legacy app needs Py 3.11 (coursera-dl 0.11.5); memory says dev venv is 3.12. Unresolved until task 8.
- pytest default tmp (AppData\Temp\pytest-of-andel) is access-denied here; pytest.ini now sets --basetemp=.pytest_tmp.
- scripts/run.ps1 starts legacy Streamlit until M5; coursera_app/download_engine.py is ruff-excluded (legacy).
- app.py:209 doesn't catch InvalidSlug (parking-lot).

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
- Which cookies beyond CAUTH does dl_coursera need? Try CAUTH only first.
- Can dl_coursera honor resolution / subtitle language? Out of v1 scope until proven.
