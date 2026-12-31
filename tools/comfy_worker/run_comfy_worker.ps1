$ErrorActionPreference = "Stop"

# Uses tools\comfy_worker\.venv when present, otherwise the python on PATH.
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$python = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { "python" }
$worker = Join-Path $PSScriptRoot "comfy_worker.py"
$config = Join-Path $PSScriptRoot "worker_config.json"

if (-not (Test-Path -LiteralPath $config)) {
    throw "Missing $config. Copy worker_config.example.json to worker_config.json and fill it in."
}

Set-Location $PSScriptRoot
& $python $worker --config $config
