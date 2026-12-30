# M3 independent verification (QA.M3)

Date: 2026-12-29. Reviewer: a separate Claude session that did not implement M3. Review only: no application
code was changed, PR #6 was not merged, no setting was changed.

## Verdict: HOLD

One merge blocker (F1): M3's append-mode resume lets two overlapping downloads of one course leave an
oversized, corrupt file under its final name while neither run reports a failure.

## Executive summary

- The reported baseline is accurate. Tests, Ruff, integration tests and CI counts all reproduced.
- The download protocol, restart recovery, on-disk secret handling and path containment held under attack.
- The dependency audit **fails** (one Pillow advisory) although CI shows green.
- 11 findings: 0 Critical, 1 High, 3 Medium, 7 Low. F1 to F3, F5 to F11 are reproduced; F4 is from source.
- F3 and F4 predate M3.

## Verified checkpoints

| Item | Value |
|---|---|
| `refs/heads/phase-3`, PR #6 head | `9afe41206d7bc6a34816f658360f3a194ef61855` |
| `refs/heads/rebuild/fastapi` (default, PR base) | `44db33f590a7a653fc3492fd0220349b9db1f411` |
| `refs/heads/main` | `f35f398c0e1af1221eca449e9d3a7d7fb49c9ef8` |
| PR #6 | open, not merged, mergeable |

## Task acceptance

| Task | Result |
|---|---|
| 14 Robust fetch loop | **Not accepted** (F1) |
| 15 Job manager and schema | Accepted with notes (F7) |
| 16 Cancel and cleanup | Accepted with notes (F2, F4, F6) |
| 17 JSON cache | Accepted with notes (F5) |
| 18 Content types | Accepted with notes (F8) |
| 19 End-to-end test | Accepted |
| 20 Phase gate | Accepted |

Detail: [requirements-traceability.md](../evidence/m3-independent/requirements-traceability.md).
Test, CI and audit results: [test-results.md](../evidence/m3-independent/test-results.md).

## Findings

Line numbers refer to `9afe412`. Reproduce any of them with
`python -m pytest -q docs/evidence/m3-independent/repro -k <test name>`.

### F1 (High): overlapping downloads corrupt a file that is reported as fine

