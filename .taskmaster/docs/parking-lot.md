# Parking lot

Ideas that are not part of the current plan. Append only; review at milestone ends.

- Course library view with manifest scanning and "update course" (roadmap 6.1, 6.2)
- Open-folder button, disk-space warning (roadmap 6.3)
- Resolution and subtitle-language options if the engine supports them (roadmap 6.4)
- Dashboard summary tiles, queue reordering
- Portable build (PyInstaller / embeddable Python) if the launcher is too technical (roadmap 8.2)
2026-11-16: make reason codes (http_500) human-readable in Streamlit failure list
2026-11-16: app.py:209 should catch InvalidSlug (uncaught traceback for bad slug in Streamlit); from task 5 review
2026-12-29: try CAUTH-only cookie file once live verification is possible (roadmap 3.3 wording; full browser set kept in M2, see task 11 log)
2026-12-29: engine drops expires=0 cookies; FIXED in M2-R2 (task 41)
2026-12-29: settings.save_settings can raise raw OSError; dl_coursera gather writes reading files without path rules; app.py connect handlers show str(exc) (M2-R1 report 5)
2026-12-29: reassess pillow CVE-2026-137940 when 13.1.0 is on PyPI (before M3 closes); pytest advisory needs the <9 pin lifted
2026-12-29: dl_coursera crawl has no request timeouts and cannot be cancelled mid-crawl (found in M3)
2026-12-29: dl_coursera 1.0.1 does not list notebook items (M3); evaluate 1.1.0 separately
- 2026-12-30: still deferred, not yet tasks: job-wide back-off on repeated 429 (roadmap 4.6); fsync before rename; long paths on Windows without long-path support; hostile shared download folders; legacy handlers showing exception text (leaves with M7). See docs/reports/M3_ACCEPTANCE.md.
- 2026-12-30: M4 verification F4: add to the M8 live list: does Coursera ever refuse a course's references while serving its materials (audit, pre-enrolled, completed)?
- 2026-12-30: M4 verification F6: an unreadable HTTP 200 (captive portal) resumes paused jobs; watch in practical testing.
