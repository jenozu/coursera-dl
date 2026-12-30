# M4: independent authentication and security verification (QA.M4)

Date: 2026-12-30 (America/Toronto). Reviewer: an agent that did not implement M4 and started without its context.
Evidence: [test-results.md](../evidence/m4-independent/test-results.md),
[requirements-traceability.md](../evidence/m4-independent/requirements-traceability.md),
[reproductions](../evidence/m4-independent/repro/).

## Verdict: HOLD

1. **One code blocker (F1).** A valid session can be recorded as expired because of a network failure, which pauses
   the whole queue. The M4 assignment says a network failure is never `expired`.
2. **One closure condition.** The owner has not accepted the Pillow advisory for M4 (task 48).

The rest of M4 holds up. F1 is narrow (it needs a refused course and a failed check together), loses no data and
exposes nothing, and the fix is small. **The owner may instead accept F1 in writing as a limitation**; the code
would then be fit to merge once Pillow is decided.

## 1. Checkpoints

| What | SHA |
|---|---|
| Implementation reviewed (`phase-4`, PR #8 head) | `45562d11e87792ff839e37ce270342273be7b352` |
| Last code commit | `aa924d68db1c834576ffa01d9ad03bde05f4f2ab` |
| Integration and default branch (`rebuild/fastapi`, PR base) | `ebc8c06bb5f5d5520d8595640221718ebefef91d` |
| PR merge ref tested by CI | `22a543c` |
| `main` | `f35f398c0e1af1221eca449e9d3a7d7fb49c9ef8` |

PR #8 is open, not merged, mergeable state `clean`, with no comments or reviews. M5 has not started.

## 2. Results by task

| Task | Result | Notes |
|---|---|---|
| 21 typed session check | **Not met in one path** | Status handling, timeouts and pre-job checks are correct. F1. |
| 22 canary independence | **Pass with findings** | The probe course can no longer expire a session. F3, F4. |
| 23 lifecycle | **Pass with findings** | Pause, resume, cancel, restart and existing databases work. F2, F5. |
| 48 Pillow | **Open** | No fixed release yet; owner acceptance outstanding. |
| 24 gate | **Pass** | Gate script, suite on 3.11 and 3.12, and hosted CI. |

## 3. Test results

**Run by the verifier (Linux):** ruff clean; 398 passed, 17 skipped on Python 3.11 and 3.12; gate script PASS;
legacy app renders; independent reproductions 59 passed, 5 strict xfail on both versions. A 25-seed stress test of
concurrent reconnects, expiries and cancels, repeated at least 9 times, found no deadlock or stuck job.

**Read from hosted CI logs, not run here:** on `45562d1`, both the push and PR runs give Windows 405 passed,
10 skipped and Ubuntu 398 passed, 17 skipped on 3.11 and 3.12, ruff clean, and `pip_audit` exit 1 (Pillow) in all
eight jobs. The reported figures are correct. The audit step is `continue-on-error`, so green is not a clean audit.

**Skips:** Milestone 5 API stubs and platform-specific tests only. None hides an M4 criterion.

**The unreviewed correction (`aa924d6`)** is correct. It adds two lines to `jobs.py` (the report says three). With
them removed, the implementer's test and two
independent cases fail. It does not close the last few instructions before the final write (F7, older than M4).

## 4. Findings

| ID | Severity | Class | Summary |
|---|---|---|---|
| F1 | Medium | **Merge blocker** | Network failure after a course refusal is recorded as expiry |
| F2 | Medium | Non-blocking defect | Expiry early in a crawl fails the running job instead of pausing it |
| F3 | Low | Non-blocking defect | A failed membership lookup can refuse a whole specialization |
| F4 | Low | Behaviour change, live check needed | A refusal for the target course's references now fails the whole course |
| F5 | Low | Non-blocking defect | A pause can leave two identical waiting jobs |
| F6 | Low | Optional improvement | An unreadable HTTP 200 resumes paused jobs |
| F7 | Low | Non-blocking, pre-existing | `cancel()` can return true for a job that ends `done` |

No finding involves credential exposure or an authentication bypass.

### F1: a network failure is recorded as expiry (blocker)

- **Source:** `coursera_app/engine.py` lines 420-429; `coursera_app/jobs.py` lines 390-391 and `_pause` (273-304).
  `tests/unit/test_engine_new.py` line 255 asserts the current behaviour for `network_error`.
- **Reproduce:** `test_network_failure_after_a_course_refusal_does_not_expire_a_valid_session`. Valid session; the
  pre-job check returns `valid`; Coursera answers `Not Authorized` for this course's references; the confirming
  check gets a 503.
- **Expected:** the session stays `connected`; only this job is affected.
- **Actual:** session `expired`, this job and every waiting job `paused: auth`.
- **Impact:** the user is told to sign in again although nothing expired. Paused jobs do not poll, so they stay held
  until a reconnect, an on-demand check or a newly submitted job. After a good check the refused job fails
  `course_access_denied`. In M4 no interface shows this yet; M5 and M6 will. The legacy app shows "session expired"
  for the download.
- **Cause:** after the probe was moved to the target course, its refusal is a statement about that course. It no
  longer shows by itself that the session expired, yet anything other than `valid` is treated as expiry.
- **Correction:** raise `AuthExpired` only when `check_cookies` returns `expired`. On `network_error`, raise
  `NetworkError` so the job fails as retryable and the session state is untouched.

### F2: expiry early in a crawl fails the running job

- **Source:** `coursera_app/jobs.py` lines 376-393; only partial crawls and failed downloads trigger a new check
  (lines 422 and 481-482). `engine.py` overrules or keeps only errors it already reads as a refusal (line 423).
- **Reproduce:** `test_expiry_between_the_precheck_and_the_crawl_pauses_the_running_job`, or the matrix test. The
  pre-job check passes, then requests get 401 from the slug lookup or the probe's course request.
- **Expected:** the running job pauses with the others.
- **Actual:** it ends `failed` with `course_not_found` or `engine_error`. The next job's check then pauses the rest.
- **Impact:** a misleading message and one manual retry. The roadmap criterion (remaining jobs pause) is still met.
  Whether Coursera refuses those two requests for an expired session is **unverified**; its catalogue lookups may
  answer anyway, in which case this does not occur.
- **Correction:** in `_run`, when a job fails for another reason and was not cancelled, call the check once; if it
  says `expired`, pause.

### F3: a failed membership lookup can refuse a specialization

- **Source:** `coursera_app/engine.py` lines 117-121.
- **Reproduce:** `test_specialization_lookup_failure_does_not_refuse_the_whole_specialization`. Two courses, the
  user can open the second; the lookup gets a 503.
- **Expected:** a network error, or a probe that does not depend on a guess.
- **Actual:** the first course is probed and the whole download fails `course_access_denied`, saying the sign-in is
  valid.
- **Impact:** wrong message; a retry normally works. With F1 unfixed and a second network failure, the queue pauses.
- **Correction:** if the lookup fails, raise its `NetworkError` or `RateLimited` instead of taking `slugs[0]`.

### F4: the target course's references now decide the whole download

- **Source:** `coursera_app/engine.py` lines 93-102. The engine's sign-in test reads the *references* of the probed
  course and stops the crawl on `Not Authorized`.
- **Reproduce:** the matrix test with `refused={"C1"}`, compared with the base.
- **Base:** 2 files downloaded, 1 partial-course failure. **Head:** `CourseAccessDenied`, nothing downloaded.
- **Impact:** affects the legacy app too. It matters only if Coursera ever refuses a course's references while
  serving its materials, which is **unverified**.
- **Recommendation:** no change now; add it to the M8 live checklist (audit, pre-enrolled and completed courses).

### F5: identical waiting jobs after a pause

- **Source:** `coursera_app/jobs.py` lines 136-142 (only `queued` rows count as duplicates) and `_pause`.
- **Reproduce:** `test_resubmitting_a_running_course_does_not_leave_two_identical_waiting_jobs`. Submit a course,
  submit it again while it runs, then expire the session.
- **Expected:** one waiting job. **Actual:** two identical ones.
- **Impact:** the second run skips the files already downloaded; no corruption.
- **Correction:** in `_pause`, cancel a waiting job that repeats the running job's course and types; or record the
  limitation for M5.

### F6: an unreadable 200 counts as a good sign-in

- **Source:** `coursera_app/services/auth_service.py` lines 143-144.
- **Reproduce:** matrix test `test_unreadable_200_resumes_paused_jobs` (a captive portal).
- **Actual:** paused jobs resume and fail `bad_response`. The roadmap says 200 means `valid`, and the
  implementation report states the choice.
- **Recommendation:** optional. Keep `valid` as the classification but do not resume jobs on it.

### F7: cancel window before the final write (older than M4)

- **Source:** `coursera_app/jobs.py` lines 486-492; `_end` does not hold the mutex that `cancel` uses.
- **Reproduce:** `test_cancel_that_returns_true_never_ends_done`; also reproduced at `ebc8c06`.
- **Actual:** `cancel()` returns true and the job ends `done`; all its files are complete.
- **Recommendation:** handle in M5 with the cancel API.

## 5. Security regression assessment

- **Temporary credential protection (M2):** `tmpstore.py`, `winsec.py` unchanged; Windows access-list tests run in
  CI, including the new one for the scratch folder.
- **Cookie expiry:** session, persistent, millisecond, expired and unreadable values behave as before; an unusable
  cookie is never sent.
- **Redaction:** a run through refusal and expiry paths left neither CAUTH nor signature in the database files,
  events, results or logs.
- **Probe redirection:** only the slug in the probe URL changes; host, session and cookie scope do not. No bypass.
- **M3 locking, integrity, atomic promotion:** the files are unchanged and their tests pass.
- **Cancel and restart:** no regression from M4.
- **Test safety:** the new guard refuses non-loopback requests made through `requests`.

## 6. Dependency audit (task 48)

`pillow 13.0.0`, CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9). Not suppressed.

