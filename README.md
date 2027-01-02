# Coursera Downloader

A local app for downloading course material that your own Coursera account is enrolled in. It runs on your
computer only (`127.0.0.1`), with a web page as its interface.

> Independent personal tool, not affiliated with Coursera. Use it only for content you are authorized to access,
> in line with Coursera's terms and applicable law. It does not bypass sign-in, enrollment, paywalls or DRM.

**Status:** ready for hands-on testing. It has been tested against a local fake of Coursera, **not yet against
the real site or with a real account**. See [Manual testing](docs/MANUAL_TESTING.md).

## Requirements

- Windows 10 or 11
- [Python 3.12 or 3.11](https://www.python.org/downloads/) (3.13 and later are not supported yet)
- Git, and an internet connection for the first start

## Install and start

```powershell
git clone https://github.com/jenozu/coursera-dl.git
cd coursera-dl
.\start.cmd
```

Or double-click `start.cmd` in the folder. The first start creates a private environment in `.venv` and installs
the app, which takes a few minutes. Your browser then opens the app.

Keep the black window open while you use it. Close the app with `Ctrl+C` in that window. Each start makes a new
private link, printed in the window; open that link if the browser did not. A bookmark of an old link will not work.

## Use

1. **Connect.** Sign in to coursera.org in Firefox, Edge or Brave, then open **Connection** and pick that browser.
   If that fails, paste the `CAUTH` cookie value there (steps are on the screen).
2. **Add courses.** Pick an enrolled course, or paste its address. Tick the kinds of file you want and press
   **Download**, or choose individual files.
3. **Downloads** shows progress, with pause, resume and cancel. **History** has retry. **Library** lists what is
   on disk, opens folders and fetches new or missing files.
4. **Settings** changes the download folder (default: `downloads` inside the app folder).

## Try it without an account

```powershell
.\start.cmd                                     # once, to install; then close it
.\.venv\Scripts\python.exe scripts\demo.py
```

Demo mode runs the real app against a pretend Coursera on your computer. To connect, open **Connection**, choose
"paste the CAUTH value" and type `demo`. Its files go to `demo-data`, which you can delete afterwards.

## Troubleshooting

| Problem | What to do |
|---|---|
| "Python 3.12 or 3.11 was not found" | Install one from python.org, then run `start.cmd` again |
| "Another copy of the app is already using this database" | The app is already running; use its window |
| Edge or Brave cannot be read | Current versions usually encrypt cookies for the browser only, and the app does not bypass that: use Firefox or paste `CAUTH`. Chrome is not supported |
| Connecting fails | The launcher window and `data\logs\app.log` say why. `.venv\Scripts\python.exe -m coursera_app.browser_auth` tests browser reading without contacting Coursera |
| "Session expired" | Sign in at coursera.org again, then reconnect. Paused downloads continue |
| Path too long, or storage errors | Choose a shorter download folder in Settings |
| Anything else | See the **Activity** screen and `data\logs\app.log` |

To update: `git pull`, then `start.cmd` (it reinstalls only if the requirements changed). To remove the app, delete
its folder (move your downloads out first).

## Security

- Your Coursera password is never asked for or stored.
- Cookies are kept in memory and are not written to the database or logs. While a course is being read they are
  in a private temporary file, which is deleted afterwards.
- The server listens on `127.0.0.1` only, and its API needs the private link's token.
- Do not share `CAUTH` values, or commit cookie files or downloaded course content.

## Known limitations

- Not yet verified with real Coursera: sign-in, browser cookie reading, the course list and real downloads.
- Quizzes, assignments submission and notebooks listed only as notebook items are not downloaded.
- No choice of video resolution or subtitle language.
- One course downloads at a time.

## Old Streamlit app

Still included until the new app has been proven in use:
`.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1`

## Development

```powershell
.\scripts\setup.ps1     # app and test tools
.\scripts\dev.ps1       # ruff + pytest
```

Tests never contact Coursera. See [Architecture](docs/ARCHITECTURE.md) and [Progress](docs/PROGRESS.md).
