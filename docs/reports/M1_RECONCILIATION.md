# M1.04 — Post-merge reconciliation and M2 readiness

Date: 2026-12-29 · Scope: documentation only · Branch: `docs/m1-reconciliation` (from `rebuild/fastapi` @ `5d78d7e`)

Legend: **[V]** verified from git or the GitHub API in this session · **[R]** stated in repo records or by the owner ·
**[A]** inference · **[X]** not available.

## 1. Verified checkpoint

| Item | Value | |
|---|---|---|
| `rebuild/fastapi` head | `5d78d7eebeb87f99d228f6ae4dfe801b8b124b5b`, "Merge pull request #3 from jenozu/phase-1" | [V] |
| Merge parents | `59cf976` (old trunk) + `d33d25e` (phase-1) — regular merge commit | [V] |
| PR #3 | closed, merged 2026-12-29T18:44:23Z, base `rebuild/fastapi`, merge SHA = `5d78d7e` | [V] |
| Content | tree of `5d78d7e` is identical to `phase-1` (`d33d25e`) | [V] |
| Harness | `.claude/HARNESS_VERSION` = `2.2.1` on `rebuild/fastapi` | [V] |
| Default branch | `main` (unchanged) | [V] |
| Stale branches | `phase-1`, `harness-bootstrap`, `harness-upgrade` still exist (not deleted, as instructed) | [V] |

## 2. CI

- Pre-merge: run 43949214175, event `pull_request`, head `d33d25e`, conclusion **success** [V]. Because the merge tree
  equals `d33d25e`'s tree, this run tested the exact merged content.
- Post-merge: run 52588806450, event `push` on `rebuild/fastapi` at `5d78d7e`, conclusion **success** [V].
  Matrix per `ci.yml`: Ubuntu + Windows × Python 3.11 + 3.12 (per-job results not listed individually here) [V/A].
- Root cause of the earlier missing run (from M1.01): `ci.yml` uses `pull_request` with default activity types
  (opened, synchronize, reopened); a base-branch change is an `edited` event and starts no run; there is no
  `workflow_dispatch`. To re-run without a commit, close and reopen the PR.

## 3. Harness default-branch targeting — recommendation

**How it works today [V]:**
- `.claude/skills/deliver/SKILL.md` step 3 opens phase PRs with `base=<default>`; step 1 merges `origin/<default>`
  into the work branch; after a merge it checks out `<default>` and branches the next phase from it.
  `run-phase` does the same after "Merged PR #n".
- `.claude/scripts/merge_gate.py` `base_ref()` reads `harness.json` from the **PR's base** first, then `origin/HEAD`.
  So the gate already behaves correctly for a PR based on `rebuild/fastapi`; only the skills assume the default.

With `main` as default, the next phase-runner would branch from `main`, merge `main` into phase work, and open its PR
against `main` — the same mistake as PR #3, but worse, because `main` lacks the M0/M1 code.

**Options:**

| Option | What changes | Risk |
|---|---|---|
| A. Temporarily set GitHub default branch to `rebuild/fastapi` until M7, then back to `main` | Repository setting only; no files | Visitors and fresh clones see the in-progress rebuild; easily reversed |
| B. Owner rule in `.claude/rules/project.md`: "integration branch is `rebuild/fastapi`; read `<default>` as it" | One protected file (owner override, allowed by CLAUDE.md) | Relies on every agent applying the override; `git symbolic-ref origin/HEAD` still says main |
| C. Edit `deliver` / `run-phase` skills | Harness files | Diverges from v2.2.1; overwritten by the next harness upgrade; excluded by the owner's instructions |

**Recommendation: A**, plus a belt-and-braces line in the phase handoff prompt telling the lead to confirm the base
of each phase PR. A is mechanical (every `<default>` lookup and `origin/HEAD` agree), needs no code or harness change,
and is undone in one click at M7 cutover. Local clones must refresh `origin/HEAD` afterwards:
`git remote set-head origin -a`. If the owner prefers `main` to stay default for visitors, choose B and the lead must
check each PR's base before running the gate. Not done here: changing the default branch is the owner's action.

