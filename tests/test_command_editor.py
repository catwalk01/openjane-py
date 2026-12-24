"""command.dat 編集画面（文書モデル＋配線）のテスト。"""
from pathlib import Path

from openjane.commandedit import CommandDocument
from openjane.commands import parse_command_dat

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _flatten(commands):
    result = []
    for cmd in commands:
        result.append((cmd.name, cmd.command, cmd.pattern,
                       cmd.places, False))
        for child in cmd.children:
            result.append((child.name, child.command,
                           child.pattern, child.places, True))
    return result


def _doc_items(doc):
    from openjane.commands import _DEFAULT_PLACES, _PREFIX_PLACES
    result = []
    for node in doc.items():
        if node.prefix is None:
            parent = doc.parent_of(node)
            places = _PREFIX_PLACES.get(
                parent.prefix, _DEFAULT_PLACES) \
                if parent is not None else _DEFAULT_PLACES
        elif node.prefix:
            places = _PREFIX_PLACES[node.prefix]
        else:
            places = _DEFAULT_PLACES
        result.append((node.name, node.command, node.pattern,
                       places, node.is_child))
    return result


SAMPLE = (ROOT / "sample" / "command.dat").read_text(
    encoding="utf-8")


def test_editor_parse_matches_command_parser():
    for text in (SAMPLE,
                 "*a=cmd1\n/b=cmd2\n+c=cmd3\n%d=cmd4\ne=cmd5\n",
                 "親=\n\t子1=$VIEW $URL\n\t+子2=cmd\n次=cmd\n",
                 "旧形式\tcmd $TEXT\n壊れた行\n=名前なし\n",
                 "\t孤児=cmd\n通常=cmd\n",
                 "検索=$LIST http://example.jp/\t(a)(b)\n"):
        doc = CommandDocument.parse(text)
        commands, _errors = parse_command_dat(text)
        assert _doc_items(doc) == _flatten(commands), text


def test_unmodified_roundtrip_keeps_every_line():
    text = ("// コメント\n"
            "旧形式\tcmd $TEXT\n"
            "壊れた行\n"
            "\n"
            "親=\n"
            "[TAB]子=$VIEW $URL\n"
            "*ツールのみ = cmd  \n")
    doc = CommandDocument.parse(text)
    assert doc.serialize() == text
    assert doc.errors  # 壊れた行の理由は出る


def test_edit_only_rewrites_edited_line():
    text = ("// コメント\n"
            "旧形式\tcmd $TEXT\n"
            "壊れた行\n"
            "対象=old\n")
    doc = CommandDocument.parse(text)
    target = doc.items()[-1]
    target.name = "対象2"
    target.command = "$CHOTTO $URL"
    target.prefix = "/"
    target.modified = True
    assert doc.serialize() == (
        "// コメント\n旧形式\tcmd $TEXT\n壊れた行\n"
        "/対象2=$CHOTTO $URL\n")


def test_add_child_inherit_and_explicit_place():
    doc = CommandDocument.parse("*親=\n\t子=cmd\n")
    child = doc.add_child(doc.items()[0])
    child.name = "追加子"
    child.command = "cmd2"
    # 頭文字なし＝親と同じ。明示すればその頭文字で書く
    assert "\t追加子=cmd2\n" in doc.serialize()
    child.prefix = "+"
    assert "\t+追加子=cmd2\n" in doc.serialize()
    added = doc.add_item(doc.items()[0])
    added.name = "末尾"
    added.command = "cmd3"
    lines = doc.serialize().splitlines()
    assert lines[-1] == "末尾=cmd3"
    # 追加した通常項目は親ブロック（子含む）の後に入る
    assert lines.index("末尾=cmd3") > lines.index("\t+追加子=cmd2")


def test_delete_parent_removes_children_only():
    doc = CommandDocument.parse(
        "親=\n\t子1=a\n\t子2=b\n残る=c\n")
    removed = doc.remove(doc.items()[0])
    assert [n.name for n in removed] == ["親", "子1", "子2"]
    assert doc.serialize() == "残る=c\n"


def test_move_parent_block_with_comment_and_children():
    doc = CommandDocument.parse(
        "// 一つ目\n一つ目=\n\t子=a\n\n二つ目=b\n")
    first = doc.items()[0]
    assert doc.move(first, 1)
    assert doc.serialize() == \
        "二つ目=b\n\n// 一つ目\n一つ目=\n\t子=a\n"
    assert doc.move(first, -1)
    assert not doc.move(first, -1)  # 端では動かない


