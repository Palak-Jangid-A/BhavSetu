# Start BhavSetu on http://localhost:8000.
# Creates the virtual environment the first time, and installs (or repairs) the packages whenever any are missing.
$ErrorActionPreference = "Continue"
Set-Location (Join-Path $PSScriptRoot "backend")
$py = ".\.venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "Creating virtual environment..."
    python -m venv .venv
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $py)) {
        Write-Host "Could not create the virtual environment. Check that Python 3.10 or newer is installed and on PATH." -ForegroundColor Red
        exit 1
    }
}

# Are the packages there? (Checked without importing, so nothing scary is printed.)
& $py -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ['fastapi', 'uvicorn', 'pydantic', 'httpx', 'multipart']) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing packages into backend\.venv (the first time takes a minute or two)..."
    & $py -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt pytest
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Package install failed. Scroll up to the first red error line." -ForegroundColor Red
        exit 1
    }
}

$port = if ($env:PORT) { $env:PORT } else { "8000" }
Write-Host "BhavSetu is starting. Open http://localhost:$port" -ForegroundColor Green
Start-Process "http://localhost:$port"
& $py -m uvicorn bhavsetu.agent.app:app --host 127.0.0.1 --port $port
