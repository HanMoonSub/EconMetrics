param(
    [string]$PythonExe = ""
)
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Check-Exit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)." }
}

& git lfs version
Check-Exit "Git LFS is required: https://git-lfs.com/"
& git lfs install --local --skip-repo
Check-Exit "Git LFS setup"
& git config core.hooksPath .githooks
Check-Exit "Repository hook setup"
& git lfs pull
Check-Exit "Versioned model/data download"

if ($PythonExe) {
    $Version = & $PythonExe -c "import platform; print(platform.python_version())"
} else {
    $Version = & py -3.13 -c "import platform; print(platform.python_version())"
}
Check-Exit "Python selection"
if ($Version.Trim() -ne "3.13.6") {
    throw "This pinned model requires Python 3.13.6, not $Version. Install the 64-bit installer from https://www.python.org/downloads/release/python-3136/ and pass -PythonExe with its python.exe path."
}

$VenvPython = Join-Path $PWD ".venv-econmetrics/Scripts/python.exe"
if (-not (Test-Path $VenvPython)) {
    if ($PythonExe) { & $PythonExe -m venv .venv-econmetrics }
    else { & py -3.13 -m venv .venv-econmetrics }
    Check-Exit "Virtual environment creation"
}
$VenvVersion = & $VenvPython -c "import platform; print(platform.python_version())"
Check-Exit "Virtual environment check"
if ($VenvVersion.Trim() -ne "3.13.6") { throw "Existing .venv-econmetrics uses another Python. Preserve or rename it before continuing." }
& $VenvPython -m pip install -r backend/requirements.txt
Check-Exit "Backend installation"
& npm --prefix frontend ci
Check-Exit "Frontend installation"
& npm --prefix frontend run build
Check-Exit "Frontend build"
& $VenvPython scripts/team_runtime.py check --repair-line-endings --load-model
Check-Exit "Runtime preflight (follow the missing-file instructions above)"
Write-Host "Ready. Run: powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run_windows.ps1"
