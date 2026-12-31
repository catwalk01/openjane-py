"""板のソート（更新時の並び）設定の回帰テスト。

Janeの設定画面の「板のソート」に相当。既定は番号順で、
勢い・since・タイトル順やカラムソート維持も選べる。
GUIはVMで起動できないため、設定の実ロードと純粋ロジック、
ソース上の不変条件で確認する。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.list_order import board_sort_target, sanitize_board_sort

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_default_number_and_choices(tmp_path):
    assert Settings().list_sort_on_reload == "number"
    assert board_sort_target("number") == (0, False)
    assert board_sort_target("momentum") == (6, True)
    assert board_sort_target("since") == (5, True)
    assert board_sort_target("title") == (1, False)
    assert board_sort_target("keep") is None
    assert sanitize_board_sort("bogus") == "number"
    path = tmp_path / "config.json"
    for value in ("momentum", "since", "title", "keep"):
        path.write_text(json.dumps(
            {"list_sort_on_reload": value}), encoding="utf-8")
        assert Settings.load(path).list_sort_on_reload == value
    path.write_text(json.dumps(
        {"list_sort_on_reload": "off"}), encoding="utf-8")
    assert Settings.load(path).list_sort_on_reload == "number"


def test_old_boolean_setting_migrates(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(
        {"list_sort_reset_on_reload": False}), encoding="utf-8")
    assert Settings.load(path).list_sort_on_reload == "keep"
    path.write_text(json.dumps(
        {"list_sort_reset_on_reload": True}), encoding="utf-8")
    assert Settings.load(path).list_sort_on_reload == "number"


def test_reset_runs_at_board_update_entry():
    boardops = _src("boardops.py")
    load = boardops[boardops.index("    def load_board(self"):]
    load = load[:load.index("    def _subject_fetch_guard")]
    # 過去ログタブ・$LIST仮想板の早期returnより後、取得開始前。
    # subject同一で詰め直し省略／304でも戻る入口に置く
    assert load.index("_show_past_log_list") < \
        load.index("_reset_thread_list_sort_on_update(board.url)")
    assert load.index(
        "_reset_thread_list_sort_on_update(board.url)") < \
        load.index("load_subject()")
    helper = boardops[
        boardops.index("def _reset_thread_list_sort_on_update"):]
    helper = helper[:helper.index("    def reload_thread_list")]
    assert "board_sort_target" in helper
    assert "table.sortItems(column, order)" in helper
    # 選択・絞り込み・スクロール・新着上位はソート後始末で保つ
    assert "_remember_thread_selection()" in helper
    assert "_after_thread_sort()" in helper


def test_setting_surfaces():
    # 設定画面・スレ覧メニュー・キー／ジェスチャ割当が同じ設定
    dialog = _src("settings_dialog.py")
    assert "板のソート（更新時の並び）" in dialog
    assert "self.list_sort_combo" in dialog
    assert "settings.list_sort_on_reload" in dialog
    menus = _src("menus.py")
    assert '"list_sort_reset_toggle"' in menus
    assert "cycle_list_sort_on_reload" in menus
    assert '"list_sort_reset_toggle"' in _src("keyconf.py")