## 4. Record reconciliation (this PR)

| File | Before | After |
|---|---|---|
| `MASTER_PLAN.md` | Legacy Phase 1–8 checklist only; no milestone status; literal `\n` still in reference notes (roadmap 1.5 said fixed) | Adds an M0–M8 status block mapped to Taskmaster, warns that legacy "Phase n" ≠ Mn, fixes the `\n`. Legacy feature boxes unchanged (none became verified by M1) |
| `CLAUDE.md` | M0 and M1 ticked | **Unchanged** — already correct; it is a never-auto (protected) path |
| `.taskmaster/tasks/tasks.json` | tasks 1–6 done, no PR record | Log on task 6: PR #3, `5d78d7e`, CI run, deferred checks. Statuses unchanged. `tasks.py validate` ok |
| `TASKS.md` | — | Regenerated with `render_tasks_md.py` (6/39) |
| `.claude/rules/memory.md` | "PR via deliver", default branch note outdated | "Now" overwritten to post-merge state; facts, decision and two gotchas added; 62 lines (cap ~80) |
| `.taskmaster/docs/human-checklist.md` | PR #3 item unticked under Done | Ticked with merge record; two To-do items: branch-targeting decision, deferred eyes-on checks |
| `.taskmaster/docs/manual-checks.md` | empty | Four eyes-on checks, each marked **NOT YET PERFORMED** |

## 5. Outstanding M1 manual verification (deferred, not passed)

1. Task 3 / roadmap 1.2 — failure-path UI summary (read-only verification so far).
2. Task 4 / roadmap 1.3 — no Network URL, LAN refused (one manual run on 2026-11-16 [R]; repeat post-merge).
3. Task 1 / roadmap 1.4 — fresh install following README verbatim (no evidence).
4. Legacy app Python version — README needs 3.11; memory records a 3.12 venv. Expected limitation until task 8.

None blocks M2: M2 code is exercised by unit tests with the fake server, and task 8 removes the Python 3.11 constraint.

## 6. Risks carried into M2

- Branch targeting (section 3) — must be settled before `/run-phase 2`.
- Legacy app possibly not runnable on the dev venv; CLAUDE.md requires it to keep working until M7. Task 8 fixes
  the root cause; until then legacy `auth.py` has no automated test.
- Parking lot: `app.py` does not catch `InvalidSlug`; reason codes not human-readable.

## 7. M2 handoff (Task 7 first)

Task 7 — engine adapter, services layer, typed errors (roadmap 2.1): move crawl/gather out of
`coursera_app/download_engine.py` into `coursera_app/engine.py`; implement `coursera_app/services/` with no
Streamlit/FastAPI imports; complete the `errors.py` hierarchy (AuthExpired, CourseNotFound, NetworkError, DiskError,
RateLimited) with engine-exception mapping; un-skip `tests/unit/test_engine_new.py` and `tests/unit/test_errors.py`;
legacy app keeps working. Then tasks 8–12 and gate 13.

Prompt for Claude Code (Windows, repo root):

```
Resume jenozu/coursera-dl at M2. Read CLAUDE.md, .claude/rules/memory.md, docs/reports/M1_RECONCILIATION.md.
State: rebuild/fastapi includes M0+M1 (5d78d7e, CI green) plus the docs/m1-reconciliation PR if merged.
Harness v2.2.1 — do not upgrade it.
Before any code: git fetch; git remote set-head origin -a; report origin/HEAD. If it is not
origin/rebuild/fastapi and .claude/rules/project.md has no integration-branch override, STOP and ask me.
Then: git checkout rebuild/fastapi && git pull; git checkout -b phase-2; run /run-phase 2 starting with task 7
(roadmap 2.1). Before running merge_gate, confirm the phase PR's base is rebuild/fastapi.
Do not perform or tick the deferred M1 eyes-on checks; leave them for me. No live Coursera.
```
