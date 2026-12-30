# M2-R1 verification evidence: commands and results

All runs used synthetic data, local mocks and loopback servers. No live Coursera, no real credentials.

## Executed locally

Environment: Linux cloud workspace, CPython 3.11 and 3.12, `requirements-dev.txt`. No Windows machine.

| Command | Result |
|---|---|
| Baseline `python -m pytest -q` at `fbd8d6a` (3.11 and 3.12) | 118 passed, 30 skipped |
| `python -m pytest -q` at `5fe6ef3` (3.11 and 3.12) | 189 passed, 31 skipped |
| `python -m ruff check .` at `5fe6ef3` | All checks passed |
| Each commit on 3.12: `1e4c6e2` / `7f78f98` / `5fe6ef3` | 130p 30s / 141p 30s / 189p 31s; ruff clean at each |
| `python .taskmaster/tasks.py set-status 13 in-progress`, then `python .taskmaster/run_checks.py run --only 13` | PASS (2 commands, 10.9 s). `.venv/Scripts/python.exe` was a local shell shim to Python 3.12 |
| `python scripts/check_engine.py` | `dl_coursera 1.0.1`; `crawl(cookies_file, slug, outdir)`, `gather_dl_tasks(outdir, soc)` found |
| Fresh venv, `requirements.txt` only, 3.11 and 3.12: import app modules, Streamlit `AppTest` of `app.py` | 0 exceptions, logged-out screen, legacy `coursera` not loaded |
| `pip-audit -r requirements.txt` (runtime) | 1 advisory: pillow 13.0.0 CVE-2026-137940 |
| `pip-audit` (installed dev environment) | 2 packages: pillow (above) and pytest 8.4.2 PYSEC-2026-1845 |
| `repro.py.txt` against `fbd8d6a` and `5fe6ef3` (3.12) | `reproduction-before.txt`, `reproduction-after.txt` |

## Hosted CI for the code checkpoint `5fe6ef3`

- pull_request run: https://github.com/jenozu/coursera-dl/actions/runs/52622472280 (success)
- push run: https://github.com/jenozu/coursera-dl/actions/runs/52622463690 (success)

| Job (pull_request run) | pytest | ruff | pip-audit step (non-blocking; **failed** on all four) |
|---|---|---|---|
| windows-latest 3.11 | 189 passed, 31 skipped | pass | 12 findings, 3 packages: pillow, pytest, setuptools |
| windows-latest 3.12 | 189 passed, 31 skipped | pass | 3 findings, 2 packages: pillow, pytest |
| ubuntu-latest 3.11 | 189 passed, 31 skipped | pass | 6 findings, 3 packages: pillow, pytest, setuptools |
| ubuntu-latest 3.12 | 189 passed, 31 skipped | pass | 3 findings, 2 packages: pillow, pytest |

Finding counts include duplicate rows as pip-audit printed them. A green run does **not** mean the audit passed.

## Skips

30 skips are unchanged from the baseline (roadmap 2.5, 3.1, 4.x, 5.x, 7.1). One is new and platform-conditional:
on Linux the Windows ACL test skips; on Windows the POSIX permission test skips instead (both total 31).

## Changes to existing tests

- `tests/conftest.py`: autouse fixture keeps tests out of the real cookie folder; new `loopback_cookies` fixture.
- `tests/unit/test_auth_service.py`: mocked URL moved from `api.coursera.test` (now a refused destination) to
  `api.coursera.org`; the two fake-server tests use `loopback_cookies`; one assertion uses `.get`.
- `tests/unit/test_engine_new.py`: default-location test renamed to `test_cookie_file_default_location` and made
  platform-aware; one comment.

No test was removed, disabled or had an expected outcome loosened.

## Independent verification

1. `git fetch && git checkout 5fe6ef3`; confirm the base is `dd8570172c563bc4f95a32c8786cfc7827e754ca`.
2. `pip install -r requirements-dev.txt`; `python -m ruff check .`; `python -m pytest -q -rs`.
3. Reproduction: copy `repro.py.txt` to a new empty folder as `repro.py`, then `python repro.py <checkout>`.
   Run it against `fbd8d6a` and `5fe6ef3`.
4. `pip-audit -r requirements.txt` and `pip-audit`; read the output, not only the exit status of CI.
5. Review the new tests in `tests/unit/test_m2_r1_*.py` against the findings; try inputs they do not cover.
