"""メモ欄（下書きパネル）の回帰テスト。

Jane Style のメモ欄風に、設定オンで下書きをステータスバー
直上のドックで開く。オフ時は従来通りダイアログ。
"""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES  # noqa: E402
from openjane.memopanel import (  # noqa: E402
    sanitize_memo_kind, sanitize_memo_list_width,
    sanitize_memo_panel_height, status_bar_action)


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_status_bar_action_routing():
    # オフ時は従来通り: 素のクリック=書き込み画面
    assert status_bar_action(False, "left") == "write"
    assert status_bar_action(False, "left", shift=True) == "reply"
    assert status_bar_action(False, "right", ctrl=True) == "thread"
    # オン時は素のクリック=メモ欄の開閉、種類指定はそのまま
    assert status_bar_action(True, "left") == "toggle"
    assert status_bar_action(True, "left", shift=True) == "reply"
    assert status_bar_action(True, "right", ctrl=True) == "thread"
    # Ctrl+左クリックや素の右クリックでは何もしない
    assert status_bar_action(True, "left", ctrl=True) is None
    assert status_bar_action(False, "right") is None
    assert status_bar_action(True, "middle") is None


def test_memo_sanitize_and_config_roundtrip(tmp_path):
    assert sanitize_memo_kind("thread") == "thread"
    assert sanitize_memo_kind("bogus") == "reply"
    assert sanitize_memo_kind(None) == "reply"
    assert sanitize_memo_panel_height(300) == 300
    assert sanitize_memo_panel_height(10) == 140
    assert sanitize_memo_panel_height(99999) == 800
    for broken in ("300", None, True, math.nan, math.inf):
        assert sanitize_memo_panel_height(broken) == 260
        assert sanitize_memo_list_width(broken) == 260
    assert sanitize_memo_list_width(10) == 140
    assert sanitize_memo_list_width(99999) == 600
    # 既定はオフ（従来のダイアログのまま）
    assert Settings().memo_panel_enabled is False
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "memo_panel_enabled": True,
        "memo_panel_height": 320,
        "memo_panel_list_width": 200,
        "memo_panel_kind": "thread",
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.memo_panel_enabled is True
    assert loaded.memo_panel_height == 320
    assert loaded.memo_panel_list_width == 200
    assert loaded.memo_panel_kind == "thread"
    # 壊れた値は既定へ寄せて起動・表示で落ちない
    path.write_text(json.dumps({
        "memo_panel_enabled": "yes",
        "memo_panel_height": "high",
        "memo_panel_kind": 3,
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.memo_panel_enabled is False
    assert loaded.memo_panel_height == 260
    assert loaded.memo_panel_kind == "reply"


def test_open_drafts_routes_to_panel_only_when_enabled():
    writeops = _src("writeops.py")
    body = writeops[writeops.index("def open_drafts("):]
    body = body[:body.index("def open_draft(")]
    assert "if self._memo_panel_enabled():" in body
    assert "self.show_memo_panel(kind)" in body
    assert "DraftDialog(self, self, kind).exec()" in body
    # ステータスバーは純粋ロジックで振り分ける
    inputops = _src("inputops.py")
    assert "status_bar_action(" in inputops
    assert 'action == "toggle"' in inputops
    assert "self.toggle_memo_panel()" in inputops


def test_memo_panel_dock_wiring():
    writeops = _src("writeops.py")
    # ステータスバー直上（下部ドック・横幅いっぱい）で開く
    assert 'dock.setObjectName("memo_dock")' in writeops
    assert "BottomDockWidgetArea" in writeops
    assert "BottomLeftCorner" in writeops
    assert "BottomRightCorner" in writeops
    # 高さは resizeDocks で当て、未変更で閉じたときは
    # 保存値を浸食しない（baseline 比較）
    assert "resizeDocks([dock], [height]" in writeops
    assert "_memo_panel_baseline_height" in writeops
    # ×で閉じても高さ記憶・メニュー同期（visibilityChanged）
    assert "dock.visibilityChanged.connect" in writeops
    # 投稿後はストアへ合わせ直し、消えた下書きを復活させない
    post = writeops[writeops.index("def _post_from_memo_panel"):]
    post = post[:post.index("def apply_memo_panel_setting")]
    assert "self.open_draft(draft)" in post
    assert "editor.refresh_from_store()" in post
    # 設定オフへ切り替えたら開いているパネルを閉じ、
    # オンへ切り替えたら開いて見せる
    apply_body = writeops[writeops.index(
        "def apply_memo_panel_setting"):]
    apply_body = apply_body[:apply_body.index("# --- 書き込み ---")]
    assert "self.hide_memo_panel()" in apply_body
    assert "self.show_memo_panel()" in apply_body
    # 終了時も高さ等を取り込む
    app = _src("app.py")
    assert "_capture_memo_panel_state" in app
    assert "apply_memo_panel_setting(memo_was_enabled)" in app
    assert "_update_status_bar_tooltip()" in app


def test_draft_editor_shared_by_dialog_and_panel():
    dialogs = _src("dialogs.py")
    assert "from .draft_editor import DraftEditorWidget" in dialogs
    editor = _src("draft_editor.py")
    # 自動保存・0件から打ち始めても消えない・sage同期は共通側
    assert "下書き0件の画面で直接打ち始めても" in editor
    assert "def _autosave" in editor
    assert "def _on_sage_toggled" in editor
    # 種類切替と宛先表示（誤投稿防止）、Escで閉じる
    assert "show_kind_switch" in editor
    assert "宛先:" in editor
    assert "WidgetWithChildrenShortcut" in editor
    # 投稿で消えた下書きを掴み続けない
    assert "def refresh_from_store" in editor
    assert "current in drafts" in editor


def test_memo_action_assignable_and_settings_ui():
    # ジェスチャ／キー割り当て可能、既定は未割り当て
    key, caption = DEFAULT_ACTIONS["memo_panel_toggle"]
    assert key == ""
    assert "メモ欄" in caption
    assert "memo_panel_toggle" not in DEFAULT_GESTURES.values()
    menus = _src("menus.py")
    assert '"memo_panel_toggle": lambda: self.toggle_memo_panel()' \
        in menus
    assert "self.memo_panel_action = a[\"memo_panel_toggle\"]" in menus
    settings = _src("settings_dialog.py")
    assert "memo_panel_check" in settings
    assert "settings.memo_panel_enabled" in settings
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "memo_panel_toggle = " in sample
    assert "memo_panel_toggle = メモ欄（下書き）の表示切替" in sample