- **Fixed release:** none on PyPI on 2026-12-30. Upstream's release issue
  ([python-pillow/Pillow#10276](https://github.com/python-pillow/Pillow/issues/10276)) schedules **13.1.0 for
  2027-01-02**, and trackers report the fix merged for it. Streamlit 1.69.0 allows it (`pillow<14`). This comes from
  web search results; the advisory page itself could not be fetched.
- **Affected function:** integer divide and modulo in `PIL.ImageMath`; `INT32_MIN` by `-1` crashes the process.
  Availability only.
- **Exposure:** Pillow arrives only through Streamlit, used by the legacy app. No `ImageMath` reference exists in
  `app.py`, `coursera_app`, `dl_coursera` or `streamlit`, and the app has no upload or image input.
- **Mitigations:** local-only app; vulnerable function not called; Streamlit goes at M7.
- **Residual risk:** very low for the current code; it would change if anything began calling `ImageMath`.

## 7. Limitations and deferred work

- **Previously accepted:** Pillow, for continued development only (M3 acceptance).
- **Disclosed by the implementer, not yet accepted by the owner:** paused jobs do not poll; a failed resume waits
  for the next good check; the status can read `connected` while jobs are paused.
- **Deferred:** tasks 42 and 43 (required for M5 acceptance; 43 also bounds a slow session check), 44, 46, 47, 39.1,
  safe logging on task 25, and the roadmap 3.5 interface (M6).
- **Manual checks:** all nine remain **not performed**.

## 8. Not verified

Live Coursera (including what an expired session returns and whether it refuses the probe requests), real
credentials, the owner's Windows machine, browser cookie import, and Windows behaviour beyond the hosted CI logs.

## 9. Owner decisions

1. **F1:** have it corrected (recommended), or accept it in writing as a limitation.
2. **Pillow:** wait for 13.1.0 and upgrade (recommended: it is due in three days, and F1 needs a change anyway), or
   accept CVE-2026-137940 in writing for M4 now.
3. **F2, F3, F5:** include them in the correction (F2 and F3 recommended) or carry them to M5.

## 10. Correction assignment (self-contained)

> **M4-R1: keep network failures from expiring a session**
>
> Repository `jenozu/coursera-dl` only. Work on `phase-4` (PR #8, reviewed at `45562d1`), base `rebuild/fastapi`
> (`ebc8c06`). Read `AGENTS.md`, `CLAUDE.md` and `docs/reports/M4_INDEPENDENT_VERIFICATION.md` on branch
> `review/m4-verification`. The reproductions are in `docs/evidence/m4-independent/repro/` on that branch.
>
> Required:
> 1. **F1.** In `engine._gather_locked`, when the engine refuses: check `expired` keeps `AuthExpired`; `valid` stays
>    `CourseAccessDenied`; `network_error` raises `NetworkError` with a fixed message. The session is not marked
>    expired and no job is paused. Two existing tests in `tests/unit/test_engine_new.py` encode the old
>    behaviour: the `network_error` case of `test_engine_refusal_stands_unless_the_check_disproves_it` (expect
>    `NetworkError`), and `test_crawl_and_gather_raises_typed_error_not_wrapper`, whose check is unreachable
>    under the test guard. Stub its check to return `expired`, so that the roadmap 3.2 acceptance case
>    (`CookiesExpiredException` becomes `AuthExpired`) is still covered. Add a job-level test.
>
> Recommended:
> 2. **F2.** In `JobManager._run`, on a non-auth failure of a job that was not cancelled, check once; pause only on
>    `expired`.
> 3. **F3.** In `engine._specialization_course`, let a failed membership lookup surface as its own error. That
>    function runs inside the crawl, so test that the typed error reaches the caller.
>
> Rules: synthetic cookies, mocked HTTP and local servers only; never live Coursera; no new dependency apart from
> the Pillow step below; no M5 work; do not edit the harness; do not merge, delete branches or change settings; do
> not mark any manual check performed.
>
> Pillow, only if the owner chose to upgrade: once 13.1.0 is on PyPI, confirm it contains the fix, require
> `pillow>=13.1.0` in `requirements.txt`, and record the `pip_audit` output on task 48.
>
> A trial of items 1-3 in a disposable worktree (about six changed lines, not committed) turned the three
> reproductions into XPASS and left exactly those two existing tests failing.
>
> Done when: the F1 reproduction (and F2, F3 if taken) XPASSes, that is, its strict marker now fails; ruff and the
> full suite pass on Python 3.11 and 3.12; hosted CI logs, audit step included, have been read; the implementation
> report is updated. Then stop and wait for a focused re-verification.

---

This review changed documentation and test evidence on `review/m4-verification` only. No application code, PR,
branch setting or harness file was changed, and nothing was merged.
