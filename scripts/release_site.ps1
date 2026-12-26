<#
.SYNOPSIS
把打包好的版本发布到 dreamer3.com，使用本机现有的免密 SSH。

.DESCRIPTION
  .\release_site.ps1                 上传、演练，通过后发布
  .\release_site.ps1 -PrepareOnly    只上传和演练，不改动线上
  .\release_site.ps1 -Rollback       恢复到发布前的版本
发布中途任何一步失败，服务器会自动恢复旧版本。
#>
param(
    [string]$Server = "root@43.129.24.162",
    [string]$SshKey = "",
    [string]$Package = "",
    [switch]$PrepareOnly,
    [switch]$Rollback
)
$ErrorActionPreference = "Stop"

if (-not $Package) {
    $found = @(Get-ChildItem -LiteralPath $PSScriptRoot -Filter "2*.tgz" | Sort-Object LastWriteTime -Descending)
    if ($found.Count -eq 0) { throw "没有找到发布包（.tgz），请把它和本脚本放在同一个文件夹" }
    $Package = $found[0].FullName
}
$release = [IO.Path]::GetFileNameWithoutExtension($Package)
if ($release -notmatch '^\d{8}-[0-9a-f]{8}$') { throw "发布包名称不正确：$release" }
$hash = (Get-FileHash -LiteralPath $Package -Algorithm SHA256).Hash.ToLower()

$options = @("-o", "BatchMode=yes", "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15")
if ($SshKey) { $options += @("-i", $SshKey) }
$folder = "/var/www/dreamina_studio_releases"

function Invoke-Server([string]$Command) {
    & ssh @options $Server $Command
    if ($LASTEXITCODE -ne 0) { throw "服务器返回错误（代码 $LASTEXITCODE），请看上面的提示" }
}

Write-Host "==> 目标 $Server，版本 $release" -ForegroundColor Cyan
if ($Rollback) {
    Invoke-Server "$folder/$release/server.sh rollback"
    Write-Host "已恢复到发布前的版本。" -ForegroundColor Green
    return
}

Write-Host "==> 上传发布包" -ForegroundColor Cyan
Invoke-Server "mkdir -p -m 700 $folder"
& scp @options $Package "${Server}:$folder/$release.tgz"
if ($LASTEXITCODE -ne 0) { throw "上传失败" }
Invoke-Server "cd $folder && echo '$hash  $release.tgz' | sha256sum -c - && test ! -f $release/published-at && rm -rf ./$release && tar -xzf $release.tgz && rm -f $release.tgz"

Write-Host "==> 在服务器上构建并离线演练（不影响线上，约几分钟）" -ForegroundColor Cyan
Invoke-Server "$folder/$release/server.sh prepare"
if ($PrepareOnly) {
    Write-Host "演练通过，线上没有改动。" -ForegroundColor Green
    return
}

Write-Host "==> 发布（网站会短暂显示正在更新）" -ForegroundColor Cyan
Invoke-Server "$folder/$release/server.sh publish"
Write-Host "发布完成：https://dreamer3.com" -ForegroundColor Green
