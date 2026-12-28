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
    # 下書きは初期値解決に含める（後から上書きして固定チェックと
    # ずらさない）。下書きの sage も初期メールからチェックへ入る
    assert "draft_name_set=" in src and "draft_mail_set=" in src
    # 固定保存は書き込み成功時のみ、前回値は常時記憶
    assert "self._save_fixed_identity(snapshot)" in src
    assert "settings.last_name = name" in src
    # 下書き画面も履歴リスト＋sage同期
    # （編集はメモ欄と共通の draft_editor.py）
    dialogs = (SRC / "draft_editor.py").read_text(encoding="utf-8")
    assert dialogs.count("_on_sage_toggled") >= 2
    assert "self.name_edit.currentText()" in dialogs
    # 設定画面は固定ハンドル表記
    settings = (SRC / "settings_dialog.py").read_text(encoding="utf-8")
    assert "固定ハンドルの名前（全体）" in settings


def test_resolve_empty_identity_set_beats_lower_stages():
    # 空のまま指定（名無し・メールなし）は下位へ落ちない
    assert resolve_identity(
        draft_name="", draft_mail="", draft_name_set=True,
        draft_mail_set=True, board_name="板", board_mail="sage",
        board_set=True) == ("", "")
    assert resolve_identity(
        board_name="", board_mail="", board_set=True,
        global_name="全体", global_mail="sage", global_set=True,
        last_name="前回") == ("", "")
    assert resolve_identity(
        global_name="", global_mail="", global_set=True,
        last_name="前回", last_mail="sage", last_set=True,
        name_history=["履歴"]) == ("", "")
    # 前回が空（名無しで書いた）でも履歴の名前が復活しない
    assert resolve_identity(
        last_name="", last_mail="sage", last_set=True,
        name_history=["履歴名"], mail_history=["a@b"]) == ("", "sage")
    # 旧形式（板別で名前だけ固定）は空のメールを全体から補う
    assert resolve_identity(
        board_name="板", global_mail="sage") == ("板", "sage")


def test_blank_draft_identity_is_not_refilled(tmp_path):
    # 下書き欄が空欄なら、フラグが立っていない旧下書き・
    # 本文だけの下書きでも空欄で開く（前回値・固定・履歴で
    # 埋めない）。名前・メール片側だけ空欄でも同じ
    lower = dict(board_name="板固定", board_mail="sage",
                 board_set=True, global_name="全体固定",
                 global_mail="a@b", global_set=True,
                 last_name="前回", last_mail="sage", last_set=True,
                 name_history=["履歴名"], mail_history=["sage"])
    assert resolve_identity(
        draft_name="", draft_mail="", draft_present=True,
        **lower) == ("", "")
    assert resolve_identity(
        draft_name="下書き名", draft_mail="",
        draft_present=True, **lower) == ("下書き名", "")
    assert resolve_identity(
        draft_name="", draft_mail="sage", draft_present=True,
        **lower) == ("", "sage")
    # 下書きが無い通常の書き込み画面では従来どおり自動入力
    assert resolve_identity(**lower) == ("板固定", "sage")

    # 旧形式 drafts.json（フラグなし／False・空欄）も
    # 読み込み時点で指定済みになり、保存し直しても空欄のまま
    from openjane.drafts import Draft, DraftStore
    path = tmp_path / "drafts.json"
    path.write_text(
        '[{"kind": "reply", "name": "", "mail": "",'
        ' "name_set": false, "mail_set": false,'
        ' "message": "本文"}]', encoding="utf-8")
    loaded = DraftStore(path).drafts[0]
    assert (loaded.name, loaded.mail, loaded.name_set,
            loaded.mail_set) == ("", "", True, True)
    assert Draft(kind="reply", message="本文").name_set is True
    assert Draft(kind="reply", message="本文").mail_set is True

    # 配線: 書き込み画面（直接投稿も同じ画面）は下書きの有無を
    # 渡し、下書き編集の自動保存は本文だけの編集でも両欄を
    # 指定済みにする
    dialog = (SRC / "write_dialog.py").read_text(encoding="utf-8")
    assert "draft_present=draft is not None" in dialog
    editor = (SRC / "draft_editor.py").read_text(encoding="utf-8")
    assert "self._current.name_set = True" in editor
    assert "self._current.mail_set = True" in editor


