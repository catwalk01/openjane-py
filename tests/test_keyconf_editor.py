"""キーコンフィグ編集画面（文書モデル＋配線）のテスト。"""
from pathlib import Path

from openjane.keyconf import DEFAULT_ACTIONS, KeyConf
from openjane.keyconfedit import (
    KeyConfDocument, key_conflicts, normalize_key, validate_key,
)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def test_unmodified_roundtrip_keeps_every_line():
    text = ("; コメント\n"
            "[Key]\n"
            "close_tab = Ctrl+W\n"
            "unknown_action = Ctrl+Z\n"
            "壊れた行\n"
            "\n"
            "[Caption]\n"
            "close_tab = 閉じる\n"
            "[Other]\n"
            "foo = bar\n")
    doc = KeyConfDocument.parse(text)
    assert doc.serialize() == text
    assert doc.keys()["close_tab"] == "Ctrl+W"
    assert doc.captions()["close_tab"] == "閉じる"
    assert any("未知のアクション" in e for e in doc.errors)


def test_edit_only_rewrites_edited_line_and_inserts_missing():
    text = ("; コメント\n[Key]\nclose_tab = Ctrl+W\n"
            "unknown_action = Ctrl+Z\n\n[Caption]\n"
            "close_tab = 閉じる\n")
    doc = KeyConfDocument.parse(text)
    doc.set_key("close_tab", "ctrl+shift+w")
    # 無い項目は [Key] 末尾へ入り、[Caption] は壊れない
    doc.set_key("reload", "F6")
    assert doc.serialize() == (
        "; コメント\n[Key]\nclose_tab = Ctrl+Shift+W\n"
        "unknown_action = Ctrl+Z\nreload = F6\n\n[Caption]\n"
        "close_tab = 閉じる\n")
    assert doc.keys()["reload"] == "F6"


def test_unassign_reset_and_reset_all():
    doc = KeyConfDocument.parse("[Key]\nclose_tab = Ctrl+W\n")
    doc.set_key("close_tab", "")
    assert doc.keys()["close_tab"] == ""
    assert "close_tab = \n" in doc.serialize() or \
        "close_tab =\n" in doc.serialize()
    doc.reset_key("close_tab")
    assert doc.keys()["close_tab"] == "Ctrl+W"
    doc.set_key("reload", "F6")
    doc.reset_all()
    assert doc.keys()["reload"] == "F5"
    assert doc.keys()["close_tab"] == "Ctrl+W"
    # 既定に戻すと [Key] の既知項目は消える（コメント等は残る）
    assert "reload" not in doc.serialize()


def test_no_key_section_created_before_caption():
    doc = KeyConfDocument.parse("[Caption]\nclose_tab = 閉じる\n")
    doc.set_key("close_tab", "Ctrl+Shift+W")
    text = doc.serialize()
    assert text.index("[Key]") < text.index("[Caption]")
    assert doc.keys()["close_tab"] == "Ctrl+Shift+W"
    assert doc.captions()["close_tab"] == "閉じる"


def test_duplicate_lines_all_updated_and_last_wins():
    text = "[Key]\nclose_tab = Ctrl+W\nclose_tab = Ctrl+Shift+W\n"
    doc = KeyConfDocument.parse(text)
    assert doc.keys()["close_tab"] == "Ctrl+Shift+W"
    assert any("重複" in e for e in doc.errors)
    doc.set_key("close_tab", "Ctrl+Alt+W")
    assert doc.serialize().count("close_tab = Ctrl+Alt+W") == 2


def test_validate_and_conflicts():
    assert validate_key("") == ""
    assert validate_key("Ctrl+Shift+T") == ""
    assert validate_key("F4") == ""
    assert validate_key("Ctrl++") == ""
    assert validate_key("Shift") != ""
    assert validate_key("Ctrl+Ctrl+W") != ""
    assert validate_key("boguskey") != ""
    assert validate_key("Ctrl+boguskey") != ""
    assert normalize_key("shift+ctrl+x") == "Ctrl+Shift+X"
    assert normalize_key("Ctrl+PgDown") == "Ctrl+PgDown"
    keys = {name: key for name, (key, _c)
            in DEFAULT_ACTIONS.items()}
    keys["reload"] = "ctrl+w"  # close_tab と競合
    conflicts = key_conflicts(keys)
    assert set(conflicts["Ctrl+W"]) == {"close_tab", "reload"}
    # 既定同士は競合しない
    defaults = {name: key for name, (key, _c)
                in DEFAULT_ACTIONS.items()}
    assert key_conflicts(defaults) == {}


