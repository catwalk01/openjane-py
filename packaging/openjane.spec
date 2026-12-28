# -*- mode: python ; coding: utf-8 -*-
"""OpenJane-Py — Windows 64bit 向け PyInstaller スペック。

使い方（Windows 上で）:
    pyinstaller packaging\\openjane.spec            # onedir（推奨・起動が速い）
    set ONEFILE=1 && pyinstaller packaging\\openjane.spec   # 単一 exe

QtWebEngine は大きいため、単一 exe（onefile）は起動のたびに
数百MBを一時展開して遅い。既定は onedir で、dist\\OpenJane-Py\\
OpenJane-Py.exe が起動ファイルになる。
"""

import os
import runpy
from pathlib import Path

ROOT = Path(SPECPATH).parent
ONEFILE = os.environ.get("ONEFILE") == "1"

# exe ファイルのアイコン。icon.ico は生成物でリポジトリに無い
# ため、無ければここで生成する。生成できないまま無言で
# アイコン無しの exe を作らない（タスクバー／エクスプローラー
# で既定アイコンになってしまう）。
ICON = ROOT / "packaging" / "icon.ico"
if not ICON.exists():
    runpy.run_path(str(ROOT / "packaging" / "make_icon.py"))
if not ICON.exists():
    raise SystemExit("packaging/icon.ico を生成できませんでした")

# 使わない Qt モジュールを除外してサイズを削る
EXCLUDES = [
    "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DRender",
    "PySide6.QtBluetooth", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    # QtWebEngine は QtQuick/Qml/Multimedia に依存するので除外しない
    # QtMultimedia / QtMultimediaWidgets は内部動画プレイヤーで
    # 使うので除外しない（FFmpegメディアプラグインと
    # libavcodec 等は PyInstaller の PySide6 フック
    # hook-PySide6.QtMultimedia が同梱する）
    "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml", "PySide6.QtSensors", "PySide6.QtSerialPort",
    "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
    "tkinter", "unittest", "pydoc",
]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[(str(ROOT / "skins"), "skins"),
           (str(ROOT / "THIRD_PARTY_NOTICES.md"), ".")],
    # 動画プレイヤーは遅延import（無い環境でも起動させるため）
    # なので、フックが確実に走るよう明示する
    # PIL はGIF切り出しで遅延importするため明示する
    hiddenimports=["PySide6.QtMultimedia",
                   "PySide6.QtMultimediaWidgets",
                   "PIL.Image"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe_kwargs = dict(
    name="OpenJane-Py",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX は QtWebEngine を壊し、誤検知も増えるため無効
    console=False,  # GUI アプリ（コンソール窓を出さない）
    icon=str(ICON),
    version=str(ROOT / "packaging" / "version_info.txt"),
)

if ONEFILE:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        runtime_tmpdir=None,
        **exe_kwargs,
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        **exe_kwargs,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name="OpenJane-Py",
    )
