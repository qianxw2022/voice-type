# -*- coding: utf-8 -*-
# voice_type 电脑端一键打包：干净 venv -> PyInstaller -> Inno Setup
# 用法：
#   .\build.ps1                          # 干净 venv 构建（推荐，产物最小）
#   .\build.ps1 -UseCurrentEnv           # 用当前 Python 环境（快，可能打入无关依赖）
#   .\build.ps1 -AppVersion 1.0.0        # 指定版本号
#   .\build.ps1 -ModelsBaseUrl https://your.host/models   # 指定模型服务器地址
#
# 轻量安装包：只装程序（约 46MB），大模型首次使用时按配置从 ModelsBaseUrl 下载。
# 模型包用 gen_models_dist.py 生成（models_dist/ 目录，含 manifest）。
#
# 前置：Inno Setup 6（https://jrsoftware.org/isinfo.php，ISCC.exe 在 PATH 或默认路径）
param([switch]$UseCurrentEnv, [switch]$Light, [string]$AppVersion = "", [string]$ModelsBaseUrl = "")

# 版本号规范 §9.7（2026-12-25 强制）：v<首次发布日期yymmdd>.<累计修改次数>(<构建时间>)
# 首次发布日期 261001 固定不变；次数记录在 build_count.txt（本目录，vt 无"源文件"目录故放根），每次构建 +1（未指定 -AppVersion 时生效）
if (-not $AppVersion) {
    $firstDate = "261001"
    $ccPath = Join-Path $PSScriptRoot "build_count.txt"
    $count = 0
    if (Test-Path $ccPath) { $count = [int]((Get-Content $ccPath -Raw).Trim()) }
    $count++
    Set-Content -Path $ccPath -Value $count -Encoding ASCII -NoNewline
    $AppVersion = "v$firstDate.$count(" + (Get-Date -Format 'yyyyMMdd_HHmm') + ")"
}

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = "1"   # 防 GBK 乱码

$venv = ".venv-build"
$venvPy = Join-Path $venv "Scripts\python.exe"

if (-not $UseCurrentEnv) {
    if (-not (Test-Path $venvPy)) {
        Write-Host "== 首次创建 venv：$venv =="
        python -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw "创建 venv 失败" }
    }
    Write-Host "== 安装依赖（干净环境）=="
    & $venvPy -m pip install --upgrade pip
    & $venvPy -m pip install -r requirements.txt pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "pip install 失败" }
    $pyi = Join-Path $venv "Scripts\pyinstaller.exe"
} else {
    Write-Host "== 使用当前 Python 环境 =="
    $pyi = "pyinstaller"
}

Write-Host "== 写入程序版本号 $AppVersion =="
$verPy = "vt\version.py"
Set-Content -Path $verPy -Value ("# -*- coding: utf-8 -*-`n""voice_type 电脑端版本号（由 build.ps1 -AppVersion 生成，2026-11-09 起）。""`nAPP_VERSION = `"$AppVersion`"") -Encoding UTF8 -NoNewline

Write-Host "== PyInstaller 打包 =="
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
# PyInstaller 日志走 stderr，在 $ErrorActionPreference=Stop 下会被当成错误，需临时放宽
$savedEA = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $pyi vt.spec --clean --noconfirm 2>&1 | Out-Null
$pyiCode = $LASTEXITCODE
$ErrorActionPreference = $savedEA
if ($pyiCode -ne 0) { throw "PyInstaller 失败" }
Write-Host "== dist\voice_type 产物 =="

# 轻量安装包：把模型服务器地址写进程序目录（models_url.txt），
# 首次启动据此下载大模型。可用 -ModelsBaseUrl https://... 指定。
if ($ModelsBaseUrl) {
    Write-Host "== 写入模型服务器地址：$ModelsBaseUrl =="
    Set-Content -Path "dist\voice_type\models_url.txt" -Value $ModelsBaseUrl -Encoding UTF8 -NoNewline
}
if ($Light -and -not $ModelsBaseUrl) {
    Write-Host "!! -Light 未指定 -ModelsBaseUrl：首次启动会提示配置模型服务器地址" -ForegroundColor Yellow
}

# 图标生成（若资源文件缺失）
if (-not (Test-Path "资源文件\app_ico.ico")) {
    Write-Host "== 生成图标 =="
    python gen_icon.py
}


$iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" }
Remove-Item -Recurse -Force installer\output -ErrorAction SilentlyContinue
# ISCC 日志同样走 stderr，临时放宽
$savedEA2 = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
$isccArgs = @("/DAppVersion=$AppVersion")
if ($Light) { $isccArgs += "/DLIGHT" }
& $iscc $isccArgs installer\setup.iss 2>&1 | Out-Null
$isccCode = $LASTEXITCODE
$ErrorActionPreference = $savedEA2
if ($isccCode -ne 0) { throw "Inno Setup 失败" }

Write-Host "== 完成 =="
Get-ChildItem installer\output | Select-Object Name, @{n='MB';e={[math]::Round($_.Length/1MB,1)}}
