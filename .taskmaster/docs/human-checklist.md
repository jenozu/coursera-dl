# Human checklist

Things only you can do. The agents queue them here and keep working instead of waiting for you.
Tick a box when it's done (`- [x]`). Each item: task id, exact steps, where to run them, what to send back (if anything).

## To do
- [ ] **Task 48: Reassess the Pillow advisory before closing M4**: read `docs/evidence/m4/pillow-audit.md`. No fixed
  release exists (2026-12-30). Accept CVE-2026-137940 again in writing (a comment on the M4 PR is enough), or say
  to hold M4. M4 is not accepted without this.
- [ ] At M7 cutover: switch the GitHub default branch back to `main` after merging `rebuild/fastapi` into it.
- [ ] Do the 2 M2 eyes-on checks in `.taskmaster/docs/manual-checks.md` (course listing and one small download, Windows).
- [ ] Do the 3 M3 eyes-on checks in `.taskmaster/docs/manual-checks.md` (Windows).
- [ ] Do the 4 deferred M1 eyes-on checks in `.taskmaster/docs/manual-checks.md` (Windows, no live course needed
  except where stated) and send back pass/fail per check.

## Done
- [x] M3 independently verified (M3-R1 PASS, `c82450a`) and accepted on 2026-12-30; PR #6 merged at the owner's
  instruction as `963f6ad`.
- [x] Review and merge the phase 2 PR: PR #5 merged as 44db33f (verified through the GitHub API at M3 preflight).
- [x] Decide how phase PRs reach rebuild/fastapi: owner set the GitHub default branch to `rebuild/fastapi` on 2026-12-29 (Option A, docs/reports/M1_RECONCILIATION.md section 3); verified via API and `git ls-remote --symref` before M2 started.
- [x] Merge PR #3 (https://github.com/jenozu/coursera-dl/pull/3): retargeted to rebuild/fastapi and merged by the owner 2026-12-29 (5d78d7e).