def test_identity_normalization():
    from openjane.write_identity import normalize_mail, normalize_name
    assert normalize_name("  コテ  ") == "コテ"
    assert normalize_name(None) == "" and normalize_name(123) == ""
    assert normalize_mail(" Sage ") == "sage"
    assert normalize_mail("SAGE") == "sage"
    assert resolve_identity(
        board_name=" コテ ", board_mail=" Sage ") == ("コテ", "sage")
    # メール履歴は sage の表記ゆれを寄せて重複させない。
    # 名前履歴の「Sage」は名前としてそのまま残す
    assert history_items(["Sage", " sage ", "a@b"], "sage",
                         sage_canonical=True) == ["sage", "a@b"]
    assert history_items(["Sage"], "sage") == ["sage", "Sage"]


def test_board_empty_fixed_roundtrip_keeps_skin(tmp_path):
    path = tmp_path / "brdcustomize.ini"
    customs = BoardCustomize()
    customs.set_skin("https://example.5ch.io/news4vip/", "dark")
    # 空のまま板別固定（名無し・メールなし）
    customs.set_identity("https://example.5ch.io/news4vip/", "", "",
                         identity_set=True)
    customs.save(path)
    custom = BoardCustomize.load(path).for_board(
        "https://example.5ch.io/news4vip/")
    assert (custom.name, custom.mail, custom.skin,
            custom.identity_set) == ("", "", "dark", True)
    # 解除してもスキンは残る。sage の表記も揃う
    customs.set_identity("https://example.5ch.io/news4vip/",
                         " コテ ", " Sage ", identity_set=True)
    customs.save(path)
    custom = BoardCustomize.load(path).for_board(
        "https://example.5ch.io/news4vip/")
    assert (custom.name, custom.mail) == ("コテ", "sage")


def test_config_broken_identity_and_empty_flags(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        '{"default_name": 123, "default_mail": null,'
        ' "last_name": " 前回 ", "last_mail": " Sage ",'
        ' "theme": "evil"}', encoding="utf-8")
    loaded = Settings.load(path)
    assert (loaded.default_name, loaded.default_mail) == ("", "")
    assert (loaded.last_name, loaded.last_mail) == ("前回", "sage")
    # 旧設定で前回値があれば指定済みとみなす
    assert loaded.last_identity_set is True
    assert loaded.theme == "light"
    # 空の全体固定・空の前回値も保存・復元できる
    settings = Settings(global_fixed_set=True,
                        last_identity_set=True)
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.global_fixed_set is True
    assert loaded.last_identity_set is True
    assert resolve_identity(
        global_name=loaded.default_name,
        global_mail=loaded.default_mail,
        global_set=loaded.global_fixed_set,
        last_name="前回", name_history=["履歴"]) == ("", "")


def test_draft_empty_identity_and_broken_values(tmp_path):
    from openjane.drafts import Draft, DraftStore
    path = tmp_path / "drafts.json"
    store = DraftStore(path)
    store.add(Draft(kind="reply", name="", mail="",
                    name_set=True, mail_set=True, message="本文",
                    board_url="https://example.5ch.io/news4vip/"))
    loaded = DraftStore(path).drafts[0]
    assert (loaded.name, loaded.mail, loaded.name_set,
            loaded.mail_set) == ("", "", True, True)
    # 旧形式で値があれば指定済み、壊れた型は空へ寄せる
    path.write_text(
        '[{"kind": "reply", "name": "コテ", "mail": 123,'
        ' "message": null, "updated": "x"}]', encoding="utf-8")
    loaded = DraftStore(path).drafts[0]
    assert loaded.name == "コテ" and loaded.name_set is True
    assert loaded.mail == "" and loaded.message == ""


def test_write_dialog_snapshot_and_draft_fixed_wiring():
    src = (SRC / "write_dialog.py").read_text(encoding="utf-8")
    # 下書き込みで初期値を決め、固定チェックは表示値と一致する
    # ときだけ済みにする（下書き投稿で固定を上書きしない）
    assert "board_set=board_set" in src
    assert "global_set=global_set" in src
    assert "last_set=" in src
    # 送信中に編集しても固定・前回値・履歴は実際に書いた値で保存。
    # カウントダウンで送信中ボタンが戻って二重投稿にならない
    assert "_posted_snapshot" in src
    assert "self._save_fixed_identity(snapshot)" in src
    assert 'getattr(self, "_posting", False)' in src
    assert "subject=subject" in src
    assert "subject=self.subject_edit.text()" not in src
    # 下書き画面: 名前・メール編集で指定済み、0件画面で
    # 前の下書きのメールが sage 解除で戻らない
    dialogs = (SRC / "draft_editor.py").read_text(encoding="utf-8")
    assert 'self._autosave(identity="name")' in dialogs
    assert 'self._autosave(identity="mail")' in dialogs
    assert "self._mail_before_sage = \"\"" in dialogs
    # 閉じたときの下書き保存は空の名前・メールも指定済みにする
    writeops = (SRC / "writeops.py").read_text(encoding="utf-8")
    assert writeops.count("name_set") >= 2
    assert "normalize_mail(mail)" in writeops


