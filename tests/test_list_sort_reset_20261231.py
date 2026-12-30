"""スレ一覧更新時の番号順リセット設定の回帰テスト。

既定はJane式に更新で番号昇順へ戻し、設定オフでカラム
ソートを維持する。GUIはVMで起動できないため、設定の
実ロードとソース上の不変条件で確認する。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_default_is_reset_and_explicit_off_keeps_sort(tmp_path):
    assert Settings().list_sort_reset_on_reload is True
    path = tmp_path / "config.json"
    path.write_text(json.dumps(
        {"list_sort_reset_on_reload": False}), encoding="utf-8")
    assert Settings.load(path).list_sort_reset_on_reload is False
    # 手編集の壊れた値では既定（番号順へ戻す）へ寄せる
    path.write_text(json.dumps(
        {"list_sort_reset_on_reload": "off"}), encoding="utf-8")
    assert Settings.load(path).list_sort_reset_on_reload is True


def test_reset_runs_at_board_update_entry():
    boardops = _src("boardops.py")
    load = boardops[boardops.index("    def load_board(self"):]
    load = load[:load.index("    def _subject_fetch_guard")]
    # 過去ログタブ・$LIST仮想板の早期returnより後、取得開始前。
    # subject同一で詰め直し省略／304でも戻る入口に置く
    assert load.index("_show_past_log_list") < \
        load.index("_reset_thread_list_sort_on_update()")
    assert load.index("_reset_thread_list_sort_on_update()") < \
        load.index("load_subject()")
    helper = boardops[
        boardops.index("def _reset_thread_list_sort_on_update"):]
    helper = helper[:helper.index("    def reload_thread_list")]
    assert "list_sort_reset_on_reload" in helper
    assert "sortItems(0, Qt.SortOrder.AscendingOrder)" in helper
    # 選択・絞り込み・スクロール・新着上位はソート後始末で保つ
    assert "_remember_thread_selection()" in helper
    assert "_after_thread_sort()" in helper


def test_setting_surfaces_stay_in_sync():
    # 設定画面・スレ覧メニュー・キー／ジェスチャ割当が同じ設定
    dialog = _src("settings_dialog.py")
    assert "スレ一覧の更新時に番号順へ並べ直す" in dialog
    assert "settings.list_sort_reset_on_reload = \\" in dialog
    menus = _src("menus.py")
    assert '"list_sort_reset_toggle"' in menus
    assert "list_sort_reset_action.setCheckable(True)" in menus
    assert '"list_sort_reset_toggle"' in _src("keyconf.py")
    # 設定保存後にメニューのチェックも同期する
    assert "list_sort_reset_action" in _src("app.py")
