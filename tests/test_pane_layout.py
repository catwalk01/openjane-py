"""ペイン配置プリセット（Jane式 2⇔3ペイン切替・右側切替）のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.keyconf import DEFAULT_ACTIONS, KeyConf, load_gestures
from openjane.pane_layout import (PANE_LAYOUTS, other_right_side,
                                  pane_visibility, sanitize_pane_layout,
                                  sanitize_right_side, toggle_two_three)

ROOT = Path(__file__).resolve().parents[1]


def test_visibility_per_layout():
    assert pane_visibility("normal") == {
        "board": True, "list": True, "review": True}
    assert pane_visibility("columns3") == {
        "board": True, "list": True, "review": True}
    assert pane_visibility("review_only") == {
        "board": False, "list": False, "review": True}
    assert pane_visibility("two_pane", "list") == {
        "board": True, "list": True, "review": False}
    assert pane_visibility("two_pane", "review") == {
        "board": True, "list": False, "review": True}
    # 壊れた値でも全部消えたりはしない
    for layout in ("", "bogus", None, 3):
        assert any(pane_visibility(layout, "bogus").values())
    assert pane_visibility("bogus") == pane_visibility("normal")
    assert pane_visibility("two_pane", "bogus") == \
        pane_visibility("two_pane", "list")


def test_sanitize_and_toggles():
    assert set(PANE_LAYOUTS) == {
        "normal", "two_pane", "columns3", "review_only"}
    assert sanitize_pane_layout("columns3") == "columns3"
    assert sanitize_pane_layout("NEXT_PANE") == "normal"
    assert sanitize_right_side("review") == "review"
    assert sanitize_right_side(None) == "list"
    # 2⇔3ペイン切替は通常と2ペインを往復し、他からは通常へ戻る
    assert toggle_two_three("normal") == "two_pane"
    assert toggle_two_three("two_pane") == "normal"
    assert toggle_two_three("columns3") == "normal"
    assert toggle_two_three("review_only") == "normal"
    assert other_right_side("list") == "review"
    assert other_right_side("review") == "list"


def test_settings_roundtrip_and_sanitize(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings(pane_layout="columns3", pane_right_side="review")
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.pane_layout == "columns3"
    assert loaded.pane_right_side == "review"
    # 手編集で壊れていても通常配置・一覧側へ寄る
    path.write_text('{"pane_layout": "sideways",'
                    ' "pane_right_side": 42}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.pane_layout == "normal"
    assert loaded.pane_right_side == "list"


def test_old_pane_actions_removed_but_tolerated(tmp_path):
    # 前のペイン/次のペインは廃止され、配置切替アクションに置き換わった
    assert "next_pane" not in DEFAULT_ACTIONS
    assert "prev_pane" not in DEFAULT_ACTIONS
    assert DEFAULT_ACTIONS["pane_toggle_2_3"][0] == "F4"
    assert DEFAULT_ACTIONS["pane_right_switch"][0] == "Shift+F4"
    for name in ("pane_normal", "pane_two", "pane_columns3",
                 "pane_review_only"):
        assert name in DEFAULT_ACTIONS
    # 旧 keyconf.ini に残っていても壊れず、無視される
    ini = tmp_path / "keyconf.ini"
    ini.write_text("[Key]\nnext_pane = F4\nprev_pane = Shift+F4\n"
                   "close_tab = Ctrl+Shift+W\n"
                   "[Caption]\nnext_pane = 次のペイン\n",
                   encoding="utf-8")
    conf = KeyConf.load(ini)
    assert "next_pane" not in conf.keys
    assert conf.keys["close_tab"] == "Ctrl+Shift+W"
    assert conf.keys["pane_toggle_2_3"] == "F4"
    # 書き出しても旧アクションは復活しない
    conf.save(tmp_path / "out.ini")
    assert "next_pane" not in (tmp_path / "out.ini").read_text(
        encoding="utf-8")
    # 旧 mouse.dat の割り当ても落として他は残す
    mouse = tmp_path / "mouse.dat"
    mouse.write_text("←=next_pane\n→=next_tab\n", encoding="utf-8")
    assert load_gestures(mouse) == {"→": "next_tab"}


def test_wiring_static():
    """GUIを起動できない環境向けの配線検査（実機確認は別途）。"""
    menus = (ROOT / "src/openjane/menus.py").read_text(encoding="utf-8")
    assert "next_pane" not in menus and "prev_pane" not in menus
    assert "ペイン配置" in menus
    assert "pane_layout_actions" in menus
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    # 縦3列はドック分割、それ以外は通常のドック位置へ戻す
    assert "splitDockWidget" in windowops
    assert "TopDockWidgetArea" in windowops
    # 分離中ドックを引き戻さない
    assert "isFloating" in windowops
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "cycle_pane" not in app
    assert "self.review_pane = lower" in app
    # 起動時は window_state 復元の後に配置プリセットを当てる
    assert app.index("restoreState") < app.index("_apply_pane_layout()")
    # 2ペイン時の自動寄せ（スレを開いたらスレビュー）
    assert 'show_pane_right_side("review")' in app
    boardops = (ROOT / "src/openjane/boardops.py").read_text(
        encoding="utf-8")
    assert 'show_pane_right_side("list")' in boardops
