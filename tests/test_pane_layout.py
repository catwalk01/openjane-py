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


def test_layout_for_visibility_manual_toggle():
    from openjane.pane_layout import layout_for_visibility
    # 手動表示/非表示の結果がプリセットに一致すれば配置として拾える
    assert layout_for_visibility(True, True, True) == ("normal", "list")
    # 縦3列のまま全部表示なら縦3列を保つ
    assert layout_for_visibility(True, True, True, "columns3") == \
        ("columns3", "list")
    assert layout_for_visibility(True, True, False) == \
        ("two_pane", "list")
    assert layout_for_visibility(True, False, True) == \
        ("two_pane", "review")
    assert layout_for_visibility(False, False, True) == \
        ("review_only", "list")
    # プリセットにない組み合わせは None（勝手に配置を書き換えない）
    assert layout_for_visibility(False, True, True) is None
    assert layout_for_visibility(False, True, False) is None
    assert layout_for_visibility(True, False, False) is None
    assert layout_for_visibility(False, False, False) is None


def test_pane_adjacent_wiring_static():
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    # 手動トグル同期・フォーカス救済・分離トグル
    assert "_on_pane_dock_visibility" in windowops
    assert "_rescue_pane_focus" in windowops
    assert "def toggle_detach_pane" in windowops
    assert "_applying_pane_layout" in windowops
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    assert "visibilityChanged.connect" in app
    # 2ペイン時の自動寄せが開く経路に漏れていない
    # （お気に入り板/ログ一覧/新着1件/キー/ドロップ/タブ移動/レス移動）
    # 自動寄せは app.py と入力/スレのミックスインに分散している
    combined = app + (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8") + (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8") + (ROOT / "src/openjane/pastlog.py").read_text(
        encoding="utf-8")  # ログ一覧は pastlog 側
    # 明示的に一覧を開く経路は ensure（隠れたペインも出す）
    assert combined.count("ensure_thread_list_visible()") >= 3
    assert combined.count('show_pane_right_side("review")') >= 6
    boardops = (ROOT / "src/openjane/boardops.py").read_text(
        encoding="utf-8")
    # アドレスバー等で板を開くときは一覧側へ寄る
    # （スレ一覧の更新だけでは寄せない。下の回帰テスト参照）
    assert boardops.count("ensure_thread_list_visible()") >= 3
    contextmenus = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    assert 'show_pane_right_side("list")' in contextmenus
    assert 'show_pane_right_side("review")' in contextmenus
    menus = (ROOT / "src/openjane/menus.py").read_text(encoding="utf-8")
    # 履歴から開くときもスレビューへ寄る／分離は専用処理を通る
    assert "_open_thread_from_list" in menus
    assert "toggle_detach_pane" in menus
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert 'show_pane_right_side("list")' in viewops
    # スレ内検索（findopsへ移行）でもスレビューへ寄る
    findops = (ROOT / "src/openjane/findops.py").read_text(
        encoding="utf-8")
    assert 'show_pane_right_side("review")' in findops


