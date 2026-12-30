# M3 independent verification: requirements traceability

Verdicts: PASS, PASS with notes, FAIL. "CI" means hosted logs; "probe" means `repro/`.

| Task | Requirement | Evidence | Verdict |
|---|---|---|---|
| 14 (4.1) | Connect and read timeouts on downloads | source; suite | PASS |
| 14 | `.part` then atomic rename; no truncated or wrong-sized final file | probes | **FAIL** (F1; F11 minor) |
| 14 | Skip complete files | suite | PASS with notes (F9) |
| 14 | Range resume with `Content-Range` and size checks | probes | PASS with notes (F2) |
| 14 | Server ignoring Range | probes | PASS |
| 14 | Backoff with jitter, `Retry-After`, no retry on 401/403/404 | probes, suite | PASS |
| 14 | One re-gather for stale addresses | suite | PASS |
| 14 | Disk errors keep the partial file | suite | PASS |
| 15 (2.5) | One worker; jobs, items, events; explicit transitions | probes, suite | PASS |
| 15 | Two jobs for one course never run concurrently (in the job manager) | probe | PASS |
| 15 | "One job per course" (Taskmaster wording) | probe | PASS with notes (F7) |
| 15 | Restart turns running jobs into `interrupted` | real SIGKILL probe | PASS |
| 15 | No secrets in the database | probe | PASS |
| 16 (4.3) | Cancel between chunks; return within one chunk interval | probe | PASS with notes (F2: the interval is unbounded in time) |
| 16 | `.part` left for resume | probe | PASS with notes (F2: nothing kept below 64 KiB per read) |
| 16 | Items and job end `cancelled` | probe | PASS with notes (F6) |
| 16 | Crawl can be cancelled | source | Not met, disclosed (F4) |
| 16 | No leftover threads or cookie files | suite, probes | PASS |
| 17 (4.4) | Refresh discards structure; JSON, not pickle | probes, suite | PASS |
| 17 | No `pickle.load` in this repository's code; none from the download folder | source, probe | PASS |
| 17 | Untrusted cache: anything unexpected means "no record" | probes | PASS with notes (F5) |
| 17 | Legacy pickle files removed | probe | PASS |
| 18 (4.5) | Explicit documented extension table | source, suite | PASS with notes (F8) |
| 18 | Deterministic filtering | suite, source | PASS |
| 18 | Selecting no readings writes no reading pages | suite | PASS |
| 19 | crawl, gather, download, verify against fake server under 30 s | run, CI | PASS (5 tests, 3.02 s here) |
| 20 | Ruff and pytest pass | run, CI | PASS |

## Cross-cutting

| Area | Evidence | Verdict |
|---|---|---|
| M2 cookie expiry and Windows ACL code | `security.py`, `winsec.py`, `browser_auth.py`, `logging_setup.py` unchanged in the diff; no M2 test file changed; Windows CI ran the ACL tests | Preserved |
| Windows ACL on the new scratch folder | inherits from the restricted parent (`OICI` in `winsec.py`) | Source only, not tested on Windows |
| Path containment and names | fuzz probe, suite | PASS |
| Credentials in files and database | probe | PASS |
| Credentials in console logs | probe | F3, predates M3 |
| Protected files | only `.claude/rules/memory.md` under `.claude`; no `.github`, requirements or `scripts` change; harness settings unchanged | PASS |
| Changed tests | two assertions now require a private `.stage` crawl folder; three skipped placeholders replaced by tests that exist elsewhere | Not weakened |
| `main` | still `f35f398` | Preserved |

## Outstanding, not performed by anyone

- 4 M1, 2 M2 and 2 M3 manual checks (`.taskmaster/docs/manual-checks.md`).
- Live Coursera behaviour: URL shapes, `Range` and validator support, CAUTH-only sign-in.
- Long paths on a Windows machine without long-path support.
