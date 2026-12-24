"""縦バー（縦メニュー・縦アイコン・縦アドレス／検索）のテスト。"""
import json
from pathlib import Path

from openjane.config import Settings
from openjane.windowlayout import (
    VERTICAL_BARS_COLLAPSED_WIDTH, VERTICAL_BARS_EXPANDED_WIDTH,
    VERTICAL_BARS_SIDES, migrate_vertical_bars,
    reset_layout_settings, sanitize_toolbar_area,
    sanitize_vertical_side, vertical_bars_width,
    vertical_close_is_user_close, vertical_dock_rescue_plan,
    vertical_main_minimum_transition,
    vertical_main_minimum_width,
    vertical_icon_action_names, vertical_panel_state,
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


def test_panel_state_and_width():
    # 閉じている間は細く、どちらか開くと入力欄の分だけ広い
    assert VERTICAL_BARS_COLLAPSED_WIDTH < 180  # 旧最小幅より細い
    assert vertical_bars_width(False, False) == \
        VERTICAL_BARS_COLLAPSED_WIDTH
    assert vertical_bars_width(True, False) == \
        VERTICAL_BARS_EXPANDED_WIDTH
    assert vertical_bars_width(False, True) == \
        VERTICAL_BARS_EXPANDED_WIDTH
    assert vertical_bars_width(True, True) == \
        VERTICAL_BARS_EXPANDED_WIDTH
    # アイコン大では列が切れない分だけ広く、小では細いまま
    assert vertical_bars_width(False, False, 32) == \
        VERTICAL_BARS_COLLAPSED_WIDTH + 8
    assert vertical_bars_width(False, False, 16) == \
        VERTICAL_BARS_COLLAPSED_WIDTH
    assert vertical_bars_width(False, False, "壊れた値") == \
        VERTICAL_BARS_COLLAPSED_WIDTH
    # 壊れた値は閉じている扱い
    assert vertical_panel_state("yes", 1) == (False, False)
    assert vertical_bars_width("yes", None) == \
        VERTICAL_BARS_COLLAPSED_WIDTH
    # 片方だけ切り替えても、もう片方は残る
    assert vertical_panel_state(False, True, "address", True) == \
        (True, True)
    assert vertical_panel_state(True, True, "search", False) == \
        (True, False)
    # 未知の欄名では勝手に開かない
    assert vertical_panel_state(False, False, "memo", True) == \
        (False, False)


def test_vertical_scroll_icons_always_at_end():
    # 横ツールバー構成に無くても ⇧／⇩ は末尾に必ず出る
    assert vertical_icon_action_names(
        ["check_new", "write"]) == [
            "check_new", "write", "scroll_top", "scroll_bottom"]
    # mtoolbar.txt で途中に指定しても重複せず末尾へそろう
    assert vertical_icon_action_names(
        ["scroll_bottom", "check_new", "scroll_top",
         "check_new"]) == [
            "check_new", "scroll_top", "scroll_bottom"]
    # 構成が空・壊れていても ⇧／⇩ だけは出る
    assert vertical_icon_action_names(None) == [
        "scroll_top", "scroll_bottom"]
    assert vertical_icon_action_names([None, 1, ""]) == [
        "scroll_top", "scroll_bottom"]


def test_config_roundtrip_and_legacy(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.vertical_bars_enabled = True
    settings.vertical_bars_side = "right"
    settings.vertical_hide_horizontal = False
    settings.vertical_address_open = True
    settings.vertical_search_open = False
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.vertical_bars_enabled is True
    assert loaded.vertical_bars_side == "right"
    assert loaded.vertical_hide_horizontal is False
    assert loaded.vertical_address_open is True
    assert loaded.vertical_search_open is False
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
    data["vertical_address_open"] = "yes"
    data["vertical_search_open"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.vertical_bars_enabled is False
    assert loaded.vertical_bars_side == "left"
    assert loaded.vertical_address_open is False
    assert loaded.vertical_search_open is False


def test_close_at_shutdown_is_not_user_close():
    # 通常の×閉じ（表示オン・適用済み・終了中でない）だけ
    # ユーザー操作として設定オフへ倒す
    assert vertical_close_is_user_close(
        True, False, True, False) is True
    # ソフト終了時のドック closeEvent では倒さない
    # （倒すと次回起動で縦バーが消える）
    assert vertical_close_is_user_close(
        True, False, True, True) is False
    # 適用中・起動適用前・既にオフでも倒さない
    assert vertical_close_is_user_close(
        True, True, True, False) is False
    assert vertical_close_is_user_close(
        True, False, False, False) is False
    assert vertical_close_is_user_close(
        False, False, True, False) is False
    assert vertical_close_is_user_close(
        None, False, True, False) is False


def test_startup_rescue_redocks_floating_or_tabified():
    # 起動時: 分離（ウィンドウ外へ一瞬出る）でもタブ化
    # （板一覧の裏へ回る）でも設定の側へ結合し直す
    assert vertical_dock_rescue_plan(
        True, True, False, True, True) == "redock"
    assert vertical_dock_rescue_plan(
        True, False, True, True, True) == "redock"
    assert vertical_dock_rescue_plan(
        True, False, True, False, True) == "redock"
    # 起動後: 意図的な分離・前面タブは勝手に戻さない
    assert vertical_dock_rescue_plan(
        True, True, False, True, False) == "show"
    assert vertical_dock_rescue_plan(
        True, False, True, True, False) == "show"
    # 左右を変えた分離と、裏へ回って見えないタブは出し直す
    assert vertical_dock_rescue_plan(
        True, True, False, True, False, True) == "redock"
    assert vertical_dock_rescue_plan(
        True, False, True, False, False) == "redock"
    # 通常表示とオフ
    assert vertical_dock_rescue_plan(
        True, False, False, True, True) == "show"
    assert vertical_dock_rescue_plan(
        False, True, True, False, True) == "hide"
    assert vertical_dock_rescue_plan(
        None, True, False, True, True) == "hide"


def test_main_minimum_width_keeps_vertical_visible():
    # 小さい窓でも縦バー＋中央最小幅までは縮めさせない
    assert vertical_main_minimum_width(True, False, False) == \
        VERTICAL_BARS_COLLAPSED_WIDTH + 240 + 24
    assert vertical_main_minimum_width(True, True, False) == \
        VERTICAL_BARS_EXPANDED_WIDTH + 240 + 24
    assert vertical_main_minimum_width(
        True, False, False, 32) == \
        VERTICAL_BARS_COLLAPSED_WIDTH + 8 + 240 + 24
    assert vertical_main_minimum_width(False, True, True) == 0
    assert vertical_main_minimum_width(None, False, False) == 0


def test_main_minimum_transition_releases_excess():
    collapsed = vertical_main_minimum_width(True, False, False)
    expanded = vertical_main_minimum_width(True, True, False)
    # 初回適用と、欄を開いたときの拡大
    assert vertical_main_minimum_transition(
        0, 0, collapsed) == (collapsed, collapsed)
    assert vertical_main_minimum_transition(
        collapsed, collapsed, expanded) == (expanded, expanded)
    # 欄を閉じたら自分が当てた分だけ下げ、窓を細くできる
    assert vertical_main_minimum_transition(
        expanded, expanded, collapsed) == (collapsed, collapsed)
    # オフ／分離（要求0）で解除
    assert vertical_main_minimum_transition(
        collapsed, collapsed, 0) == (0, 0)
    # 他の理由で付いた大きい最小幅は消さない・下げない
    assert vertical_main_minimum_transition(
        900, collapsed, expanded) == (900, expanded)
    assert vertical_main_minimum_transition(
        900, expanded, 0) == (900, 0)
    # 壊れた値は要求なしとして扱う
    assert vertical_main_minimum_transition(
        collapsed, collapsed, "壊れた値") == (0, 0)
    assert vertical_main_minimum_transition(
        None, None, collapsed) == (collapsed, collapsed)


def test_reset_layout_turns_vertical_off():
    settings = Settings()
    settings.vertical_bars_enabled = True
    settings.vertical_bars_side = "right"
    settings.vertical_hide_horizontal = False
    settings.vertical_address_open = True
    settings.vertical_search_open = True
    settings.theme = "dark"
    reset_layout_settings(settings)
    assert settings.vertical_bars_enabled is False
    assert settings.vertical_bars_side == "left"
    assert settings.vertical_hide_horizontal is True
    assert settings.vertical_address_open is False
    assert settings.vertical_search_open is False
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
    # スレ内検索も縦検索欄にある（前後・抽出・オプション付き）
    assert "vertical_find_edit" in vertical
    assert "vertical_find_prev_button" in vertical
    assert "vertical_find_next_button" in vertical
    assert "vertical_find_extract_button" in vertical
    assert "vertical_find_extract_tree_button" in vertical
    assert "_on_vertical_find_changed" in vertical
    assert "_find_from_vertical" in vertical
    assert "build_find_option_widgets" in vertical
    assert "dockLocationChanged.connect" in vertical
    assert "visibilityChanged.connect" in vertical
    assert "on_user_close" in vertical
    # メニュー列とアイコン列が分離して横並び（2列）
    assert "vertical_menu_column" in vertical
    assert "vertical_icon_column" in vertical
    assert "columns.addWidget(menu_column" in vertical
    assert "columns.addWidget(icon_column" in vertical
    # アドレス／検索は開閉式で、開閉が幅へ反映される
    assert "vertical_address_toggle" in vertical
    assert "vertical_search_toggle" in vertical
    assert "vertical_address_panel" in vertical
    assert "vertical_search_panel" in vertical
    assert "set_vertical_panel_open" in vertical
    assert "ensure_vertical_panel_open" in vertical
    assert "reset_vertical_bars" in vertical
    # ⇧／⇩ は既存の先頭／末尾移動アクションを共有する
    assert "vertical_icon_action_names" in vertical
    assert "vertical_scroll_buttons" in vertical
    assert "action.changed.connect" in vertical
    assert "_sync_vertical_scroll_button" in vertical
    # Alt+A は横バーを出し直さず縦アドレス欄を開閉する
    assert 'set_vertical_panel_open("address", opened)' in vertical
    # 旧い太い最小幅は残っていない
    assert "setMinimumWidth(180)" not in vertical
    assert "setMinimumWidth(168)" not in vertical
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
    # 終了フラグはバックアップ復元直後の早期returnより前に
    # 立て、縦バーの×判定がそれを見る（終了で消えない）
    assert app.index("self._app_closing = True") < \
        app.index("_backup_restored_pending")
    assert "vertical_close_is_user_close" in vertical
    assert "_app_closing" in vertical
    # 終了処理中（closingDown）のドックcloseでもオフに倒さない
    assert "closingDown()" in vertical
    # 起動復元から縦バーを外し、configを正として結合し直す
    # （分離ドックがウィンドウ外へ一瞬出て消えない）
    assert "detach_vertical_bars_for_restore" in vertical
    assert "removeDockWidget(dock)" in vertical
    assert "vertical_dock_rescue_plan" in vertical
    assert "tabifiedDockWidgets(dock)" in vertical
    assert "Qt.Orientation.Horizontal" in vertical
    assert "_rescue_vertical_bars" in vertical
    assert "_vertical_rescue_attempts" in vertical
    assert "_sync_vertical_main_minimum_width" in vertical
    # 分離・結合でも最小幅と左右を取り込む
    assert "topLevelChanged.connect" in vertical
    # Qt既定ポップアップの表示トグルで設定と食い違う
    # 隠し方／出し方をさせない
    assert "def createPopupMenu" in vertical
    assert "removeAction(dock.toggleViewAction())" in vertical
    # ×閉じでもメイン窓の最小幅要求を外す
    closed = vertical[vertical.index(
        "def _on_vertical_bars_closed"):]
    assert "_sync_vertical_main_minimum_width()" in closed
    # 保存失敗の理由を成功メッセージで上書きしない
    assert "def _save_vertical_bars_settings(self) -> bool" \
        in vertical
    assert vertical.count(
        "if not self._save_vertical_bars_settings():") >= 3
    assert app.index("detach_vertical_bars_for_restore()") < \
        app.index("self.restoreState(") < \
        app.index("apply_vertical_bars(startup=True)")
    # ドラッグで移した左右はその場で保存し、起動復元中の
    # 移動では config の左右を上書きしない
    assert "if self.capture_vertical_bars():" in vertical
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    # 「すべて戻す」で左へ戻す移動が右配置を上書きしない
    reattach = windowops[windowops.index("def reattach_all"):]
    reattach = reattach[:reattach.index("def detach_tab")]
    assert reattach.index("_applying_vertical_bars = True") < \
        reattach.index("LeftDockWidgetArea,") < \
        reattach.index("_applying_vertical_bars = False")
    settings = (ROOT / "src/openjane/settings_dialog.py").read_text(
        encoding="utf-8")
    assert "vertical_bars_check" in settings
    assert "vertical_side_combo" in settings
    assert "vertical_hide_horizontal_check" in settings
    assert "vertical_address_open_check" in settings
    assert "vertical_search_open_check" in settings
    # 閉じた検索欄へのフォーカス経路は開いてから当てる
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    assert viewops.count(
        'ensure_vertical_panel_open("search")') >= 2
    contextmenus = (
        ROOT / "src/openjane/contextmenus.py").read_text(
            encoding="utf-8")
    assert 'ensure_vertical_panel_open("search")' in contextmenus
    # 配置初期化は縦バー自体も隠して開閉・幅を戻す
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    assert "reset_vertical_bars" in windowops
    assert "toolbar_area_combos" not in settings
    keyconf = (ROOT / "src/openjane/keyconf.py").read_text(
        encoding="utf-8")
    assert '"toggle_vertical_bars": ("",' in keyconf


def test_vertical_find_sync_wiring():
    # 縦スレ内検索と横Ctrl+Fバーの双方向同期・隣接経路
    vertical = (ROOT / "src/openjane/verticalbars.py").read_text(
        encoding="utf-8")
    # 縦→横は鏡写し（横側のeditTextChangedで検索が1回走る）、
    # 横→縦も鏡写し接続がある
    assert "_mirror_vertical_text(find, text)" in vertical
    assert "find.editTextChanged.connect" in vertical
    assert "self.vertical_find_edit" in vertical
    # 横バーを隠すときスレ内検索バーも隠す（解除はしない）
    assert 'getattr(self, "find_bar", None)' in vertical
    findops = (ROOT / "src/openjane/findops.py").read_text(
        encoding="utf-8")
    # 抽出ボタンは横・縦の両方を同期する
    assert "_find_extract_buttons" in findops
    assert "vertical_find_extract_button" in findops
    assert "vertical_find_extract_tree_button" in findops
    # Ctrl+Fは縦欄へ、抽出メニューも横バーを出し直さない
    assert "_vertical_find_available" in findops
    assert 'ensure_vertical_panel_open("search")' in findops
    # 縦欄の語を明示的に受け、F3も開いた縦欄の語を優先する
    assert "query: str | None = None" in findops
    assert "vertical.currentText().strip()" in findops
    inputops = (ROOT / "src/openjane/inputops.py").read_text(
        encoding="utf-8")
    # Esc／Shift+Enterは縦欄でも効く
    assert "vertical_find_edit" in inputops
    assert "_find_from_vertical(False)" in inputops
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    # Ctrl+Fのフォーカス判定と色・フォント適用に縦欄が入る
    assert viewops.count("vertical_find_edit") >= 3
    app = (ROOT / "src/openjane/app.py").read_text(encoding="utf-8")
    # 検索履歴の候補更新にも縦欄が入る
    assert 'getattr(self, "vertical_find_edit", None)' in app
    threadops = (ROOT / "src/openjane/threadops.py").read_text(
        encoding="utf-8")
    # タブ切替で抽出語を横欄へ写したら縦欄へも写す
    assert "vertical_find_edit" in threadops


def test_adjacent_entry_points_do_not_bypass_vertical_settings():
    # 2026-12-23夜の隣接監査。縦バー本体だけでなく、横バーを
    # 出し直す入口・タブ化して裏へ回った縦バー・すべて戻す
    # 経路が設定と食い違わないことを固定する
    vertical = (ROOT / "src/openjane/verticalbars.py").read_text(
        encoding="utf-8")
    # 右クリック既定メニュー: 横非表示設定中は横バーの
    # 表示トグルも出さない（併用・縦オフでは残す判定）
    popup = vertical[vertical.index("def createPopupMenu"):]
    popup = popup[:popup.index("def _horizontal_bars")]
    assert "vertical_visibility_plan" in popup
    assert "== (True, False)" in popup
    assert "menu.removeAction(bar.toggleViewAction())" in popup
    # 表示メニューのスレ一覧検索バーは生の表示トグルでなく
    # 縦使用中は縦検索欄へ寄せる共通アクションを使う
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert 'view_menu.addAction(a["list_search_bar"])' in menus
    assert "list_search_bar.toggleViewAction()" not in menus
    # タブ化して裏へ回った縦バーでも Ctrl+F／Alt+A／
    # スレ一覧検索は横バーへフォールバックせず前面へ出す
    ensure = vertical[vertical.index(
        "def ensure_vertical_panel_open"):]
    ensure = ensure[:ensure.index("def reset_vertical_bars")]
    assert "dock.show()" in ensure
    assert "dock.raise_()" in ensure
    assert "_vertical_bars_enabled()" in ensure
    available = vertical[vertical.index(
        "def _vertical_find_available"):]
    available = available[:available.index(
        "def _sync_vertical_scroll_button")]
    assert "dock.isVisible()" not in available
    alt_a = vertical[vertical.index(
        "def toggle_horizontal_bar"):]
    alt_a = alt_a[:alt_a.index("def capture_vertical_bars")]
    assert "dock is not None and dock.isVisible()" not in alt_a
    assert "dock.raise_()" in alt_a
    contextmenus = (
        ROOT / "src/openjane/contextmenus.py").read_text(
            encoding="utf-8")
    toggle_list = contextmenus[contextmenus.index(
        "def toggle_list_search_bar_action"):]
    toggle_list = toggle_list[:toggle_list.index(
        "def ref_tree_off_action")]
    assert "vertical_bars_enabled" in toggle_list
    assert "vertical_bars_dock.isVisible()" not in toggle_list
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    # 一覧検索の開閉は共通ヘルパーへ移したのでそちらも含める
    search_bar = viewops[viewops.index(
        "def _toggle_list_search_surface"):]
    search_bar = search_bar[:search_bar.index(
        "def focus_search")]
    assert "vertical_bars_enabled" in search_bar
    assert "vertical_bars_dock.isVisible()" not in search_bar
    # 隠れている間に幅条件が変わったら、次に表示するとき
    # 標準幅を当て直す（古い幅のまま残さない）
    sync_width = vertical[vertical.index(
        "def _sync_vertical_bars_width"):]
    sync_width = sync_width[:sync_width.index(
        "def _sync_vertical_main_minimum_width")]
    assert "if dock.isHidden():" in sync_width
    assert "self._vertical_width_applied = False" in sync_width
    # 配置初期化の結合し直しも適用中として扱い、左右を
    # 結合先で上書きしない
    reset = vertical[vertical.index("def reset_vertical_bars"):]
    reset = reset[:reset.index("def _connect_vertical_field_sync")]
    assert reset.index("_applying_vertical_bars = True") < \
        reset.index("addDockWidget") < \
        reset.index("_applying_vertical_bars = False")
    # 「すべて戻す」で閉じていたビューアを開かない。
    # ビューア処理が縦バーの有無やループ変数に依存しない
    windowops = (ROOT / "src/openjane/windowops.py").read_text(
        encoding="utf-8")
    reattach = windowops[windowops.index("def reattach_all"):]
    reattach = reattach[:reattach.index("def detach_tab")]
    assert "viewer_was_visible" in reattach
    assert reattach.index("viewer_was_visible") < \
        reattach.index('getattr(self, "vertical_bars_dock"')
    assert "if dock is self.viewer_dock" not in reattach
    # ループ変数 dock の表示（ビューアだけ無条件表示）に戻さない
    assert "\n                dock.show()" not in reattach
