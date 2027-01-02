# Manual checks

The phase-runner adds checks here instead of stopping mid-phase. Each item: `### Task <id> - <title> (<date>)`
with numbered steps and the expected result.

- **Agent-checkable:** provable with a running dev server and curl, a script or a query.
  Run them with `/manual-checks run`.
- **Eyes-on:** need a human looking at a screen, a phone, a real device or server. Do them, then tell the lead
  what passed and failed (`/manual-checks results ...`).

## Agent-checkable

## Eyes-on

Since M7, `scripts\run.ps1` starts the new app; steps below that name the legacy app use the Streamlit command.
The practical checklist for the new app is `docs/MANUAL_TESTING.md`.

Status of every item below: NOT YET PERFORMED. Deferred from M1 on 2026-12-29 so M1 could merge; none blocks M2.

### Task 3 - Streamlit outcome summary, failure path (2026-12-29)
Roadmap 1.2. Verified by reading app.py only; no AppTest was run.
1. Start the legacy app (`streamlit run app.py --server.address 127.0.0.1`) with a working legacy setup (see the Python check below).
2. Download a selection where at least one item fails (any item that returns an HTTP error is enough).
Expected: status shows "Download finished with errors", a warning reads "Downloaded X, skipped Y, failed Z",
and each failed file is listed with its reason. A run with no failures shows a green success message.

### Task 4 - Streamlit not reachable from the LAN (2026-12-29)
Roadmap 1.3. Recorded once in the task 4 log on 2026-11-16; repeat after the merge.
1. `streamlit run app.py --server.address 127.0.0.1`; read the startup log.
2. From another device on the LAN, open http://<this PC's LAN IP>:8501.
Expected: log shows only 127.0.0.1/localhost (no "Network URL"); the LAN request is refused.

### Task 1 - Fresh install following the README verbatim (2026-12-29)
Roadmap 1.4. No recorded evidence.
1. Fresh clone of rebuild/fastapi into an empty folder, new venv, follow README steps exactly.
Expected: the app reaches the logged-out screen; no ModuleNotFoundError and no "Missing dependency" message.

### Legacy app Python version (2026-12-29)
README requires Python 3.11 for legacy coursera-dl; memory.md records the dev venv as 3.12.
1. `.\.venv\Scripts\python.exe --version`; then start the legacy app.
Expected: record the version. On 3.12, expect the "Missing dependency" screen; that is a known limitation
until task 8 removes coursera-dl, not an M1 failure. Note the result here.

### M2 - Legacy app course listing via the memberships endpoint (2026-12-29)
Task 8 replaced coursera-dl with one call to api.coursera.org/api/memberships.v1. Tested only against the
local fake server and mocks; the real reply shape is unverified. Status: NOT YET PERFORMED.
1. On Windows, `.\scripts\setup.ps1` in the existing venv (it no longer installs coursera-dl), then `streamlit run app.py --server.address 127.0.0.1`.
2. Connect from your browser (or manual CAUTH) with your own account.
Expected: your enrolled courses appear in the course list. If the list is empty or an error mentions
"unexpected shape", send back the error text only (never the CAUTH value).

### M2 - One small legacy download on Windows (2026-12-29)
Tasks 7, 11, 12 changed crawl, cookie-file location and file naming. Status: NOT YET PERFORMED.
1. Download one small content type (e.g. PDFs) for one course you are enrolled in.
Expected: the summary shows counts; files land under the course folder with readable names; afterwards
`%LOCALAPPDATA%\coursera-downloader\tmp` (moved there by M2-R1) holds no `coursera_*` files.
Try it once from the browser and, if convenient, once with manual CAUTH (fixed in M2-R2, untested live).

### M3 - Repeat download and resume through the legacy app (2026-12-29)
Status: NOT YET PERFORMED.
1. On Windows, download videos for one course you are enrolled in. Close the app part way through.
2. Start it again and repeat the same selection; then repeat once more after it finishes.
Expected: the second run completes the interrupted file (no `.part` left); the third run reports files as
skipped. Note whether videos or subtitles are downloaded again, or listed as "unverified".

### M3 - Deep course titles without long-path support (2026-12-29)
Status: NOT YET PERFORMED. CI runners have long paths enabled, so this is untested on an ordinary machine.
1. With a course that has long module and lesson titles, download readings or PDFs.
Expected: no storage error; files appear under the course folder.


### M3 - Two tabs on one course (2026-12-29)
Status: NOT YET PERFORMED.
1. On Windows, open the app in two browser tabs and start the same course in both, a few seconds apart.
Expected: the second tab waits, then reports the files as skipped; all files open correctly. Then close the
app during a download, start it again and repeat: it must not stay waiting.