def test_global_fixed_survives_settings_ok_and_sage_typing():
    from openjane.write_identity import (
        global_fixed_set_after_settings, is_sage_typing_prefix)
    # 片側だけ空／両方空の全体固定は、設定画面で未変更のまま
    # OKしても解除されない（名前・sageが復活しない）
    assert global_fixed_set_after_settings(
        "コテ", "", True, "コテ", "") is True
    assert global_fixed_set_after_settings(
        "", "sage", True, "", " Sage ") is True
    assert global_fixed_set_after_settings(
        "", "", True, "", "") is True
    # 変更して両方空にしたら解除、片側だけでもその組で固定
    assert global_fixed_set_after_settings(
        "コテ", "", True, "", "") is False
    assert global_fixed_set_after_settings(
        "", "", False, "コテ", "") is True
    # sage 手入力の途中経過だけを途中として扱う
    assert is_sage_typing_prefix("s")
    assert is_sage_typing_prefix(" Sag ")
    assert not is_sage_typing_prefix("sage")
    assert not is_sage_typing_prefix("")
    assert not is_sage_typing_prefix("a@b")
    # 両画面とも途中経過で sage 前のメールを上書きしない
    for name in ("write_dialog.py", "draft_editor.py"):
        src = (SRC / name).read_text(encoding="utf-8")
        assert "_is_sage_typing_prefix(text)" in src, name


def test_draft_be_fixed_intent_and_broken_config(tmp_path):
    from openjane.drafts import Draft, DraftStore
    path = tmp_path / "drafts.json"
    store = DraftStore(path)
    store.add(Draft(kind="reply", message="本文", be_on=False,
                    board_fixed=False, global_fixed=True))
    loaded = DraftStore(path).drafts[0]
    assert (loaded.be_on, loaded.board_fixed,
            loaded.global_fixed) == (False, False, True)
    # 未指定は None のまま（開くときの既定に委ねる）
    store.add(Draft(kind="reply", message="x"))
    assert DraftStore(path).drafts[0].be_on is None
    # 書き戻しは本文の有無にかかわらず行い、意図も保存する
    writeops = (SRC / "writeops.py").read_text(encoding="utf-8")
    assert "copy_be_selection_to_draft(draft, dialog)" in writeops
    assert "draft_store.remove(draft)" in writeops
    dialog = (SRC / "write_dialog.py").read_text(encoding="utf-8")
    assert 'getattr(draft, "be_on", None)' in dialog
    assert "self.be_check.setEnabled(False)" in dialog
    # 非dict JSON・真偽値の表記ゆれで落ちない／空固定が落ちない
    config = tmp_path / "config.json"
    config.write_text("[]", encoding="utf-8")
    assert Settings.load(config).theme == "light"
    config.write_text(
        '{"global_fixed_set": 1, "last_identity_set": "true"}',
        encoding="utf-8")
    loaded_settings = Settings.load(config)
    assert loaded_settings.global_fixed_set is True
    assert loaded_settings.last_identity_set is True


def test_boardcfg_broken_file_backup_and_default(tmp_path):
    path = tmp_path / "brdcustomize.ini"
    # [DEFAULT] が全板へ継承されない
    path.write_text(
        "[DEFAULT]\nname=継承\nmail=sage\nidentity_set=1\n"
        "[news4vip]\nskin=dark\n", encoding="utf-8")
    custom = BoardCustomize.load(path).for_board(
        "https://example.5ch.io/news4vip/")
    assert (custom.name, custom.mail, custom.skin) == \
        ("", "", "dark")
    # 壊れたファイルは空で読めても、保存前にバックアップが残る
    broken = "[news4vip\nname=x\n"
    path.write_text(broken, encoding="utf-8")
    customs = BoardCustomize.load(path)
    assert customs.load_failed is True
    customs.set_identity(
        "https://example.5ch.io/news4vip/", "コテ", "sage")
    customs.save(path)
    backup = tmp_path / "brdcustomize.ini.bak"
    assert backup.read_text(encoding="utf-8") == broken
    assert BoardCustomize.load(path).for_board(
        "https://example.5ch.io/news4vip/").name == "コテ"


def test_post_success_save_failure_still_closes():
    src = (SRC / "write_dialog.py").read_text(encoding="utf-8")
    body = src[src.index("def on_posted"):]
    # 保存例外でも警告して accept（再投稿可能状態に戻さない）
    assert "書き込みは成功しましたが" in body
    assert body.index("QMessageBox.warning") < \
        body.index("self.accept()")
