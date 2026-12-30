# -*- mode: python ; coding: utf-8 -*-
"""OpenJane-Py — Windows 64bit 向け PyInstaller スペック。

使い方（Windows 上で）:
    pyinstaller packaging\\openjane.spec            # onedir（推奨・起動が速い）
    set ONEFILE=1 && pyinstaller packaging\\openjane.spec   # 単一 exe

単一 exe（onefile）は起動のたびに一時展開して遅いため、既定は
onedir で、dist\\OpenJane-Py\\OpenJane-Py.exe が起動ファイルになる。

配布サイズの内訳（2026-12-29、Linuxで同specをビルドして計測。
Windowsでも構成はほぼ同じはずだが実サイズはCI/実機未確認）:
全体約220MBのうちPySide6/Qtが約145MBで大半を占める。内訳は
ICUデータ約38MB、FFmpeg（avcodec等）約20MB、QtQuick/Qml約17MB
（FFmpegメディアプラグインが依存するので動画再生に必要）、
QtGui/Widgets/Core約27MB、翻訳ファイル約7.5MB、Pillow約16MB。
自前コード（PYZ）は約4MBしかないため、コードのリファクタリング
では配布サイズはほぼ変わらない。削れるのは「使っていないのに
フックが拾う同梱物」だけなので、以下で除外する。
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

# 使う Qt モジュールは QtCore / QtGui / QtWidgets / QtNetwork
# （QNetworkProxyのみ）/ QtMultimedia / QtMultimediaWidgets /
# QtWebView（ちょっと見ビューワー。WindowsではWebView2）だけ。
# それ以外は将来の誤importでも同梱されないよう全部除外する。
# なお QtQuick / QtQml の「ライブラリ」は FFmpegメディア
# プラグインが依存するため同梱される（動画再生に必要）。
# Pythonモジュールとしての QtQuick / QtQml は使わないので除外可。
_UNUSED_QT = [
    "Qt3DAnimation", "Qt3DCore", "Qt3DExtras", "Qt3DInput",
    "Qt3DLogic", "Qt3DRender", "QtBluetooth", "QtCanvasPainter",
    "QtCharts", "QtConcurrent", "QtDBus", "QtDataVisualization",
    "QtDesigner", "QtGraphs", "QtGraphsWidgets", "QtHelp",
    "QtHttpServer", "QtLabsStyleKit", "QtLocation", "QtNetworkAuth",
    "QtNfc", "QtOpenGL", "QtOpenGLWidgets", "QtPdf", "QtPdfWidgets",
    "QtPositioning", "QtPrintSupport", "QtQml", "QtQmlFeatures",
    "QtQuick", "QtQuick3D", "QtQuickControls2", "QtQuickTest",
    "QtQuickWidgets", "QtRemoteObjects", "QtScxml", "QtSensors",
    "QtSerialBus", "QtSerialPort", "QtSpatialAudio", "QtSql",
    "QtStateMachine", "QtSvg", "QtSvgWidgets", "QtTest",
    "QtTextToSpeech", "QtUiTools", "QtWebChannel", "QtWebEngineCore",
    "QtWebEngineQuick", "QtWebEngineWidgets", "QtWebSockets",
    "QtXml",
]
# Pillow は動画GIF切り出し（RGB→アニメーションGIF書き出し）
# だけに使う。preinitで読まれる BMP/GIF/JPEG/PPM/PNG 以外の
# プラグインは除外する（PIL.Image.init は読めないプラグインを
# 黙って飛ばす）。ただし残す側がトップレベルで import する
# 補助モジュールは除外できない: PIL.Image 自体が TiffTags、
# Gif/Png が ImageChops、ImagePalette が Gimp*File、
# Jpeg が JpegPresets を読む。これらを除外すると
# 「from PIL import Image」自体が失敗してGIF書き出しが
# 丸ごと壊れる（2026-12-29隣接監査で実測）。
_UNUSED_PIL = [
    "AvifImagePlugin", "BlpImagePlugin", "BufrStubImagePlugin",
    "CurImagePlugin", "DcxImagePlugin", "DdsImagePlugin",
    "EpsImagePlugin", "FitsImagePlugin", "FliImagePlugin",
    "FpxImagePlugin", "FtexImagePlugin", "GbrImagePlugin",
    "GribStubImagePlugin",
    "Hdf5StubImagePlugin", "IcnsImagePlugin", "IcoImagePlugin",
    "ImImagePlugin", "ImageCms", "ImageFilter",
    "ImageOps", "ImageQt", "ImageShow", "ImageTk", "ImtImagePlugin",
    "IptcImagePlugin", "Jpeg2KImagePlugin",
    "McIdasImagePlugin", "MicImagePlugin", "MpegImagePlugin",
    "MpoImagePlugin", "MspImagePlugin", "PalmImagePlugin",
    "PcdImagePlugin", "PcxImagePlugin", "PdfImagePlugin",
    "PdfParser", "PixarImagePlugin", "PsdImagePlugin",
    "QoiImagePlugin", "SgiImagePlugin", "SpiderImagePlugin",
    "SunImagePlugin", "TgaImagePlugin", "TiffImagePlugin",
    "WebPImagePlugin", "WmfImagePlugin",
    "XVThumbImagePlugin", "XbmImagePlugin", "XpmImagePlugin",
]
EXCLUDES = (
    [f"PySide6.{name}" for name in _UNUSED_QT]
    + [f"PIL.{name}" for name in _UNUSED_PIL]
    + ["tkinter", "unittest", "pydoc", "idlelib", "lib2to3",
       "ensurepip", "venv"]
)

# QtWebView のプラグインは PyInstaller に専用フックが無く、
# hiddenimports だけでは plugins/webview 配下が同梱されない。
# 未同梱のまま QWebView を作るとネイティブ側でプロセスごと
# 落ちることがある（推定）ため、WebView2プラグインと
# WebView2Loader を明示的に集める。WebEngine側プラグインは
# QtWebEngine未同梱なので集めない（実行時も
# QT_WEBVIEW_PLUGIN=webview2 でWebView2を明示する）。
def _webview_binaries():
    import importlib.util
    spec = importlib.util.find_spec("PySide6")
    if spec is None or not spec.submodule_search_locations:
        return []
    qt = Path(list(spec.submodule_search_locations)[0]) / "Qt"
    found = []
    plugin_dir = qt / "plugins" / "webview"
    if plugin_dir.is_dir():
        for item in sorted(plugin_dir.iterdir()):
            if item.is_file() and "webengine" not in \
                    item.name.lower():
                found.append((str(item),
                              "PySide6/Qt/plugins/webview"))
    for item in qt.rglob("*[Ww]eb[Vv]iew2[Ll]oader*"):
        if item.is_file():
            found.append((str(item), "PySide6/Qt/bin"))
    return found


a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=_webview_binaries(),
    datas=[(str(ROOT / "skins"), "skins"),
           (str(ROOT / "THIRD_PARTY_NOTICES.md"), ".")],
    # 動画プレイヤーは遅延import（無い環境でも起動させるため）
    # なので、フックが確実に走るよう明示する
    # PIL はGIF切り出しで遅延importするため明示する
    # QtWebView はちょっと見ビューワー（外部板認証）用。
    # WindowsではWebView2（Edgeのエンジン）を使うので
    # Chromium同梱のQtWebEngineと違い配布サイズはほぼ増えない
    hiddenimports=["PySide6.QtMultimedia",
                   "PySide6.QtMultimediaWidgets",
                   "PySide6.QtWebView",
                   "PIL.Image"],
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

# フックが拾った同梱物のうち、使っていないものを落とす。
# 削減見込みはLinux計測ベースの推定（Windows実サイズ未確認）。
def _keep_bundle(dest: str) -> bool:
    path = dest.replace("\\", "/").lower()
    name = path.rsplit("/", 1)[-1]
    # 除外は PySide6 / Pillow 配下だけに当てる。自前データ
    # （skins/ 等）に同名ファイルがあっても落とさない。
    # また Qt 側が将来 libwebp 等を別DLLで同梱する形に
    # なっても、Pillow 側の同名ライブラリと混同して
    # Qt の WebP 画像プラグインの依存を落とさない
    in_qt = path.startswith("pyside6/")
    in_pil = path.startswith(("pil/", "pillow.libs/"))
    if in_qt:
        # Qt翻訳は日本語だけ残す（標準ダイアログ用。
        # 読み込みは openjane.qttranslations）。約7MB削減見込み
        if "/translations/" in path and path.endswith(".qm"):
            return path.endswith("_ja.qm")
        # PDFを画像として開く機能はない。qpdfプラグインと
        # QtPdfライブラリで約4.5MB削減見込み
        if "plugins/imageformats/" in path and "qpdf" in name:
            return False
        if name.startswith(("libqt6pdf", "qt6pdf")):
            return False
        # Qt仮想キーボードは使わない（日本語入力はWindows IME）。
        # プラグインとライブラリで約0.7MB削減見込み。
        # QtQuick/Qmlライブラリ自体はFFmpegプラグインが依存する
        # ため残す
        if "virtualkeyboard" in name:
            return False
    if in_pil:
        # Pillowの未使用形式（AVIF/WebP/カラーマネジメント/
        # Tk連携）。GIF書き出しに必要な _imaging 本体と
        # その依存（libjpeg/libtiff等）は残す。約6MB削減見込み
        if name.startswith(("_avif", "_webp", "_imagingcms",
                            "_imagingtk", "libavif", "libwebp",
                            "libsharpyuv", "liblcms2")):
            return False
    return True


a.binaries = [b for b in a.binaries if _keep_bundle(b[0])]
a.datas = [d for d in a.datas if _keep_bundle(d[0])]

pyz = PYZ(a.pure)

exe_kwargs = dict(
    name="OpenJane-Py",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX は誤検知を増やすため無効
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