def test_pane_sizes_sanitize_and_roundtrip(tmp_path):
    from openjane.pane_layout import sanitize_pane_sizes
    assert sanitize_pane_sizes([300, 500]) == [300, 500]
    assert sanitize_pane_sizes(None) == [260, 420]
    assert sanitize_pane_sizes(["x", True]) == [260, 420]
    # 小さすぎ/大きすぎは挟み込む
    assert sanitize_pane_sizes([10, 99999]) == [140, 3000]
    assert sanitize_pane_sizes([300]) == [300, 420]
    path = tmp_path / "config.json"
    Settings(pane_layout="columns3",
             pane_columns3_widths=[310, 520]).save(path)
    loaded = Settings.load(path)
    assert loaded.pane_columns3_widths == [310, 520]
    path.write_text('{"pane_columns3_widths": "wide",'
                    ' "pane_normal_sizes": [1, 2]}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.pane_columns3_widths == [260, 420]
    assert loaded.pane_normal_sizes == [140, 240]


def test_columns3_drag_wiring_static():
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    # 縦3列は入れ子ドック。許可しないと境界ドラッグで幅を変えられない
    assert "AllowNestedDocks" in app
    assert "setDockOptions" in app
    # 中身の最小幅が境界ドラッグを止めない
    assert "self.thread_table.setMinimumWidth(0)" in app
    assert "lower.setMinimumWidth(240)" in app
    # 終了時にドラッグした幅を取り込んでから設定を保存する
    assert app.index("_capture_pane_sizes()") < \
        app.index('self.settings.save(self.config_dir / "config.json")',
                  app.index("def closeEvent"))
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    assert "def _capture_pane_sizes" in windowops
    assert "def _restore_pane_sizes" in windowops
    assert "_applied_pane_layout" in windowops
    assert "pane_columns3_widths" in windowops
    # 配置切替前に取り込み、適用後に当て直す（遅延分も含む）
    assert windowops.index("_capture_pane_sizes()") < \
        windowops.index("self.settings.pane_layout = layout")
    assert "QTimer.singleShot" in windowops
    theme = (ROOT / "src/openjane/theme.py").read_text(encoding="utf-8")
    # ドック境界・スプリッタの掴み代を確保する（1pxだと掴めない）
    assert theme.count("QMainWindow::separator") >= 2
    assert "width: 6px" in theme


def test_manual_board_hide_persists_as_override(tmp_path):
    """板一覧だけ隠す組み合わせはプリセットに無いが保存される。"""
    from openjane.pane_layout import (effective_pane_visibility,
                                      manual_pane_state,
                                      sanitize_pane_visible_override)
    # 通常配置で板一覧だけ非表示 → 配置は変えず上書き False
    assert manual_pane_state(False, True, True) == \
        ("normal", "list", False, None)
    assert effective_pane_visibility(
        "normal", "list", False, None) == \
        {"board": False, "list": True, "review": True}
    # 縦3列・2ペインでも同じ
    assert manual_pane_state(False, True, True, "columns3") == \
        ("columns3", "list", False, None)
    assert manual_pane_state(False, True, False, "two_pane") == \
        ("two_pane", "list", False, None)
    # プリセットに一致する組み合わせは従来どおり配置として保存
    assert manual_pane_state(False, False, True) == \
        ("review_only", "list", None, None)
    assert manual_pane_state(True, True, True) == \
        ("normal", "list", None, None)
    # ピン留めで出ている板一覧は手動表示として上書きしない
    assert manual_pane_state(
        True, True, True, "review_only", board_pinned=True)[2] is None
    # 全部隠れる組み合わせでもスレビューは出る
    assert effective_pane_visibility(
        "two_pane", "list", False, False)["review"] is True
    # 壊れた上書き値は「上書きなし」
    for broken in ("yes", 1, 0, [], {}):
        assert sanitize_pane_visible_override(broken) is None
    assert sanitize_pane_visible_override(True) is True
    assert sanitize_pane_visible_override(False) is False
    # config 往復（再起動相当）
    path = tmp_path / "config.json"
    Settings(pane_board_visible=False).save(path)
    loaded = Settings.load(path)
    assert loaded.pane_board_visible is False
    assert loaded.pane_list_visible is None
    path.write_text('{"pane_board_visible": "yes",'
                    ' "pane_list_visible": 0}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.pane_board_visible is None
    assert loaded.pane_list_visible is None


def test_manual_hide_wiring_static():
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    # 起動・再適用では上書きを当て、手動切替では保存する
    assert "effective_pane_visibility(" in windowops
    assert "manual_pane_state(" in windowops
    assert "再起動後も保たれます" in windowops
    # 明示的なプリセット切替では上書きを消す
    assert windowops.count("pane_board_visible = None") >= 1
    # 終了時の閉じ通知で保存し直さない
    assert "_app_closing" in windowops
    hover = (ROOT / "src/openjane/boardhoverops.py").read_text(
        encoding="utf-8")
    assert "_app_closing" in hover
    assert "from_layout" in hover
