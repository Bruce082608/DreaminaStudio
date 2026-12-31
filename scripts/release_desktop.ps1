<#
.SYNOPSIS
    构建 Dreamina Studio Windows PC 单文件桌面版 (.exe)，并同步静态下载包到 public/downloads/（供 Home 页一键下载），可选上传到线上后端发布服务。

.EXAMPLE
    .\scripts\release_desktop.ps1 -VersionCode 1 -VersionName "1.0.0"

.EXAMPLE
    .\scripts\release_desktop.ps1 -VersionCode 2 -VersionName "1.1.0" -ReleaseNotes "- 优化桌面工作台体验" -Upload -AdminToken "<JWT>"
#>
param(
    [ValidateRange(1, 2147483647)]
    [int]$VersionCode = 2,

    [ValidateNotNullOrEmpty()]
    [string]$VersionName = "1.1.0",

    [int]$MinSupportedVersionCode = 0,
    [switch]$ForceUpdate,
    [string]$ReleaseNotes = "- 新增桌面端自动获取更新（支持秒级热更新与整包自动替换重启）`n- 支持一键放到桌面与开始菜单快捷启动，点击图标自动唤起已有窗口`n- 优化多显示器窗口位置记忆、个人中心设置及默认下载位置管理",
    [switch]$SkipWebBuild,
    [switch]$SkipPublicCopy,
    [switch]$EnableLocalDev,
    [switch]$PlaceOnDesktop,
    [switch]$Upload,
    [string]$ServerUrl = "https://dreamer3.com",
    [string]$ApiPrefix = "/api",
    [string]$AdminToken = $env:DREAMINA_ADMIN_TOKEN,
    [string]$ReleaseToken = $env:DREAMINA_RELEASE_UPLOAD_TOKEN
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$desktopDir = Join-Path $repoRoot "desktop"
$srcDir = Join-Path $desktopDir "src"
$cacheDir = Join-Path $desktopDir ".cache\webview2"
$buildDir = Join-Path $desktopDir "build"
$distOutDir = Join-Path $desktopDir "dist"
$icoPath = Join-Path $desktopDir "assets\dreamina.ico"
$manifestPath = Join-Path $desktopDir "app.manifest"
$cscPath = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

if (-not (Test-Path $cscPath)) {
    throw "未找到 .NET Framework 64 位编译器：$cscPath"
}

New-Item -ItemType Directory -Force -Path $cacheDir, $buildDir, $distOutDir | Out-Null

Push-Location $repoRoot
try {
    # 1. Generate multi-resolution Windows .ico from brand icon
    Write-Host "==> [1/5] 生成 Windows 桌面高分图标 (dreamina.ico)..." -ForegroundColor Cyan
    & python (Join-Path $repoRoot "scripts\generate_desktop_icon.py")
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $icoPath)) {
        throw "生成 desktop/assets/dreamina.ico 失败"
    }

    # 2. Ensure WebView2 SDK assemblies are cached locally
    $coreDll = Join-Path $cacheDir "Microsoft.Web.WebView2.Core.dll"
    $winFormsDll = Join-Path $cacheDir "Microsoft.Web.WebView2.WinForms.dll"
    $loaderDll = Join-Path $cacheDir "WebView2Loader.dll"

    if (-not ((Test-Path $coreDll) -and (Test-Path $winFormsDll) -and (Test-Path $loaderDll))) {
        Write-Host "==> [2/5] 下载并缓存 Microsoft.Web.WebView2 SDK..." -ForegroundColor Cyan
        $nupkgPath = Join-Path $cacheDir "webview2.nupkg"
        $extractDir = Join-Path $cacheDir "pkg"
        if (Test-Path $extractDir) { Remove-Item -Recurse -Force $extractDir }

        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $indexJson = Invoke-RestMethod -Uri "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/index.json" -TimeoutSec 20
        $stableVer = ($indexJson.versions | Where-Object { $_ -notmatch '-' } | Select-Object -Last 1)
        if (-not $stableVer) { throw "无法获取 Microsoft.Web.WebView2 稳定版本号" }
        Write-Host "    使用 Microsoft.Web.WebView2 $stableVer"
        $pkgUrl = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$stableVer/microsoft.web.webview2.$stableVer.nupkg"
        Invoke-WebRequest -Uri $pkgUrl -OutFile $nupkgPath -UseBasicParsing -TimeoutSec 60

        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::ExtractToDirectory($nupkgPath, $extractDir)

        $coreFound = Get-ChildItem -Path $extractDir -Recurse -Filter "Microsoft.Web.WebView2.Core.dll" | Where-Object { $_.FullName -match 'net462|net45' } | Select-Object -First 1
        $wfFound = Get-ChildItem -Path $extractDir -Recurse -Filter "Microsoft.Web.WebView2.WinForms.dll" | Where-Object { $_.FullName -match 'net462|net45' } | Select-Object -First 1
        $loaderFound = Get-ChildItem -Path $extractDir -Recurse -Filter "WebView2Loader.dll" | Where-Object { $_.FullName -match 'win-x64' } | Select-Object -First 1

        if (-not $coreFound -or -not $wfFound -or -not $loaderFound) {
            throw "WebView2 NuGet 包缺少 net462/win-x64 所需 DLL"
        }
        Copy-Item -Force $coreFound.FullName $coreDll
        Copy-Item -Force $wfFound.FullName $winFormsDll
        Copy-Item -Force $loaderFound.FullName $loaderDll
        Remove-Item -Recurse -Force $extractDir, $nupkgPath
    } else {
        Write-Host "==> [2/5] 已命中本地 WebView2 SDK 缓存" -ForegroundColor Cyan
    }

    # 3. Build frontend web bundle
    if (-not $SkipWebBuild) {
        Write-Host "==> [3/5] 构建最新前端资源 (npm run build)..." -ForegroundColor Cyan
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build 失败" }
    } else {
        Write-Host "==> [3/5] 跳过前端重新构建，复用现有 dist/" -ForegroundColor Yellow
    }

    $distDir = Join-Path $repoRoot "dist"
    if (-not (Test-Path (Join-Path $distDir "index.html"))) {
        throw "未找到 dist/index.html，请先构建前端。"
    }

    # 4. Pack dist/ into desktop/build/web-dist.zip (excluding downloads/* and large landing wallpaper mp4)
    Write-Host "==> [4/5] 打包嵌入式前端资源包 (web-dist.zip)..." -ForegroundColor Cyan
    $webZipPath = Join-Path $buildDir "web-dist.zip"
    if (Test-Path $webZipPath) { Remove-Item -Force $webZipPath }

    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::Open($webZipPath, [System.IO.Compression.ZipArchiveMode]::Create)
    $packedCount = 0
    try {
        $distFull = (Resolve-Path $distDir).Path
        $files = Get-ChildItem -Path $distFull -Recurse -File
        foreach ($f in $files) {
            $rel = $f.FullName.Substring($distFull.Length).TrimStart('\', '/').Replace('\', '/')
            if ($rel -match '^downloads/' -or $rel -match '\.map$' -or $rel -match '^assets/auth-wallpaper-[A-Za-z0-9_-]+\.mp4$') {
                continue
            }
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $zip,
                $f.FullName,
                $rel,
                [System.IO.Compression.CompressionLevel]::Optimal
            ) | Out-Null
            $packedCount++
        }
    } finally {
        $zip.Dispose()
    }
    $zipMb = [Math]::Round((Get-Item $webZipPath).Length / 1MB, 2)
    Write-Host "    已打包 $packedCount 个前端文件 ($zipMb MB)"

    # Generate BuildVersion.cs with Windows file metadata
    $asmParts = ($VersionName -replace '[^0-9.]', '').Split('.') | Where-Object { $_ -ne '' }
    $vMaj = if ($asmParts.Count -ge 1) { [int]$asmParts[0] } else { 1 }
    $vMin = if ($asmParts.Count -ge 2) { [int]$asmParts[1] } else { 0 }
    $vPat = if ($asmParts.Count -ge 3) { [int]$asmParts[2] } else { 0 }
    $asmVer = "$vMaj.$vMin.$vPat.$VersionCode"
    $safeVerEscaped = $VersionName.Replace('"', '\"')
    $isCi = ($env:GITHUB_ACTIONS -eq 'true') -or ($env:CI -eq 'true')
    $embedLocalWorkspace = (-not $isCi) -and (-not $Upload) -and ($EnableLocalDev -or $SkipPublicCopy)
    $localWorkspaceEscaped = if ($embedLocalWorkspace) { $repoRoot.Replace('\', '\\').Replace('"', '\"') } else { "" }

    $buildVerCs = Join-Path $buildDir "BuildVersion.cs"
    @"
using System.Reflection;

[assembly: AssemblyTitle("Dreamina Studio Desktop")]
[assembly: AssemblyDescription("Dreamina Studio AI 视听创作桌面工作台")]
[assembly: AssemblyCompany("Dreamina Studio")]
[assembly: AssemblyProduct("Dreamina Studio")]
[assembly: AssemblyCopyright("Copyright (c) Dreamina Studio")]
[assembly: AssemblyVersion("$asmVer")]
[assembly: AssemblyFileVersion("$asmVer")]

namespace DreaminaStudio.Desktop
{
    internal static class BuildVersion
    {
        public const string VersionName = "$safeVerEscaped";
        public const int VersionCode = $VersionCode;
        public const string LocalWorkspaceRoot = "$localWorkspaceEscaped";
    }
}
"@ | Set-Content -Path $buildVerCs -Encoding UTF8

    # 5. Compile single-file native Windows x64 GUI .exe
    $safeVerToken = ($VersionName -replace '[^A-Za-z0-9._-]+', '-').Trim('.-')
    if (-not $safeVerToken) { $safeVerToken = "1.0.0" }
    $exeName = "DreaminaStudio-v$safeVerToken-win-x64.exe"
    $exePath = Join-Path $distOutDir $exeName
    if (Test-Path $exePath) { Remove-Item -Force $exePath }

    Write-Host "==> [5/5] 编译单文件 Windows PC 桌面程序 ($exeName)..." -ForegroundColor Cyan
    $cscArgs = @(
        "/nologo",
        "/utf8output",
        "/target:winexe",
        "/platform:x64",
        "/optimize+",
        "/out:$exePath",
        "/win32icon:$icoPath",
        "/win32manifest:$manifestPath",
        "/reference:System.dll",
        "/reference:System.Core.dll",
        "/reference:System.Drawing.dll",
        "/reference:System.Windows.Forms.dll",
        "/reference:System.Net.Http.dll",
        "/reference:System.IO.Compression.dll",
        "/reference:System.IO.Compression.FileSystem.dll",
        "/reference:System.Web.Extensions.dll",
        "/reference:$coreDll",
        "/reference:$winFormsDll",
        "/resource:$webZipPath,web-dist.zip",
        "/resource:$coreDll,Microsoft.Web.WebView2.Core.dll",
        "/resource:$winFormsDll,Microsoft.Web.WebView2.WinForms.dll",
        "/resource:$loaderDll,WebView2Loader.dll",
        "/resource:$icoPath,dreamina.ico",
        (Join-Path $srcDir "Program.cs"),
        (Join-Path $srcDir "ServerConfigStore.cs"),
        (Join-Path $srcDir "DesktopOtaManager.cs"),
        (Join-Path $srcDir "DesktopUpdateManager.cs"),
        (Join-Path $srcDir "DesktopShortcutManager.cs"),
        (Join-Path $srcDir "LocalDevUpdater.cs"),
        (Join-Path $srcDir "LocalProxyServer.cs"),
        (Join-Path $srcDir "MediaDownload.cs"),
        (Join-Path $srcDir "MainWindow.cs"),
        $buildVerCs
    )

    & $cscPath @cscArgs
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $exePath)) {
        throw "csc.exe 编译失败 (exit $LASTEXITCODE)"
    }

    $exeInfo = Get-Item $exePath
    $sha256 = (Get-FileHash -Path $exePath -Algorithm SHA256).Hash.ToLowerInvariant()
    $sizeMb = [Math]::Round($exeInfo.Length / 1MB, 2)
    $nowUnix = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()

    # Copy to public/downloads/ so Home page immediately offers working direct download even without manual admin upload
    if (-not $SkipPublicCopy) {
        $publicDownloads = Join-Path $repoRoot "public\downloads"
        New-Item -ItemType Directory -Force -Path $publicDownloads | Out-Null
        Get-ChildItem -Path $publicDownloads -Filter "DreaminaStudio-*.exe" -ErrorAction SilentlyContinue | Remove-Item -Force
        Copy-Item -Force $exePath (Join-Path $publicDownloads $exeName)

        $manifestObj = [ordered]@{
            versionCode  = $VersionCode
            versionName  = $VersionName
            fileName     = $exeName
            fileSize     = $exeInfo.Length
            sha256       = $sha256
            releaseNotes = $ReleaseNotes
            downloadUrl  = "/downloads/$exeName"
            platform     = "windows"
            arch         = "x64"
            publishedAt  = $nowUnix
        }
        $manifestJsonPath = Join-Path $publicDownloads "desktop-manifest.json"
        $manifestObj | ConvertTo-Json -Depth 4 | Set-Content -Path $manifestJsonPath -Encoding UTF8

        # Also sync into existing dist/downloads if dist exists so preview/deploy is immediately updated
        $distDownloads = Join-Path $distDir "downloads"
        New-Item -ItemType Directory -Force -Path $distDownloads | Out-Null
        Get-ChildItem -Path $distDownloads -Filter "DreaminaStudio-*.exe" -ErrorAction SilentlyContinue | Remove-Item -Force
        Copy-Item -Force $exePath (Join-Path $distDownloads $exeName)
        Copy-Item -Force $manifestJsonPath (Join-Path $distDownloads "desktop-manifest.json")
    }

    Write-Host ""
    Write-Host "Windows PC 桌面端 .exe 构建完成：" -ForegroundColor Green
    Write-Host "  程序路径 : $exePath"
    Write-Host "  版本信息 : v$VersionName (Build $VersionCode)"
    Write-Host "  文件大小 : $sizeMb MB ($($exeInfo.Length) bytes)"
    Write-Host "  SHA-256  : $sha256"

    if ($PlaceOnDesktop) {
        Write-Host ""
        Write-Host "==> 安装到本地程序目录并创建桌面快捷方式..." -ForegroundColor Cyan
        $installProc = Start-Process -FilePath $exePath -ArgumentList "--install-shortcut-silent" -Wait -PassThru -NoNewWindow
        if ($installProc.ExitCode -ne 0) {
            throw "创建桌面快捷方式失败 (exit $($installProc.ExitCode))"
        }
        $canonicalExe = Join-Path $env:LOCALAPPDATA "DreaminaStudio\DreaminaStudio.exe"
        $desktopLnk = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) "Dreamina Studio.lnk"
        $startMenuLnk = Join-Path ([Environment]::GetFolderPath('Programs')) "Dreamina Studio.lnk"
        Write-Host "已放置到桌面与开始菜单：" -ForegroundColor Green
        Write-Host "  安装位置 : $canonicalExe"
        Write-Host "  桌面图标 : $desktopLnk"
        Write-Host "  开始菜单 : $startMenuLnk"
    }

    if ($Upload) {
        $baseUrl = $ServerUrl.TrimEnd('/')
        $prefix = $ApiPrefix.TrimEnd('/')
        $endpoint = "$baseUrl$prefix/admin/app-releases/desktop"
        Write-Host ""
        Write-Host "==> 上传并发布桌面版到 $endpoint ..." -ForegroundColor Cyan

        $authHeader = $null
        if ($ReleaseToken) {
            $authHeader = "X-Release-Token: $ReleaseToken"
        } elseif ($AdminToken) {
            $authHeader = "Authorization: Bearer $AdminToken"
        } else {
            throw "启用 -Upload 时请传入 -AdminToken / -ReleaseToken 或设置环境变量。"
        }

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
            "-F", "exe=@$exePath;type=application/vnd.microsoft.portable-executable",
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
