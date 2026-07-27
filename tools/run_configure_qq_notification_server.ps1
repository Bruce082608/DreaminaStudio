$ErrorActionPreference = "Stop"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$configurator = Join-Path $PSScriptRoot "configure_qq_notification_server.py"

if (-not (Test-Path -LiteralPath $python)) {
    throw "QQ bot virtual environment was not found: $python"
}

Set-Location (Split-Path $PSScriptRoot -Parent)
& $python $configurator
