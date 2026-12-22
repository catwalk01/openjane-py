"""配置の初期化とツールバー縦表示のテスト。"""
from pathlib import Path

from openjane.config import Settings
from openjane.windowlayout import reset_layout_settings

ROOT = Path(__file__).resolve().parents[1]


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


def test_wiring():
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    assert "def reset_window_layout_action" in windowops
    assert "QMessageBox.question" in windowops
    assert "StandardButton.No" in windowops  # 既定は「いいえ」
    assert "vertical_bars_dock" in windowops
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"reset_window_layout"' in menus
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "apply_vertical_bars(startup=True)" in app
    assert "capture_vertical_bars()" in app
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "vertical_bars_check" in settings
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    assert '"reset_window_layout": ("",' in keyconf  # 既定未割り当て
