# M2-R2: residual corrections

Date: 2026-12-29 · Branch `phase-2` (PR #5 to `rebuild/fastapi` @ `dd85701`) · Harness 2.2.1
Before: `fcfcd60` · Code after: `5194c7a` · Dependency follow-up: `aace0b6` · Responds to the independent M2-R1 verification
(branch `review/m2-r1-verification`, commit `660cddc`). Evidence: [docs/evidence/m2-r2/](../evidence/m2-r2/test-results.md)

PR #5 is not merged. M3 has not started.

## Dispositions

| Finding | Disposition |
|---|---|
| R2-01 cookie expiry | Fixed |
| R2-02 Windows temp fallback | Fixed (fails closed) |
| R2-03 advisories | pytest and setuptools fixed (owner approved, 2026-12-29); Pillow deferred |

## R2-01 Cookie expiry

**Confirmed**, with one correction to the earlier analysis: the engine's loader drops a blank expiry too
(`engine-loader-behaviour.md`). Blanking the field, as suggested in M2-R1 section 5.1, would not have worked.

- Session cookies (no expiry, or 0), including manual CAUTH, are written to the temporary file with an expiry
  24 hours ahead. The in-memory cookie and the memberships jar keep them as session cookies.
- Persistent cookies keep their exact expiry, now also in the memberships jar.
- Expired or unreadable expiry values reject the cookie everywhere: browser reader, session store, cookie file,
  jar. Before this, unreadable and fractional values became session cookies.
- Values above 1e11 are read as milliseconds, which Firefox 142 and later store. Without this an expired
  cookie from such a database would look valid. Whether `rookiepy` converts them itself was not verified.
- Domain, path and secure rules are unchanged.
- Tested through `dl_coursera`'s own loader and through its real `crawl()` with mocked HTTP.

## R2-02 Windows temporary storage

**Confirmed:** without `LOCALAPPDATA`, the file went to `data/tmp` with unverified permissions.

- Windows now requires `LOCALAPPDATA` to be an existing, absolute, non-UNC folder. Otherwise the download stops
  with `storage_error` and a hint, and nothing is written. There is no fallback.
- The folder is resolved at each use, so the app still starts.
- Locking and stale-file cleanup are unchanged. Old files in `data/tmp` are still swept.
- POSIX behaviour is unchanged.

**Limitations:** the folder's ACL is not checked at run time; it is checked by a test on GitHub's Windows
runners only. A `LOCALAPPDATA` deliberately set to a shared folder, or a mapped network drive, is not detected.

### Does this block closing M2?
**Assessment: no.** Tested on Windows CI (`tests/unit/test_m2_r3.py`) with `LOCALAPPDATA` granting Everyone
full control:

| Python on the runner | Temporary cookie file |
|---|---|
| 3.12.10 | not accessible to Everyone (the new `tmp` folder is restricted by `mkdir(0o700)`) |
| 3.11.9 | **inherits Everyone** |

Python added that restriction in 3.12.4 and 3.11.10; 3.11.9 is what the Windows 3.11 job installs. Exposure needs
all of: `LOCALAPPDATA` redirected to a folder other users can read (not the Windows default), and either an older
Python or a `tmp` folder that already exists with broad access. The file holds the session cookie and lasts for
the crawl, or until the next start if the app is killed.

Recorded as an accepted limitation, for the owner or verifier to overrule. Optional hardening, not implemented:
check the folder's ACL before writing, or require it to be inside the user profile.

## The 24-hour expiry

It does not extend the sign-in or any persistent cookie.

- It is written only to the temporary file, which is deleted after the crawl. The caller's cookie, the session
  store and the memberships jar keep "session cookie".
- The `Cookie` request header carries names and values only, so Coursera never sees the date. How long the
  session stays valid is decided by Coursera.
- Persistent cookies are written with their own expiry, rounded down.
- One effect in the other direction: a single crawl running over 24 hours would stop sending session cookies.

## R2-03 Dependency advisories

The owner approved both upgrades on 2026-12-29. Nothing is suppressed and the audit step is unchanged.

| Package | Change | Result in CI |
|---|---|---|
| pytest | `requirements-dev.txt`: `>=8,<9` to `>=9.0.3,<10` (installs 9.2.0) | `PYSEC-2026-1845` no longer reported |
| setuptools | `ci.yml` upgrade command adds `"setuptools>=84.1.0"` (installs 84.2.1) | all five setuptools advisories no longer reported |

That line is the only workflow change. 84.1.0 is the highest fix version among the advisories. The setuptools
change covers CI only; an existing local 3.11 environment needs
`python -m pip install --upgrade "setuptools>=84.1.0"`. Setup scripts were not changed.

### Pillow: deferred
13.0.0, `CVE-2026-137940`, runtime, via `streamlit` only. It is now the only finding, in all four CI jobs and in
`pip-audit -r requirements.txt`. It is a crash in `ImageMath` division; no `ImageMath` use was found in the app or
the libraries checked in M2-R1. No newer release was on PyPI on 2026-12-29.
**Reassess when 13.1.0 is published, and before M3 closes.**

The audit step stays non-blocking, so a green run does not mean a clean audit: it still fails on Pillow.

## Still open

- Manual checks: 4 M1 and 2 M2, all NOT YET PERFORMED.
- Live behaviour is unverified, including whether CAUTH alone satisfies the engine.
- Earlier items unchanged: raw `OSError` from `save_settings`; `dl_coursera` writes reading files without the
  path rules; `app.py` connect handlers show `str(exc)`; logging `extra=` fields are not redacted.
- No harness reviewer agent was run; independent verification follows.
