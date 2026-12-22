"""縦バー（縦メニュー・縦アイコン・縦アドレス／検索）のテスト。"""
import json
from pathlib import Path

from openjane.config import Settings
from openjane.windowlayout import (VERTICAL_BARS_SIDES,
                                   migrate_vertical_bars,
                                   reset_layout_settings,
                                   sanitize_toolbar_area,
                                   sanitize_vertical_side,
                                   vertical_visibility_plan)

ROOT = Path(__file__).resolve().parents[1]


def test_sanitize_and_plan():
    assert list(VERTICAL_BARS_SIDES) == ["left", "right"]
    assert sanitize_vertical_side("right") == "right"
    for broken in (None, "", "top", 1, True, []):
        assert sanitize_vertical_side(broken) == "left"
    # 横バーは上下だけ。旧左右は上へ寄せる
    assert sanitize_toolbar_area("bottom") == "bottom"
    assert sanitize_toolbar_area("left") == "top"
    assert sanitize_toolbar_area("壊れた値") == "top"
    assert vertical_visibility_plan(True, True) == (True, False)
    assert vertical_visibility_plan(True, False) == (True, True)
    assert vertical_visibility_plan(False, True) == (False, True)
    assert vertical_visibility_plan(None, True) == (False, True)


def test_migrate_legacy_left_right():
    # 旧config（新設定なし）で左右配置なら縦バーへ移行
    assert migrate_vertical_bars(
        None, "left", True, "left", "top") == (True, "left", True)
    assert migrate_vertical_bars(
        None, "left", True, "top", "right") == (True, "right", True)
    assert migrate_vertical_bars(
        None, "right", False, "top", "bottom") == \
        (False, "right", False)
    # 新設定が明示されていれば旧配置より優先
    assert migrate_vertical_bars(
        False, "right", False, "left", "left") == \
        (False, "right", False)
    assert migrate_vertical_bars(
        True, "壊れた値", "x", "top", "top") == (True, "left", True)


def test_config_roundtrip_and_legacy(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.vertical_bars_enabled = True
    settings.vertical_bars_side = "right"
    settings.vertical_hide_horizontal = False
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.vertical_bars_enabled is True
    assert loaded.vertical_bars_side == "right"
    assert loaded.vertical_hide_horizontal is False
    # 旧config: 左右配置だけ書かれている
    data = json.loads(path.read_text(encoding="utf-8"))
    for key in ("vertical_bars_enabled", "vertical_bars_side",
                "vertical_hide_horizontal"):
        data.pop(key, None)
    data["menubar_area"] = "right"
    data["toolbar_area"] = "top"
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.vertical_bars_enabled is True
    assert loaded.vertical_bars_side == "right"
    assert loaded.vertical_hide_horizontal is True
    assert loaded.menubar_area == "top"  # 横は上へ戻る
    # 壊れた値
    data["vertical_bars_enabled"] = "yes"
    data["vertical_bars_side"] = "斜め"
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.vertical_bars_enabled is False
    assert loaded.vertical_bars_side == "left"


def test_reset_layout_turns_vertical_off():
    settings = Settings()
    settings.vertical_bars_enabled = True
    settings.vertical_bars_side = "right"
    settings.vertical_hide_horizontal = False
    settings.theme = "dark"
    reset_layout_settings(settings)
    assert settings.vertical_bars_enabled is False
    assert settings.vertical_bars_side == "left"
    assert settings.vertical_hide_horizontal is True
    assert settings.theme == "dark"


def test_wiring():
    vertical = (ROOT / "src/openjane/verticalbars.py").read_text(
        encoding="utf-8")
    # 縦専用ドックは左右だけ。同じメニュー／アクションを共有
    assert "LeftDockWidgetArea" in vertical
    assert "RightDockWidgetArea" in vertical
    assert "_vertical_menus" in vertical
    assert "setDefaultAction" in vertical
    assert "vertical_url_edit" in vertical
    assert "vertical_search_edit" in vertical
    assert "vertical_list_search" in vertical
    assert "dockLocationChanged.connect" in vertical
    assert "on_user_close" in vertical
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert '"toggle_vertical_bars"' in menus
    assert "toolbar_action_names" in menus
    # 横バーは上下だけ（左右へ回す旧方式は撤去）
    assert menus.count("setAllowedAreas") >= 2
    assert "orientationChanged.connect" not in menus
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "_build_vertical_bars()" in app
    assert "apply_vertical_bars(startup=True)" in app
    assert "capture_vertical_bars()" in app
    assert "orientationChanged.connect" not in app
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "vertical_bars_check" in settings
    assert "vertical_side_combo" in settings
    assert "vertical_hide_horizontal_check" in settings
    assert "toolbar_area_combos" not in settings
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    assert '"toggle_vertical_bars": ("",' in keyconf