- **Where:** `coursera_app/download_engine.py:81-123` (no lock per course or file);
  `coursera_app/downloader.py:200` (resume appends with `"ab"`), `:203-207` and `:252-261` (promotion trusts a
  byte counter, not the file's size).
- **Requirement:** task 14 and roadmap 4.1: no truncated or wrong file under a final name.
- **Reproduce:** `test_second_tab_started_during_a_fresh_download`. Start a download; 0.5 s later call
  `download_course` again for the same course.
- **Expected / actual:** a 307200-byte file, or a reported failure / a 372736-byte file, first call
  `succeeded 1`, second `skipped 1`, `failed 0`. With an existing partial file: 483328 bytes.
- **Why:** the second call finds the first call's `.part` and appends to it. Each counts only its own bytes.
- **Impact:** a damaged video or PDF that the user believes is complete. It is repaired only if the same course
  is downloaded again. Needs two sessions at once (for example two tabs).
- **Introduced by M3:** yes. The same probe at `44db33f` leaves a correct file.
- **Correction:** hold an exclusive lock per course (or target file) across download and promotion, so the
  second caller is refused or waits; it must work between Streamlit sessions and the job manager. Also require
  `getsize(.part) == total` before the rename. The size check **alone is not enough**: the other writer can
  still append after the rename.

### F2 (Medium): cancel and resume work only in whole 64 KiB reads

- **Where:** `coursera_app/downloader.py:252-261` (`r.iter_content(_CHUNK)` returns only when 64 KiB have
  arrived, or at the end).
- **Requirement:** roadmap 4.3 (cancel returns within one chunk interval, `.part` left for resume); 4.1
  (disconnect mid-body, then resume).
- **Reproduce:** `test_cancel_returns_promptly_on_a_slow_link`, `test_drops_under_one_chunk_still_make_progress`.
- **Expected / actual:** cancel in about a second, received bytes kept / at 4 KiB/s cancel returned after
  11.8 s with 0 bytes kept. A link that drops every 60000 bytes made 16 requests and no progress.
- **Impact:** slow or unstable links. The read timeout never fires on a trickle. By arithmetic (not tested),
  below about 1.5 KiB/s a chunk outlasts `shutdown`'s 45 s. At ordinary speeds the effect is not noticeable.
- **Correction:** read what is available (for example urllib3 `read1`, keeping the current exception mapping)
  and write it before checking cancel. A smaller chunk only reduces the problem. Not tested by this review.
- The existing cancel test trickles 64 KiB pieces, so it cannot see this.

### F3 (Medium, predates M3): a signed URL can be printed to the console

- **Where:** dl_coursera `Crawler.py:337` logs full asset records; `coursera_app/logging_setup.py:85`
  `install_redaction` runs only through `setup_logging`, which nothing in the application calls.
- **Requirement:** hard rule 2: never log signed-URL query strings.
- **Reproduce:** `test_engine_warning_does_not_print_a_signed_url` (the assets reply holds one more record than
  was asked for).
- **Expected / actual:** query string masked / `Signature=...` printed in full.
- **Impact:** a short-lived download address in terminal output or a pasted bug report. Needs an unusual reply.
- **Correction:** call `install_redaction()` when the app starts, or at import of `engine.py`. With it
  installed, this probe passes.

### F4 (Medium, predates M3, disclosed): a stalled crawl cannot time out or be cancelled

- **Where:** dl_coursera `Crawler._get` calls `sess.get(url)` with no timeout; `coursera_app/engine.py:323`.
- **Evidence:** source inspection only; not reproduced.
- **Impact:** a hung request would leave a job in `crawling`, block the queue and make `shutdown` return False.
  The job manager has no UI yet.
- **Correction:** before M5 wires jobs to the UI, give the engine's session a default timeout or run the crawl
  where it can be abandoned. Not required for this PR.

### F5 (Low): one bad cache value breaks the course until the file is deleted

- **Where:** `coursera_app/cache.py:36` (`urlsplit` can raise), `:94` (a huge integer overflows).
- **Requirement:** task 17 and the module's own rule: anything unexpected means "no record".
- **Actual:** `"url": "http://["` or `"created": 10**400` raises. Every later run fails with `EngineError`,
  because the cache is never discarded. The legacy app has no refresh button. Needs a damaged or edited file.
- **Correction:** catch `ValueError` and `OverflowError` in `load_structure` and return `None`.

### F6 (Low): an accepted cancel can end as `done_with_errors`

- **Where:** `coursera_app/services/download_service.py:78-85`.
- **Actual:** cancel during the second crawl, which then fails: `cancel()` returned True, final status
  `done_with_errors`. Expected `cancelled`.
- **Correction:** check `cancel.is_set()` after `regather`, including its failure branch.

### F7 (Low): the same course can be queued twice

- **Where:** `coursera_app/jobs.py:90-101`.
- **Actual:** two `submit` calls give two queued jobs; they run one after the other. The roadmap criterion
  (never concurrent) is met; the task's "one job per course" is not enforced.
- **Correction:** refuse a second queued or running job, or record that duplicates are intended.

### F8 (Low): the legacy "Videos" choice leaves out `.webm`

- **Where:** `coursera_app/download_engine.py:56`, against `engine.KINDS` and the README table.
- **Actual:** `.webm` is downloaded under "Supplementary files", not "Videos".
- **Correction:** use `engine.classify` in the legacy filter, or add the extension there.

### F9 (Low): unverified files look like ordinary skips

- **Where:** `coursera_app/services/download_service.py:91-97`.
- **Actual:** a cut-off file from the old downloader plus a server 500 gives `skipped 1, failed 0`, shown as
  success. Keeping the file is a disclosed choice; hiding that it was not checked is the problem.
- **Correction:** count and show "unverified" separately.

### F10 (Low): a path outside the download folder can be reported as skipped

- **Where:** `coursera_app/services/download_service.py:91-97`.
- **Actual:** with a linked subfolder pointing outside, an existing file turns `path_outside_output` into
  `skipped`. Nothing is written.
- **Correction:** exclude `path_outside_output` from that conversion.

### F11 (Low): a cut-off compressed reply can be promoted

- **Where:** `coursera_app/downloader.py:219` (no size check when `Content-Encoding` is present).
- **Actual:** half a gzip stream with a matching `Content-Length` became the final file. Needs a server that
  ignores `Accept-Encoding: identity` and sends a damaged stream.
- **Correction:** treat an unfinished compressed stream as `incomplete`, or refuse encoded replies.

## Optional improvements (not defects)

- Flush and `fsync` before the final rename (power-loss protection; theoretical).
- No job-wide back-off on repeated 429; after a long `Retry-After` the next file is requested at once. This is
  roadmap 4.6, outside M3.
- Add a Windows CI test for the scratch folder's access list.
- No written M2-R2 verification report was found on the branches; tasks 40 and 41 were closed on the owner's
  statement, as the M3 report says. Record it if you want the trail complete.

## Security regression assessment

No security regression found in M3 apart from the integrity defect F1. No cookie or signature reached the
download folder, database or app log. No pickle is read from the download folder. M2's cookie validation,
expiry handling and Windows ACL code are unchanged and their tests pass. F3 is older than M3. Windows behaviour
rests on CI only.

## Merge blockers

1. **F1.**

## Non-blocking limitations

F2 to F11; Pillow CVE-2026-137940 (no release newer than 13.0.0 on PyPI); the 8 manual checks not performed;
live Coursera behaviour unverified; long paths on an unconfigured Windows machine untested.

## Bounded correction assignment (M3-R1)

On `phase-3`, for PR #6. Nothing from M4 or later.

**Required**

1. Fix F1 as described: exclusive lock plus on-disk size check.
2. Add regression tests to `tests/`: two overlapping `download_course` calls, and an appended `.part`.

Done when the four F1 probes pass, the suite and Ruff pass on all four CI jobs, and no test is weakened or
newly skipped.

**Recommended in the same pass (small; owner decides):** F2, F3, F5.

**Defer:** F4 (before M5), F6 to F11 (backlog).

Then a re-check of the changed code by a reviewer that did not write it.
