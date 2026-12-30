# M2-R2 verification evidence

Synthetic data and mocked HTTP only. No live Coursera, no real credentials, no owner machine.

## Local (Linux, CPython 3.11 and 3.12), code commit `5194c7a`

| Check | Result |
|---|---|
| `pytest -q` | 219 passed, 31 skipped (M2-R1: 189 / 31) |
| `ruff check .` | All checks passed |
| Gate 13 (`run_checks.py run --only 13`, after reopening it; `.venv` shim to 3.12) | PASS |
| `scripts/check_engine.py` | `dl_coursera 1.0.1`, `crawl` and `gather_dl_tasks` present |
| Streamlit `AppTest`, `requirements.txt`-only venvs | 0 exceptions, logged-out screen |
| New `tests/unit/test_m2_r2.py` run against `fcfcd60` | 28 failed, 2 passed (`new-tests-against-fcfcd60.txt`) |
| `pip-audit -r requirements.txt` | pillow only |
| `pip-audit` (dev environment) | pillow, pytest (`uv` venvs carry no setuptools) |
| Trial, throwaway venv: pytest 9.0.3 | 219 passed, 31 skipped |
| Trial, throwaway venv: pytest 9.0.3 + setuptools 84.2.1 | 219 passed, 31 skipped; audit reports pillow only |

The trials ran on Linux / 3.12 only and changed nothing in the repository.

## Hosted CI, code commit `5194c7a`

pull_request https://github.com/jenozu/coursera-dl/actions/runs/52625530352 and push
https://github.com/jenozu/coursera-dl/actions/runs/52625520569: success. Each of the four jobs: 219 passed,
31 skipped, ruff clean. The non-blocking `pip-audit` step failed in all four (`ci-audit-5194c7a.txt`).

## Skips and existing tests

Skip count is unchanged. No existing test was edited, removed or disabled.

## After the dependency upgrades, commit `aace0b6`

| Check | Result |
|---|---|
| Fresh venvs, CI's install commands, Linux 3.11 and 3.12 | setuptools 84.2.1, pytest 9.2.0, ruff clean, `pip check` clean |
| `pytest -q` locally | 223 passed, 32 skipped (four tests added in `test_m2_r3.py`; one is Windows-only) |
| Gate 13, `check_engine.py` | PASS; signatures unchanged |
| `pip-audit` (environment and `-r requirements.txt`) | pillow only |
| CI run 52630380882 | four jobs green; Ubuntu 223/32, Windows 224/31; audit: pillow only (`ci-after-upgrades-aace0b6.txt`) |

The first push of the added tests (`2d67248`, runs 52629811557 and 52629804912) failed CI on a line-length lint
error in the new file; `aace0b6` fixes it. The sections above describe the earlier commit `5194c7a`.

## Private temporary files, commit `b4fe332`

| Check | Result |
|---|---|
| Local Linux `pytest -q`, `ruff check .` | 233 passed, 38 skipped; clean |
| Gate 13, `check_engine.py`, `pip-audit -r requirements.txt` | PASS; signatures unchanged; pillow only |
| CI run 52633585017 | four jobs green; Ubuntu 233/38, Windows 240/31; audit: pillow only (`ci-private-files-b4fe332.txt`) |

The extra Ubuntu skips are the Windows-only tests (seven), which ran in both Windows jobs.

Two earlier pushes failed on Windows only, which Linux could not show:
- `59bfb8c` (run 52632191268): `ctypes` functions used as dictionary keys, so every cookie write raised.
- `f4a5264` (run 52632881882): product code passed; the test's PowerShell check inherited `PSModulePath` from
  the CI shell and could not run `Get-Acl`.

The `aace0b6` results above describe the code before this change.

## Independent verification

1. Check out `phase-2`; `pip install -r requirements-dev.txt`; `ruff check .`; `pytest -q -rs`.
2. Copy `tests/unit/test_m2_r2.py` into a checkout of `fcfcd60` and run it to see the original behaviour.
3. Read the audit output in the CI logs, not only the job status.
