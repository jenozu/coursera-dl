# M3-R1: reliability and security corrections

PR #6, branch `phase-3`. Started from `9afe412`; code checkpoint `5a8334d`. Review checkpoint `e49c79c`.
Not merged. `main`, repository settings and the harness are unchanged; M4 is not started.

## Result

All 11 findings are addressed, with the residual risks listed in
[finding dispositions](../evidence/m3-r1/finding-dispositions.md). The 16 failing reviewer probes pass
unmodified on Python 3.11 and 3.12, and CI is green on Windows and Ubuntu. The dependency audit still fails on
Pillow. Details: [test results](../evidence/m3-r1/test-results.md).

## What changes for you

- A second download of the same course waits for the first.
- The legacy app lists files it kept but could not verify.
- `.webm` now counts as a video.
- The crawl gives up on a silent server instead of hanging.

## How it was done

One session, no subagents and no independent review of these fixes. Defects were reproduced first (F4 has no
reproduction in the report; it is covered by new stall and cancel tests).

## Still open

Live Coursera behaviour and your Windows machine are unverified. 4 M1, 2 M2 and 3 M3 manual checks are not
performed. Deferred items from M3 remain: `extra=` log redaction, raw settings `OSError`, legacy handlers showing
exception text, the 24-hour session-cookie expiry, long paths without long-path support, hostile shared folders.
Downloads by a version without the new lock are not excluded by it: close older copies of the app.

## Handoff for the independent reviewer

Check the PR #6 head against `9afe412` without relying on this report. Synthetic data only; do not merge.

1. Fresh clone, Python 3.11 and 3.12, `pip install -r requirements-dev.txt`.
2. Run your probes unmodified, `pytest -q -rs`, `ruff check .`, `scripts/check_engine.py` and
   `pip_audit -r requirements.txt`; read the CI job logs, including the audit step.
3. Attack the locking (`coursera_app/locks.py`): two processes, app plus job manager, a killed holder, cancel
   while waiting, course names differing only in case, lock order under `run_downloads` and the re-gather.
4. Attack `_Fetch.stream`: exception mapping around `read1`, chunked and `Content-Length` truncation, compressed
   replies, resume after a drop, disk full.
5. Attack the engine session patch: does every engine request time out, does cancel cache nothing, is the cookie
   file always removed.
6. On Windows, run the two-tab case and check lock release after killing the app.
