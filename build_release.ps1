# OpenLiveHelper / 开源直播助手 —— Windows 便携版打包脚本
#
# 用法（在项目根目录执行）：
#   powershell -ExecutionPolicy Bypass -File .\build_release.ps1
#
# 输出：
#   dist\OpenLiveHelper\                     解压即用的程序目录
#   OpenLiveHelper-Win64-Portable.zip        最终便携包
#
# 说明：脚本会自动创建独立的构建虚拟环境 .venv-build，不会污染你的全局 Python。

[CmdletBinding()]
param(
    [string]$Python = "python",
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$AppName = "OpenLiveHelper"
$ZipName = "$AppName-Win64-Portable.zip"
$VenvDir = Join-Path $root ".venv-build"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "==> 检查 Python" -ForegroundColor Cyan
& $Python --version
if ($LASTEXITCODE -ne 0) {
    throw "没有找到 Python，请先安装 Python 3.10+ 并加入 PATH。"
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "==> 创建构建虚拟环境 .venv-build" -ForegroundColor Cyan
    & $Python -m venv $VenvDir
}

if (-not $SkipInstall) {
    Write-Host "==> 安装依赖与 PyInstaller" -ForegroundColor Cyan
    & $VenvPython -m pip install --upgrade pip
    & $VenvPython -m pip install -r (Join-Path $root "requirements.txt")
    & $VenvPython -m pip install --upgrade pyinstaller
}

Write-Host "==> 清理旧产物" -ForegroundColor Cyan
foreach ($item in @("build", "dist", "$AppName.spec")) {
    $path = Join-Path $root $item
    if (Test-Path $path) { Remove-Item $path -Recurse -Force }
}
$zipPath = Join-Path $root $ZipName
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

Write-Host "==> 调用 PyInstaller 打包（单目录模式，启动更快）" -ForegroundColor Cyan
$pyinstallerArgs = @(
    "--noconfirm",
    "--clean",
    "--onedir",
    "--console",
    "--name", $AppName,
    "--add-data", "ui;ui",
    "--add-data", "music;music",
    "--collect-submodules", "app",
    "--hidden-import", "websockets.asyncio.client",
    "--hidden-import", "comtypes.stream",
    "--exclude-module", "tkinter",
    "--exclude-module", "unittest",
    "--exclude-module", "pydoc",
    "main.py"
)
& $VenvPython -m PyInstaller @pyinstallerArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败。" }

$distDir = Join-Path $root "dist\$AppName"
if (-not (Test-Path $distDir)) { throw "没有找到打包输出目录：$distDir" }

Write-Host "==> 补充说明文档与曲库目录" -ForegroundColor Cyan
Copy-Item (Join-Path $root "README.md") $distDir -Force
Copy-Item (Join-Path $root "LICENSE") $distDir -Force
$docsDir = Join-Path $root "docs"
if (Test-Path $docsDir) { Copy-Item $docsDir $distDir -Recurse -Force }
$musicDir = Join-Path $distDir "music"
if (-not (Test-Path $musicDir)) { New-Item -ItemType Directory -Path $musicDir | Out-Null }
Copy-Item (Join-Path $root "music\PUT-MP3-HERE.txt") $musicDir -Force

# 不要把本机的配置和日志带进发布包
$dataDir = Join-Path $distDir "data"
if (Test-Path $dataDir) { Remove-Item $dataDir -Recurse -Force }

Write-Host "==> 生成便携压缩包 $ZipName" -ForegroundColor Cyan
Compress-Archive -Path $distDir -DestinationPath $zipPath -CompressionLevel Optimal -Force

$sizeMb = [math]::Round((Get-Item $zipPath).Length / 1MB, 1)
Write-Host ""
Write-Host "打包完成！" -ForegroundColor Green
Write-Host "  程序目录：$distDir"
Write-Host "  便携压缩包：$zipPath（$sizeMb MB）"
Write-Host "  解压后双击 $AppName.exe 即可运行，配置保存在 data\config.json。"