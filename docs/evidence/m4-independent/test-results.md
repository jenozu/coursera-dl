# M4 independent verification: test results

Run 2026-12-30 (America/Toronto) against `45562d11e87792ff839e37ce270342273be7b352`.
No live Coursera, no real credentials: synthetic cookies, mocked HTTP and the local fake server only.

## 1. Executed by the verifier (Ubuntu 24.04, Linux)

Python 3.12.3 and 3.11.18, pytest 9.2.0, ruff 0.17.8, pip-audit 2.10.1.

| Check | Result |
|---|---|
| `python -m ruff check .` | passed |
| `python -m pytest -q -rs`, 3.12 | 398 passed, 17 skipped |
| `python -m pytest -q -rs`, 3.11 | 398 passed, 17 skipped |
| `test_jobs_db` + `test_auth_service` + `test_engine_new`, 20 repeats (3.12) | 120 passed every time |
| `run_checks.py run --only 24` (gate), disposable worktree, task reset to in-progress | PASS |
| `streamlit.testing` AppTest of `app.py` | 0 exceptions, 0 errors |
| Independent reproductions (`repro/`), 3.11 and 3.12 | 59 passed, 5 xfailed (strict) |

The gate script expects `.venv/Scripts/python.exe`; a two-line shell wrapper stood in for it. Windows was not
run by the verifier.

Run the reproductions from the repository root:

```
python -m pytest -q -rxX -p tests.conftest docs/evidence/m4-independent/repro
```

Add `-s -k matrix` to see what each boundary does (section 3).

## 2. What the independent tests cover

| Area | Tests | Result |
|---|---|---|
| Statuses 200, 401, 403, 302, 404, 429, 500, 503 over a real socket | 8 | as specified |
| Refused connection and read timeout | 1 | `network_error` |
| Session, far-future, millisecond, expired and unreadable cookie expiry | 6 | as specified; no request sent for an unusable cookie |
| Reconnect with 401, 503, 302 or disconnect, then a good one | 1 | resumes only on the good one |
| Paused jobs across a restart with a new session store | 1 | stay paused, run after reconnect |
| CAUTH and signature absent from database files, events, results and logs | 1 | none found |
| Cancel during the check after a failed file or a partial crawl, each check answer | 6 | cancelled |
| Random reconnect, disconnect, expiry and cancel while 12 jobs run (25 seeds) | 25 | no deadlock, no stuck job |
| Refused course with a working check | 1 | only that job fails |
| Defects | 5 xfail | F1, F2, F3, F5, F7 |

The stress test was repeated at least 9 times (225 runs or more). One instrumented run of 25 seeds recorded
pauses in 24 seeds, with 629 `paused: auth` events, 594 resumes, 57 cancels and 231 completed jobs.

**Mutation check of `aa924d6`** (the two added lines removed): the implementer's
`test_cancel_during_the_check_after_a_failed_download_is_honoured` fails, and so do the independent
`failed_file-valid` and `failed_file-network_error` cases. The correction is effective and covered.

**Existing database:** a database created by `ebc8c06` (one done, one downloading, one queued job) opened with
`45562d1`: schema text unchanged; done stays done; downloading becomes interrupted, items too; queued stays queued
and pauses when run with no sign-in.

**Trial of the recommended corrections** (disposable worktree at `45562d1`, discarded afterwards, never
committed): changing F1, F2 and F3 (6 lines) made the three matching reproductions XPASS. The existing suite then
gave 2 failed, 396 passed, 17 skipped: `test_engine_refusal_stands_unless_the_check_disproves_it[network_error]`
and `test_crawl_and_gather_raises_typed_error_not_wrapper`, both of which expect the behaviour F1 describes.

## 3. Boundary matrix (observed output)

Expiry after a passing pre-check, two jobs queued:

| Where Coursera first answers 401 | Running job | Waiting job |
|---|---|---|
| Slug lookup and every later request | `failed`, `course_not_found` | paused |
| Engine's sign-in test, course request | `failed`, `engine_error` | paused |
| Engine's sign-in test, references request (`Not Authorized` body not needed) | paused | paused |
| Course materials | paused | paused |

The fake server's 401 body is `{}`. What Coursera really returns at each point is unknown.

| Scenario | Observed |
|---|---|
| Course refused, confirming check answers 503 | job paused, session `expired`; an on-demand check returns `valid`, then the job fails `course_access_denied` |
| Every request answers 200 with an HTML page after a pause | check returns `valid`, job resumes and fails `bad_response` |

## 4. Legacy app download, base against PR head

Course with one video and one PDF selected; `ebc8c06` run with the PR's fake server.

| Refused references for | `ebc8c06` | `45562d1` |
|---|---|---|
| nothing | 2 succeeded | 2 succeeded |
| the engine's probe course (C0) | `AuthExpired` (false) | 2 succeeded |
| the course being downloaded (C1) | 2 succeeded, 1 failed (partial) | `CourseAccessDenied`, nothing downloaded |

The C1 row is finding F4.

**F7 on the base:** at `ebc8c06`, `cancel()` called just before the final write returns `True` and the job ends
`done`. The window is older than M4.

## 5. Hosted CI (read from job logs; not run by the verifier)

Head `45562d1`. All jobs conclude `success`.

| Run | Job | Id | Tests | Ruff | `pip_audit` |
|---|---|---|---|---|---|
| 52815424113 (PR, merge `22a543c`) | Ubuntu 3.11 | 163487489400 | 398 passed, 17 skipped | clean | exit 1, Pillow |
| | Ubuntu 3.12 | 163487489740 | 398 passed, 17 skipped | clean | exit 1, Pillow |
| | Windows 3.11 | 163487489829 | 405 passed, 10 skipped | clean | exit 1, Pillow |
| | Windows 3.12 | 163487489753 | 405 passed, 10 skipped | clean | exit 1, Pillow |
| 52815399664 (push) | Ubuntu 3.11 | 163487405015 | 398 passed, 17 skipped | clean | exit 1, Pillow |
| | Ubuntu 3.12 | 163487405458 | 398 passed, 17 skipped | clean | exit 1, Pillow |
| | Windows 3.11 | 163487405327 | 405 passed, 10 skipped | clean | exit 1, Pillow |
| | Windows 3.12 | 163487405519 | 405 passed, 10 skipped | clean | exit 1, Pillow |

The figures match the implementation report. The report cites run 52814864601 on `aa924d6`; `45562d1` differs from
it only in report, evidence, memory and task records.

The audit step is `continue-on-error`, so the job stays green when the audit fails.

## 6. Skipped tests

**Linux, 17** (from `-rs`): 7 in `tests/api/test_api_security.py` (roadmap 5.1-5.3), 1 in
`tests/unit/test_security.py` (roadmap 5.1), 9 Windows access-list tests in the M2 files.

**Windows, 10:** CI does not print reasons. They were identified by matching each `s` in the progress output of all
four Windows logs against the collected test order (415 tests): the same 7 API tests, `test_host_header_allowlist`,
`test_posix_directory_and_file_are_owner_only` and `test_escaping_path_stays_a_failure` (symlink).

No skipped test covers an M4 criterion. The new scratch-folder access-list test is not among the Windows skips,
so it ran there.

## 7. Dependency audit (verifier, 2026-12-30T14:35-05:00)

`python -m pip_audit -r requirements.txt` and `python -m pip_audit` both exit 1:

```
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
pillow 13.0.0  CVE-2026-137940
```

PyPI's newest Pillow is 13.0.0 (uploaded 2026-10-16); 13.1.0 is not there.
