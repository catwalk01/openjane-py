"""Shift+Enter 書き込み実行と下書き直接投稿の回帰テスト。"""

from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_post_key_sequences_default_and_custom():
    from openjane.postshortcut import (post_key_sequences,
                                       resolve_post_key)
    # 既定は Return / テンキー Enter の両方
    assert post_key_sequences(None) == ["Shift+Return", "Shift+Enter"]
    assert post_key_sequences("Shift+Enter") == [
        "Shift+Return", "Shift+Enter"]
    # カスタムはそのまま、空は無効
    assert post_key_sequences("Ctrl+Return") == ["Ctrl+Return"]
    assert post_key_sequences("") == []
    assert post_key_sequences("  ") == []

    class _KeyConf:
        keys = {"post_submit": "Ctrl+Return"}

    class _Window:
        keyconf = _KeyConf()

    assert resolve_post_key(_Window()) == "Ctrl+Return"
    assert resolve_post_key(None) is None
    assert resolve_post_key(object()) is None


def test_post_submit_action_registered_but_not_global():
    from openjane.keyconf import DEFAULT_ACTIONS
    assert DEFAULT_ACTIONS["post_submit"][0] == "Shift+Return"
    menus = _src("menus.py")
    assert '"post_submit": self.post_submit_action' in menus
    # メイン画面全体に張ると検索の Shift+Enter（前へ）を奪う
    assert 'name != "post_submit"' in menus


def test_write_dialog_shift_enter_and_direct_flow():
    write = _src("write_dialog.py")
    assert "PostShortcut(" in write
    assert "self, self.do_post" in write
    assert "resolve_post_key(window)" in write
    # IME変換中は発火しない・長押しリピート無効
    shortcut = _src("postshortcut.py")
    assert "preeditString" in shortcut
    assert "setAutoRepeat(False)" in shortcut
    assert "WidgetWithChildrenShortcut" in shortcut
    # Samba待ちを Shift+Enter／直接投稿で迂回できない
    assert "Samba待ち中です" in write
    # 直接投稿: 確認画面だけ表示、成功/失敗を1回だけ通知
    assert "def post_direct(self, on_done)" in write
    assert "self._notify_direct(True" in write
    assert "下書きは保持しています" in write
    assert "同意文は必ず見せる" in write


def test_draft_direct_post_wiring():
    editor = _src("draft_editor.py")
    assert "direct_post_button" in editor
    assert "そのまま書き込む" in editor
    assert "そのままスレ立て" in editor
    assert "書き込み画面で開く" in editor
    assert "PostShortcut(" in editor
    assert "self, self._direct_post" in editor
    # 送信中は二重投稿・編集・削除・切替を止める
    assert "def set_direct_posting" in editor
    assert "self.message_edit):" in editor
    # 失敗時は理由表示で下書き保持（削除は成功時のみ window 側）
    writeops = _src("writeops.py")
    direct = writeops[writeops.index("def post_draft_direct"):
                      writeops.index("def post_submit_action")]
    assert "_resolve_draft_target(draft)" in direct
    assert "dialog.post_direct(done)" in direct
    assert "if ok:" in direct
    assert "self.draft_store.remove(draft)" in direct
    assert "_direct_posting_draft" in direct
    # ダイアログ版も直接投稿でき、失敗時は開いたまま
    dialogs = _src("dialogs.py")
    assert "on_direct_post=self._direct_post_draft" in dialogs
    assert "post_draft_direct(draft, done)" in dialogs
    # メモ欄も同じ直接投稿経路
    assert "on_direct_post=self.post_draft_direct" in writeops
