@echo off
rem OpenJane-Py Windows 64bit ビルド（ダブルクリックで実行可）
rem 前提: Python 3.11+ (64bit) がインストール済みで py ランチャーが使えること
setlocal
cd /d %~dp0\..

if not exist .venv-win (
    py -3 -m venv .venv-win || goto :error
)
call .venv-win\Scripts\activate.bat
python -m pip install --upgrade pip || goto :error
python -m pip install "PySide6>=6.6" pyinstaller pillow || goto :error
python packaging\make_icon.py || goto :error

rem 既定は onedir。単一 exe にしたい場合は次行の rem を外す
rem set ONEFILE=1
python -m PyInstaller --noconfirm --clean packaging\openjane.spec || goto :error

echo.
echo ビルド完了: dist\OpenJane-Py\OpenJane-Py.exe
echo ログ・設定は exe 直下の Logs / config に保存されます。
pause
exit /b 0

:error
echo ビルドに失敗しました。
pause
exit /b 1
