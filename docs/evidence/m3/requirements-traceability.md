# M3 requirements traceability

Test files: D = `tests/unit/test_downloader.py`, J = `tests/unit/test_jobs_db.py`, C = `tests/unit/test_cache.py`,
E = `tests/unit/test_engine_new.py`, I = `tests/integration/test_end_to_end.py`.

| Task | Requirement | Code | Evidence |
|---|---|---|---|
| 14 (4.1) | Connect/read timeouts | downloader.py | D slow_server, timeout_every_time |
| 14 | `.part`, atomic promotion, no truncated final file | downloader.py | D success, truncated_body, reply_without_length |
| 14 | Detect complete files | downloader.py, cache.py Manifest | D existing_* |
| 14 | Range resume, Content-Range and size checks | downloader.py | D mid_body, resume_in_a_later_run, wrong_content_range, changed_object, without_validator |
| 14 | Server ignores Range | downloader.py | D server_ignoring_range |
| 14 | Bounded backoff, jitter, Retry-After, no retry on permanent errors | downloader.py | D backoff, 429, retry_after_longer, permanent_errors, 500_three_times |
| 14 | One re-gather | services/download_service.py | I cached_unsigned_address, cancel_restart_resume |
| 14 | Disk failures | downloader.py, jobs.py | D disk_full; J disk_full |
| 15 (2.5) | One worker; jobs, items, events; explicit transitions | jobs.py, db.py, schema.sql | J moves_queued_to_done, illegal_transition |
| 15 | No concurrent jobs per course | jobs.py, unique index | J never_runs_twice, database_refuses_two |
| 15 | Restart recovery, safe transactions | jobs.py, db.py | J restart_marks, second_manager, lost_final_write |
| 15 | No secrets persisted | jobs.py, schema.sql | J no_secret_reaches_the_database |
| 16 (4.3) | Cancel between chunks, keep partial, states, threads, cookie files | downloader.py, jobs.py | D cancel_*; J cancel_* |
| 17 (4.4) | Validated JSON cache, no pickle from download folder | cache.py, engine.py | C legacy_pickle, bad_cache, real_crawl_writes_json_only |
| 17 | Refresh, expiry and re-gather | cache.py, course_service.py | C fresh_cache, refresh_structure, old_cache; I expired |
| 17 | No signed URLs in cache | cache.storable_url | C signed_urls_are_never_stored |
| 18 (4.5) | Documented extension mapping, deterministic filtering | engine.py, README | E classification table; C selecting_no_reading |
| 19 (7.1) | crawl, gather, select, download, validate; cancel, resume, restart, failures | tests/fake_coursera.py | I (5 tests, 2.33 s) |
| 20 | Phase gate | .taskmaster | gate PASS, test-results.md |

Partly met or differing from the roadmap:

- 4.4 "no `pickle.load` in our code path": true of this repository's code. dl_coursera still unpickles, but only
  inside a scratch folder that was just created, so there is nothing planted for it to read.
- 4.4 suggested evaluating dl_coursera 1.1.0: not done; 1.0.1 stays pinned.
- 2.5 "cancel stops within one chunk": holds for downloads. A crawl in progress cannot be interrupted.
- 4.5 notebooks: classified, but the engine does not list notebook items.
