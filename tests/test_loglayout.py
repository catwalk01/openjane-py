"""Jane互換ログフォルダ構成のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.loglayout import BoardLog, board_folder

RAW = "1234567890.dat<>テストスレ (10)\n".encode("cp932")


def test_board_folder(tmp_path):
    folder = board_folder(tmp_path, "雑談系２", "ニュー速(嫌儲)",
                          "https://greta.5ch.io/poverty/")
    assert folder == tmp_path / "2ch" / "雑談系２" / "ニュー速(嫌儲)"


def test_subject_and_idb(tmp_path):
    folder = board_folder(tmp_path, "雑談系２", "ニュー速(嫌儲)")
    log = BoardLog(folder, board_name="ニュー速(嫌儲)",
                   board_url="https://greta.5ch.io/poverty/")
    log.save_subject(RAW, "Sun, 13 Dec 2026 02:39:15 GMT")
    assert (folder / "subject.txt").read_bytes() == RAW
    lines = (folder / "subject.idb").read_bytes().decode("cp932").splitlines()
    assert lines[0] == "ニュー速(嫌儲)"
    assert lines[1] == "Sun, 13 Dec 2026 02:39:15 GMT"
    assert log.subject_last_modified() == "Sun, 13 Dec 2026 02:39:15 GMT"
    assert log.load_subject() == RAW


def test_dat_and_idx(tmp_path):
    folder = board_folder(tmp_path, "雑談系２", "ニュー速(嫌儲)")
    log = BoardLog(folder, board_name="ニュー速(嫌儲)",
                   board_url="https://greta.5ch.io/poverty/")
    log.save_dat("9245000000", b"dat-body", "★ 5ちゃんねるからのお知らせ",
                 6, "Sat, 09 Apr 2022 12:24:07 GMT")
    assert (folder / "9245000000.dat").read_bytes() == b"dat-body"
    lines = (folder / "9245000000.idx").read_bytes().decode("cp932").splitlines()
    assert lines[0] == "★ 5ちゃんねるからのお知らせ"
    assert lines[1] == "Sat, 09 Apr 2022 12:24:07 GMT"
    assert lines[2] == "6"
    assert lines[5] == "https://greta.5ch.io/poverty"
    assert log.dat_last_modified("9245000000") == "Sat, 09 Apr 2022 12:24:07 GMT"


def test_head_setting(tmp_path):
    folder = board_folder(tmp_path, "雑談系２", "ニュー速(嫌儲)")
    log = BoardLog(folder, board_name="ニュー速(嫌儲)",
                   board_url="https://greta.5ch.io/poverty/")
    log.save_head(b"<p>rule</p>", "Wed, 22 Apr 2026 16:11:01 GMT")
    log.save_setting(b"BBS_TITLE=x\n", "Fri, 13 Nov 2026 07:40:09 GMT")
    assert log.head_last_modified() == "Wed, 22 Apr 2026 16:11:01 GMT"
    assert log.setting_last_modified() == "Fri, 13 Nov 2026 07:40:09 GMT"
    lines = (folder / "setting.idb").read_bytes().decode("cp932").splitlines()
    assert lines[0] == "https://greta.5ch.io/poverty/SETTING.TXT"


