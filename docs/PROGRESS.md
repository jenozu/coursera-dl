# Progress

The one living status page. Task detail is in `TASKS.md`.

| Batch | State |
|---|---|
| M4 auth hardening | Merged into `rebuild/fastapi` (PR #8, `dc5bb43`) after corrections F1-F3 |
| M5 backend API | Built on `app-completion` |
| M6 web interface | Built on `app-completion`; checked in Chrome on Linux against the fake server |
| M7 integration | Launcher, instructions and demo mode built on `app-completion`; legacy app kept |
| M8 live verification | Needs the owner: `docs/MANUAL_TESTING.md` |

Final PR: `app-completion` into `rebuild/fastapi`, not to be merged without the owner's approval.

## Open items

- No live Coursera or real-account verification yet; all manual checks are outstanding.
- Pillow CVE-2026-137940: accepted for development; reassess before the final release (task 48 record, task 39.1).
- Task 31 (remove Streamlit) waits until the owner has tested the new app.
- Coverage target and engine contract test (tasks 32, 33): see `TASKS.md`.
- Task 47 and M4 findings F4 and F6: practical testing / M8.
