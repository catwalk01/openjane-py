"""設定・セッション・Samba・置換・AA・コマンド・NG拡張のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.aa import load_aa_list
from openjane.boardcfg import BoardCustomize
from openjane.commands import CommandSet
from openjane.config import Settings, save_with_backup
from openjane.model import Res
from openjane.ng import NGFilter
from openjane.replace import Replacer
from openjane.samba import WriteWait
from openjane.session import RecentList, Session, TextList, append_kakikomi

BOARD = "https://hayabusa9.5ch.io/news4vip/"


def test_settings_and_backup(tmp_path):
    path = tmp_path / "config.json"
    s = Settings(default_name="名無し", ng_transparent=True)
    s.save(path)
    s.default_name = "変更後"
    s.save(path)
    assert Settings.load(path).default_name == "変更後"
    assert Settings.load(path).ng_transparent
    assert Path(f"{path}.bak").exists()  # 世代バックアップ


def test_session_and_lists(tmp_path):
    session = Session(board_url=BOARD, board_name="VIP",
                      tabs=[{"board_url": BOARD, "dat_name": "1700000000",
                             "title": "テスト"}], active_tab=0)
    session.save(tmp_path / "session.dat")
    loaded = Session.load(tmp_path / "session.dat")
    assert loaded.tabs[0]["dat_name"] == "1700000000"

    names = TextList()
    names.add("名無し")
    names.add("コテハン")
    names.add("名無し")  # 先頭へ移動
    assert names.items == ["名無し", "コテハン"]
    names.save(tmp_path / "name.dat")
    assert TextList.load(tmp_path / "name.dat").items[0] == "名無し"

    recent = RecentList()
    recent.add(BOARD, "1700000000", "テスト")
    recent.save(tmp_path / "RecentlyRead.dat")
    assert RecentList.load(tmp_path / "RecentlyRead.dat") \
        .entries[0].title == "テスト"

    append_kakikomi(tmp_path / "kakikomi.txt", BOARD, "1700000000",
                    "テスト", "名無し", "sage", "本文です")
    assert "本文です" in (tmp_path / "kakikomi.txt").read_text(
        encoding="utf-8")


def test_samba(tmp_path):
    wait = WriteWait()
    assert wait.remaining(BOARD) == 0
    learned = wait.learn_from_error(
        BOARD, "Samba24: 30秒待ってから書き込んでください")
    assert learned == 30
    wait.note_posted(BOARD)
    assert 25 <= wait.remaining(BOARD) <= 30
    assert wait.remaining(BOARD, adjust=10) >= 35
    wait.save(tmp_path / "WriteWait.ini")
    assert WriteWait.load(tmp_path / "WriteWait.ini") \
        .waits["hayabusa9.5ch.io"] == 30
    assert wait.learn_from_error(BOARD, "普通のエラー") is None


def test_replace_and_aa(tmp_path):
    (tmp_path / "ReplaceStr.txt").write_text(
        "age\tsage\n\\d+円\t金額\trx\n", encoding="utf-8")
    replacer = Replacer.load(tmp_path / "ReplaceStr.txt")
    assert replacer.apply("age 100円") == "sage 金額"

    (tmp_path / "AAList.txt").write_text(
        "[やる夫]\n ∧＿∧\n（´∀｀）\n\n[モナー]\n ∧＿∧\n", encoding="utf-8")
    entries = load_aa_list(tmp_path / "AAList.txt")
    assert [e.title for e in entries] == ["やる夫", "モナー"]


def test_commands_and_boardcfg(tmp_path):
    (tmp_path / "command.dat").write_text(
        "開く\txdg-open $URL\n", encoding="utf-8")
    (tmp_path / "URLExec.dat").write_text(
        "example\\.com\tmpv $URL\n", encoding="utf-8")
    (tmp_path / "SearchEngineList.ini").write_text(
        "[SearchEngine]\nGoogle = https://www.google.com/search?q=%s\n",
        encoding="utf-8")
    cmds = CommandSet.load(tmp_path)
    assert cmds.commands[0].name == "開く"
    assert cmds.url_exec[0].match("https://example.com/x")
    assert cmds.search_url("Google", "テスト") == \
        "https://www.google.com/search?q=%E3%83%86%E3%82%B9%E3%83%88"

    (tmp_path / "brdcustomize.ini").write_text(
        "[news4vip]\nmail = sage\nskin = dark\n", encoding="utf-8")
    custom = BoardCustomize.load(tmp_path / "brdcustomize.ini") \
        .for_board(BOARD)
    assert custom.mail == "sage" and custom.skin == "dark"


def test_ng_extensions(tmp_path):
    ng = NGFilter()
    ng.add("thread", "荒らしスレ")
    assert ng.is_ng_thread("荒らしスレ part2")
    assert not ng.is_ng_thread("普通のスレ")
    ng.add("ex", "name:コテ&word:宣伝")
    res = Res(number=1, name="コテハン", mail="", date_id="",
              body="宣伝です", title="t")
    assert ng.check(res) is not None
    res2 = Res(number=2, name="コテハン", mail="", date_id="",
               body="普通", title="t")
    assert ng.check(res2) is None
    # Jane txt 相互運用
    ng.add("word", "NGワード")
    ng.export_jane_txt(tmp_path)
    assert (tmp_path / "NGwords.txt").exists()
    ng2 = NGFilter()
    assert ng2.import_jane_txt(tmp_path) >= 2
    assert ng2.is_ng_thread("荒らしスレ")
