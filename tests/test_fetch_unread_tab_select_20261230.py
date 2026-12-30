"""未読タブ選択で新着取得する設定の回帰テスト。

判定は純粋ロジックを直接、GUI配線は既存テストと同じく
ソース検査で確認する（このVMはlibEGLなしでGUI起動不可）。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.list_order import should_fetch_unread_tab

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_should_fetch_only_unread_when_enabled():
    base = dict(enabled=True, read=10, total=15)
    assert should_fetch_unread_tab(**base) is True
    # 既定オフ相当・未読なし・未取得（read=0）は取得しない
    assert should_fetch_unread_tab(
        **{**base, "enabled": False}) is False
    assert should_fetch_unread_tab(
        **{**base, "total": 10}) is False
    assert should_fetch_unread_tab(
        **{**base, "read": 0}) is False
    # 終端・取得中・復元中・取得先なしでは無駄取得しない
    for key in ("terminal", "refreshing", "restoring"):
        assert should_fetch_unread_tab(
            **{**base, key: True}) is False
    assert should_fetch_unread_tab(
        **{**base, "fetchable": False}) is False


def test_setting_default_off_and_roundtrip(tmp_path):
    assert Settings().fetch_unread_on_tab_select is False
    path = tmp_path / "config.json"
    Settings(fetch_unread_on_tab_select=True).save(path)
    assert Settings.load(path).fetch_unread_on_tab_select is True
    # 手編集で壊れた値は既定（オフ）へ寄せる
    path.write_text(
        json.dumps({"fetch_unread_on_tab_select": "yes"}),
        encoding="utf-8")
    assert Settings.load(path).fetch_unread_on_tab_select is False


def test_settings_dialog_wiring():
    dialog = _src("settings_dialog.py")
    assert "未読があるスレタブを選択すると新着を取得する" in dialog
    assert "self.fetch_unread_tab_select_check" in dialog
    assert "settings.fetch_unread_on_tab_select" in dialog
    # 操作→タブとペインのページに入っている
    page = dialog[dialog.index('add_page("操作", "タブとペイン"'):]
    page = page[:page.index('add_page("操作", "マウスとスクロール"')]
    assert "fetch_unread_tab_select_check" in page


def test_tab_change_wiring_and_guards():
    threadops = _src("threadops.py")
    changed = threadops[threadops.index(
        "def on_thread_tab_changed"):]
    changed = changed[:changed.index(
        "def _maybe_fetch_unread_on_tab_select")]
    assert "_maybe_fetch_unread_on_tab_select" in changed
    # 保留ジャンプがあったタブでは取得を始めない
    assert "had_pending_jump" in changed
    helper = threadops[threadops.index(
        "def _unread_tab_fetch_eligible"):]
    helper = helper[:helper.index("def current_thread")]
    # 一括クローズ・高速切替の中間タブは予約＋再判定で除く
    assert "QTimer.singleShot(" in helper
    assert "_unread_tab_fetch_token" in helper
    assert helper.count("_unread_tab_fetch_eligible(thread)") >= 2
    assert "_suppress_unread_tab_fetch" in helper
    assert "_suppress_unread_tab_fetch" in _src("windowops.py")
    assert "should_fetch_unread_tab(" in helper
    assert "terminal_reason(thread)" in helper
    assert "_refreshing_threads" in helper
    assert "_restoring_session" in helper
    assert "local://" in helper
    assert "_log_deleted_keys" in helper
    # 人気レス抽出を解除しない経路で取得する
    assert "self.check_new_only(" in helper
    assert "notify_busy=False" in helper
