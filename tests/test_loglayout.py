"""Jane互換ログフォルダ構成のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.loglayout import (BoardLog, board_folder,
                                migrate_legacy_log_dir)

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


def test_migrate_legacy_log_dir(tmp_path):
    legacy = tmp_path / "appdata" / "OpenJane-Py" / "Log"
    (legacy / "2ch" / "雑談系２" / "ニュー速(嫌儲)").mkdir(parents=True)
    (legacy / "config.json").write_text("{}", encoding="utf-8")
    (legacy / "favorites.json").write_text("[]", encoding="utf-8")
    (legacy / "search.db").write_bytes(b"old-db")
    dat = legacy / "2ch" / "雑談系２" / "ニュー速(嫌儲)" / "9245000000.dat"
    dat.write_bytes(b"dat-body")

    dest = tmp_path / "exe" / "Log"
    assert migrate_legacy_log_dir(dest, legacy) is True
    assert (dest / "config.json").exists()
    assert (dest / "favorites.json").exists()
    assert (dest / "2ch" / "雑談系２" / "ニュー速(嫌儲)"
            / "9245000000.dat").read_bytes() == b"dat-body"
    # 検索DBは持ち込まない。元フォルダは消さない
    assert not (dest / "search.db").exists()
    assert dat.exists()
    # 2回目は上書きしない
    (dest / "config.json").write_text('{"new": true}', encoding="utf-8")
    assert migrate_legacy_log_dir(dest, legacy) is False
    assert (dest / "config.json").read_text(encoding="utf-8") == '{"new": true}'


def test_migrate_legacy_log_dir_no_legacy(tmp_path):
    dest = tmp_path / "Log"
    assert migrate_legacy_log_dir(dest, tmp_path / "missing") is False
    assert not dest.exists()
