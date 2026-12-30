# M3-R1 test results

Code checkpoint tested: `5a8334d`. Later commits on `phase-3` change documentation and records only.
Synthetic data and loopback servers only.

## Before and after: the reviewer's probes

The probes are from `review/m3-verification` at `e49c79c`, run unmodified:

```
git archive origin/review/m3-verification docs/evidence/m3-independent/repro | tar -x -C .pytest_probes
python -m pytest -q .pytest_probes/docs/evidence/m3-independent/repro
```

| | Python 3.11 | Python 3.12 |
|---|---|---|
| Before, at `9afe412` | 16 failed, 24 passed | 16 failed, 24 passed |
| After, at `5a8334d` | 40 passed, 3 warnings in 16.76s | 40 passed, 3 warnings in 17.15s |

Failures before the fixes (3.12):

```
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_truncated_compressed_body_is_not_promoted
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_promotion_checks_the_size_on_disk
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_two_legacy_downloads_of_one_course
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_cancel_returns_promptly_on_a_slow_link
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_drops_under_one_chunk_still_make_progress
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_escaping_path_is_not_reported_as_skipped
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_second_tab_started_during_a_fresh_download[one-file-course]
FAILED docs/evidence/m3-independent/repro/test_download_probes.py::test_second_tab_started_during_a_fresh_download[two-file-course]
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_corrupt_structure_cache_means_no_record[unparseable-url]
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_corrupt_structure_cache_means_no_record[huge-timestamp]
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_cancel_stays_cancelled_when_the_second_crawl_fails
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_one_course_has_one_waiting_job
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_engine_warning_does_not_print_a_signed_url
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_legacy_videos_choice_matches_the_documented_table
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_unverified_files_are_visible_in_the_legacy_summary
FAILED docs/evidence/m3-independent/repro/test_jobs_cache_probes.py::test_corrupt_cache_recovers_on_the_next_run
16 failed, 24 passed in 26.06s
```

The three warnings afterwards come from the probe's own server thread: `test_promotion_checks_the_size_on_disk`
expects a `Range` header on the restart, but the damaged partial file is now discarded and fetched whole.

## Regression tests

`tests/unit/test_m3_r1.py` (21 cases on Linux) run against the `9afe412` source, with only the new `locks.py`
and `errors.py` copied in so it can be imported: **18 failed, 3 passed**. The three that pass are controls: a
valid multi-member gzip reply, a damaged gzip reply the old code already rejected, and the cross-process test of
the new lock itself.

## Local checks (Linux)

| Check | Result |
|---|---|
| `pytest -q`, Python 3.11 and 3.12 | 356 passed, 20 skipped each |
| `ruff check .` | clean |
| Lock, job, downloader and integration tests, 6 repeats (3.12) | 85 passed every time |
| `scripts/check_engine.py` | dl_coursera 1.0.1; `crawl` and `gather_dl_tasks` present |
| Task 20 gate (reopened and re-run) | PASS |
| `pip_audit -r requirements.txt` | 1 advisory: pillow 13.0.0, CVE-2026-137940 |

## Hosted CI, job logs read, head `5a8334d`

Runs [52654852160](https://github.com/jenozu/coursera-dl/actions/runs/52654852160) (pull request) and
[52654846975](https://github.com/jenozu/coursera-dl/actions/runs/52654846975) (push) gave identical results:

| Job | pytest | Ruff | pip-audit step |
|---|---|---|---|
| windows-latest 3.11 and 3.12 | 362 passed, 14 skipped | clean | exit 1: pillow only |
| ubuntu-latest 3.11 and 3.12 | 356 passed, 20 skipped | clean | exit 1: pillow only |

The jobs report success because the audit step has `continue-on-error: true`. **The dependency audit does not
pass.** No newer Pillow than 13.0.0 was found by either this work or the independent review on 2026-12-29.

## Skips and changed tests

- No existing test was skipped or removed. One new test is skipped on Windows (it needs a symlink).
- `test_jobs_db.py`, three tests: the second job for a course now selects `video, subtitle`, because an identical
  waiting job is no longer queued twice (F7). Assertions are unchanged.
- `test_cache.py`, one assertion: `.cache` now also holds `download.lock`.
