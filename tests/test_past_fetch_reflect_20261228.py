"""取得済み過去ログが一覧へ反映されない件の回帰テスト。

外部板で保存先と一覧先のフォルダが割れる経路
（http/https表記ゆれ、板名が分かる前の仮名フォルダ）、
手動更新が30秒キャッシュで済む経路、表示オフのまま
取得する経路を固定する。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.loglayout import (BoardLog, find_board_folder,
                                merge_split_board_logs)
from openjane.model import Board, Res, Thread, resolve_board
from openjane.pastfetchops import PastFetchOpsMixin
from openjane.pastlog import PastLogOpsMixin

BOARD = "https://bbs.jpnkn.com/hololiveneet/"
ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _save(folder, key, title, board_url):
    BoardLog(folder, board_url=board_url).save_dat(
        key,
        f"名無し<><>2026/01/01<> 本文 <>{title}\n".encode("cp932"),
        title, 1, None)


def test_find_board_folder_finds_key_folder_dat(tmp_path):
    """正式名フォルダにsubjectだけ、datは仮名フォルダにある。"""
    saved = tmp_path / "2ch" / "外部板" / "hololiveneet"
    _save(saved, "1798369261", "hololive 9852",
          "http://bbs.jpnkn.com/hololiveneet/")
    canon = tmp_path / "2ch" / "外部板" / "hololive"
    BoardLog(canon, board_name="hololive",
             board_url=BOARD).save_subject(
                 b"1798371874.dat<>hololive 9853 (1)\n", None)
    assert find_board_folder(
        tmp_path, "外部板", "hololive", BOARD) == saved


def test_merge_split_board_logs_both_have_dat(tmp_path):
    """両フォルダにdatが割れていても正式側へ寄せる。"""
    saved = tmp_path / "2ch" / "外部板" / "hololiveneet"
    _save(saved, "1798369261", "hololive 9852",
          "http://bbs.jpnkn.com/hololiveneet/")
    canon = tmp_path / "2ch" / "外部板" / "hololive"
    _save(canon, "1798371874", "hololive 9853", BOARD)
    folder = find_board_folder(
        tmp_path, "外部板", "hololive", BOARD)
    assert folder == canon
    assert merge_split_board_logs(
        tmp_path, "外部板", "hololive", BOARD, folder) == 1
    assert (canon / "1798369261.dat").is_file()
    assert (canon / "1798369261.idx").is_file()
    # 既にある分は触らない（2回目は移すものなし）
    assert merge_split_board_logs(
        tmp_path, "外部板", "hololive", BOARD, folder) == 0


def test_merge_split_skips_other_host_same_key(tmp_path):
    """同キー・別ホストの板のdatは統合しない。"""
    other = tmp_path / "2ch" / "外部板" / "hololiveneet"
    _save(other, "1798369261", "別板",
          "https://example.com/hololiveneet/")
    canon = tmp_path / "2ch" / "外部板" / "hololive"
    _save(canon, "1798371874", "hololive 9853", BOARD)
    assert merge_split_board_logs(
        tmp_path, "外部板", "hololive", BOARD, canon) == 0
    assert (other / "1798369261.dat").is_file()
    assert not (canon / "1798369261.dat").exists()


def test_resolve_board_matches_scheme_and_www_variants():
    known = Board(name="hololive", url=BOARD, category="外部板")
    for url in ("http://bbs.jpnkn.com/hololiveneet/",
                "https://www.bbs.jpnkn.com/hololiveneet",
                "HTTPS://BBS.JPNKN.COM/hololiveneet/"):
        assert resolve_board(
            Board(name="", url=url), [known]) is known


def test_resolve_board_ignores_past_log_virtual_board():
    virtual = Board(name="hololive（過去ログ）",
                    url=BOARD + "#past-log",
                    category="過去ログ")
    incoming = Board(name="", url=BOARD)
    assert resolve_board(incoming, [virtual]) is incoming


def test_manual_reload_marks_past_cache_stale(tmp_path):
    class _Window(PastLogOpsMixin):
        def board_log(self, url):
            return SimpleNamespace(folder=tmp_path)

    window = _Window()
    window._past_log_cache = {
        str(tmp_path): {"threads": [], "at": 12345.0}}
    window._mark_past_cache_stale(BOARD)
    assert window._past_log_cache[str(tmp_path)]["at"] == 0.0
    # 手動更新経路が鮮度を落とす配線
    boardops = (ROOT / "boardops.py").read_text(encoding="utf-8")
    reload_src = boardops[
        boardops.index("def reload_thread_list"):
        boardops.index("def load_board")]
    assert "_mark_past_cache_stale" in reload_src


def test_past_fetch_start_turns_display_on(tmp_path):
    """表示オフでも明示取得したら一覧に出る形にする。"""
    messages = []
    turned = []

    class _Window(PastFetchOpsMixin):
        def __init__(self):
            self.settings = Settings()
            self.settings.show_past_logs_in_list = False
            self.tabs = {}
            self._past_fetch_label = SimpleNamespace(
                setText=lambda text: None, show=lambda: None,
                hide=lambda: None)
            self._past_fetch_stop_button = SimpleNamespace(
                show=lambda: None, hide=lambda: None)
            self.current_board = Board(
                name="hololive", url=BOARD, category="外部板")

        def statusBar(self):
            return SimpleNamespace(showMessage=messages.append)

        def set_show_past_logs(self, on):
            turned.append(on)
            self.settings.show_past_logs_in_list = on

        def log_path(self, thread):
            return tmp_path / f"{thread.dat_name}.dat"

    window = _Window()
    thread = Thread(
        board_url=BOARD, dat_name="1798371874",
        title="hololive 9853",
        res_list=[Res(number=1, name="名無し", mail="",
                      date_id="", body="前スレなし",
                      title="hololive 9853")])
    assert window.start_past_fetch(thread, manual=True) is True
    assert turned == [True]
    assert window.settings.show_past_logs_in_list is True