def test_move_child_stays_within_siblings():
    doc = CommandDocument.parse(
        "親=\n\t子1=a\n\t子2=b\n次=c\n")
    child2 = doc.items()[2]
    assert doc.move(child2, -1)
    assert [n.name for n in doc.items()] == \
        ["親", "子2", "子1", "次"]
    assert not doc.move(child2, -1)
    child1 = doc.items()[2]
    assert not doc.move(child1, 1)  # 親の外へは出ない


def test_validate_blocks_bad_edits_not_existing_broken():
    doc = CommandDocument.parse(
        "検索=$LIST http://example.jp/\t([invalid\n通常=cmd\n")
    # 既存の不正な抽出式は理由表示のみで保存を止めない
    assert doc.errors and doc.validate() == []
    node = doc.items()[1]
    node.modified = True
    node.name = ""
    assert any("空" in p for p in doc.validate())
    node.name = "a=b"
    assert any("=" in p for p in doc.validate())
    node.name = "*先頭"
    assert any("表示場所" in p for p in doc.validate())
    node.name = "通常"
    node.command = "cmd\twith-tab"
    assert any("タブ" in p for p in doc.validate())
    node.command = "$LIST http://example.jp/"
    node.pattern = "([invalid"
    assert any("抽出正規表現" in p for p in doc.validate())
    node.pattern = "(a)"
    assert doc.validate() == []


def test_orphan_child_becomes_top_level_on_edit():
    doc = CommandDocument.parse("\t孤児=cmd\n")
    node = doc.items()[0]
    assert not node.is_child and doc.errors
    node.command = "cmd2"
    node.modified = True
    assert doc.serialize() == "孤児=cmd2\n"


def test_encoding_and_newline_preserved():
    raw = "検索=cmd $TEXT\r\n次=cmd2\r\n".encode("cp932")
    doc = CommandDocument.from_bytes(raw)
    assert doc.encoding == "cp932" and doc.newline == "\r\n"
    node = doc.items()[0]
    node.command = "cmd $TEXTU"
    node.modified = True
    assert doc.to_bytes() == \
        "検索=cmd $TEXTU\r\n次=cmd2\r\n".encode("cp932")
    # Shift_JIS で書けない文字が入ったら UTF-8 へ切り替える
    node.name = "検索🏺"
    assert "検索🏺".encode("utf-8") in doc.to_bytes()
    bom = CommandDocument.from_bytes(
        b"\xef\xbb\xbf" + "a=cmd\n".encode("utf-8"))
    assert bom.to_bytes().startswith(b"\xef\xbb\xbf")
    assert CommandDocument.from_bytes(None).existed is False


def test_settings_page_wiring():
    settings = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "CommandEditorPage" in settings
    assert 'add_page("機能", "外部コマンド"' in settings
    assert "def command_result" in settings
    assert "def accept" in settings
    assert "validation_errors" in settings
    assert "disk_changed" in settings
    page = (SRC / "commandedit_ui.py").read_text(encoding="utf-8")
    for label in ("追加", "子項目を追加", "削除", "上へ", "下へ",
                  "再読込", "表示場所", "抽出正規表現",
                  "コマンドへ挿入"):
        assert label in page
    # 実在シグナルだけを使う（currentRowChanged 等）
    for signal in ("currentRowChanged", "textChanged",
                   "currentIndexChanged", "clicked"):
        assert signal in page


def test_save_and_entry_wiring():
    app = (SRC / "app.py").read_text(encoding="utf-8")
    # 保存してから再読込する（即反映）。未編集では触らない
    assert "dialog.command_result()" in app
    assert app.index("dialog.command_result()") < \
        app.index("self.ensure_commands(force=True)")
    assert "command.dat を保存できませんでした" in app
    menus = (SRC / "menus.py").read_text(encoding="utf-8")
    assert '"command_edit"' in menus
    assert 'page=("機能", "外部コマンド")' in menus
    keyconf = (SRC / "keyconf.py").read_text(encoding="utf-8")
    assert '"command_edit": ("", "外部コマンドの編集（設定）")' \
        in keyconf
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "command_edit = " in sample
    ops = (SRC / "commandops.py").read_text(encoding="utf-8")
    assert '"command_edit"' in ops  # ツール→外部コマンド末尾の入口
