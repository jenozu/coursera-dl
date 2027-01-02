# Manual testing (Windows)

None of these has been performed. Note OK or FAIL beside each. Never send back a `CAUTH` value or a signed URL.

## A. Without an account (demo mode, about 10 minutes)

Start with `.\.venv\Scripts\python.exe scripts\demo.py` (see the README).

- [ ] `start.cmd` on a fresh clone installs and opens the app
- [ ] Connect by typing `demo` as the CAUTH value; two sample courses are listed
- [ ] Download Sample Course One; pause, then resume while it runs
- [ ] Choose individual files and download only some
- [ ] Sample Course Two fails with a readable reason
- [ ] Library lists the files; **Open folder** opens Explorer
- [ ] Press Ctrl+C during a download and start again: **History** shows the job as interrupted; reconnect, then **Resume** completes it

## B. With your account

- [ ] Connect from Firefox, open and closed; then try Edge and Brave (expect a clear refusal when their cookies are App-Bound)
- [ ] Manual `CAUTH` connects
- [ ] Your enrolled courses are listed (first check of the real memberships reply)
- [ ] Download one small course, PDFs only; then videos; both sets are present
- [ ] A course with long titles downloads without path errors
- [ ] Disconnect the network mid-download: the job reports failures, not success; **Retry** completes it
- [ ] Sign out of coursera.org in the browser mid-download: the app asks you to reconnect, then continues
- [ ] Open the same course in two tabs and start both: no corrupted files
- [ ] From another device on your network, the app is unreachable
- [ ] `data\logs\app.log` holds no cookie values or signed URLs
- [ ] Note whether any course is refused for its text but serves its files (audit or finished courses)
- [ ] Note any odd behavior behind a hotel or captive-portal network

The older checks in `.taskmaster/docs/manual-checks.md` (for the Streamlit app and earlier milestones) also
remain open.
