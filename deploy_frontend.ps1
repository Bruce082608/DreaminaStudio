# Dreamina Studio - one-command frontend deployment
# Usage:
#   .\deploy_frontend.ps1 -ServerIp 203.0.113.10 -SshUser root
#   .\deploy_frontend.ps1 -SshKey C:\path\to\key.pem   (with DREAMINA_SERVER_IP set)

[CmdletBinding()]
param(
    [string]$ServerIp = $env:DREAMINA_SERVER_IP,
    [string]$SshUser = "root",
    [string]$RemoteDir = "/var/www/dreamina_studio",
    [string]$ReleaseDir = "/var/www/dreamina_studio_releases",
    [string]$NginxConfDir = "/etc/nginx/conf.d",
    [string]$NginxConfFile = "dreamina_studio_tls.conf",
    [string]$RemoteNginxConfFile = "dreamina_studio.conf",
    [string]$SshKey = "",
    [string]$SiteUrl = "https://dreaminastudio.xyz",
    [string]$ReleaseToken = $env:DREAMINA_RELEASE_UPLOAD_TOKEN,
    [string]$OtaNotes = "",
    [switch]$PublishOta,
    [switch]$ForceOtaReload,
    [switch]$SkipNginxConfig,
    [switch]$KeepArchive
)

$ErrorActionPreference = "Stop"
if (-not $ServerIp -or -not $ServerIp.Trim()) {
    throw "ServerIp is required. Pass -ServerIp <host> or set `$env:DREAMINA_SERVER_IP."
}
$ServerIp = $ServerIp.Trim()
$repoRoot = $PSScriptRoot
$timestamp = Get-Date -Format "yyyyMMddHHmmss"
$archiveName = "dreamina_studio_frontend_$timestamp.tgz"
$archivePath = Join-Path $repoRoot $archiveName
$remoteArchive = "/tmp/$archiveName"
$remoteTarget = "$SshUser@$ServerIp"

function Write-Step {
    param([string]$Message)
    Write-Host ""
    Write-Host "==> $Message" -ForegroundColor Cyan
}

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments
    )

    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FilePath failed with exit code $LASTEXITCODE"
    }
}

function ConvertTo-UnixScript {
    param([Parameter(Mandatory = $true)][string]$Script)
    return $Script.Replace("`r`n", "`n")
}

$sshOptions = @(
    "-o", "StrictHostKeyChecking=accept-new",
    "-o", "ConnectTimeout=15"
)

if ($SshKey.Trim()) {
    $sshOptions += @("-i", $SshKey)
}

try {
    Push-Location $repoRoot

    Write-Host "=========================================" -ForegroundColor Cyan
    Write-Host "Dreamina Studio frontend deploy" -ForegroundColor Cyan
    Write-Host "Target: ${remoteTarget}:$RemoteDir" -ForegroundColor Cyan
    Write-Host "=========================================" -ForegroundColor Cyan

    Write-Step "Building frontend"
    Invoke-Native npm run build

    if (!(Test-Path (Join-Path $repoRoot "dist\index.html"))) {
        throw "Build output dist\index.html was not found."
    }

    Write-Step "Packaging dist"
    if (Test-Path $archivePath) {
        Remove-Item -LiteralPath $archivePath -Force
    }
    Invoke-Native tar -C "dist" -czf $archivePath "."

    Write-Step "Preparing remote release directory"
    $prepareRemote = @"
set -e
mkdir -p '$RemoteDir' '$ReleaseDir'
if [ -d '$RemoteDir' ] && [ "`$(find '$RemoteDir' -mindepth 1 -maxdepth 1 2>/dev/null | head -n 1)" ]; then
  cp -a '$RemoteDir' '$ReleaseDir/dreamina_studio_$timestamp'
fi
"@
    Invoke-Native ssh @sshOptions $remoteTarget (ConvertTo-UnixScript $prepareRemote)

    Write-Step "Uploading frontend archive"
    Invoke-Native scp @sshOptions $archivePath "${remoteTarget}:$remoteArchive"

    Write-Step "Publishing frontend on server"
    $publishRemote = @"
set -e
rm -rf '$RemoteDir'/*
tar -xzf '$remoteArchive' -C '$RemoteDir'
chown -R root:root '$RemoteDir'
find '$RemoteDir' -type d -exec chmod 755 {} \;
find '$RemoteDir' -type f -exec chmod 644 {} \;
rm -f '$remoteArchive'
"@
    Invoke-Native ssh @sshOptions $remoteTarget (ConvertTo-UnixScript $publishRemote)

    if (!$SkipNginxConfig) {
        $localNginxConf = Join-Path $repoRoot $NginxConfFile
        if (!(Test-Path $localNginxConf)) {
            throw "Nginx config file was not found: $localNginxConf"
        }

        Write-Step "Uploading Nginx config"
        Invoke-Native scp @sshOptions $localNginxConf "${remoteTarget}:$NginxConfDir/$RemoteNginxConfFile"
    }

    Write-Step "Testing and reloading Nginx"
    Invoke-Native ssh @sshOptions $remoteTarget "nginx -t && systemctl reload nginx"

    Write-Step "Verifying deployed site"
    $siteUrl = "$($SiteUrl.TrimEnd('/'))/"
    $apiUrl = "$($SiteUrl.TrimEnd('/'))/api/health"
    $siteResponse = Invoke-WebRequest -Uri $siteUrl -UseBasicParsing -TimeoutSec 20
    if ($siteResponse.StatusCode -ne 200) {
        throw "Site verification failed with HTTP $($siteResponse.StatusCode)."
    }

    Write-Host "Frontend OK: $siteUrl ($($siteResponse.Headers.'Content-Type'))" -ForegroundColor Green

    try {
        $apiResponse = Invoke-RestMethod -Uri $apiUrl -TimeoutSec 20
        Write-Host "API OK: $apiUrl ($($apiResponse.status))" -ForegroundColor Green
    } catch {
        Write-Host "API check skipped/failed: $($_.Exception.Message)" -ForegroundColor Yellow
    }

    if ($PublishOta) {
        if (-not $ReleaseToken -or -not $ReleaseToken.Trim()) {
            throw "PublishOta requires -ReleaseToken or `$env:DREAMINA_RELEASE_UPLOAD_TOKEN."
        }
        Write-Step "Publishing Android OTA hot-update from live web dist"
        $otaUrl = "$($SiteUrl.TrimEnd('/'))/api/admin/app-releases/android/ota/publish-live"
        $otaBody = @{
            releaseNotes = $OtaNotes
            forceReload = [bool]$ForceOtaReload
            minNativeVersionCode = 2
        } | ConvertTo-Json -Compress
        $otaRes = Invoke-RestMethod -Uri $otaUrl -Method Post -Headers @{ "X-Release-Token" = $ReleaseToken.Trim() } -ContentType "application/json; charset=utf-8" -Body $otaBody -TimeoutSec 60
        $otaVer = $otaRes.otaCurrent.bundleVersion
        Write-Host "Android OTA published: #$otaVer ($($otaRes.otaCurrent.fileSize) bytes)" -ForegroundColor Green
    }

    Write-Host ""
    Write-Host "Deployment completed successfully." -ForegroundColor Green
} finally {
    Pop-Location

    if (!$KeepArchive -and (Test-Path $archivePath)) {
        Remove-Item -LiteralPath $archivePath -Force
    }
}
