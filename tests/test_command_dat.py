"""command.dat（外部コマンド）仕様準拠の回帰テスト。"""

from pathlib import Path

from openjane.commands import (
    PLACE_LIST, PLACE_RESNUM, PLACE_THREAD, PLACE_TOOL,
    CommandContext, CommandSet, command_argv,
    extract_list_entries, is_url_command, needs_input,
    parse_command_dat, split_command_kind, substitute,
)

ROOT = Path(__file__).resolve().parents[1]


def test_prefix_places_and_default():
    commands, errors = parse_command_dat(
        "*ツールのみ=cmd1\n"
        "/スレ欄のみ=cmd2\n"
        "+レス番=cmd3\n"
        "%一覧のみ=cmd4\n"
        "無印=cmd5\n")
    assert errors == []
    by_name = {c.name: c for c in commands}
    assert by_name["ツールのみ"].places == {PLACE_TOOL}
    assert by_name["スレ欄のみ"].places == {PLACE_THREAD}
    assert by_name["レス番"].places == {PLACE_RESNUM}
    assert by_name["一覧のみ"].places == {PLACE_LIST}
    assert by_name["無印"].places == {
        PLACE_TOOL, PLACE_THREAD, PLACE_LIST}
    cs = CommandSet(commands=commands)
    assert [c.name for c in cs.commands_for(PLACE_TOOL)] == \
        ["ツールのみ", "無印"]
    assert [c.name for c in cs.commands_for(
        ("thread", "resnum"))] == ["スレ欄のみ", "レス番", "無印"]


def test_submenu_children_inherit_places():
    commands, errors = parse_command_dat(
        "Googleで2ch全文検索=\n"
        "\t指定なし=$LIST http://example.com/?q=$TEXTIU\n"
        "\t24時間以内=$LIST http://example.com/?q=$TEXTIU&d=1\n"
        "次=cmd\n")
    assert errors == []
    parent = commands[0]
    assert parent.is_submenu
    assert [c.name for c in parent.children] == \
        ["指定なし", "24時間以内"]
    assert parent.children[0].kind == "list"
    assert commands[1].name == "次"
    # [TAB] 表記のコピペでも子項目になる
    commands2, _ = parse_command_dat("親=\n[TAB]子=cmd\n")
    assert commands2[0].children[0].name == "子"


def test_legacy_tab_format_and_comments():
    commands, errors = parse_command_dat(
        "// コメント\n\n開く\txdg-open $URL\n")
    assert errors == []
    assert commands[0].name == "開く"
    assert commands[0].command == "xdg-open $URL"


def test_broken_lines_reported_not_fatal():
    commands, errors = parse_command_dat(
        "壊れた行\n良い=cmd\n$LIST壊れ=$LIST http://e.com/\t([bad\n")
    assert [c.name for c in commands] == ["良い", "$LIST壊れ"]
    assert len(errors) == 2
    assert "1行目" in errors[0]


def test_substitute_all_keywords():
    ctx = CommandContext(
        text="選択 文字", link="https://example.com/a",
        url="https://greta.5ch.io/test/read.cgi/poverty/123/",
        title="スレタイ", number="42", boardname="ニュー速(嫌儲)",
        burl="https://greta.5ch.io/poverty/", bbsname="poverty",
        host="greta.5ch.io", datname="123", input="入力",
        basepath="C:/Jane", logpath="C:/Jane/Log",
        localdat="C:/Jane/Log/x.dat", localidx="C:/Jane/Log/x.idx")
    assert substitute("$TEXT|$LINK|$URL|$TITLE|$NUMBER", ctx) == \
        "選択 文字|https://example.com/a|" \
        "https://greta.5ch.io/test/read.cgi/poverty/123/|スレタイ|42"
    assert substitute(
        "$BOARDNAME|$BURL|$BBSNAME|$HOST|$DATNAME", ctx) == \
        "ニュー速(嫌儲)|https://greta.5ch.io/poverty/|poverty|" \
        "greta.5ch.io|123"
    assert substitute(
        "$INPUT|$BASEPATH|$LOGPATH|$LOCALDAT|$LOCALIDX", ctx) == \
        "入力|C:/Jane|C:/Jane/Log|C:/Jane/Log/x.dat|" \
        "C:/Jane/Log/x.idx"
    # キーワード直後に文字が続く書き方（$BURLi）
    assert substitute("$BURLi/$DATNAME.html", ctx) == \
        "https://greta.5ch.io/poverty/i/123.html"
    # 未知のキーワードはそのまま
    assert substitute("$FOO $TEXT", ctx) == "$FOO 選択 文字"


