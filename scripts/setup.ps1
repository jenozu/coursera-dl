$ErrorActionPreference = "Stop"

$python = if (Test-Path ".\.venv\Scripts\python.exe") {
    ".\.venv\Scripts\python.exe"
} else {
    "python"
}

& $python -m pip install --upgrade pip

# Install app + development/test dependencies into the selected interpreter.
& $python -m pip install -r requirements-dev.txt


Write-Host ""
Write-Host "Setup complete."
Write-Host "Test: $python -m pytest"
Write-Host "Run:  .\scripts\run.ps1 (or double-click start.cmd)"
