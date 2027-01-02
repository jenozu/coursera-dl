@echo off
rem Coursera Downloader launcher. Double-click it.
rem The first run creates a private Python environment in .venv and installs the app into it.
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

if exist "%PY%" goto check_version
echo Setting up for first use...
py -3.12 -m venv .venv >nul 2>&1
if exist "%PY%" goto check_version
py -3.11 -m venv .venv >nul 2>&1
if exist "%PY%" goto check_version
python -m venv .venv >nul 2>&1
if exist "%PY%" goto check_version
echo.
echo Python 3.12 or 3.11 was not found. Install it from https://www.python.org/downloads/
echo and then run this file again.
goto failed

:check_version
"%PY%" -c "import sys; sys.exit(0 if sys.version_info[:2] in ((3, 11), (3, 12)) else 1)"
if not errorlevel 1 goto check_packages
echo.
echo The .venv folder was not made with Python 3.11 or 3.12, or no longer works.
echo Delete the .venv folder and run this file again.
goto failed

:check_packages
rem Install only when requirements.txt differs from what was installed last.
fc /b requirements.txt .venv\requirements.installed >nul 2>&1
if not errorlevel 1 goto run
echo Installing what the app needs. This needs the internet and can take a few minutes...
"%PY%" -m pip install --quiet --disable-pip-version-check "setuptools>=84.1.0" -r requirements.txt
if errorlevel 1 (
    echo.
    echo Installation failed. Check your internet connection and run this file again.
    goto failed
)
copy /y requirements.txt .venv\requirements.installed >nul

:run
"%PY%" run.py %*
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
pause
exit /b 1
