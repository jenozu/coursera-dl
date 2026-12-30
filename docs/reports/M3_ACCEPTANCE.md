# M3 — Acceptance and reconciliation record

Date: 2026-12-30 (America/Toronto). Written after the merge, on branch `docs/m3-acceptance`. No application code,
test, CI, harness or repository setting changes.

## 1. Owner decision

- M3-R1 PASS accepted; merge of PR #6 into `rebuild/fastapi` approved, as a regular merge commit.
- Pillow advisory accepted **for continued development only**; reassess before closing M4 and before final release.
- Unsupported filesystem locking and overall crawl deadlines are required corrections before M5 acceptance.

## 2. Checkpoints

| What | SHA |
|---|---|
| Approved implementation (PR #6 head) | `9c653294f2858116afd40f373421d51863280fc3` |
| Independent verification (`review/m3-verification`) | `c82450a07c577f249b1fbfd40cc7d7e41e16956a` |
| Trunk before the merge | `44db33f` |
| Merge commit on `rebuild/fastapi` | `963f6adc8a84480c89bc91cc24a4d158edc2bb7f` |

Reports on `review/m3-verification` (not merged into the trunk):
`docs/reports/M3_INDEPENDENT_VERIFICATION.md` (first review, HOLD at `9afe412`) and
`docs/reports/M3_R1_INDEPENDENT_VERIFICATION.md` (corrections, PASS at `9c65329`).

## 3. Merge checks

Before: both checkpoints at their branch heads; PR #6 open, base `rebuild/fastapi`, mergeable state `clean`; 8/8
check runs on `9c65329` succeeded; the review branch added only documents; `pip_audit` still reported Pillow only.

After: the merge commit has parents `44db33f` and `9c65329`, its tree is identical to `9c65329`
(`2eb23fe4a82ce5b9c597aa9a4636972b7f5221e2`), PR #6 shows merged, and every branch still exists.
Post-merge CI run 52787851745: 4/4 jobs succeeded.

| Job (3.11 and 3.12) | Tests | Ruff | `pip_audit` |
|---|---|---|---|
| Ubuntu | 356 passed, 20 skipped | clean | exit 1: Pillow only |
| Windows | 362 passed, 14 skipped | clean | exit 1: Pillow only |

A green run does not mean a clean audit: the audit step is `continue-on-error`.

**Merge method:** the GitHub merge API with `merge_method=merge`, not `.claude/scripts/merge_gate.py`. The gate
tries a squash first and deletes the head branch, which contradicts the owner's instruction. The harness was not
changed.

## 4. Pillow

`pillow 13.0.0`, CVE-2026-137940. Rechecked 2026-12-30: no fixed release available from PyPI. It comes in only
through Streamlit. Open, not suppressed. Tasks 48 (before closing M4) and 39.1 (before final release).

## 5. Taskmaster reconciliation

- M3 tasks 14–20 were already `done`; acceptance is logged on task 20. M3 is ticked in `CLAUDE.md` and
  `MASTER_PLAN.md`.
- **Tasks 40 and 41 (M2 corrections)** stay `done`, on this evidence:
  - M2-R1 independent verification (`review/m2-r1-verification`, `660cddc`) returned **HOLD** at `fcfcd60`.
    Task 41 then addressed its cookie-expiry blocker and follow-ups.
  - The owner stated that M2-R2 verification passed at `b5b4dc1`; PR #5 merged as `44db33f`; post-merge CI run
    52642115271 was green.
  - **No M2-R2 verification report exists on any branch.** That step rests on the owner's statement. The M3-R1
    review found no regression in M2 credential protection, which is not the same as verifying M2-R2.

## 6. Residual findings

| ID | Finding | Task | Milestone | Condition |
|---|---|---|---|---|
| R1 | Waits forever where the filesystem cannot lock | 42 | M5 | Required before M5 acceptance (gate 45) |
| R2 | No overall crawl deadline; cancel and downloads unbounded against a trickling server | 43 | M5 | Required before M5 acceptance (gate 45) |
| R3 | Busy course shows `crawling` and blocks other courses | 46 | M6 | Phase 6 |
| R4 | Raw deflate and padded gzip replies refused | 47 | M8 | Decide from live evidence |
| R5 | Course lock taken before the path check | 44 | M5 | Phase 5; not an owner acceptance condition |

Acceptance criteria are in each task (`python .taskmaster/tasks.py show <id>`). Milestones for R3–R5, and M5 for
R5, are Claude's assignments and can be changed.

## 7. Manual checks: nine, all NOT YET PERFORMED

Details in `.taskmaster/docs/manual-checks.md`, unchanged by this record.

- M1: Streamlit outcome summary on failure; Streamlit not reachable from the LAN; fresh install per README;
  legacy app Python version.
- M2: course listing through the memberships endpoint; one small legacy download on Windows.
- M3: repeat download and resume; deep course titles without long-path support; two tabs on one course.

## 8. Previously deferred requirements

| Requirement | Where it is now tracked |
|---|---|
| Redaction of logging `extra=` fields and factory-less records; uvicorn access formatter; safe-logging contract before M5 integration | log on task 25 |
| Raw `OSError` from `settings.save_settings` | log on task 25, parking lot |
| 24-hour expiry on session cookies | log on task 21 |
| Windows CI test for the scratch folder's access list | log on task 21 |
| Legacy handlers showing exception text | parking lot (goes with Streamlit in M7) |
| Job-wide back-off on repeated 429 (roadmap 4.6; no task exists) | parking lot |
| `fsync` before rename; long paths without long-path support; hostile shared download folders | parking lot |
| CAUTH-only cookie file after live verification | parking lot (needs M8) |
| Subtitle language and resolution choice; dashboard tiles, queue reordering, scheduling, notifications, pause; quizzes and notebooks unless the engine supports them | parking lot, roadmap "Deferred" |
| `dl_coursera` 1.0.1 does not list notebook items; evaluate 1.1.0 | parking lot |
| Default branch back to `main` at cutover | human checklist (M7) |

The parking lot's older entries are all kept.

## 9. Not verified

Live Coursera behaviour, the owner's Windows machine and the nine manual checks. This record adds no new testing
of application code.
