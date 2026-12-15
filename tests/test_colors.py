"""色・フォント設定（Jane Style「色・フォント」相当）のテスト。

QtWidgets はこの VM で import できない（libEGL なし）ため、
colors.py の純粋ロジックと、配線の静的検査で確認する。
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.colors import (  # noqa: E402
    AREAS, area_style, qss_rules, sanitize_area_styles,
    thread_view_background, widget_qss)
from openjane.config import Settings  # noqa: E402

SRC = ROOT / "src" / "openjane"


def test_sanitize_keeps_valid_and_drops_broken():
    raw = {
        "tree": {"font_family": "MS PGothic", "font_size": 14,
                 "font_color": "#00FF00", "background": "#002020"},
        "list": {"font_size": "big", "font_color": "red;evil",
                 "background": "#12345"},
        "unknown_area": {"background": "#000000"},
        "hint": "not-a-dict",
    }
    out = sanitize_area_styles(raw)
    assert out["tree"] == {"font_family": "MS PGothic", "font_size": 14,
                           "font_color": "#00ff00",
                           "background": "#002020"}
    # 壊れた項目だけ落ちて全項目未指定になった領域は残らない
    assert "list" not in out
    assert "unknown_area" not in out
    assert "hint" not in out
    assert sanitize_area_styles(None) == {}
    assert sanitize_area_styles([1, 2]) == {}


def test_thread_view_background_only():
    # スレビューは文字色・フォントがスキン優先で背景だけ通る
    out = sanitize_area_styles({"thread_view": {
        "font_family": "X", "font_size": 20,
        "font_color": "#ffffff", "background": "#002020"}})
    assert out["thread_view"]["background"] == "#002020"
    assert out["thread_view"]["font_color"] == ""
    assert out["thread_view"]["font_size"] == 0
    assert thread_view_background(out) == "#002020"
    assert thread_view_background({}) == ""


def test_font_family_qss_injection_stripped():
    out = sanitize_area_styles(
        {"tree": {"font_family": 'x";} QWidget{color:red'}})
    family = out["tree"]["font_family"]
    assert '"' not in family and ";" not in family
    assert "{" not in family and "}" not in family


def test_qss_rules_only_specified():
    assert qss_rules(area_style({}, "tree")) == []
    assert widget_qss("QTreeWidget", area_style({}, "tree")) == ""
    style = area_style({"list": {"background": "#002020",
                                 "font_color": "#00ff00"}}, "list")
    qss = widget_qss("QTableWidget", style, ("QTableWidget::item",))
    assert "QTableWidget, QTableWidget::item{" in qss
    assert "background-color:#002020" in qss
    assert "color:#00ff00" in qss
    assert "font-size" not in qss  # 未指定は既存文字サイズのまま


def test_settings_roundtrip(tmp_path):
    settings = Settings()
    settings.area_styles = {
        "tree": {"font_family": "MS PGothic", "font_size": 14,
                 "font_color": "#00ff00", "background": "#002020"}}
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.area_styles["tree"]["background"] == "#002020"
    # 既存の文字サイズ設定は壊れない
    assert loaded.font_size_board == settings.font_size_board
    assert loaded.font_size == settings.font_size


def test_settings_load_sanitizes_broken(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        '{"area_styles": {"tree": {"background": "evil"},'
        ' "list": {"font_size": 999}}}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.area_styles == {}


def _source(file: str) -> str:
    return (SRC / file).read_text(encoding="utf-8")


def test_settings_page_wiring():
    text = _source("settings_dialog.py")
    assert '"色・フォント"' in text
    assert "QFontDialog.getFont" in text
    assert "QColorDialog.getColor" in text
    assert "既定に戻す" in text
    assert "すべて（一括）" in text
    assert "プレビュー" in text
    # apply_to で保存される
    assert "settings.area_styles = sanitize_area_styles" in text
    # tabInserted/tabRemoved へ connect していない
    assert "tabInserted.connect" not in text
    assert "tabRemoved.connect" not in text


def test_apply_wiring():
    app = _source("app.py")
    # 起動時と設定保存時の両方で即反映
    assert app.count("self.apply_area_styles()") >= 2
    # スレビュー背景上書きとヒント優先
    assert "thread_view_background" in app
    viewops = _source("viewops.py")
    assert "def apply_area_styles" in viewops
    # 既存文字サイズを基準にしてから上書きする
    method = viewops[viewops.index("def apply_area_styles"):]
    assert method.index("self.apply_font_sizes()") < \
        method.index('"tree"')
    # 書き込み欄・メモ欄はダイアログ生成時に当てる
    assert '"write"' in _source("write_dialog.py")
    assert '"memo"' in _source("dialogs.py")


def test_areas_cover_required():
    keys = [key for key, _label, _preview in AREAS]
    for required in ("tree", "list", "extract", "thread_view",
                     "thread_title", "write", "memo", "hint", "other"):
        assert required in keys
    # colors.py は QtWidgets に依存しない（純粋ロジック）
    tree = ast.parse(_source("colors.py"))
    imports = [n.names[0].name for n in ast.walk(tree)
               if isinstance(n, ast.Import)]
    assert not any("PySide6" in name for name in imports)
