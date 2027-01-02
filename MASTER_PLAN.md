# Coursera Downloader — Master Plan

This file is the source of truth for the project's scope and feature checklist. Complete work phase-by-phase, update checkboxes after verification, and commit each meaningful checkpoint.

## Rebuild milestone status (M0–M8)

The FastAPI rebuild is tracked task-by-task in `.taskmaster/tasks/tasks.json` (rendered as `TASKS.md`); milestone
Mn = Taskmaster phase n, and acceptance criteria live in `docs/audit/IMPROVEMENT_ROADMAP.md`. The legacy feature
phases below (Phase 1–8) are a different numbering: **"Phase 3" below is not M3.** Tick a feature box only when the
feature is verified in the app the user runs.

- [x] M0 Prep — merged to `rebuild/fastapi` via PR #1 (2026-11-16)
- [x] M1 Critical fixes (roadmap 1.1–1.6, tasks 2–6) — merged via PR #3 (2026-12-29, `5d78d7e`); CI green.
  Four eyes-on checks deferred, not yet performed: `.taskmaster/docs/manual-checks.md`.
- [x] M2 Backend core (roadmap 2.1–2.4, 3.3, 4.2; tasks 7–13) — on `phase-2`, PR #5 to `rebuild/fastapi`: M2-R1 and M2-R2 done, merged 2026-12-29
  merge (2026-12-29). Two eyes-on checks deferred, not yet performed: `.taskmaster/docs/manual-checks.md`.
- [x] M3 Download engine (roadmap 4.1, 4.3–4.5, 2.5; tasks 14–20) — merged via PR #6 (2026-12-30, `963f6ad`); accepted after
  independent verification (`c82450a`). Three eyes-on checks not yet performed. Record: `docs/reports/M3_ACCEPTANCE.md`.
- [x] M4 Auth hardening — PR #8, merged 2026-12-30 (`dc5bb43`)
- [x] M5 API · [x] M6 Web UI — built on `app-completion`, awaiting the owner's testing and merge approval
- [ ] M7 Cutover and docs (launcher and docs built; legacy removal waits for owner testing) · [ ] M8 Live verification and release

M1 changed the legacy app's download path (own download loop with per-item outcomes, slug and path checks,
localhost-only Streamlit); none of the unticked feature boxes below became verified by it.

## Phase 1 — Foundation
- [x] Refactor the single-file prototype into a maintainable project structure
- [x] Add `requirements.txt`
- [x] Add `.env.example`
- [x] Add application configuration module
- [x] Add Coursera authentication/service wrapper
- [x] Remove the hard-coded local `venv/Lib/site-packages` path hack
- [x] Add a basic test suite
- [x] Add a project README with local setup/run instructions
- [x] Add downloads/runtime folders to `.gitignore`
- [x] Verify the app still imports/starts with the new structure (Python 3.11 + `setup.ps1`)

## Phase 2 — Browser Authentication
- [x] Detect supported browser choices
- [x] Read Coursera CAUTH from Firefox with `rookiepy`
- [x] Read Coursera CAUTH from Edge with `rookiepy`
- [x] Read Coursera CAUTH from Brave with `rookiepy`
- [x] Add manual CAUTH entry as a fallback
- [x] Build authenticated Coursera session from CAUTH
- [x] Validate authentication before loading courses
- [x] Detect expired/invalid authentication
- [x] Provide clear browser re-login guidance
- [x] Avoid persisting raw browser cookies unnecessarily
- [x] Remove username/password storage from the normal app flow

## Phase 3 — Course Library
- [ ] Retrieve enrolled courses
- [ ] Accept a Coursera course URL or course slug as fallback
- [ ] Add course search/filtering
- [ ] Display course metadata
- [ ] Retrieve course curriculum/modules
- [ ] Enumerate downloadable lessons/files
- [ ] Add course detail view

## Phase 4 — Download Configuration & Engine
- [ ] Download videos
- [ ] Download subtitles
- [ ] Download PDFs
- [ ] Download readings/HTML
- [ ] Download assignments
- [ ] Download quizzes where supported
- [ ] Download notebooks where supported
- [ ] Download supplementary files
- [ ] Add video-resolution selector
- [ ] Add subtitle-language selector
- [ ] Add destination-folder configuration
- [ ] Preserve course/module folder structure
- [ ] Skip existing files safely
- [x] Sanitize filenames (M2 task 12: Windows-safe segments, length caps, de-duplication; unit-tested, not yet eyes-on)
- [ ] Cache syllabus/course metadata where useful
- [ ] Resume interrupted course downloads
- [x] Replace the legacy `coursera-dl 0.11.5` crawl/download path with `dl_coursera 1.0.1` adapter

## Phase 5 — Download Manager
- [ ] Create persistent download jobs
- [ ] Add download queue
- [ ] Track per-file and overall progress
- [ ] Add real cancel support
- [ ] Add pause/resume where technically feasible
- [ ] Retry failed items
- [ ] Persist download state
- [ ] Persist/download logs
- [ ] Handle app restart without losing history

## Phase 6 — Local Library & History
- [ ] Add SQLite persistence
- [ ] Store downloaded courses
- [ ] Store downloaded files/items
- [ ] Show download history
- [ ] Detect missing files
- [ ] Re-download missing files
- [ ] Update an already-downloaded course
- [ ] Open course/download folder from the UI

## Phase 7 — UI Polish & Reliability
- [ ] Improve course/library layout
- [ ] Add download dashboard
- [ ] Add settings page
- [ ] Add storage/disk-space information
- [ ] Add friendly typed error messages
- [ ] Handle network failures
- [ ] Handle authentication failures
- [ ] Handle unavailable content
- [ ] Handle rate limiting
- [ ] Improve accessibility and responsive layout

## Phase 8 — Distribution
- [ ] Define supported Python/Windows versions
- [ ] Create portable Windows build
- [ ] Create installer if useful
- [ ] Add application versioning
- [ ] Add GitHub release workflow
- [ ] Document upgrades and troubleshooting

## Reference Implementation Notes
- `touhid314/Coursera-Downloader` is a useful reference for browser-cookie authentication and UI behavior, but its download service has a current 2026 outage report.
- `FLZ101/dl_coursera` is used as the maintained MIT-licensed crawl/download backend.
- Do not copy its telemetry/remote notification behavior into this project.
- Prefer our own clean service boundaries and tests instead of copying the reference repository wholesale.

## Working Rules
1. `MASTER_PLAN.md` is the project source of truth.
2. Do not mark a task complete until it has been implemented and reasonably verified.
3. Update this file as part of each phase/task completion.
4. Commit and push meaningful completed checkpoints.
5. Avoid committing Coursera credentials, cookies, sessions, downloaded course content, or other private data.
