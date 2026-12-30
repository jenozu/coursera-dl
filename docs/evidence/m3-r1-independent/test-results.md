# M3-R1 independent test results

Code tested: `9c653294f2858116afd40f373421d51863280fc3`, Linux, 2026-12-29.

## Existing checks

| Check | Python 3.11 | Python 3.12 |
|---|---|---|
| `pytest -q` | 356 passed, 20 skipped | 356 passed, 20 skipped |
| `ruff check .` | clean | clean |
| `pip_audit -r requirements.txt` | 1 advisory (pillow 13.0.0) | same |
| Original 40 probes | 40 passed | 40 passed |

- The 3 warnings in the original probes come from the probe's own server thread (`KeyError: 'range'`): the
  damaged partial file is now discarded and fetched whole.
- `scripts/check_engine.py`: dl_coursera 1.0.1, expected functions present.
- M3-R1, job, downloader and integration tests, 8 repeats (3.11): 85 passed every time.
- Oldest allowed `urllib3` (2.3.0, 3.12): 356 passed, 20 skipped; integrity probes as below.
- `test_m3_r1.py` against `9afe412` source (with `locks.py`, `errors.py`): 18 failed, 3 passed.

## New probes

Each asserts the wanted behaviour, so a failure is a reproduction. Both Pythons: **57 passed, 4 failed**.

| Failing probe | Item |
|---|---|
| `test_filesystem_without_locks_does_not_wait_forever` (2 cases) | R1 |
| `test_tolerated_variants_are_still_accepted` (2 cases) | R4 |

Also run: `ui_smoke.py` (notice shown, no exception), `fuzz_cache.py` (30,007 cases, no exception),
`bench.py` (400 MiB median 0.45 s at `9afe412`, 0.46 s at `9c65329`).

To run, from a `phase-3` checkout:

```
git checkout origin/review/m3-verification -- docs/evidence
python -m pytest -q docs/evidence/m3-r1-independent/repro      # about 2 minutes; needs openssl
PYTHONPATH=. python docs/evidence/m3-r1-independent/repro/ui_smoke.py
```

Run this folder and `m3-independent/repro` separately. Signal and `/dev/full` probes skip where unsupported.

## Hosted CI for `9c65329`, job logs read

| Run | Event | Ubuntu 3.11 / 3.12 | Windows 3.11 / 3.12 |
|---|---|---|---|
| [52655432096](https://github.com/jenozu/coursera-dl/actions/runs/52655432096) | pull_request (merge `dcf2670` into `44db33f`) | 356 passed, 20 skipped | 362 passed, 14 skipped |
| [52655426346](https://github.com/jenozu/coursera-dl/actions/runs/52655426346) | push | 356 passed, 20 skipped | 362 passed, 14 skipped |

In all 8 jobs Ruff passed, `urllib3` 2.8.1 was installed, and the `python -m pip_audit` step reported
`Found 1 known vulnerability in 1 package` (pillow 13.0.0, CVE-2026-137940) and **exited 1**. The job
conclusion is `success` only because that step has `continue-on-error: true`.
