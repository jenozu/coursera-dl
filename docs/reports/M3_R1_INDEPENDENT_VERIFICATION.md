# M3-R1 independent verification (QA.M3-R1)

Date: 2026-12-29. Reviewer: the separate Claude session that wrote the QA.M3 report; it did not implement
M3 or M3-R1. No application code was changed, PR #6 was not merged, no setting was changed. Synthetic data
and loopback servers only.

## Verdict: PASS

F1 to F11 are corrected, and no merge blocker was found. This clears the QA.M3 HOLD. It does not merge
anything: merging PR #6 and accepting the residual risks and the Pillow advisory are the owner's decisions.

## Checkpoints

| Item | Value |
|---|---|
| `refs/heads/phase-3`, PR #6 head (verified) | `9c653294f2858116afd40f373421d51863280fc3` |
| Previously reviewed | `9afe41206d7bc6a34816f658360f3a194ef61855` (an ancestor) |
| `refs/heads/rebuild/fastapi` (PR base) | `44db33f590a7a653fc3492fd0220349b9db1f411` |
| `refs/heads/main` | `f35f398c0e1af1221eca449e9d3a7d7fb49c9ef8` |
| PR #6 | open, not merged, mergeable state `clean` |

`.github`, `scripts` and `.claude/harness.json` are not in the correction diff.

## What was checked

| Request | Result |
|---|---|
| 1. Original 40 probes, unmodified | 40 passed on Python 3.11 and 3.12 (byte-identical to `e49c79c`) |
| 2. F1 to F11 in source | All corrected: [findings](../evidence/m3-r1-independent/findings-verification.md) |
| 3. Course and file locking | Held across processes, with a killed or frozen holder, app against job manager, and a 12-thread mixed run. No deadlock. One edge case (R1) |
| 4. Integrity and compressed replies | No truncated or damaged reply was promoted, over HTTP or TLS. A full disk is reported as one |
| 5. Crawl timeout and cancel limits | Acceptable for M3 (below) |
| 6. Hosted CI and audit | Tests and Ruff pass in all 8 jobs. **The dependency audit fails** (Pillow) |
| 7. Residual risks and Pillow | Below |
| 8. M2 credential protection | No regression found |

Counts, commands and CI run ids: [test-results.md](../evidence/m3-r1-independent/test-results.md).

The implementer's before/after claims also reproduced: its `test_m3_r1.py` gives 18 failed, 3 passed
against the `9afe412` source.

## Demonstrated merge blockers

None.

## Optional improvements

None of these blocks the merge.

| ID | What | Evidence | Suggested |
|---|---|---|---|
| R1 | The lock treats every `OSError` as "another download holds it". Where locking is unsupported, a download waits forever with no message, and the legacy app has no cancel. Before M3-R1 it would have run | Fault injection (`ENOLCK`, `EOPNOTSUPP`); not seen on a real filesystem | Wait only on "would block" errors; fail on the rest |
| R2 | The F4 and F2 residuals are written only in the M3-R1 documents; I found no entry in `tasks.json` or the parking lot | Search of the plan | Record them, and add an overall crawl deadline before M5 |
| R3 | A job waiting for a busy course shows `crawling` and holds back jobs for other courses; a second legacy tab waits without a message | Observed (job); source (tab) | A "waiting" message or state in M5/M6 |
| R4 | Raw `deflate` and zero-padded gzip replies are now refused; the old code accepted them. Only a server that ignores `Accept-Encoding: identity` would send them | Probes, old and new source | Leave, unless live use shows it |
| R5 | The job manager takes the course lock before `check_course_path`, so a too-deep path on Windows without long paths may report `storage_error` instead of `path_too_long` | Source only; not reproduced | Check the path first |

## Crawl timeout and cancel limits

Acceptable for closing M3.

- A silent server: cancel took effect after 30.1 s in the crawl and 29.0 s in a download, with the real
  timeouts. Before M3-R1 the crawl could wait forever.
- A server that keeps trickling a reply can hold the crawl for as long as it likes; cancel waits for that
  reply to end. Measured: a reply of about 4 s with a 0.5 s read timeout delayed cancel by 3.7 s.
- This needs an unusual server, and the job manager has no user interface until M5. Treat R2 as a condition
  for M5, not for this merge.
- Roadmap 4.3 asks for cancel "within one chunk interval". That holds on a link that is delivering data;
  on a silent one the bound is the read timeout.

## Residual risks and Pillow

- The risks listed in the M3-R1 dispositions match what I found in source. Older copies of the app are not
  excluded by the new lock; close them before using this one.
- **Pillow 13.0.0, CVE-2026-137940: open.** `pip_audit` exits 1 locally and in every CI job, and
  `continue-on-error: true` makes the job green anyway. On 2026-12-29 the newest release the package index
  offered was still 13.0.0, so there is nothing to upgrade to.
- Reachability: the advisory is in `ImageMath`; no tracked `.py` file imports `ImageMath` or PIL. Pillow is
  installed as a Streamlit dependency. Public trackers disagree on the fixed version
  ([Debian](https://security-tracker.debian.org/tracker/CVE-2026-137940) lists versions through 13.1.0).
- I assess it as not a merge blocker. Accepting it is the owner's call; recheck when 13.1.x appears.

## Not verified

- I ran nothing on Windows; Windows results come from CI. macOS is untested.
- Live Coursera was not contacted.
- 9 manual checks (4 M1, 2 M2, 3 M3, including the new two-tab check) are not performed.
- The legacy app's new notice was tested with Streamlit's test runner and a stubbed download, not a browser.
