"""配置の初期化とツールバー縦表示のテスト。"""
import json
from pathlib import Path

from openjane.config import Settings
from openjane.windowlayout import (TOOLBAR_AREAS, is_vertical_area,
                                   menubar_vertical_width,
                                   reset_layout_settings,
                                   sanitize_toolbar_area,
                                   toolbar_moves)

ROOT = Path(__file__).resolve().parents[1]


def test_sanitize_area_and_vertical():
    assert list(TOOLBAR_AREAS) == ["top", "left", "right", "bottom"]
    for area in TOOLBAR_AREAS:
        assert sanitize_toolbar_area(area) == area
    for broken in (None, "", "LEFT", 1, True, []):
        assert sanitize_toolbar_area(broken) == "top", broken
    assert is_vertical_area("left") and is_vertical_area("right")
    assert not is_vertical_area("top") and not is_vertical_area("bottom")
    assert not is_vertical_area("壊れた値")


def test_menubar_vertical_width():
    # 最長ラベル＋余白。狭すぎ・広すぎにはならない
    assert menubar_vertical_width([40, 80, 60]) == 108
    assert menubar_vertical_width([]) == 110
    assert menubar_vertical_width([10]) == 72
    assert menubar_vertical_width([999]) == 220
    assert menubar_vertical_width([None, "x", True, -5]) == 110


def test_reset_layout_settings_only_layout():
    settings = Settings()
    settings.pane_layout = "columns3"
    settings.pane_right_side = "review"
    settings.pane_normal_sizes = [500, 600]
    settings.pane_columns3_widths = [500, 600]
    settings.split_ratio = 0.8
    settings.menubar_area = "left"
    settings.toolbar_area = "right"
    settings.memo_panel_height = 500
    settings.memo_panel_list_width = 500
    settings.image_viewer_geometry = [1, 2, 3, 4]
    settings.video_viewer_geometry = [1, 2, 3, 4]
    settings.video_viewer_in_window = True
    settings.image_viewer_always_on_top = True
    settings.video_viewer_always_on_top = True
    settings.theme = "dark"  # 配置以外は触らない
    reset_layout_settings(settings)
    assert settings.pane_layout == "normal"
    assert settings.pane_right_side == "list"
    assert settings.pane_normal_sizes == [260, 420]
    assert settings.pane_columns3_widths == [260, 420]
    assert settings.split_ratio == 0.5
    assert settings.menubar_area == settings.toolbar_area == "top"
    assert settings.memo_panel_height == 260
    assert settings.memo_panel_list_width == 260
    assert settings.image_viewer_geometry == []
    assert settings.video_viewer_geometry == []
    assert settings.video_viewer_in_window is False
    assert settings.image_viewer_always_on_top is False
    assert settings.video_viewer_always_on_top is False
    assert settings.theme == "dark"


def test_config_roundtrip_and_broken(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.menubar_area = "left"
    settings.toolbar_area = "right"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.menubar_area == "left"
    assert loaded.toolbar_area == "right"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["menubar_area"] = "斜め"
    data["toolbar_area"] = 42
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.menubar_area == loaded.toolbar_area == "top"


def test_wiring():
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    assert "def reset_window_layout_action" in windowops
    assert "QMessageBox.question" in windowops
    assert "StandardButton.No" in windowops  # 既定は「いいえ」
    assert "def apply_toolbar_areas" in windowops
    assert "def capture_toolbar_areas" in windowops
    assert "menubar_vertical_width" in windowops
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"reset_window_layout"' in menus
    assert "orientationChanged.connect" in menus
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "menubar_toolbar.orientationChanged.connect" in app
    assert "_sync_toolbar_orientation" in windowops
    assert "self.apply_toolbar_areas(startup=True)" in app
    assert "previous=previous_toolbar_areas" in app
    assert "self.capture_toolbar_areas()" in app
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "toolbar_area_combos" in settings
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    assert '"reset_window_layout": ("",' in keyconf  # 既定未割り当て


def test_toolbar_moves():
    targets = {"menubar_area": "top", "toolbar_area": "left"}
    # 既に指定領域なら動かさない
    assert toolbar_moves(targets, dict(targets)) == []
    # 設定で変更したものだけ移す。変更していない浮動
    # （current=None）ツールバーは無関係な設定保存で
    # 結合し直さない
    assert toolbar_moves(
        targets, {"menubar_area": None, "toolbar_area": "top"},
        previous={"menubar_area": "top",
                  "toolbar_area": "top"}) == ["toolbar_area"]
    # 設定で変更したものは分離中でも指定領域へ移す
    assert toolbar_moves(
        {"menubar_area": "left", "toolbar_area": "top"},
        {"menubar_area": None, "toolbar_area": "top"},
        previous={"menubar_area": "top",
                  "toolbar_area": "top"}) == ["menubar_area"]
    # 起動時: config の配置が window_state 側の古い配置に勝つ。
    # 分離中はそのまま
    assert toolbar_moves(
        targets, {"menubar_area": "right",
                  "toolbar_area": None},
        skip_floating=True) == ["menubar_area"]
    # 壊れた値は上へ寄せて判定する
    assert toolbar_moves({"menubar_area": "斜め"},
                         {"menubar_area": "top"}) == []
