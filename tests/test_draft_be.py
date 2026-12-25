"""下書き／メモ欄のBE欄（チェック＋アカウント選択）。"""

import json
from pathlib import Path
from types import SimpleNamespace

from openjane.be import BEAccount
from openjane.befield import be_selection_index, copy_be_selection_to_draft
from openjane.bewheel import cycled_index
from openjane.drafts import Draft, DraftStore

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _accounts():
    return [BEAccount("a@example.jp", "pw-a"),
            BEAccount("b@example.jp", "pw-b"),
            BEAccount("a@example.jp", "pw-a2")]


def test_draft_be_selection_wins_over_last_used():
    settings = SimpleNamespace(be_last_mail="b@example.jp",
                               be_last_occurrence=0)
    draft = Draft(be_on=True, be_mail="a@example.jp",
                  be_occurrence=1)
    # 同名行の2件目（パスワード違い）まで下書き指定で戻る
    assert be_selection_index(_accounts(), draft, settings) == (2, False)
    # 下書き指定が無ければ前回選択
    assert be_selection_index(
        _accounts(), Draft(), settings) == (1, False)


def test_draft_be_missing_account_is_unselected_not_substituted():
    settings = SimpleNamespace(be_last_mail="b@example.jp",
                               be_last_occurrence=0)
    draft = Draft(be_on=True, be_mail="gone@example.jp")
    # 別アカウントへ勝手に寄せず未選択＋見つからない扱い
    assert be_selection_index(_accounts(), draft, settings) == (-1, True)


def test_wheel_from_unselected_enters_at_an_end():
    # 未選択から下向きは先頭、上向きは末尾（2件目へ飛ばない）
    assert cycled_index(-1, 3, 1) == 0
    assert cycled_index(-1, 3, -1) == 2
    assert cycled_index(-1, 3, 0) == -1


def test_draft_be_account_not_persisted_to_disk(tmp_path):
    path = tmp_path / "drafts.json"
    store = DraftStore(path)
    store.add(Draft(kind="reply", message="本文", be_on=True,
                    be_mail="a@example.jp", be_occurrence=1,
                    be_affirmed=True))
    raw = path.read_text(encoding="utf-8")
    # be_on は残るが、メアド・付け直し意図は残らない
    # （drafts.json は設定バックアップにも入るため）
    assert "a@example.jp" not in raw
    row = json.loads(raw)[0]
    assert row["be_on"] is True
    assert "be_mail" not in row
    assert "be_occurrence" not in row
    assert "be_affirmed" not in row
    loaded = DraftStore(path).drafts[0]
    assert loaded.be_on is True
    assert loaded.be_mail == ""
    assert loaded.be_affirmed is False


def test_draft_be_account_in_file_is_ignored_on_load(tmp_path):
    path = tmp_path / "drafts.json"
    path.write_text(json.dumps([{
        "kind": "reply", "message": "本文", "be_on": True,
        "be_mail": "a@example.jp", "be_occurrence": 2,
        "be_affirmed": True}]), encoding="utf-8")
    loaded = DraftStore(path).drafts[0]
    assert loaded.be_mail == ""
    assert loaded.be_occurrence == 0
    assert loaded.be_affirmed is False


def test_copy_be_selection_to_draft_keeps_intent_when_unusable():
    draft = Draft(be_on=True, be_mail="keep@example.jp",
                  be_occurrence=1)
    dialog = SimpleNamespace(
        be_check=SimpleNamespace(isChecked=lambda: False),
        be_combo=SimpleNamespace(currentIndex=lambda: -1),
        be_accounts=[], _be_touched=False)
    copy_be_selection_to_draft(draft, dialog)
    # 選べなかった画面で閉じても選択意図は消えない
    assert draft.be_on is False
    assert draft.be_mail == "keep@example.jp"
    assert draft.be_occurrence == 1


def test_copy_be_selection_to_draft_records_account_and_affirm():
    draft = Draft()
    dialog = SimpleNamespace(
        be_check=SimpleNamespace(isChecked=lambda: True),
        be_combo=SimpleNamespace(currentIndex=lambda: 2),
        be_accounts=_accounts(), _be_touched=True)
    copy_be_selection_to_draft(draft, dialog)
    assert draft.be_on is True
    assert draft.be_mail == "a@example.jp"
    assert draft.be_occurrence == 1
    assert draft.be_affirmed is True


def test_draft_editor_be_wiring():
    editor = _src("draft_editor.py")
    # 書き込み画面と同じホイールコンボ＋共通読み込み
    assert "from .befield import BEWheelComboBox" in editor
    assert "self.be_combo = BEWheelComboBox(self)" in editor
    assert "load_be_accounts(self.window, settings)" in editor
    # 表示はメアドだけ
    assert "[a.label for a in self.be_accounts]" in editor
    # 切替で前回選択を覚え、下書きへ意図を保存する
    assert "remember_be_selection(" in editor
    assert "draft.be_on = self.be_check.isChecked()" in editor
    assert "self._current.be_affirmed = True" in editor
    # アカウント無し／外部板／見つからない／パスワード空は
    # 無効化または理由ツールチップ（無言BEなしにしない）
    assert "BEアカウントなし" in editor
    assert "BEは5ch.ioの板にだけ使えます" in editor
    assert "選んだBEアカウントがありません" in editor
    assert "BEパスワードが空です" in editor
    # 送信中はBE欄も止め、終了後は無効状態へ戻す
    assert "self.be_check, self.be_combo," in editor
    assert "self._sync_be_controls()" in editor
    # 無効な欄では下書きの意図を上書きしない
    assert "not getattr(self, \"_be_usable\", False)" in editor


def test_write_dialog_uses_draft_be_selection_and_guards():
    dialog = _src("write_dialog.py")
    assert "from .befield import BEWheelComboBox" in dialog
    assert "load_be_accounts(window, settings)" in dialog
    assert "be_selection_index(" in dialog
    # 選んだ先が無い／未選択のまま付け直しても投稿しない
    assert "下書きで選んだBEアカウントが見つかりません" in dialog
    assert "BEアカウントが選ばれていません" in dialog
    # メモ欄で付け直した意図は自動チェックアウトで落とさない
    assert "draft_be_affirmed" in dialog
    # パスワード空ガードは従来どおり
    assert "BEパスワードが空です" in dialog


def test_writeops_writeback_preserves_be_selection():
    writeops = _src("writeops.py")
    # 開いて閉じた場合、書き込み画面から下書き化した場合、
    # 直接投稿の確認画面で変えてキャンセルした場合
    assert writeops.count("copy_be_selection_to_draft(draft, dialog)") == 3
