"""配布サイズ削減（2026-12-29）の回帰テスト。

spec の同梱物フィルタ _keep_bundle を取り出して、Windows /
Linux 両形式の配置先パスで判定を確認する。必要なもの
（日本語翻訳・動画・GIF書き出し・画像プラグイン）を
落とさないことが要点。
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = (ROOT / "packaging" / "openjane.spec").read_text(
    encoding="utf-8")


def _keep_bundle():
    tree = ast.parse(SPEC)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) \
                and node.name == "_keep_bundle":
            code = compile(ast.Module(body=[node], type_ignores=[]),
                           "openjane.spec", "exec")
            namespace = {}
            exec(code, namespace)  # noqa: S102 - 自前specの関数だけ
            return namespace["_keep_bundle"]
    raise AssertionError("_keep_bundle が spec にない")


KEEP = [
    # 日本語翻訳は残す
    "PySide6/Qt/translations/qt_ja.qm",
    "PySide6/Qt/translations/qtbase_ja.qm",
    r"PySide6\Qt\translations\qtmultimedia_ja.qm",
    # 動画再生に必要なFFmpegプラグインとQtQuick/Qmlライブラリ
    "PySide6/Qt/plugins/multimedia/libffmpegmediaplugin.so",
    r"PySide6\plugins\multimedia\ffmpegmediaplugin.dll",
    "PySide6/Qt/lib/libQt6Quick.so.6",
    r"PySide6\Qt6Qml.dll",
    "PySide6/Qt/lib/libavcodec.so.63",
    # 画像プラグイン（GIF/JPEG/WebP/SVG/TIFFは表示に使う）
    "PySide6/Qt/plugins/imageformats/libqgif.so",
    r"PySide6\plugins\imageformats\qjpeg.dll",
    r"PySide6\plugins\imageformats\qwebp.dll",
    # Pillow本体とGIF書き出しに必要な依存
    "PIL/_imaging.cpython-312-x86_64-linux-gnu.so",
    r"PIL\_imaging.cp312-win_amd64.pyd",
    "pillow.libs/libjpeg-6dc8d115.so.62.4.0",
    "pillow.libs/libtiff-20b7e810.so.6.3.0",
    # スキンと告知文
    "skins/default/Res.html",
    "THIRD_PARTY_NOTICES.md",
]

DROP = [
    # 日本語以外の翻訳
    "PySide6/Qt/translations/qt_de.qm",
    r"PySide6\Qt\translations\qtbase_fr.qm",
    # PDF画像プラグインとQtPdfライブラリ
    "PySide6/Qt/plugins/imageformats/libqpdf.so",
    r"PySide6\plugins\imageformats\qpdf.dll",
    "PySide6/Qt/lib/libQt6Pdf.so.6",
    r"PySide6\Qt6Pdf.dll",
    # Qt仮想キーボード
    "PySide6/Qt/plugins/platforminputcontexts/"
    "libqtvirtualkeyboardplugin.so",
    r"PySide6\plugins\platforminputcontexts"
    r"\qtvirtualkeyboardplugin.dll",
    "PySide6/Qt/lib/libQt6VirtualKeyboard.so.6",
    r"PySide6\Qt6VirtualKeyboardQml.dll",
    # Pillowの未使用形式
    "PIL/_avif.cpython-312-x86_64-linux-gnu.so",
    r"PIL\_webp.cp312-win_amd64.pyd",
    "PIL/_imagingcms.cpython-312-x86_64-linux-gnu.so",
    "pillow.libs/libavif-c6062d5f.so.16.4.2",
    "pillow.libs/libwebp-51b0b3f7.so.7.2.0",
    "pillow.libs/liblcms2-88eaba2f.so.2.0.19",
]


def test_keep_bundle_keeps_needed():
    keep = _keep_bundle()
    for dest in KEEP:
        assert keep(dest), dest


def test_keep_bundle_drops_unused():
    keep = _keep_bundle()
    for dest in DROP:
        assert not keep(dest), dest


def test_spec_excludes_unused_modules():
    # 使うQtモジュールは除外しない
    for name in ("QtCore", "QtGui", "QtWidgets", "QtNetwork",
                 "QtMultimedia", "QtMultimediaWidgets"):
        assert f'"{name}"' not in SPEC.split("_UNUSED_QT")[1] \
            .split("]")[0], name
    # 未使用Qt・Pillowプラグインの除外が入っている
    for text in ('"QtWebEngineCore"', '"QtPdf"', '"QtQuick"',
                 '"AvifImagePlugin"', '"WebPImagePlugin"',
                 '"PIL.Image"', "upx=False"):
        assert text in SPEC, text
