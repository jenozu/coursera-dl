# Starts the app from the repo root (127.0.0.1 only) with the environment made by setup.ps1.
# Most people can double-click start.cmd instead, which also installs what is missing.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
$python = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }

Write-Host "Starting Coursera Downloader ..."
& $python run.py @args
exit $LASTEXITCODE