def test_encodings():
    ctx = CommandContext(text="あ", input="あ")
    # UTF-8
    assert substitute("$TEXTU", ctx) == "%E3%81%82"
    assert substitute("$TEXTIU", ctx) == "%E3%81%82"
    assert substitute("$INPUTU", ctx) == "%E3%81%82"
    # EUC-JP
    assert substitute("$TEXTX", ctx) == "%A4%A2"
    assert substitute("$TEXTIX", ctx) == "%A4%A2"
    assert substitute("$TEXTIE", ctx) == "%A4%A2"
    assert substitute("$INPUTX", ctx) == "%A4%A2"
    # Shift_JIS（無指定エンコード）
    assert substitute("$TEXTE", ctx) == "%82%A0"
    assert substitute("$INPUTE", ctx) == "%82%A0"
    assert needs_input("cmd $INPUT")
    assert needs_input("http://e.com/?q=$INPUTE")
    assert not needs_input("cmd $TEXT")


def test_kind_and_url_detection():
    assert split_command_kind("$LIST http://e.com/") == \
        ("list", "http://e.com/")
    assert split_command_kind("$VIEW $LINK") == ("view", "$LINK")
    assert split_command_kind("$CHOTTO $URL") == ("chotto", "$URL")
    assert split_command_kind("$LISTX cmd") == ("", "$LISTX cmd")
    assert is_url_command("http://www.google.co.jp/search?q=$TEXTU")
    assert not is_url_command("$LIST http://e.com/")
    assert not is_url_command("mpv $URL")


def test_command_argv_keeps_selection_one_arg():
    ctx = CommandContext(text='a b"; rm -rf /; echo "')
    argv = command_argv('mytool --query "$TEXT" $URL',
                        CommandContext(text=ctx.text,
                                       url="https://e.com/"))
    assert argv[0] == "mytool"
    assert argv[1] == "--query"
    # 選択文字列は空白・引用符があっても1引数に収まる
    assert argv[2] == '"a b"; rm -rf /; echo ""' or \
        argv[2] == 'a b"; rm -rf /; echo "'
    assert argv[3] == "https://e.com/"
    assert len(argv) == 4


def test_extract_list_with_pattern():
    page = (
        '</a> <a href="http://greta.5ch.io/test/read.cgi/'
        'poverty/1700000000/l100">12 スレタイA (100.5/日)</a>'
        '</td><td>321'
        '</a> <a href="http://hayabusa9.5ch.io/test/read.cgi/'
        'news4vip/1700000100/l100">3 スレタイB (50.0/日)</a>'
        '</td><td>45')
    pattern = (r'</a> <a href="(http.+?)/l100".+?\d{1,4}\s+'
               r'(.+?)\s+\([0-9. ]+/日\)</a></td><td>(\d{1,4})')
    entries = extract_list_entries(
        page, pattern, "http://ttsearch.net/")
    assert len(entries) == 2
    assert entries[0].board_url == "http://greta.5ch.io/poverty/"
    assert entries[0].dat_name == "1700000000"
    assert entries[0].title == "スレタイA"
    assert entries[0].res_count == 321
    assert entries[1].board_url == \
        "http://hayabusa9.5ch.io/news4vip/"


def test_extract_list_default_and_dedupe():
    page = (
        '<a href="https://greta.5ch.io/test/read.cgi/poverty/'
        '1700000000/">スレA</a> (123) '
        '<a href="https://greta.5ch.io/test/read.cgi/poverty/'
        '1700000000/l50">スレA重複</a> '
        '<a href="/test/read.cgi/poverty/1700000200/">スレB</a>')
    entries = extract_list_entries(
        page, "", "https://greta.5ch.io/poverty/")
    assert [(e.dat_name, e.title, e.res_count)
            for e in entries] == [
        ("1700000000", "スレA", 123),
        ("1700000200", "スレB", 0)]


def test_load_shift_jis_and_sample(tmp_path):
    (tmp_path / "command.dat").write_bytes(
        "検索=http://example.com/?q=$TEXTU\n".encode("cp932"))
    cs = CommandSet.load(tmp_path)
    assert cs.commands[0].name == "検索"
    assert cs.version
    sample = (ROOT / "sample" / "command.dat").read_text(
        encoding="utf-8")
    commands, errors = parse_command_dat(sample)
    assert errors == []
    names = [c.name for c in commands]
    assert "Google検索" in names
    parent = next(c for c in commands
                  if c.name == "Googleで2ch全文検索")
    assert len(parent.children) == 4
    assert all(c.kind == "list" for c in parent.children)


