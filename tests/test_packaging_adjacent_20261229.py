"""2026-12-29 変更の隣接監査の回帰テスト。

- サイズ削減で除外した Pillow 補助モジュール
  （TiffTags / ImageChops / Gimp*File / JpegPresets）は
  残す側がトップレベルで import するため、除外すると
  GIF切り出しが丸ごと壊れていた。spec の除外リストを
  そのまま import ブロッカーにして実書き出しで固定する。
- 同梱物フィルタは PySide6 / Pillow 配下だけに当てる
  （skins 等の自前データや Qt 側の同名DLLを落とさない）。
- Qt 日本語翻訳は同梱するだけでなく QTranslator で
  読み込む（入れないと標準ダイアログは英語のまま）。
- Defender / SignPath ドキュメントの不足分。
"""

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = (ROOT / "packaging" / "openjane.spec").read_text(
    encoding="utf-8")


def _spec_list(name):
    tree = ast.parse(SPEC)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name
                for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} が spec にない")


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


def test_pil_excludes_keep_transitive_helpers():
    unused = _spec_list("_UNUSED_PIL")
    # 残す側（PIL.Image / Gif / Png / ImagePalette / Jpeg）が
    # トップレベルで読む補助モジュールは除外しない
    for name in ("TiffTags", "ImageChops", "GimpGradientFile",
                 "GimpPaletteFile", "JpegPresets"):
        assert name not in unused, name
    # 未使用プラグインの除外自体は残っている
    for name in ("AvifImagePlugin", "WebPImagePlugin",
                 "TiffImagePlugin"):
        assert name in unused, name


def test_gif_export_works_with_spec_excludes(tmp_path):
    # spec の除外リスト通りに import できない状態を再現し、
    # GIF切り出し（videogif.write_gif）が通ることを固定する
    unused = ",".join(_spec_list("_UNUSED_PIL"))
    code = (
        "import sys, importlib.abc\n"
        f"blocked = {{'PIL.' + n for n in {unused!r}.split(',')}}\n"
        "class B(importlib.abc.MetaPathFinder):\n"
        "    def find_spec(self, name, path=None, target=None):\n"
        "        if name in blocked:\n"
        "            raise ModuleNotFoundError(name)\n"
        "sys.meta_path.insert(0, B())\n"
        "from openjane.videogif import write_gif\n"
        "frames = [(8, 8, bytes([255, 0, 0] * 64)),"
        " (8, 8, bytes([0, 255, 0] * 64))]\n"
        f"print(write_gif({str(tmp_path / 'out.gif')!r}, frames, 10))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True,
        text=True, env={"PYTHONPATH": str(ROOT / "src"),
                        "PATH": "/usr/bin:/bin"})
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "out.gif").stat().st_size > 0


def test_keep_bundle_scoped_to_qt_and_pil():
    keep = _keep_bundle()
    # 自前データ（skins）は同名でも落とさない
    for dest in ("skins/default/virtualkeyboard.png",
                 "skins/default/translations/custom_fr.qm",
                 "skins/default/libwebp-logo.png",
                 "skins/default/Qt6Pdf.dll",
                 "THIRD_PARTY_NOTICES.md"):
        assert keep(dest), dest
    # Qt 側の libwebp 等は Pillow 側と混同して落とさない
    assert keep(r"PySide6\libwebp-7.dll")
    assert keep("PySide6/Qt/lib/libwebp.so.7")
    # 本来の除外は効いたまま
    for dest in ("PySide6/Qt/translations/qt_de.qm",
                 r"PySide6\plugins\imageformats\qpdf.dll",
                 "PySide6/Qt/lib/libQt6VirtualKeyboard.so.6",
                 "pillow.libs/libwebp-51b0b3f7.so.7.2.0",
                 r"PIL\libwebp.dll",
                 r"PIL\_webp.cp312-win_amd64.pyd"):
        assert not keep(dest), dest
    # 必要なものは残る
    for dest in ("PySide6/Qt/translations/qtbase_ja.qm",
                 r"PySide6\translations\qtbase_ja.qm",
                 r"PySide6\plugins\imageformats\qwebp.dll",
                 r"PySide6\plugins\imageformats\qsvg.dll",
                 r"PySide6\plugins\multimedia"
                 r"\ffmpegmediaplugin.dll",
                 r"PySide6\plugins\tls\qopensslbackend.dll"):
        assert keep(dest), dest


def test_qt_translation_dirs_cover_layouts(tmp_path):
    from openjane.qttranslations import translation_dirs
    dirs = [str(d) for d in translation_dirs(
        meipass=tmp_path / "_internal",
        pyside6_dir=tmp_path / "site" / "PySide6",
        qt_translations_path=tmp_path / "qt" / "translations")]
    assert dirs[0].endswith("qt/translations") or \
        dirs[0].endswith(r"qt\translations")
    joined = "\n".join(dirs).replace("\\", "/")
    assert "PySide6/Qt/translations" in joined
    assert "PySide6/translations" in joined
    # 重複は除く
    assert len(dirs) == len(set(dirs))


def test_install_qt_translations_loads_and_keeps_refs(tmp_path):
    from openjane.qttranslations import install_qt_translations
    folder = tmp_path / "translations"
    folder.mkdir()
    (folder / "qtbase_ja.qm").write_bytes(b"qm")
    (folder / "qt_ja.qm").write_bytes(b"qm")

    class FakeTranslator:
        def load(self, path):
            return Path(path).is_file()

    class FakeApp:
        def __init__(self):
            self.installed = []

        def installTranslator(self, translator):
            self.installed.append(translator)
            return True

    app = FakeApp()
    loaded = install_qt_translations(
        app, dirs=[folder], translator_factory=FakeTranslator)
    assert loaded == ["qtbase_ja.qm", "qt_ja.qm"]
    # GC で翻訳が外れないよう app 側に保持される
    assert app._oj_translators == app.installed
    # 無いフォルダだけでも落ちない
    assert install_qt_translations(
        FakeApp(), dirs=[tmp_path / "none"],
        translator_factory=FakeTranslator) == []


def test_app_installs_translations_before_windows():
    app_src = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    assert "install_qt_translations(app)" in app_src
    # プロファイル選択ダイアログより前に効かせる
    assert app_src.index("install_qt_translations(app)") < \
        app_src.index("ProfilePickerDialog")


def test_defender_doc_adjacent_items():
    doc = (ROOT / "docs/defender-false-positive.md").read_text(
        encoding="utf-8")
    for needle in ("signpath.org/apply", "signpath.org/terms",
                   "Authors / Reviewers", "Code signing policy",
                   "プライバシー", "評判", "申請 ID",
                   "command.dat"):
        assert needle in doc, needle
    ts = (ROOT / "docs/troubleshooting.md").read_text(
        encoding="utf-8")
    # 除外は恒久設定にしない案内
    assert "除外を外してください" in ts
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "Code signing policy" in readme
