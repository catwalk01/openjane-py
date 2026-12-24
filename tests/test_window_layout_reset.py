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


def test_main_window_geometry_clamp_and_roundtrip(tmp_path):
    from openjane.windowlayout import clamp_main_window_geometry
    screens = [[0, 0, 1920, 1040], [1920, 0, 1280, 1024]]
    # そのまま収まる値はそのまま
    assert clamp_main_window_geometry(
        [100, 50, 1200, 800], screens) == [100, 50, 1200, 800]
    # 2台目モニタ上の窓は2台目へ寄る
    assert clamp_main_window_geometry(
        [2000, 100, 1000, 700], screens) == [2000, 100, 1000, 700]
    # 画面外・大きすぎは画面内へ収める（戻れなくならない）
    assert clamp_main_window_geometry(
        [5000, 5000, 3000, 2000], screens) == [0, 0, 1920, 1040]
    assert clamp_main_window_geometry(
        [-500, -500, 800, 600], screens) == [0, 0, 800, 600]
    # 小さすぎは最小へ、壊れた値は既定（[]）
    assert clamp_main_window_geometry(
        [0, 0, 10, 10], screens) == [0, 0, 320, 240]
    for broken in (None, [], [1, 2, 3], ["x", 0, 800, 600],
                   [0, 0, float("inf"), 600], [True, 0, 800, 600]):
        assert clamp_main_window_geometry(broken, screens) == []
    assert clamp_main_window_geometry([0, 0, 800, 600], []) == []
    # config 往復と壊れた値
    path = tmp_path / "config.json"
    Settings(main_window_geometry=[10, 20, 1000, 700],
             main_window_maximized=True).save(path)
    loaded = Settings.load(path)
    assert loaded.main_window_geometry == [10, 20, 1000, 700]
    assert loaded.main_window_maximized is True
    path.write_text('{"main_window_geometry": "big",'
                    ' "main_window_maximized": 1}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.main_window_geometry == []
    assert loaded.main_window_maximized is False


def test_reset_clears_pane_override_and_main_geometry():
    settings = Settings()
    settings.pane_board_visible = False
    settings.pane_list_visible = True
    settings.main_window_geometry = [10, 20, 1000, 700]
    settings.main_window_maximized = True
    reset_layout_settings(settings)
    assert settings.pane_board_visible is None
    assert settings.pane_list_visible is None
    assert settings.main_window_geometry == []
    assert settings.main_window_maximized is False


def test_main_window_geometry_wiring_static():
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    # 起動時に復元し、終了時に取り込んでから設定を保存する
    assert "_restore_main_window_geometry()" in app
    close = app.index("def closeEvent")
    assert app.index("_capture_main_window_geometry()", close) < \
        app.index('self.settings.save(self.config_dir / "config.json")',
                  close)
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    assert "clamp_main_window_geometry(" in windowops
    assert "normalGeometry()" in windowops
    assert "WindowMaximized" in windowops
