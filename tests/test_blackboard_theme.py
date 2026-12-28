"""黒板テーマ（深い緑地＋チョーク色）の回帰テスト。"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _source(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_blackboard_qss_is_green_chalk_and_complete():
    from openjane.theme import BLACKBOARD, DARK, THEMES
    assert set(THEMES) == {"light", "dark", "blackboard"}
    # 地は深い緑、文字はチョーク白
    assert "background: #1d3329" in BLACKBOARD
    assert "color: #f0ecd9" in BLACKBOARD
    # DARK と同じセレクタ構成で、ダーク色が残っていない
    dark_colors = set(re.findall(r"#[0-9a-f]{6}", DARK))
    bb_colors = set(re.findall(r"#[0-9a-f]{6}", BLACKBOARD))
    assert not (dark_colors & bb_colors)
    assert BLACKBOARD.count("{") == DARK.count("{")
    # フォーカス枠はチョーク黄色
    assert "border-color: #d9c27a" in BLACKBOARD


def test_theme_cycle_and_labels():
    from openjane.theme import (THEME_LABELS, THEME_ORDER, next_theme,
                                sanitize_theme_name)
    assert THEME_ORDER == ("light", "dark", "blackboard")
    assert THEME_LABELS["blackboard"] == "黒板"
    assert next_theme("light") == "dark"
    assert next_theme("dark") == "blackboard"
    assert next_theme("blackboard") == "light"
    assert next_theme("bogus") == "dark"  # 不正値はライト扱いから次へ
    assert sanitize_theme_name("blackboard") == "blackboard"
    assert sanitize_theme_name(None) == "light"


def test_config_roundtrip_keeps_blackboard(tmp_path):
    from openjane.config import Settings
    path = tmp_path / "config.json"
    settings = Settings()
    settings.theme = "blackboard"
    settings.save(path)
    assert Settings.load(path).theme == "blackboard"
    # 壊れた値はライトへ寄せる
    path.write_text('{"theme": "green"}', encoding="utf-8")
    assert Settings.load(path).theme == "light"


def test_default_skin_palette_blackboard():
    from openjane.skin import (THEME_CSS_PALETTES, resolve_theme_css,
                               sanitize_theme)
    assert sanitize_theme("blackboard") == "blackboard"
    keys = set(THEME_CSS_PALETTES["light"])
    for palette in THEME_CSS_PALETTES.values():
        assert set(palette) == keys
    palette = THEME_CSS_PALETTES["blackboard"]
    assert palette["BG"] == "#1d3329"
    assert palette["TEXT"] == "#f0ecd9"
    css = resolve_theme_css(
        "body{background:__OJ_BG__;color:__OJ_TEXT__}", "blackboard")
    assert "#1d3329" in css and "#f0ecd9" in css
    assert "__OJ_" not in css
    # トークンの無い Jane 系スキンは書き換えない
    jane = "body{background:#002020;color:#e8e8e8}"
    assert resolve_theme_css(jane, "blackboard") == jane


def test_list_and_tab_defaults_blackboard():
    from openjane.colors import table_theme_defaults
    from openjane.tabcolors import theme_tab_defaults
    table = table_theme_defaults("blackboard")
    assert table["foreground"] == "#f0ecd9"
    assert table["row_odd"] != table["row_even"]
    assert table["selected_fg"] == "#f5f2e2"
    # 不正値はライト既定へ
    assert table_theme_defaults("bogus") == table_theme_defaults("light")
    tabs = theme_tab_defaults("blackboard")
    assert tabs["active"]["default"] == "#f5f2e2"
    # 多段タブのホバー地でも読める明るさ（コントラスト比4.5以上）
    assert tabs["inactive"]["default"] == "#c0cdb6"
    assert theme_tab_defaults("bogus") == theme_tab_defaults("light")


def test_entry_points_wired():
    # 設定画面・表示メニュー・keyconf/ジェスチャの入口が揃っている
    dialog = _source("settings_dialog.py")
    assert "THEME_ORDER" in dialog
    assert "settings.theme = self._selected_theme()" in dialog
    menus = _source("menus.py")
    assert '"黒板テーマ"' in menus
    assert 'set_theme_action("blackboard")' in menus
    assert '"theme_blackboard"' in menus
    # メニューアイコンは黒板（暗い地）でも明るい線色側
    assert '!= "light"' in menus
    from openjane.keyconf import DEFAULT_ACTIONS
    assert DEFAULT_ACTIONS["theme_blackboard"] == ("", "黒板テーマ")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "theme_blackboard" in sample
    viewops = _source("viewops.py")
    assert "next_theme(self.settings.theme)" in viewops
    assert "THEME_LABELS" in viewops
