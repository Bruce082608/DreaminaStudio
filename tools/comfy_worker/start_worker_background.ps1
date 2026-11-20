# Runs the worker with no window and restarts it if it exits.
# Used by the "DreaminaComfyWorker" logon task; run_comfy_worker.ps1 stays the foreground option.
# Each run writes logs\worker-<timestamp>.err.log (the worker logs to stderr); the newest 20 are kept.
$ErrorActionPreference = "Stop"

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$python = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { (Get-Command python).Source }
$worker = Join-Path $PSScriptRoot "comfy_worker.py"
$config = Join-Path $PSScriptRoot "worker_config.json"
$logDir = Join-Path $PSScriptRoot "logs"

if (-not (Test-Path -LiteralPath $config)) {
    throw "Missing $config. Copy worker_config.example.json to worker_config.json and fill it in."
}
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

while ($true) {
    Get-ChildItem -LiteralPath $logDir -Filter "worker-*.log" |
        Sort-Object LastWriteTime -Descending | Select-Object -Skip 40 |
        Remove-Item -Force -ErrorAction SilentlyContinue

    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $process = Start-Process -FilePath $python `
        -ArgumentList @("-u", "`"$worker`"", "--config", "`"$config`"") `
        -WorkingDirectory $PSScriptRoot -NoNewWindow -PassThru -Wait `
        -RedirectStandardError (Join-Path $logDir "worker-$stamp.err.log") `
        -RedirectStandardOutput (Join-Path $logDir "worker-$stamp.out.log")
    Add-Content -LiteralPath (Join-Path $logDir "worker-$stamp.err.log") `
        -Value "$(Get-Date -Format s) worker exited with code $($process.ExitCode); restarting in 30s"
    Start-Sleep -Seconds 30
}
