"""「文字サイズ」ページを色・フォントへ統合（2026-12-28）。

独立ページは削除し、5項目（保存キー font_size_*）は
色・フォントページ上部へ移す。検索「文字サイズ」でも
色・フォントが当たるよう見出し文言を残す。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def test_no_standalone_font_size_page():
    dialog = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert 'add_page("閲覧", "文字サイズ"' not in dialog
    assert '"文字サイズ", "色・フォント"' not in dialog
    spec = (ROOT / "docs" / "spec.md").read_text(encoding="utf-8")
    assert "スレ一覧／文字サイズ／" not in spec


def test_font_size_spins_moved_to_color_font_page():
    pages = (SRC / "settings_pages.py").read_text(encoding="utf-8")
    # 見出し（設定検索で当たる）と5項目すべて
    assert 'QLabel("文字サイズ"' in pages
    for attr in ("font_size", "font_size_board", "font_size_list",
                 "font_size_board_tab", "font_size_thread_tab"):
        assert f"self.{attr}" in pages
    for label in ("スレ欄", "板一覧", "スレ一覧",
                  "板タブ", "スレタブ"):
        assert f'("{label}", self.font_size' in pages


def test_font_size_keys_and_defaults_unchanged():
    dialog = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    # スピン生成・範囲・保存は従来通り
    assert "self.font_size.setRange(8, 40)" in dialog
    for attr in ("font_size", "font_size_board", "font_size_list",
                 "font_size_board_tab", "font_size_thread_tab"):
        assert f"settings.{attr} = self.{attr}.value()" in dialog
    config = (SRC / "config.py").read_text(encoding="utf-8")
    for attr in ("font_size_board", "font_size_list",
                 "font_size_board_tab", "font_size_thread_tab"):
        assert f"{attr}: int = 13" in config
