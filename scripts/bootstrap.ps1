# Bootstrap a local development environment for Dreamina Studio (Windows).
# Creates backend\.venv, installs pinned backend dependencies and npm packages.
$ErrorActionPreference = 'Stop'

Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error 'python is required (3.10+ recommended to match the Docker image)'
}

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Error 'npm is required (Node 20.19+ recommended)'
}

if (-not (Test-Path backend\.venv)) {
    Write-Host '>> creating backend\.venv'
    python -m venv backend\.venv
}

Write-Host '>> installing backend dependencies'
backend\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
backend\.venv\Scripts\python.exe -m pip install --quiet -r backend\requirements.txt

if (-not (Test-Path node_modules)) {
    Write-Host '>> installing frontend dependencies'
    npm ci
}

Write-Host ''
Write-Host 'Bootstrap complete.'
Write-Host '  Activate the backend venv:  backend\.venv\Scripts\Activate.ps1'
Write-Host '  Run backend tests:           python -m unittest discover -s backend -p "test_*.py" -v'
