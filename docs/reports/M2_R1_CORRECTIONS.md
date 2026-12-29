# M2-R1: bounded backend security and reliability corrections

Date: 2026-12-29 · Branch: `phase-2` (PR #5 to `rebuild/fastapi`) · Harness 2.2.1 (unchanged)
Reviewed checkpoint: `fbd8d6a11d966cfa528b492c788e2c96092c76ae` · Corrected code checkpoint: `5fe6ef3`
Assignment: [M2_R1_ASSIGNMENT.md](M2_R1_ASSIGNMENT.md) · Evidence: [docs/evidence/m2-r1/](../evidence/m2-r1/test-results.md)

## 1. Summary

All five findings were reproduced with synthetic data and corrected. 189 tests pass and 31 skip, locally on
Linux and in hosted CI on Windows and Ubuntu, Python 3.11 and 3.12. Ruff and gate 13 pass. Nothing was run
against live Coursera or on the owner's machine. PR #5 is not merged.

**Needs an owner decision (section 5):** a separate, older bug means the download engine never sends a manual
CAUTH value or any session cookie. It was found during this work and was **not** fixed, as it is outside scope.

## 2. Preflight and procedure

Matched before any change: `rebuild/fastapi` = `dd85701` and default branch; PR #5 open against it, auto-merge
off; `phase-2` = `fbd8d6a`; harness 2.2.1; M2 report and tests present; manual checks NOT YET PERFORMED.

Deviations: run in a cloud session, sequentially, without harness subagents; `deliver` and `merge_gate.py` were
not run (`harness.json` is `merge: auto`, and the owner forbids automatic merging). No independent reviewer
agent has looked at these changes yet.

## 3. Findings

### M2-F01 Cookie domain and destination: CONFIRMED, FIXED
- **Reproduced:** `.evilcoursera.org` and `coursera.org.attacker.test` reached the cookie file; a newline in a
  value added a second line; a `secure` cookie followed a redirect to another host over plain http.
  `rookiepy`'s `["coursera.org"]` filter itself returns those look-alike domains (synthetic Firefox database).
- **Root cause:** substring domain check; cookies flattened to a name/value dict; no field validation.
- **Threat model:** a look-alike site's cookies in the user's browser could be picked as CAUTH or enter the
  cookie file; a redirect from the memberships endpoint would carry the credential elsewhere.
- **Fix:** `security.clean_cookie` (exact domain or subdomain, printable ASCII, no `;`) used by the browser
  reader, `SessionStore`, the cookie file and a scoped jar. The listing call requires https on coursera.org and
  follows no redirects. Manual CAUTH in the legacy path is now marked `secure`.
- **Tests:** `tests/unit/test_m2_r1_cookies.py`. Only test fixtures widen the domain to 127.0.0.1.

### M2-F02 Windows path length: CONFIRMED, FIXED
- **Reproduced:** 265 characters against a limit of 240 with long folders; 60 against 56 after a `(2)` suffix;
  emoji names at 131 UTF-16 units against 76; `CONIN$` and `COM¹` accepted.
- **Root cause:** only the file name was shortened, before the suffix, counting code points.
- **Fix:** the limit is applied after de-duplication in UTF-16 units; long folder names are shortened
  independently of the file name; an impossible path raises `PathTooLong`; too deep a download folder fails
  before the crawl. Reserved names are rechecked after truncation.
- **Tests:** `tests/unit/test_m2_r1_paths.py`, plus the deep-folder test in `test_m2_r1_errors.py`.

### M2-F03 Temporary cookie isolation: CONFIRMED, FIXED
- **Reproduced:** one instance's startup sweep deleted another's active file.
- **Root cause:** the sweep matched by name only; Windows privacy depended on wherever the repo sat.
- **Fix:** `coursera_app/tmpstore.py`: each file has a lock held by its owner, so only unowned files are swept.
  Windows uses `%LOCALAPPDATA%\coursera-downloader\tmp`; elsewhere `data/tmp` is forced to 0700. A file that
  cannot be deleted is emptied if possible, logged without its path, and retried at next start.
- **Deviation from roadmap 3.3:** Windows no longer uses `data/tmp` (recorded in the PRD decision log).
- **Tests:** active/stale, a second real process, orphan locks, failed deletion, POSIX modes, and a Windows
  `icacls` check that passed on both Windows CI jobs.

### M2-F04 Typed errors: CONFIRMED, FIXED
- **Reproduced:** raw `NotADirectoryError` from the cookie folder and output folder; `PermissionError` was
  classified `engine_error`.
- **Fix:** all of `crawl_and_gather` and the legacy download step are inside the boundary. New `storage_error`
  and `path_too_long`. Disk full stops the course as `disk_full`; other file errors are recorded per item.
  Messages are fixed strings with no local paths.
- **Tests:** `tests/unit/test_m2_r1_errors.py` (ENOSPC, EACCES, EROFS, blocked directory, failed write).

### M2-F05 Redaction coverage: CONFIRMED, FIXED
- **Reproduced:** a console handler added before setup received the secret; six text shapes leaked (escaped
  JSON, relative signed URL, header dict, cookie repr, JSON-escaped URL, escaped quote).
- **Fix:** `setup_logging` installs a log record factory, so records are redacted before any handler. A raw
  exception is detached only when its text had to be redacted; clean records keep their arguments.
  Logging is still not wired into any entry point (M5).
- **Tests:** `tests/unit/test_m2_r1_logging.py` (handlers added before and after).

## 4. Dependency advisories

**CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9, Pillow. Identifier confirmed. Remediation deferred.**
- Installed 13.0.0, through `streamlit 1.69.0` only (`pillow>=9.2.0,<14`).
- Effect: crash (denial of service) when `ImageMath` divides mode-`I` pixels by -1. Medium.
- Exposure: no `ImageMath` reference found in the app, `streamlit`, `dl_coursera` or `rookiepy`; the app opens
  no user-supplied images. Assessed as not reachable (static search, not a proof).
- Fix: several advisory aggregators give 13.1.0 as fixed, but PyPI's newest release on 2026-12-29 was 13.0.0,
  so it cannot be installed; `pip-audit` lists no fix version. Pillow's published schedule has a quarterly
  release on 2 January.
- **Reassess** before M3 closes, and as soon as 13.1.0 is on PyPI; Streamlit's range already allows it.
  Nothing was suppressed. The GitHub and OSV advisory APIs were not reachable from this session.

**Also reported by CI, not in the original M2 report (it audited runtime requirements only):**
- `pytest 8.4.2`, PYSEC-2026-1845 / CVE-2025-71176 (fixed 9.0.3): predictable `/tmp` folder on Unix.
  Development only, and `pytest.ini` sets `--basetemp` inside the repo. Upgrading crosses the `<9` pin.
- `setuptools` on some CI runners: the interpreter's preinstalled tooling, absent from the runtime audit.

## 5. Found but not fixed (outside the authorized findings)

1. **Engine drops `expires=0` cookies (recommend fixing before M3).** `_netscape_line` writes `0` for session
   cookies and manual CAUTH; `MozillaCookieJar.load` treats that as expired and loads nothing (checked on 3.11
   and 3.12). Expected effect: downloads with manual CAUTH fail as "session expired". The loader behaviour was
   run; the full download was not. The same code predates M2. Likely fix: write an empty expiry field.
2. `settings.save_settings` can raise a raw `OSError` from `mkdir`, `mkstemp` or `replace`.
3. `dl_coursera`'s gather step writes its reading files itself, without the app's path rules.
4. `app.py` connect handlers show `str(exc)` for unexpected errors.

## 6. Remaining risks and limitations

- Live behaviour is unverified. If the memberships endpoint redirects, or CAUTH is host-only on `www`,
  listing will now fail instead of sending the cookie.
- Python's cookie rules send a host-only `coursera.org` cookie to its subdomains too.
- Long folder names are now shortened, so two similar ones can merge (files stay distinct) and files saved
  earlier under longer names would download again. One impossible path fails the whole course.
- Windows ACLs were checked on GitHub runners only. SYSTEM and administrators can read the file. A
  redirected or networked `LOCALAPPDATA` is unverified. An older app version running at the same time can
  still delete or lose a file.
- Redaction is pattern-based. It does not cover logging `extra=` fields or records built without the factory.
  uvicorn's access formatter needs a check at M5 if a request line is ever redacted.
- Disk full ends the run without a summary and can leave a `.part` file.

## 7. Requirements traceability

| Requirement | Where |
|---|---|
| F01 domain, scope, redirect, serialization, browser and manual paths, fake server | section 3, `test_m2_r1_cookies.py` |
| F02 final invariant, long parents, extensions, determinism, containment, reserved and Unicode | `test_m2_r1_paths.py`, existing `test_security.py` |
| F03 private storage, concurrency, staleness, Windows permissions, cleanup failures | `test_m2_r1_cookies.py` |
| F04 permission, disk full, directory creation, classification, no sensitive text | `test_m2_r1_errors.py` |
| F05 all handlers, exceptions, escaped values, signed URLs, diagnostics kept, no M5 wiring | `test_m2_r1_logging.py` |
| Verification, skips, legacy compatibility | evidence file |

## 8. Manual checks (all NOT YET PERFORMED)

Four deferred M1 checks, unchanged; M2 course listing; M2 small Windows download (folder to inspect updated).

## 9. Merge readiness

**Not yet.** Ready for independent verification of M2-R1; merge only after it passes and the owner approves.
Decide on item 5.1 first.

## 10. Handoff for independent verification

> Verify M2-R1 on jenozu/coursera-dl, PR #5 (`phase-2` into `rebuild/fastapi`, base `dd85701`). Code checkpoint
> `5fe6ef3`, reviewed-before `fbd8d6a`. Read `docs/reports/M2_R1_ASSIGNMENT.md`, this report and
> `docs/evidence/m2-r1/test-results.md`, then follow its verification steps. Check each disposition against the
> code, look for bypasses, and assess section 5.1. Do not merge, do not start M3, use synthetic data only.
