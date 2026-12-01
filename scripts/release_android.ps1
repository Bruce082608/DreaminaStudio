<#
.SYNOPSIS
    构建 Dreamina Studio Android APK（支持版本号参数与正式签名），并可选直接上传发布到后端更新服务。

.EXAMPLE
    # 仅本地打包 Release APK（需先配置 android/keystore.properties）
    .\scripts\release_android.ps1 -VersionCode 2 -VersionName "1.1.0"

.EXAMPLE
    # 打包并直接上传发布到线上服务器
    .\scripts\release_android.ps1 -VersionCode 2 -VersionName "1.1.0" -ReleaseNotes "- 新增应用内检查更新" -Upload -AdminToken "<JWT>"
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 2147483647)]
    [int]$VersionCode,

    [Parameter(Mandatory = $true)]
    [ValidateNotNullOrEmpty()]
    [string]$VersionName,

    [ValidateSet("release", "debug")]
    [string]$BuildType = "release",

    [int]$MinSupportedVersionCode = 0,
    [switch]$ForceUpdate,
    [string]$ReleaseNotes = "",
    [switch]$SkipWebSync,
    [switch]$Upload,
    [string]$ServerUrl = "https://dreaminastudio.xyz",
    [string]$ApiPrefix = "/api",
    [string]$AdminToken = $env:DREAMINA_ADMIN_TOKEN
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$androidDir = Join-Path $repoRoot "android"
$keystoreProps = Join-Path $androidDir "keystore.properties"

if ($BuildType -eq "release" -and -not (Test-Path $keystoreProps)) {
    Write-Warning "未找到 android/keystore.properties，产物将是未签名 Release APK（无法直接安装到真机）。"
    Write-Warning "正式分发请先按 android/README.md 创建签名证书与 keystore.properties，或加 -BuildType debug 测试。"
}

if (-not $env:JAVA_HOME) {
    $studioJbr = "C:\Program Files\Android\Android Studio\jbr"
    if (Test-Path $studioJbr) {
        $env:JAVA_HOME = $studioJbr
    }
}
if (-not $env:ANDROID_HOME) {
    $defaultSdk = Join-Path $env:LOCALAPPDATA "Android\Sdk"
    if (Test-Path $defaultSdk) {
        $env:ANDROID_HOME = $defaultSdk
    }
}

Push-Location $repoRoot
try {
    if (-not $SkipWebSync) {
        Write-Host "==> [1/3] 构建前端并同步到 Android 工程..." -ForegroundColor Cyan
        & npm run android:sync
        if ($LASTEXITCODE -ne 0) { throw "npm run android:sync 执行失败" }
    }

    $gradleTask = if ($BuildType -eq "release") { ":app:assembleRelease" } else { ":app:assembleDebug" }
    Write-Host "==> [2/3] 编译 Android APK ($gradleTask, v$VersionName / Build $VersionCode)..." -ForegroundColor Cyan
    Push-Location $androidDir
    try {
        & .\gradlew.bat $gradleTask "-PAPP_VERSION_CODE=$VersionCode" "-PAPP_VERSION_NAME=$VersionName"
        if ($LASTEXITCODE -ne 0) { throw "Gradle 构建失败" }
    } finally {
        Pop-Location
    }

    $apkDir = Join-Path $androidDir "app\build\outputs\apk\$BuildType"
    $apkFile = Get-ChildItem -Path $apkDir -Filter "*.apk" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $apkFile) {
        throw "未在 $apkDir 找到生成的 APK 文件。"
    }

    $sha256 = (Get-FileHash -Path $apkFile.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    $sizeMb = [Math]::Round($apkFile.Length / 1MB, 2)

    Write-Host ""
    Write-Host "APK 构建完成：" -ForegroundColor Green
    Write-Host "  路径    : $($apkFile.FullName)"
    Write-Host "  版本    : v$VersionName (Build $VersionCode)"
    Write-Host "  大小    : $sizeMb MB ($($apkFile.Length) bytes)"
    Write-Host "  SHA-256 : $sha256"

    if ($Upload) {
        if (-not $AdminToken) {
            throw "启用 -Upload 时请传入 -AdminToken 或设置环境变量 DREAMINA_ADMIN_TOKEN。"
        }
        $baseUrl = $ServerUrl.TrimEnd('/')
        $prefix = $ApiPrefix.TrimEnd('/')
        $endpoint = "$baseUrl$prefix/admin/app-releases/android"
        Write-Host ""
        Write-Host "==> [3/3] 上传并发布到 $endpoint ..." -ForegroundColor Cyan

        $forceStr = if ($ForceUpdate) { "true" } else { "false" }
        $curlArgs = @(
            "--fail-with-body",
            "-sS",
            "-X", "POST",
            "-H", "Authorization: Bearer $AdminToken",
            "-F", "versionCode=$VersionCode",
            "-F", "versionName=$VersionName",
            "-F", "minSupportedVersionCode=$MinSupportedVersionCode",
            "-F", "forceUpdate=$forceStr",
            "-F", "releaseNotes=$ReleaseNotes",
            "-F", "apk=@$($apkFile.FullName);type=application/vnd.android.package-archive",
            $endpoint
        )
        $response = & curl.exe @curlArgs
        if ($LASTEXITCODE -ne 0) {
            throw "上传发布失败：$response"
        }
        Write-Host "发布成功！" -ForegroundColor Green
        Write-Host $response
    }
} finally {
    Pop-Location
}
