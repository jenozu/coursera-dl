# M4 task 48: Pillow reassessment

Run 2026-12-30T13:24:23-05:00, Linux, Python 3.12, pip-audit 2.10.1, fresh venv.

## `python -m pip_audit -r requirements.txt` (exit 1)

```
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
------ ------- --------------- ------------
pillow 13.0.0  CVE-2026-137940
```

## `python -m pip_audit` (whole environment, the form CI runs; exit 1)

```
Found 1 known vulnerability in 1 package
Name   Version ID              Fix Versions
------ ------- --------------- ------------
pillow 13.0.0  CVE-2026-137940
```

## Newer release?

- `pip index versions pillow`: installed 13.0.0, latest 13.0.0.
- PyPI JSON API: latest 13.0.0 (files uploaded 2026-10-16); GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 lists no
  fixed version.
- `pip show`: pillow 13.0.0 is required only by streamlit 1.69.0.
- `grep -rn ImageMath app.py coursera_app`: nothing.

## Outcome

No fixed release exists, so `requirements.txt` is unchanged and nothing is suppressed. **The owner must accept the
advisory again in writing before M4 is accepted.** Task 48 stays open until then.
