"""名前・メール履歴／固定ハンドル／sage同期のテスト。"""

from pathlib import Path

from openjane.boardcfg import BoardCustomize
from openjane.config import Settings
from openjane.session import TextList
from openjane.write_identity import history_items, is_sage, resolve_identity

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def test_resolve_priority():
    # 下書き＞板別固定＞全体固定＞前回＞履歴先頭（名前・メール独立）
    assert resolve_identity(
        draft_name="下書き", board_name="板", global_name="全体",
        last_name="前回", name_history=["履歴"]) == ("下書き", "")
    assert resolve_identity(
        board_name="板", board_mail="sage", global_name="全体",
        global_mail="a@b", last_name="前回") == ("板", "sage")
    assert resolve_identity(
        global_name="全体", last_name="前回",
        name_history=["履歴"]) == ("全体", "")
    assert resolve_identity(
        last_name="前回", last_mail="sage",
        name_history=["履歴"]) == ("前回", "sage")
    assert resolve_identity(
        name_history=["履歴名"], mail_history=["sage"]) == \
        ("履歴名", "sage")
    # 板別が名前だけならメールは全体固定から補う
    assert resolve_identity(board_name="板", global_mail="sage") == \
        ("板", "sage")


def test_is_sage_and_history_items():
    assert is_sage("sage") and is_sage(" Sage ") and is_sage("SAGE")
    assert not is_sage("") and not is_sage("sage2") and not is_sage(None)
    assert history_items(["b", "a", "b"], "sage", "a") == \
        ["sage", "a", "b"]
    assert history_items(None, "", "sage") == ["sage"]


def test_board_fixed_identity_roundtrip(tmp_path):
    path = tmp_path / "brdcustomize.ini"
    customs = BoardCustomize()
    customs.set_skin("https://example.5ch.io/news4vip/", "dark")
    customs.set_identity(
        "https://example.5ch.io/news4vip/", "コテ%ハン", "sage")
    customs.save(path)
    loaded = BoardCustomize.load(path)
    custom = loaded.for_board("https://example.5ch.io/news4vip/")
    assert (custom.name, custom.mail, custom.skin) == \
        ("コテ%ハン", "sage", "dark")
    # 固定解除してもスキンは残る
    loaded.set_identity("https://example.5ch.io/news4vip/", "", "")
    loaded.save(path)
    custom = BoardCustomize.load(path).for_board(
        "https://example.5ch.io/news4vip/")
    assert (custom.name, custom.mail, custom.skin) == ("", "", "dark")


def test_history_and_last_identity_persist(tmp_path):
    # Jane由来の Shift_JIS name.dat/mail.dat も読める
    (tmp_path / "name.dat").write_bytes(
        "コテハン\n名無し\nコテハン\n".encode("cp932"))
    assert TextList.load(tmp_path / "name.dat").items == \
        ["コテハン", "名無し"]
    settings = Settings(default_name="全体", default_mail="sage",
                        last_name="前回", last_mail="sage")
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert (loaded.default_name, loaded.default_mail,
            loaded.last_name, loaded.last_mail) == \
        ("全体", "sage", "前回", "sage")


def test_write_dialog_wiring():
    src = (SRC / "write_dialog.py").read_text(encoding="utf-8")
    # 履歴ドロップダウン＋sage常時リスト＋固定チェック
    assert "history_items(" in src and '"sage"' in src
    assert "この名前・メールをこの板で固定" in src
    assert "この名前・メールを全体で固定" in src
    # sage双方向同期（初期表示・下書き・手入力・外したら戻る）
    assert "self.sage_check.setChecked(is_sage(initial_mail))" in src
    assert "currentTextChanged.connect" in src
    assert "_mail_before_sage" in src
    assert "self._on_mail_text_changed(draft.mail)" in src
    # 固定保存は書き込み成功時のみ、前回値は常時記憶
    assert "self._save_fixed_identity()" in src
    assert "settings.last_name = name" in src
    # 下書き画面も履歴リスト＋sage同期
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert dialogs.count("_on_sage_toggled") >= 2
    assert "self.name_edit.currentText()" in dialogs
    # 設定画面は固定ハンドル表記
    settings = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert "固定ハンドル（全体）名前" in settings
