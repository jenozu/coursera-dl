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

## Independent verification

1. Check out `phase-2`; `pip install -r requirements-dev.txt`; `ruff check .`; `pytest -q -rs`.
2. Copy `tests/unit/test_m2_r2.py` into a checkout of `fcfcd60` and run it to see the original behaviour.
3. Read the audit output in the CI logs, not only the job status.
