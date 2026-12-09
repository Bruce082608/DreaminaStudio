<#
.SYNOPSIS
    构建 Dreamina Studio 原生 Android APK（android-native/，支持单元测试门禁、版本号参数、正式签名校验），并可选直接上传发布到后端更新服务。

.EXAMPLE
    # 运行单元测试并本地打包签名 Release APK（需先配置 android-native/keystore.properties）
    .\scripts\release_android.ps1 -VersionCode 2 -VersionName "2.0.0"

.EXAMPLE
    # 打包并通过 Release Token 直接上传发布到线上服务器
    .\scripts\release_android.ps1 -VersionCode 2 -VersionName "2.0.0" -ReleaseNotes "- 全原生客户端升级" -Upload -ReleaseToken "<TOKEN>"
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
    [switch]$SkipWebSync, # 已废弃的兼容参数（android-native 纯原生工程不再执行前端同步）
    [switch]$SkipTests,
    [switch]$Upload,
    [string]$ServerUrl = "https://dreaminastudio.xyz",
    [string]$ApiPrefix = "/api",
    [string]$ReleaseToken = $env:DREAMINA_RELEASE_UPLOAD_TOKEN,
    [string]$AdminToken = $env:DREAMINA_ADMIN_TOKEN
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$androidDir = Join-Path $repoRoot "android-native"
$keystoreProps = Join-Path $androidDir "keystore.properties"

if ($SkipWebSync) {
    Write-Verbose "-SkipWebSync 已废弃：android-native 为纯原生工程，无需前端同步。"
}

if ($BuildType -eq "release" -and -not (Test-Path $keystoreProps)) {
    Write-Warning "未找到 android-native/keystore.properties，产物将是未签名 Release APK（无法直接安装到真机）。"
    Write-Warning "正式分发请先按 android-native/README.md 配置签名证书与 keystore.properties，或加 -BuildType debug 测试。"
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
    $gradleTask = if ($BuildType -eq "release") { ":app:assembleRelease" } else { ":app:assembleDebug" }
    Push-Location $androidDir
    try {
        if (-not $SkipTests) {
            Write-Host "==> [1/3] 运行 Android 单元测试 (testDebugUnitTest)..." -ForegroundColor Cyan
            & .\gradlew.bat testDebugUnitTest --console=plain
            if ($LASTEXITCODE -ne 0) { throw "Android 单元测试 (testDebugUnitTest) 失败" }
        } else {
            Write-Host "==> [1/3] 已跳过单元测试 (-SkipTests)..." -ForegroundColor Yellow
        }

        Write-Host "==> [2/3] 编译原生 Android APK ($gradleTask, v$VersionName / Build $VersionCode)..." -ForegroundColor Cyan
        & .\gradlew.bat $gradleTask "-PAPP_VERSION_CODE=$VersionCode" "-PAPP_VERSION_NAME=$VersionName" --console=plain
        if ($LASTEXITCODE -ne 0) { throw "Gradle 构建失败" }
    } finally {
        Pop-Location
    }

    $apkDir = Join-Path $androidDir "app\build\outputs\apk\$BuildType"
    $expectedApkPath = Join-Path $apkDir "app-$BuildType.apk"
    if (Test-Path $expectedApkPath) {
        $apkFile = Get-Item -Path $expectedApkPath
    } else {
        $apkFile = Get-ChildItem -Path $apkDir -Filter "*.apk" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    }
    if (-not $apkFile) {
        throw "未在 $apkDir 找到生成的 APK 文件。"
    }

    if ($BuildType -eq "release" -and (Test-Path $keystoreProps)) {
        if (-not $env:ANDROID_HOME) {
            throw "未设置 ANDROID_HOME，无法定位 apksigner.bat 校验 Release APK 签名。"
        }
        $buildToolsRoot = Join-Path $env:ANDROID_HOME "build-tools"
        if (-not (Test-Path $buildToolsRoot)) {
            throw "未找到 Android SDK build-tools 目录：$buildToolsRoot"
        }
        $apksigner = Get-ChildItem -Path $buildToolsRoot -Directory |
            Sort-Object { try { [version]($_.Name -replace '[^0-9.]', '') } catch { [version]"0.0.0" } } -Descending |
            ForEach-Object { Join-Path $_.FullName "apksigner.bat" } |
            Where-Object { Test-Path $_ } |
            Select-Object -First 1 |
            ForEach-Object { Get-Item $_ }

        if (-not $apksigner) {
            throw "未在 $buildToolsRoot 下找到 apksigner.bat，无法校验 Release APK 签名。"
        }

        Write-Host "==> 校验 Release APK 签名 ($($apksigner.FullName))..." -ForegroundColor Cyan
        & $apksigner.FullName verify $apkFile.FullName
        if ($LASTEXITCODE -ne 0) {
            throw "Release APK 签名校验失败（apksigner verify 退出码：$LASTEXITCODE）。"
        }
        Write-Host "  签名校验: PASSED" -ForegroundColor Green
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
        if ($ReleaseToken) {
            $authHeader = "X-Release-Token: $ReleaseToken"
        } elseif ($AdminToken) {
            $authHeader = "Authorization: Bearer $AdminToken"
        } else {
            throw "启用 -Upload 时请传入 -ReleaseToken（或设置环境变量 DREAMINA_RELEASE_UPLOAD_TOKEN），或者传入 -AdminToken（或设置环境变量 DREAMINA_ADMIN_TOKEN）。"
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
            "-H", $authHeader,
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
