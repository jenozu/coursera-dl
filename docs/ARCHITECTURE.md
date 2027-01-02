# Architecture

One Python process on the user's computer: FastAPI serves the page and the API, one worker thread downloads.

```text
start.cmd -> run.py -> coursera_app/main.py (app, request checks)
  web/            the page: plain HTML, CSS, JavaScript
  api/            routes
  services/       sign-in, courses, library (no web framework)
  jobs.py, db.py  persistent queue (SQLite, data/app.db)
  engine.py       reads a course's structure with dl_coursera (its only importer)
  downloader.py   our own file download: resume, verification, path containment
  netguard.py     makes network calls cancellable, with deadlines
  locks.py, tmpstore.py, winsec.py   one writer per course; private temporary files
```

## Rules that hold everywhere

- Listen on `127.0.0.1` only. Requests must name that host; a foreign `Origin` is refused; `/api` needs the
  per-start token (sent as a header, never in a query string).
- Sign-in cookies live in memory. Logs and stored messages pass through redaction.
- Files are written only inside the download folder.
- The page inserts server text with `textContent` only, under `default-src 'self'`.

## Jobs

`queued -> crawling -> downloading -> done | done_with_errors | failed | cancelled`, plus `interrupted` after a
restart. A queued job can be paused (by the user, or because the sign-in expired) or waiting for a course
folder another process is using. Progress reaches the page over `/api/events`.
