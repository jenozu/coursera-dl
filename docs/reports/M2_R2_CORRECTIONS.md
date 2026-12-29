# M2-R2: residual corrections

Date: 2026-12-29 · Branch `phase-2` (PR #5 to `rebuild/fastapi` @ `dd85701`) · Harness 2.2.1
Before: `fcfcd60` · Code after: `5194c7a` · Responds to the independent M2-R1 verification
(branch `review/m2-r1-verification`, commit `660cddc`). Evidence: [docs/evidence/m2-r2/](../evidence/m2-r2/test-results.md)

PR #5 is not merged. M3 has not started.

## Dispositions

| Finding | Disposition |
|---|---|
| R2-01 cookie expiry | Fixed |
| R2-02 Windows temp fallback | Fixed (fails closed) |
| R2-03 advisories | Documented; no change applied; two upgrades need owner approval |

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

## R2-03 Dependency advisories

Audit output: `docs/evidence/m2-r2/ci-audit-5194c7a.txt`. Nothing was suppressed; no pin or CI setting changed.

### Pillow (runtime)
13.0.0, `CVE-2026-137940`, via `streamlit` only. A crash in `ImageMath` division; no `ImageMath` use was found in
the app or the libraries checked in M2-R1. PyPI's newest release is still 13.0.0, so there is nothing to
install. **Deferred.** Reassess when 13.1.0 is published, and before M3 closes.

### pytest (development only)
8.4.2, `PYSEC-2026-1845` / `CVE-2025-71176`: predictable temporary folder on Unix. Fixed in 9.0.3; there is no
fixed 8.x. `pytest.ini` puts the temp folder inside the repo, which avoids the affected `/tmp` path in normal
runs. **Needs approval:** change `pytest>=8,<9` to `pytest>=9.0.3,<10` in `requirements-dev.txt` (a major
upgrade). The suite passed on 9.0.3 in a Linux trial.

### setuptools (interpreter tooling, not a project dependency)
Not in `requirements.txt`; it comes preinstalled with some Python installs.

| Where | Version | Advisories |
|---|---|---|
| Windows CI, 3.11 | 65.5.0 | PYSEC-2022-43012, PYSEC-2025-49, PYSEC-2026-1918, PYSEC-2026-3447, GHSA-xmj3-9gf7-h52w |
| Ubuntu CI, 3.11 | 79.0.1 | PYSEC-2026-3447, GHSA-xmj3-9gf7-h52w |
| Both 3.12 CI jobs | not reported | none |

They concern package download, manifest filtering and wheel installation; the app does none of these.
**Needs approval:** add `setuptools` to CI's existing upgrade line
(`python -m pip install --upgrade pip setuptools`). A Linux trial with 84.2.1 and pytest 9.0.3 passed and left
only Pillow. On a local 3.11 venv the same command applies.

The audit step stays non-blocking; making it blocking is a CI policy decision for the owner, and it would fail
today because of Pillow.

## Still open

- Manual checks: 4 M1 and 2 M2, all NOT YET PERFORMED.
- Live behaviour is unverified, including whether CAUTH alone satisfies the engine.
- Earlier items unchanged: raw `OSError` from `save_settings`; `dl_coursera` writes reading files without the
  path rules; `app.py` connect handlers show `str(exc)`; logging `extra=` fields are not redacted.
- No harness reviewer agent was run; independent verification follows.
