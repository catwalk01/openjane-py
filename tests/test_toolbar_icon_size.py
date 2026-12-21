"""ツールバーアイコンサイズ（小/中/大）のテスト。"""
import json
import re
from pathlib import Path

from openjane.config import Settings
from openjane.menuui import (DEFAULT_TOOLBAR_ICON_SIZE,
                             TOOLBAR_ICON_SIZES,
                             sanitize_toolbar_icon_size,
                             toolbar_stylesheet)

ROOT = Path(__file__).resolve().parents[1]


def test_sanitize_choices_and_broken():
    assert TOOLBAR_ICON_SIZES == (16, 24, 32)
    assert Settings().toolbar_icon_size == DEFAULT_TOOLBAR_ICON_SIZE == 24
    for value, expected in ((16, 16), (24, 24), (32, 32),
                            (15, 16), (20, 16), (21, 24), (99, 32),
                            (0, 16), (-5, 16)):
        assert sanitize_toolbar_icon_size(value) == expected, value
    for broken in (None, "16", True, False, [], {}):
        assert sanitize_toolbar_icon_size(broken) == 24, broken


def test_stylesheet_shrinks_and_grows():
    # 中（既定）はテーマ既定のまま（従来表示を変えない）
    assert toolbar_stylesheet(24) == ""
    small = toolbar_stylesheet(16)
    large = toolbar_stylesheet(32)

    def button_vpad(sheet):
        match = re.search(r"QToolButton \{ padding: (\d+)px", sheet)
        assert match
        return int(match.group(1))

    # 小はテーマ既定（6px）より詰まり、大は広がる。
    # 検索欄の余白も連動しないと高さが詰まらない
    assert button_vpad(small) < 6 < button_vpad(large)
    assert "QComboBox" in small and "QComboBox" in large
    assert "#main_toolbar" in small


def test_config_roundtrip_and_broken(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.toolbar_icon_size = 16
    settings.save(path)
    assert Settings.load(path).toolbar_icon_size == 16
    data = json.loads(path.read_text(encoding="utf-8"))
    data["toolbar_icon_size"] = "小さい"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).toolbar_icon_size == 24


def test_wiring():
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert "def apply_toolbar_icon_size" in menus
    assert "setIconSize" in menus
    # 設定保存・テーマ・起動時（apply_menu_customization）と
    # ツールバー構築直後の両方で当てる
    assert menus.count("self.apply_toolbar_icon_size()") >= 2
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "toolbar_icon_size_combo" in settings
    assert "settings.toolbar_icon_size" in settings