def test_edited_invalid_blocks_but_existing_broken_does_not():
    doc = KeyConfDocument.parse(
        "[Key]\nreload = boguskey\nclose_tab = Ctrl+W\n")
    assert doc.errors and doc.validate() == []
    doc.set_key("close_tab", "Ctrl+boguskey")
    assert any("分かりません" in p for p in doc.validate())


def test_encoding_and_newline_preserved():
    raw = "; 設定\r\n[Key]\r\nclose_tab = Ctrl+W\r\n".encode("cp932")
    doc = KeyConfDocument.from_bytes(raw)
    assert doc.encoding == "cp932" and doc.newline == "\r\n"
    doc.set_key("close_tab", "Ctrl+Shift+W")
    assert doc.to_bytes() == \
        "; 設定\r\n[Key]\r\nclose_tab = Ctrl+Shift+W\r\n".encode("cp932")
    bom = KeyConfDocument.from_bytes(
        b"\xef\xbb\xbf[Key]\nclose_tab = Ctrl+W\n")
    assert bom.to_bytes().startswith(b"\xef\xbb\xbf")
    assert KeyConfDocument.from_bytes(None).existed is False


def test_keyconf_load_tolerant_and_save_preserves_comments(tmp_path):
    path = tmp_path / "keyconf.ini"
    path.write_bytes(
        ("; 手編集コメント\n[Key]\nclose_tab = Ctrl+W\n"
         "[Key]\nclose_tab = Ctrl+Shift+W\n"
         "unknown_action = Ctrl+Z\n").encode("cp932"))
    conf = KeyConf.load(path)
    # 重複セクション・項目でも後の行が効く
    assert conf.keys["close_tab"] == "Ctrl+Shift+W"
    conf.keys["reload"] = "F6"
    conf.save(path)
    text = path.read_bytes().decode("cp932")
    assert "; 手編集コメント" in text
    assert "unknown_action = Ctrl+Z" in text
    assert KeyConf.load(path).keys["reload"] == "F6"


def test_settings_page_and_save_wiring():
    settings = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "KeyConfEditorPage" in settings
    assert 'add_page("機能", "キーコンフィグ"' in settings
    assert "def keyconf_result" in settings
    assert "key_editor.flush_pending()" in settings
    assert "key_editor.disk_changed()" in settings
    # Janeインポート後に旧編集で上書き戻さない
    assert "key_editor.load()" in settings
    page = (SRC / "keyconfedit_ui.py").read_text(encoding="utf-8")
    for label in ("キーを押して割り当て", "未割り当てにする",
                  "既定に戻す", "すべて既定に戻す", "再読込",
                  "⚠競合", "絞り込み"):
        assert label in page
    # 実在シグナルだけを使う（PySide6スタブで確認）
    for signal in ("currentRowChanged", "textChanged",
                   "editingFinished", "keySequenceChanged",
                   "clicked"):
        assert signal in page
    assert "setMaximumSequenceLength(1)" in page
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "dialog.keyconf_result()" in app
    assert "self.save_keyconf_result(" in app
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    assert "def apply_keyconf" in menus
    assert "def save_keyconf_result" in menus
    assert "keyconf.ini を保存できませんでした" in menus
    assert '"keyconf_edit"' in menus
    assert 'page=("機能", "キーコンフィグ")' in menus
    # 競合時は先勝ち・post_submit は全体に張らない
    assert "used_keys" in menus
    assert 'name != "post_submit"' in menus
    keyconf = (SRC / "keyconf.py").read_text(encoding="utf-8")
    assert '"keyconf_edit": ("", "キーコンフィグの編集（設定）")' \
        in keyconf
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "keyconf_edit = " in sample
    assert "keyconf_edit = キーコンフィグの編集（設定）" in sample
    ops = (SRC / "janeimportops.py").read_text(encoding="utf-8")
    assert "apply_keyconf(KeyConf.load" in ops
