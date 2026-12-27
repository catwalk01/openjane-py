"""スレ一覧ドックのタイトルバー表示・非表示。"""

from pathlib import Path

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.pane_layout import dock_title_bar_visible

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_title_bar_visibility_rule():
    assert dock_title_bar_visible(True) is True
    assert dock_title_bar_visible(False) is False
    # 分離中は設定で隠していても出す（操作手段を残す）
    assert dock_title_bar_visible(False, floating=True) is True
    # 壊れた設定値は表示側
    assert dock_title_bar_visible(None) is True
    assert dock_title_bar_visible(0) is True


def test_config_default_and_roundtrip(tmp_path):
    assert Settings().thread_list_dock_title_visible is True
    path = tmp_path / "config.json"
    path.write_text(
        '{"thread_list_dock_title_visible": false}',
        encoding="utf-8")
    assert Settings.load(path).thread_list_dock_title_visible \
        is False


def test_action_unassigned_by_default():
    key, caption = DEFAULT_ACTIONS[
        "toggle_thread_list_dock_title"]
    assert key == ""
    assert "タイトルバー" in caption
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "toggle_thread_list_dock_title = \n" in sample
    assert "toggle_thread_list_dock_title = " + caption in sample


def test_wiring():
    menus = _src("menus.py")
    assert '"toggle_thread_list_dock_title":' in menus
    assert "self.thread_list_dock_title_action" in menus
    windowops = _src("windowops.py")
    assert "def toggle_thread_list_dock_title" in windowops
    assert "setTitleBarWidget(empty)" in windowops
    assert "setTitleBarWidget(None)" in windowops
    # 板一覧ドックは対象外
    assert "board_dock.setTitleBarWidget" not in windowops
    app = _src("app.py")
    assert "init_thread_list_dock_title()" in app
    assert "apply_thread_list_dock_title_visibility()" in app
    assert "dock.topLevelChanged.connect" in windowops
    dialog = _src("settings_dialog.py")
    assert "thread_list_dock_title_check" in dialog
    assert "settings.thread_list_dock_title_visible" in dialog


def test_layout_reset_restores_title_bar():
    from types import SimpleNamespace

    from openjane.windowlayout import reset_layout_settings
    settings = SimpleNamespace(
        thread_list_dock_title_visible=False)
    reset_layout_settings(settings)
    assert settings.thread_list_dock_title_visible is True
