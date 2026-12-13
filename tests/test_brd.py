"""jane2ch.brd 形式のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.brd import BrdStore, boards_to_brd, brd_to_boards
from openjane.model import Board

SAMPLE = ("0,3\r\n"
          "外部板\t0C\r\n"
          "\tkenmo.org\tpoverty\t嫌儲.org\r\n"
          "ヘッドライン\t0\r\n"
          "\theadline.5ch.io\tbbynamazu\t地震速報\r\n"
          "\theadline.5ch.io\tbbyall\t総合\r\n").encode("cp932")


def test_brd_parse():
    boards, custom = brd_to_boards(SAMPLE)
    assert custom == {"外部板"}
    assert len(boards) == 3
    assert boards[0].url == "https://kenmo.org/poverty/"
    assert boards[0].category == "外部板"
    assert boards[1].name == "地震速報"
    assert boards[1].category == "ヘッドライン"


def test_brd_roundtrip(tmp_path):
    boards, custom = brd_to_boards(SAMPLE)
    store = BrdStore(tmp_path)
    store.save(boards, custom)
    assert (tmp_path / "jane2ch.brd").read_bytes() == SAMPLE
    boards2, custom2 = store.load()
    assert [b.url for b in boards2] == [b.url for b in boards]
    assert custom2 == custom
