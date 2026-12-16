"""タブ色設定（Xeno「タブ色」相当）のテスト。

QtWidgets はこの VM で import できない（libEGL なし）ため、
tabcolors.py の純粋ロジックと、配線の静的検査で確認する。
setTabTextColor / setTabIcon / QRadioButton.toggled が実在する
ことは PySide6 スタブ（QtWidgets.pyi）で確認済み。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.tabcolors import (  # noqa: E402
    TAB_STATE_KEYS, board_tab_state, default_tab_colors,
    default_text_color, resolve_tab_color, sanitize_tab_colors,
    theme_tab_defaults, thread_tab_state)

SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_states_cover_screenshot():
    assert TAB_STATE_KEYS == [
        "default", "loading", "log_broken", "write_ng",
        "unfetched", "new", "important", "auto_reload"]


def test_sanitize_fills_and_drops_broken():
    out = sanitize_tab_colors({
        "mode": "custom", "display": "mark",
        "active": {"new": "#FF0000", "loading": "red;evil",
                   "unknown": "#000000"},
        "inactive": "not-a-dict",
    })
    assert out["mode"] == "custom"
    assert out["display"] == "mark"
    assert out["active"]["new"] == "#ff0000"
    # 壊れた色・欠けた状態は既定で補う（全状態そろう）
    defaults = default_tab_colors()
    assert out["active"]["loading"] == defaults["active"]["loading"]
    assert out["inactive"] == defaults["inactive"]
    assert set(out["active"]) == set(TAB_STATE_KEYS)
    assert "unknown" not in out["active"]
    # 壊れた全体は既定（おまかせ・文字色）
    assert sanitize_tab_colors(None) == defaults
    assert sanitize_tab_colors({"mode": "x", "display": "y"}) == defaults


def test_resolve_auto_uses_theme_custom_uses_stored():
    colors = sanitize_tab_colors({
        "mode": "custom",
        "active": {"new": "#123456"},
        "inactive": {"new": "#654321"}})
    assert resolve_tab_color(colors, "dark", True, "new") == "#123456"
    assert resolve_tab_color(colors, "dark", False, "new") == "#654321"
    colors["mode"] = "auto"
    # おまかせはテーマ既定（ダークは明るい青）
    assert resolve_tab_color(colors, "dark", True, "new") == \
        theme_tab_defaults("dark")["active"]["new"]
    assert resolve_tab_color(colors, "light", False, "default") == \
        "#5a6068"
    assert default_text_color("dark", True) == "#ffffff"
    assert default_text_color("light", False) == "#5a6068"


def test_thread_state_priority():
    assert thread_tab_state() == "default"
    assert thread_tab_state(auto_reload=True) == "auto_reload"
    assert thread_tab_state(unfetched=True, auto_reload=True) == \
        "unfetched"
    assert thread_tab_state(important=True, unfetched=True) == \
        "important"
    assert thread_tab_state(unread=3, important=True) == "new"
    assert thread_tab_state(write_ng=True, unread=3) == "write_ng"
    assert thread_tab_state(log_broken=True, write_ng=True) == \
        "log_broken"
    assert thread_tab_state(loading=True, log_broken=True) == "loading"


def test_board_state():
    assert board_tab_state() == "default"
    assert board_tab_state(auto_reload=True) == "auto_reload"
    assert board_tab_state(has_unread=True, auto_reload=True) == "new"
    assert board_tab_state(loading=True, has_unread=True) == "loading"


def test_settings_roundtrip_and_sanitize(tmp_path):
    settings = Settings()
    settings.tab_colors = sanitize_tab_colors({
        "mode": "custom", "display": "mark",
        "active": {"important": "#abcdef"}})
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.tab_colors["mode"] == "custom"
    assert loaded.tab_colors["display"] == "mark"
    assert loaded.tab_colors["active"]["important"] == "#abcdef"
    # 手編集で壊れていても既定へ寄る
    path.write_text('{"tab_colors": {"mode": "x",'
                    ' "active": {"new": "evil"}}}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.tab_colors == default_tab_colors()


def test_state_materials_wiring():
    ops = _src("tabcolorops.py")
    # 材料: 取得中集合・既読・人気レス閾値・オートリロード
    assert "_refreshing_threads" in ops
    assert "_loading_boards" in ops
    assert "read_count" in ops
    assert "popular_threshold" in ops
    assert "anchor_counts" in ops
    assert "auto_reload" in ops
    # 書き込み不可: DAT落ち/過去ログ/1000レス
    assert "dat_dropped" in ops
    assert "_RES_LIMIT = 1000" in ops
    # 文字色(Style型)=setTabTextColor、マーク(View型)=●アイコン
    assert "setTabTextColor" in ops
    assert "setTabIcon" in ops
    assert '"mark"' in ops
    # スレ・板・左タブ・多段ボタン全部へ当てる
    assert "thread_tabs_b" in ops
    assert "board_tabs" in ops
    assert "left_tabs" in ops
    assert "thread_multi_bar_b" in ops


def test_thread_flags_set_and_cleared():
    threadops = _src("threadops.py")
    # DAT落ち（ローカル/過去ログ）で書き込み不可フラグ
    assert threadops.count("thread.dat_dropped = True") >= 2
    # 取得失敗・空dat・dat作り直し検出でログ破損フラグ
    assert threadops.count("thread.log_broken = True") >= 3
    # 正常取得でだけ下ろす（DAT落ちローカル表示中は残す）
    assert "if not fail_note:" in threadops
    model = _src("model.py")
    assert "dat_dropped: bool = False" in model
    assert "log_broken: bool = False" in model
    # 重複タブにもフラグを引き継ぐ
    assert "dat_dropped=thread.dat_dropped" in _src("contextmenus.py")


def test_subject_sync_for_unfetched_and_board_new():
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def _show_subject"):]
    body = body[:body.index("def _thread_list_scroll")]
    # subject の既知レス数で開いているタブを更新（未取得/新着判定）
    assert "open_thread.res_count = max(" in body
    assert "_board_unread[board.url]" in body
    assert "has_fetched_unread(" in body


def test_settings_page_and_immediate_apply():
    dialog = _src("settings_dialog.py")
    assert 'add_page("外観", "タブ色"' in dialog
    for label in ("タブの背景色のモード", "おまかせ", "カスタム",
                  "状態の表示", "マーク(View型)", "文字色(Style型)",
                  "アクティブタブ", "非アクティブタブ",
                  "タブ色を既定に戻す"):
        assert label in dialog, label
    assert "QColorDialog.getColor" in dialog
    assert "settings.tab_colors = sanitize_tab_colors" in dialog
    app = _src("app.py")
    # 保存・起動・定期・オートリロード切替で即反映
    assert app.count("self.refresh_tab_colors()") >= 3
    assert "_tab_color_timer" in app
    assert "TabColorOpsMixin" in app
    # テーマ切替でもおまかせ色が追随する
    viewops = _src("viewops.py")
    theme_body = viewops[viewops.index("def apply_theme"):]
    theme_body = theme_body[:theme_body.index("def apply_area_styles")]
    assert "refresh_tab_colors" in theme_body


def test_theme_qss_does_not_override_tab_text_color():
    # QSS の QTabBar::tab color は setTabTextColor を上書きするので
    # テーマには入れない（既定色は tabcolorops が当てる）
    theme = _src("theme.py")
    for line in theme.splitlines():
        if "QTabBar::tab" in line:
            assert "color:" not in line
    assert "color: #5a6068; }" not in theme.split("QTabBar::tab")[1] \
        .split("}")[0]
    # 色・フォントの文字色もタブバーへは当てない（状態色が正）
    viewops = _src("viewops.py")
    assert 'style["font_color"] = ""' in viewops


def test_multi_row_appearance_and_lock_coexist():
    tabbar = _src("tabbar.py")
    assert "tab_appearance" in tabbar
    assert "_apply_appearance" in tabbar
    # 署名に状態色を含める（ポーリングで状態変化を拾う）
    assert "self._appearance(i)" in tabbar
    # ロック🔒はテキスト側に残る
    assert '"🔒 " + text' in tabbar
    viewops = _src("viewops.py")
    assert "board_multi_bar.tab_appearance" in viewops
    assert "thread_multi_bar.tab_appearance" in viewops
    assert "bar_b.tab_appearance" in viewops
