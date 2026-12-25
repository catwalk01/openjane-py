"""メモ欄の切り離しウィンドウ（簡易タブ型メモ帳）の回帰テスト。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES  # noqa: E402
from openjane.memopanel import memo_tab_title  # noqa: E402
from openjane.windowlayout import reset_layout_settings  # noqa: E402


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_memo_tab_title():
    assert memo_tab_title("買い物\n牛乳") == "買い物"
    assert memo_tab_title("\n\n  hello   world \nnext") == "hello world"
    assert memo_tab_title("") == "(空のメモ)"
    assert memo_tab_title("  \n\t") == "(空のメモ)"
    assert memo_tab_title("あ" * 30) == "あ" * 24 + "…"


def test_memo_window_config_roundtrip(tmp_path):
    assert Settings().memo_window_geometry == []
    assert Settings().memo_window_always_on_top is False
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "memo_window_geometry": [10, 20, 640, 480],
        "memo_window_always_on_top": True,
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.memo_window_geometry == [10, 20, 640, 480]
    assert loaded.memo_window_always_on_top is True
    path.write_text(json.dumps({
        "memo_window_geometry": "bogus",
        "memo_window_always_on_top": "yes",
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.memo_window_geometry == []
    assert loaded.memo_window_always_on_top is False
    # 配置初期化で切り離し窓の位置・最前面も既定へ戻る
    settings = Settings(memo_window_geometry=[1, 2, 3, 4],
                        memo_window_always_on_top=True)
    reset_layout_settings(settings)
    assert settings.memo_window_geometry == []
    assert settings.memo_window_always_on_top is False


def test_memo_window_action_registered():
    key, caption = DEFAULT_ACTIONS["memo_window_toggle"]
    assert key == ""  # 既定未割り当て（既存の割り当てを奪わない）
    assert "切り離す" in caption
    assert "memo_window_toggle" not in DEFAULT_GESTURES.values()
    menus = _src("menus.py")
    assert '"memo_window_toggle": lambda: self.toggle_memo_window()' \
        in menus
    assert 'thread_menu.addAction(a["memo_window_toggle"])' in menus
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "memo_window_toggle = " in sample


def test_memo_window_wiring():
    writeops = _src("writeops.py")
    # パネルの切り離しボタンから開き、戻すとパネルへ帰る
    assert "on_detach_memo=self.detach_memo_window" in writeops
    assert "def detach_memo_window" in writeops
    assert "def reattach_memo_window" in writeops
    assert 'self.show_memo_panel("memo")' in writeops
    # 切り離し中は同じメモをパネル／ダイアログで二重に開かない
    assert 'requested == "memo" and memo_window is not None' \
        in writeops
    assert 'kind == "memo" and memo_window is not None' in writeops
    # 位置・最前面はビューアと同じ形で覚える
    assert "clamp_geometry" in writeops
    assert "memo_window_geometry" in writeops
    assert "memo_window_always_on_top" in writeops
    editor = _src("draft_editor.py")
    assert "メモをウィンドウに切り離す" in editor
    assert "def _detach_memo" in editor
    # 送信中は切り離せない（BE付き直接投稿を壊さない）
    detach = editor[editor.index("def _detach_memo"):]
    detach = detach[:detach.index("def _apply_kind_visibility")]
    assert "_direct_posting" in detach
    # 終了時・配置初期化でも切り離し窓を閉じる
    assert '"_memo_window"' in _src("app.py")
    assert '"_memo_window"' in _src("windowops.py")


def test_memo_window_only_handles_memo_kind():
    window = _src("memowindow.py")
    # 宛先なしメモだけをタブにし、下書き・BEには触らない
    assert 'self.store.of_kind("memo")' in window
    assert 'Draft(kind="memo")' in window
    assert "be_" not in window
    assert "board_url" not in window
    # 新規・削除・自動保存・空状態の理由
    assert "def new_memo" in window
    assert "def delete_current" in window
    assert "self.store.update(draft)" in window
    assert "メモはまだありません" in window
    # 削除済みメモの遅れた変更で復活させない
    assert "draft not in self.store.drafts" in window
