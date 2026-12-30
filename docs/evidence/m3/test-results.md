# M3 test results

Code checkpoint tested: `da9f4fe` (later commits on `phase-3` change only documentation and records).

## Executed locally (Linux cloud workspace)

| Check | Result |
|---|---|
| Baseline at `44db33f`, Python 3.11 and 3.12 | 233 passed, 38 skipped each; Ruff clean |
| `pytest -q`, Python 3.11 and 3.12 | 335 passed, 20 skipped each |
| `ruff check .` | All checks passed |
| `python scripts/check_engine.py` | dl_coursera 1.0.1; `crawl` and `gather_dl_tasks` present |
| Phase gate `run_checks.py run --only 20` | PASS, ruff + pytest, 15.1 s |
| `pytest tests/integration` | 5 passed in 2.33 s; slowest test 1.20 s (target: under 30 s) |
| Jobs, downloader and integration tests, repeated 6 times (before review fixes) | 58 passed every time |
| `pip_audit -r requirements.txt` | 1 advisory: pillow 13.0.0, CVE-2026-137940 |

Reproduce: `.venv/Scripts/python.exe -m pytest -q` and `-m ruff check .`; `pytest -rs` lists skips.

## Hosted CI

[Run 52647164106](https://github.com/jenozu/coursera-dl/actions/runs/52647164106), head `da9f4fe`, job logs read:

| Job | pytest | Ruff | pip-audit |
|---|---|---|---|
| windows-latest 3.11 | 342 passed, 13 skipped | clean | pillow CVE-2026-137940 only |
| windows-latest 3.12 | 342 passed, 13 skipped | clean | same |
| ubuntu-latest 3.11 | 335 passed, 20 skipped | clean | same |
| ubuntu-latest 3.12 | 335 passed, 20 skipped | clean | same |

The run on the final PR head is reported in the pull request.

## Regression proof for the review fixes

The new tests run against the pre-fix source (`317a7d0`): 7 failed, 83 passed. The failures are the tests for
review findings 1, 2, 3, 4 and 6. Finding 5 (Windows long paths) cannot fail on Linux.

## Skips

- 12 placeholders for later milestones: 7 API security (5.1-5.3), 4 auth service (3.1), 1 security (5.1).
- Linux only: 8 Windows ACL tests. Windows only: 1 POSIX permission test.
- No new skip was added. 18 fewer than baseline because M3 placeholders are now real tests.

## Changed acceptance checks

- `tests/test_download_engine.py`: two tests asserted that the engine crawled into the download folder. They now
  assert a private `.stage` folder, different from the download folder and removed afterwards.
- `tests/unit/test_engine_new.py`: placeholder skips for "second run", "stale failed list" and "video-only writes
  no reading HTML" were removed; the behaviour is tested in `test_cache.py`, `test_download_engine.py` and the
  integration tests.
