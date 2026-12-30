# M3 implementation report: download engine

> Superseded in part by [M3_R1_CORRECTIONS.md](M3_R1_CORRECTIONS.md): independent verification found 11 defects,
> since corrected. The security assessment and limitations below describe `9afe412`.

Branch `phase-3` from `44db33f590a7a653fc3492fd0220349b9db1f411`, PR to `rebuild/fastapi`. Not merged.

## How it was built

One Claude cloud session acted as lead and built tasks 14-19 itself. The harness `phase-runner`, builder and
verifier subagents, `/run-phase`, `deliver` and `merge_gate.py` were not used. One read-only `reviewer` subagent
reviewed the M3 diff. The task 20 gate was run with the harness script.

## Preflight

Verified: `rebuild/fastapi` at `44db33f` and default branch; `main` at `f35f398`; PR #5 merged; harness 2.2.1;
CI run 52642115271 green on all four jobs; tasks 14-20 are phase 3. One conflict: correction tasks 40 and 41
were still `in-progress`. They were marked done on the owner's statement that M2-R2 passed independent
verification at `b5b4dc1`; no written M2-R2 verification report was found in the repository branches.

## Task dispositions

Tasks 14-20: done in Taskmaster. M3 is left unticked in CLAUDE.md and MASTER_PLAN.md until you accept it.

## Behaviour you may notice

- The legacy app now writes reading pages only when readings, everything, or nothing is selected.
- Old `crawl.pkl`, `crawl.json`, `gather.json` and the failed-task list are deleted from a course's `.cache`.
- A file that cannot be checked against the server is kept and reported `unverified`.
- A partly unreadable course ends `done_with_errors` (`partial_course`), not `done`.

## Review findings (all addressed in `da9f4fe`)

| # | Finding | Fix |
|---|---|---|
| 1 | Partly failed crawl reported as success | Job and legacy summary report it |
| 2 | A failed final DB write could block the queue | Worker recovers stale rows before claiming |
| 3 | Resume without ETag/Last-Modified could mix two objects | Restart instead |
| 4 | Known wrong-sized file reported skipped | Reported failed |
| 5 | Windows scratch paths could exceed 260 characters | Long-path prefix on the scratch folder |
| 6 | Re-signed subtitle URL looked like a new file | `expiry` treated as a signing parameter |

The reviewer did not re-review the fixes. Its test note (a weak Range assertion) was also fixed.

## Security assessment

- Tests use only synthetic data, mocks and loopback servers. Nothing contacted live Coursera.
- The reviewer found no cookie or signed query string on disk, in the database or in events, no path escape,
  and no pickle read from the download folder (static reading plus its local reproductions, before the fixes).
- M2 cookie validation and Windows ACL code paths are kept; `tmpstore.py` gained the scratch folder beside them.
  Windows ACL tests passed in CI.
- Engine-written reading files now pass through the path rules (carried-forward item from M2: addressed).
- No dependency added or changed.

### Pillow CVE-2026-137940 (reassessed 2026-12-29)

Still present in all four CI audits, and no fixed release was available: 13.0.0 is the newest on PyPI.
Sources disagree on whether 13.1.0 will fix it ([Debian tracker](https://security-tracker.debian.org/tracker/CVE-2026-137940),
[Vulert](https://vulert.com/vuln-db/pillow--imagemath-integer-division-and-modulo-can-trigger-a-hardware-exception)).
Downgrading to 12.3.0 is worse (same advisory and others). The flaw is a crash in `ImageMath`; a search of
`app.py` and `coursera_app` found no use of it. Pillow arrives through Streamlit, which M7 removes. Not suppressed.

## Remaining limitations

- Not verified: live Coursera compatibility, CAUTH-only cookies, anything on your own Windows machine.
  4 M1, 2 M2 and 2 M3 manual checks are NOT YET PERFORMED.
- The engine's own requests have no timeout and a crawl cannot be cancelled; shutdown can report failure then.
- Signed addresses are never cached, so real courses will probably be crawled again on each run.
- Long-path handling is untested on a machine without long-path support (CI runners have it enabled).
- Hostile shared download directories are not supported.
- `JobManager` is not wired to any UI (M5). Reading pages are not job items.
- Existing Python 3.11 venvs may need the `setuptools` upgrade in the README.
- Still deferred: logging `extra=` redaction (M5), raw settings `OSError`, legacy handlers showing exception
  text, 24-hour session-cookie expiry.

## Kinds of evidence

- **Executed here:** local test, lint, gate, audit and engine-contract results.
- **Hosted CI:** Windows and Ubuntu results in `docs/evidence/m3/test-results.md`.
- **Static inspection:** reviewer's security reading; the `ImageMath` search.
- **Assumed, unverified:** real Coursera URL shapes (including `expiry`), server support for Range and validators.

## Independent verification handoff

Verify `phase-3` against `44db33f` without trusting this report. Use synthetic data only; never contact Coursera,
use real credentials or merge.

1. Fresh clone, check out the PR head, Python 3.11 and 3.12, `pip install -r requirements-dev.txt`.
2. Run `pytest -q -rs`, `ruff check .`, `python scripts/check_engine.py`, `pip_audit -r requirements.txt`, and
   `python .taskmaster/run_checks.py run --only 20` (expects `.venv`). Read the CI job logs for the PR head.
3. Try to break resume: changed object, bad Content-Range, ignored Range, missing length, disk full.
4. Kill a process mid-job and restart; cancel during crawl and download; submit one course twice; fail DB writes.
5. Search the download folder, database and logs for planted cookie values and signed query strings.
6. Plant `crawl.pkl` and a hostile `structure.json` and slugs in a course folder.
7. On Windows: run with long paths disabled; check the cookie and scratch folder ACLs and cleanup.
8. Confirm the diff touches no `.github`, `.claude` configuration, requirements or M4+ work.
