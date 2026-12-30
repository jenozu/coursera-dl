# F1 to F11 against `9c65329`

"Original" is the QA.M3 probe, unmodified. "New" is in `repro/` here.

| ID | Sev. | What the source now does | Original | New checks | Result |
|---|---|---|---|---|---|
| F1 | High | `locks.py`: course lock (in-process `RLock` plus `flock`/`msvcrt` on `.cache/download.lock`), held by `download_course`, `crawl_and_gather`, `run_downloads` and the job; `file_lock` in `download_one`; `promote` checks the size on disk | pass | two processes at three offsets, killed holder then Range resume, frozen holder, spawned child, app and job manager, stress | Fixed |
| F2 | Med. | `stream` uses `read1`, so bytes are written and cancel is seen as data arrives | pass | silent server: 29.0 s after cancel; 400 MiB speed unchanged (0.45 s before, 0.46 s after) | Fixed, no total ceiling |
| F3 | Med. | `crawl_and_gather` calls `install_redaction()`, which wraps the record factory once | pass | 5000 repeat installs; synthetic secrets absent from logs | Fixed |
| F4 | Med. | `dl_coursera_run.requests` replaced so its sessions time out at (10, 30) and refuse requests once cancelled | n/a (source finding) | every engine request carries the timeout; `requests.Session` itself untouched; one timeout retried; three give a partial, uncached course; cancel is per thread | Fixed, residual trickle |
| F5 | Low | `load_structure` catches `ValueError` and `OverflowError` | pass | 30,007 mutated records, none raised | Fixed |
| F6 | Low | cancel checked after the second crawl, success or failure | pass | | Fixed |
| F7 | Low | `submit` returns an identical queued job | pass | | Fixed for identical requests |
| F8 | Low | legacy filter uses `engine.classify` | pass | | Fixed |
| F9 | Low | `summarize` and `app.py` count and name unverified files | pass | app test runner, with and without failures | Fixed |
| F10 | Low | `path_outside_output` is never turned into "skipped" | pass | | Fixed |
| F11 | Low | compressed bodies are inflated locally and must reach end of stream; unknown encodings refused | pass | chunked and length truncation, TLS, random packet splits, 20 MB high-ratio, multi-member | Fixed (see R4) |
