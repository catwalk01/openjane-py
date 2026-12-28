# OpenJane-Py Windows 64bit ビルド（PowerShell）
# 使い方: .\packaging\build.ps1 [-OneFile]
param([switch]$OneFile)

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path ".venv-win")) {
    py -3 -m venv .venv-win
}
& ".venv-win\Scripts\Activate.ps1"
python -m pip install --upgrade pip
python -m pip install "PySide6>=6.6" pyinstaller pillow
python packaging\make_icon.py

if ($OneFile) { $env:ONEFILE = "1" }
python -m PyInstaller --noconfirm --clean packaging\openjane.spec

if ($OneFile) {
    Write-Host "ビルド完了: dist\OpenJane-Py.exe"
} else {
    Write-Host "ビルド完了: dist\OpenJane-Py\OpenJane-Py.exe"
}
Write-Host "ログ・設定は exe 直下の Logs / config に保存されます。"
