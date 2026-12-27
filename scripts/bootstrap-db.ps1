$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $repoRoot "backend/.venv/Scripts/python.exe"
if (-not (Test-Path $python)) {
    throw "Backend dependencies are missing. Run ./scripts/setup.ps1 first."
}

Push-Location (Join-Path $repoRoot "backend")
try {
    & $python -m app.db.bootstrap
    if ($LASTEXITCODE -ne 0) { throw "Database role bootstrap failed." }
    & (Join-Path $repoRoot "backend/.venv/Scripts/alembic.exe") upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Database migration failed." }
} finally {
    Pop-Location
}

Write-Host "Application role and migrations are ready."