def test_wiring():
    ops = (ROOT / "src/openjane/commandops.py").read_text(
        encoding="utf-8")
    assert "class CommandOpsMixin" in ops
    assert "ensure_commands" in ops
    assert "_load_command_list_board" in ops
    assert "QInputDialog.getText" in ops
    menus = (ROOT / "src/openjane/menus.py").read_text(
        encoding="utf-8")
    assert "_command_menu.aboutToShow.connect" in menus
    context = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    assert '_add_command_submenu(\n            menu, "list"' in context
    assert '("thread", "resnum")' in context
    popup = (ROOT / "src/openjane/popupops.py").read_text(
        encoding="utf-8")
    assert "_add_command_submenu" in popup
    boardops = (ROOT / "src/openjane/boardops.py").read_text(
        encoding="utf-8")
    assert '_load_command_list_board' in boardops
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    assert "CommandOpsMixin" in app
    assert "ensure_commands(force=True)" in app
    paths = (ROOT / "src/openjane/paths.py").read_text(
        encoding="utf-8")
    assert '"command.dat": ("command.dat", "Command.dat")' in paths


def test_submenu_child_place_differs_from_parent():
    # 親は容器。子の頭文字の場所で表示される
    commands, errors = parse_command_dat(
        "親=\n\t+レス番子=tool $NUMBER\n\t/スレ欄子=tool\n")
    assert errors == []
    from openjane.commands import CommandSet
    cs = CommandSet(commands=commands)
    resnum = cs.commands_for("resnum")
    assert [c.name for c in resnum[0].children] == ["レス番子"]
    thread = cs.commands_for("thread")
    assert [c.name for c in thread[0].children] == ["スレ欄子"]
    # 親コマンド併記は警告になる
    _c, errors2 = parse_command_dat(
        "親=tool\n\t子=tool2\n")
    assert any("親のコマンド" in e for e in errors2)


def test_load_broken_layout_does_not_crash(tmp_path):
    from openjane.commands import CommandSet
    (tmp_path / "command.dat").mkdir()  # フォルダ
    (tmp_path / "SearchEngineList.ini").write_bytes(
        "[検索]\n例=https://example.com/?q=%s\n".encode(
            "cp932"))
    (tmp_path / "URLExec.dat").write_text(
        "([invalid\ttool\n"
        "example\\.com\ttool $URL\textra\n"
        "区切りなし行\n", encoding="utf-8")
    cs = CommandSet.load(tmp_path)
    assert cs.errors  # 理由が残る
    assert cs.search_engines.get("例", "").startswith(
        "https://example.com/")
    # タブを含むコマンドは切り捨てられない
    assert cs.url_exec[0].command == "tool $URL\textra"


def test_list_extract_rejects_non_http():
    entries = extract_list_entries(
        '<a href="file://host/board/1700000000">x</a>'
        '<a href="https://example.com/board/1700000001">y</a>',
        r'href="([^"]+)">([^<]+)', "https://example.com/")
    assert [e.dat_name for e in entries] == ["1700000001"]


def test_url_command_case_insensitive():
    from openjane.commands import is_url_command
    assert is_url_command("HTTPS://example.com/?q=$TEXTU")
    assert not is_url_command("file:///etc/passwd")


def test_menu_refresh_and_view_scheme_wiring():
    ops = (ROOT / "src/openjane/commandops.py").read_text(
        encoding="utf-8")
    # メニュー二重防止の再入ガード
    assert "_refreshing_command_menu" in ops
    # $VIEW のスキーム検証
    assert "$VIEW のURLが不正です" in ops
    # 世代は板ごと
    assert "_command_list_generations" in ops
    # URLExec は再読込後のルールを使う
    for name in ("threadops.py", "contextmenus.py",
                 "image_replace_ops.py", "popupops.py"):
        src = (ROOT / "src/openjane" / name).read_text(
            encoding="utf-8")
        assert "self.commands.run_url_exec" not in src, name
    # 仮想板はセッションに残さない・板タブ操作対象外
    session = (ROOT / "src/openjane/sessionops.py").read_text(
        encoding="utf-8")
    assert '"外部コマンド"' in session
    context = (ROOT / "src/openjane/contextmenus.py").read_text(
        encoding="utf-8")
    assert "is_virtual" in context
