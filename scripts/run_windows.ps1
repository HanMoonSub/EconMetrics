param([string]$SpatialBundle = "", [int]$Port = 8012)
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location (Split-Path $PSScriptRoot -Parent)
$Python = Join-Path $PWD ".venv-econmetrics/Scripts/python.exe"
if (-not (Test-Path $Python)) { throw "Run scripts/setup_windows.ps1 first." }
if ($SpatialBundle) {
    $env:ECONMETRICS_SPATIAL_BUNDLE = (Resolve-Path $SpatialBundle).Path
}
& $Python scripts/team_runtime.py check --repair-line-endings --load-model
if ($LASTEXITCODE -ne 0) { throw "Runtime is not ready. Server was not started; see docs/TEAM_SETUP.md." }
Write-Host "Open http://127.0.0.1:$Port/ and keep this terminal open."
& $Python -m uvicorn backend.web:create_web_app --factory --host 127.0.0.1 --port $Port
if ($LASTEXITCODE -ne 0) { throw "Server exited with code $LASTEXITCODE." }
