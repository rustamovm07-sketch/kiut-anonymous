# First-time setup on Windows. Run from the project folder:
#   powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Test-Path ".venv")) {
    Write-Host "Creating virtual environment..."
    py -3 -m venv .venv
}

Write-Host "Installing dependencies..."
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env - open it and set BOT_TOKEN and ADMIN_IDS." -ForegroundColor Yellow
}

Write-Host "Applying database migrations..."
.\.venv\Scripts\python.exe -m alembic upgrade head

Write-Host "Running tests..."
.\.venv\Scripts\python.exe -m pytest -q

Write-Host "Done. Start the bot with: .\.venv\Scripts\python.exe run.py" -ForegroundColor Green
