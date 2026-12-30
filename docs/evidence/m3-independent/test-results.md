# M3 independent verification: test results

Date: 2026-12-29. Code under test: `phase-3` at `9afe41206d7bc6a34816f658360f3a194ef61855`.
Synthetic data, mocks and loopback servers only. Nothing contacted Coursera. No real credential was used.

Environment: Linux cloud workspace, CPython 3.11.18 and 3.12.3, packages installed fresh from
`requirements-dev.txt` (dl-coursera 1.0.1, requests 2.34.2, urllib3 2.8.1, streamlit 1.69.0, pillow 13.0.0).
**Nothing was run on Windows by this review**; Windows evidence comes from hosted CI logs only.

## Existing suite, run by this review

| Check | 3.11 | 3.12 |
|---|---|---|
| `pytest -q -rs` at `9afe412` | 335 passed, 20 skipped | 335 passed, 20 skipped |
| `ruff check .` | clean | clean |
| `pytest -q` at base `44db33f` | 233 passed, 38 skipped | 233 passed, 38 skipped |

- `pytest tests/integration` (3.12): 5 passed in 3.02 s (reported 2.33 s; target under 30 s).
- Jobs, downloader and integration tests repeated 10 times (3.12): 64 passed every time.
- Skips at head: 12 placeholders for later milestones and 8 Windows ACL tests.
- `scripts/check_engine.py`: dl_coursera 1.0.1, `crawl` and `gather_dl_tasks` present.
- Coverage (3.12, `--cov=coursera_app`): 87% total; downloader 89%, jobs 98%, engine 96%, cache 97%.
- Regression claim re-checked: the head's downloader, jobs, cache and integration tests against the
  source at `317a7d0` give 7 failed, 83 passed, as the M3 report says.
- Phase gate `run_checks.py --only 20`: **not run** (it expects `.venv`); its two commands were run directly.

## Hosted CI, job logs read

| Run | Head | Event | Ubuntu 3.11 / 3.12 | Windows 3.11 / 3.12 | Ruff | pip-audit step |
|---|---|---|---|---|---|---|
| 52647761029 | `9afe412` (merge ref `32bc478`) | pull_request | 335 passed, 20 skipped each | 342 passed, 13 skipped each | clean | **exit code 1** in all four |
| 52647704469 | `9afe412` | push | same | same | clean | **exit code 1** in all four |
| 52647164106 | `da9f4fe` | push | same | same | clean | **exit code 1** in all four |

The jobs show "success" only because the audit step has `continue-on-error: true`.

## Dependency audit

`pip_audit -r requirements.txt`, run by this review on 3.11 and 3.12, and in all CI logs above:

```
pillow 13.0.0  CVE-2026-137940   (no fix version listed)
```

### Pillow reassessment (2026-12-29)

- PyPI's newest release is 13.0.0 (uploaded 2026-10-16). 13.1.0 is not published.
- Public trackers disagree: several name 13.1.0 as the fixed version
  ([cve.bz](https://cve.bz/cve/CVE-2026-137940)); others list no fix yet
  ([GitLab advisories](https://advisories.gitlab.com/pypi/pillow/CVE-2026-137940/)). One
  [OpenCVE](https://app.opencve.io/cve/CVE-2026-137940) entry names 13.1.1. Check the release notes when a new
  version appears, not only the version number.
- The flaw is a process crash in `ImageMath` integer division. A search of this repository's Python files
  found no `ImageMath` use. Pillow arrives through Streamlit only.
- The OSV API was not reachable from the review workspace.
- Assessment: **not a merge blocker**. Keep it open; upgrade when a fixed release is on PyPI.

## Independent probes

```
python -m pytest -q docs/evidence/m3-independent/repro
```

Each probe asserts the required behaviour, so **a failure is a reproduction**. The folder is outside
`testpaths`, so normal `pytest` and CI do not collect it.

Result on 3.11 and on 3.12: **16 failed (findings), 24 passed (controls)**.

| Finding | Failing probe | Observed |
|---|---|---|
| F1 | `test_two_legacy_downloads_of_one_course` | final file 483328 bytes, expected 307200; no failure reported |
| F1 | `test_second_tab_started_during_a_fresh_download` (2) | 372736 bytes, expected 307200; no failure reported |
| F1 | `test_promotion_checks_the_size_on_disk` | oversized `.part` promoted as `done` |
| F2 | `test_cancel_returns_promptly_on_a_slow_link` | returned after 11.8 s; `.part` holds 0 bytes |
| F2 | `test_drops_under_one_chunk_still_make_progress` | 16 requests, 0 bytes kept, `network_error` |
| F3 | `test_engine_warning_does_not_print_a_signed_url` | `Signature=` value in the log output |
| F5 | `test_corrupt_structure_cache_means_no_record` (2) | `ValueError`, `OverflowError` |
| F5 | `test_corrupt_cache_recovers_on_the_next_run` | `EngineError` on both later runs |
| F6 | `test_cancel_stays_cancelled_when_the_second_crawl_fails` | `done_with_errors` after an accepted cancel |
| F7 | `test_one_course_has_one_waiting_job` | two queued jobs |
| F8 | `test_legacy_videos_choice_matches_the_documented_table` | `.webm` not selected |
| F9 | `test_unverified_files_are_visible_in_the_legacy_summary` | `skipped 1, failed 0`, no mark |
| F10 | `test_escaping_path_is_not_reported_as_skipped` | `skipped` / `unverified` |
| F11 | `test_truncated_compressed_body_is_not_promoted` | half a gzip stream promoted |

### Controls that held

- Resume: six malformed or missing `Content-Range` replies; changed object on 206; server ignoring `Range`
  (same, changed and shorter object).
- Truncated `Content-Length` and chunked replies leave no final file; a reply with no length is refused.
- 401, 403, 404 are not retried; `Retry-After` is honoured, and one over 300 s fails the item.
- Real `SIGKILL` mid-download: job becomes `interrupted`, the retry resumes with `Range` to identical bytes.
- Real `SIGKILL` mid-crawl: cookie file and scratch folder are swept at the next start.
- A signed crawl leaves neither the signature nor the cookie value in the download folder, database or app log
  (with `setup_logging` installed).
- A planted `crawl.pkl` is deleted and never loaded.
- 3000 fuzzed server file names stay inside the download folder and within 240 characters.
- The database refuses an unknown status and a second running job per course.
- A failing item write does not wedge the queue.

### Baseline comparison for F1

The two-tab probe was also run three times against `44db33f` (with the `Task` constructor calls reduced to its
three fields). All runs left a correct 307200-byte file and the second call reported `failed`. The defect is
new in M3, which added append-mode resume.

### Limits of the F1 reproduction

It calls `download_course` from two threads. It does not drive Streamlit. That two browser tabs run on separate
threads is Streamlit's normal session model, not something this review exercised. In the two-tab runs a later
third run downloaded the file again and repaired it, but the first two runs had reported no failure.
