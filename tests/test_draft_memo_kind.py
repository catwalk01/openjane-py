"""ただのメモ欄（宛先なし・投稿しない自由メモ）種別。"""

from pathlib import Path

from openjane.config import Settings
from openjane.drafts import Draft, DraftStore
from openjane.keyconf import DEFAULT_ACTIONS
from openjane.memopanel import MEMO_KINDS, MEMO_KIND_LABELS, sanitize_memo_kind

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_memo_kind_registered():
    assert MEMO_KINDS == ("reply", "thread", "memo")
    assert MEMO_KIND_LABELS["memo"] == "メモ欄"
    assert sanitize_memo_kind("memo") == "memo"
    assert sanitize_memo_kind("bogus") == "reply"
    # 最後に開いた種類として再起動後も残る
    assert Settings(memo_panel_kind="memo").memo_panel_kind == "memo"
    # メニュー／キー・ジェスチャ割り当て入口（既定未割り当て）
    assert DEFAULT_ACTIONS["drafts_memo"] == ("", "メモ欄を開く")


def test_memo_draft_roundtrip_without_target(tmp_path):
    path = tmp_path / "drafts.json"
    store = DraftStore(path)
    store.add(Draft(kind="memo", message="買い物メモ\n牛乳"))
    store.add(Draft(kind="reply", message="レス本文",
                    board_url="https://greta.5ch.io/poverty/",
                    dat_name="123"))
    loaded = DraftStore(path)
    memos = loaded.of_kind("memo")
    assert len(memos) == 1
    assert memos[0].message == "買い物メモ\n牛乳"
    assert memos[0].board_url == ""
    assert memos[0].target_label == "メモ欄（宛先なし・投稿しません）"
    assert memos[0].label == "買い物メモ 牛乳"
    assert Draft(kind="memo").label == "(空のメモ)"
    # レス下書き側へ混ざらない
    assert len(loaded.of_kind("reply")) == 1


def test_memo_editor_hides_posting_fields_and_guards():
    editor = _src("draft_editor.py")
    assert "def _apply_kind_visibility" in editor
    assert 'memo = self.kind == "memo"' in editor
    # 名前・メール・sage・BE・投稿ボタンは出さない
    assert "self.direct_post_button.setVisible(not memo)" in editor
    assert "self.post_button.setVisible(not memo)" in editor
    assert "メモ（自動保存）" in editor
    # 宛先を持たず、Shift+Enter等でも投稿しない
    assert "ただのメモ欄は宛先を持たない" in editor
    assert editor.count("メモ欄は投稿しません") >= 2
    # BE意図をメモへ写さない
    assert 'self.kind == "memo"' in editor


def test_memo_menu_and_post_guards_wiring():
    menus = _src("menus.py")
    assert '"drafts_memo": lambda: self.open_drafts("memo")' in menus
    assert 'thread_menu.addAction(a["drafts_memo"])' in menus
    writeops = _src("writeops.py")
    # 直接投稿・書き込み画面経由のどちらでも投稿しない
    assert writeops.count("メモ欄は投稿しません") >= 2
    dialogs = _src("dialogs.py")
    assert '"メモ欄" if kind == "memo"' in dialogs
