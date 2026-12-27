$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot

foreach ($command in @("node", "npm")) {
    if (-not (Get-Command $command -ErrorAction SilentlyContinue)) {
        throw "Required command '$command' was not found. Install uv and Node.js 22+, then run this script again."
    }
}

$uv = Get-Command uv -ErrorAction SilentlyContinue
if ($uv) {
    $uvCommand = $uv.Source
} else {
    $uvScripts = python -c "import sysconfig; print(sysconfig.get_path('scripts', 'nt_user'))"
    $uvCommand = Join-Path $uvScripts "uv.exe"
    if (-not (Test-Path $uvCommand)) {
        throw "uv was not found. Install it with 'python -m pip install --user uv', then run this script again."
    }
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env with local development defaults."
}

$dockerReady = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
    docker compose --env-file .env up -d postgres redis pgadmin
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Docker Compose could not start PostgreSQL, Redis, and pgAdmin. Application packages will still be installed."
    } else {
        $dockerReady = $true
    }
} else {
    Write-Warning "Docker is unavailable. Application packages will still be installed; PostgreSQL, Redis, and pgAdmin remain unstarted."
}

& $uvCommand sync --project backend --extra dev
if ($LASTEXITCODE -ne 0) { throw "Backend dependency installation failed." }

Push-Location (Join-Path $repoRoot "apps/web")
try {
    npm install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "Frontend dependency installation failed." }
} finally {
    Pop-Location
}

if ($dockerReady) {
    & (Join-Path $repoRoot "scripts/bootstrap-db.ps1")
}

Write-Host "Setup complete. Start the API and web app in separate terminals; see Readme.md."
