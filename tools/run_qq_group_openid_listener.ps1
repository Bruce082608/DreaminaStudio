$ErrorActionPreference = "Stop"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$listener = Join-Path $PSScriptRoot "qq_group_openid_listener.py"

if (-not (Test-Path -LiteralPath $python)) {
    throw "QQ bot virtual environment was not found: $python"
}

Set-Location (Split-Path $PSScriptRoot -Parent)
& $python $listener --production
