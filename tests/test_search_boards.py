"""ログ検索の板選択（横断選択）のテスト。

同名板がカテゴリ違いで存在しても board_path で区別して
絞れること、簡易選択・対象なし・旧DB移行・消えたdatの
索引掃除、ダイアログ配線を確認する。
"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Board
from openjane.search import LogSearch
from openjane.searchboards import (EMPTY_REASONS, MODE_ACTIVE, MODE_ALL,
                                   MODE_CUSTOM, MODE_FAVORITES, MODE_OPEN,
                                   MODE_THREAD_BOARD, BoardChoice,
                                   choice_for_board, dedupe_choices,
                                   log_board_choices, simple_selection,
                                   target_keys)

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _write_dat(folder: Path, dat_name: str, title: str, body: str):
    folder.mkdir(parents=True, exist_ok=True)
    dat = (f"名無し<>sage<>2026/01/01(木) 00:00:00.00 "
           f"ID:AbCdEfGh<>{body}<>{title}\n")
    (folder / f"{dat_name}.dat").write_bytes(dat.encode("cp932"))


def _make_logs(tmp_path):
    # 同名板「同名板」がカテゴリ違いで2つ、同dat番号
    _write_dat(tmp_path / "2ch" / "カテゴリA" / "同名板",
               "1700000000", "Aのスレ", "共通の話題です")
    _write_dat(tmp_path / "2ch" / "カテゴリB" / "同名板",
               "1700000000", "Bのスレ", "共通の話題です")
    _write_dat(tmp_path / "2ch" / "カテゴリA" / "別板",
               "1700000001", "別板のスレ", "共通の話題です")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def test_board_filter_distinguishes_same_name_boards(tmp_path):
    searcher = _make_logs(tmp_path)
    # 全板（従来通り）
    assert len(searcher.instant_search("共通の話題")) == 3
    # board_path で1板だけ（FTS即答経路）
    hits = searcher.instant_search(
        "共通の話題", boards={"2ch/カテゴリA/同名板"})
    assert len(hits) == 1
    assert hits[0].title == "Aのスレ"
    assert hits[0].board_path == "2ch/カテゴリA/同名板"
    # 走査経路（正規表現・範囲・日付併用）でも同じ
    import datetime
    hits = searcher.instant_search(
        "共通.*話題", regex_mode=True, scope="body",
        date_from=datetime.date(2025, 1, 1),
        date_to=datetime.date(2027, 1, 1),
        boards={"2ch/カテゴリB/同名板", "2ch/カテゴリA/別板"})
    assert {h.title for h in hits} == {"Bのスレ", "別板のスレ"}
    # 板名だけの指定では当たらない（旧配置の board_path=板名を
    # 選んだときにカテゴリ違いの同名板へ漏らさないため。
    # キーは board_path のみ）
    assert searcher.instant_search(
        "共通の話題", boards={"同名板"}) == []
    # 対象なしは空（全件へ広げない）
    assert searcher.instant_search("共通の話題", boards=set()) == []
    assert searcher.search("共通の話題", boards=set()) == []
    # スレタイ検索も絞れる
    rows = searcher.search_threads(
        "スレ", boards={"2ch/カテゴリA/同名板"})
    assert len(rows) == 1 and rows[0][2] == "Aのスレ"


def test_deleted_dat_index_purged(tmp_path):
    searcher = _make_logs(tmp_path)
    gone = tmp_path / "2ch" / "カテゴリA" / "別板" / "1700000001.dat"
    gone.unlink()
    searcher.index_all()
    hits = searcher.instant_search("共通の話題")
    assert {h.title for h in hits} == {"Aのスレ", "Bのスレ"}
    assert searcher.search_threads("別板") == []


def test_old_db_migration_adds_board_path(tmp_path):
    # v2形式のDB（board_path無し）を作って開き直す。
    # 旧形式は本文複製で肥大するため、ファイルごと捨てて
    # 小さい形式（v4）で作り直す
    _write_dat(tmp_path / "2ch" / "カテゴリA" / "同名板",
               "1700000000", "Aのスレ", "共通の話題です")
    db = sqlite3.connect(str(tmp_path / "search.db"))
    db.executescript(
        """
        CREATE TABLE files (path TEXT PRIMARY KEY, mtime REAL,
                            size INTEGER);
        CREATE VIRTUAL TABLE res_fts USING fts5(
            board, dat_name, title, name, body,
            tokenize = 'trigram');
        CREATE TABLE res_meta (rowid INTEGER PRIMARY KEY,
                               res_number INTEGER,
                               date_id TEXT DEFAULT '');
        CREATE TABLE threads (board TEXT, dat_name TEXT, title TEXT,
                              res_count INTEGER,
                              PRIMARY KEY (board, dat_name));
        PRAGMA user_version = 2;
        """)
    db.commit()
    db.close()
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    hits = searcher.instant_search(
        "共通の話題", boards={"2ch/カテゴリA/同名板"})
    assert len(hits) == 1 and hits[0].board_path == "2ch/カテゴリA/同名板"
    version = searcher.db.execute("PRAGMA user_version").fetchone()[0]
    assert version == 4
    assert "作り直します" in searcher.migration_notice


def test_simple_selection_modes(tmp_path):
    active = choice_for_board(
        Board(name="アクティブ板", url="https://a.5ch.io/act/",
              category="カテゴリA"), tmp_path)
    opened = choice_for_board(
        Board(name="開いている板", url="https://a.5ch.io/open/",
              category="カテゴリA"), tmp_path)
    fav = choice_for_board(
        Board(name="お気に入り板", url="https://a.5ch.io/fav/",
              category="カテゴリB"), tmp_path)
    assert active.board_path == "2ch/カテゴリA/アクティブ板"
    # 4 全取得ログは絞り込みなし
    assert simple_selection(MODE_ALL, active=active) is None
    assert target_keys(None) is None
    # 1/2/3/5
    assert simple_selection(MODE_ACTIVE, active=active) == [active]
    assert simple_selection(
        MODE_OPEN, open_boards=[opened, opened, active]) == \
        [opened, active]
    assert simple_selection(
        MODE_FAVORITES, favorite_boards=[fav]) == [fav]
    assert simple_selection(
        MODE_THREAD_BOARD, thread_board=opened) == [opened]
    # 対象が無いモードは空＋理由（全件へ広げない）
    for mode in (MODE_ACTIVE, MODE_OPEN, MODE_FAVORITES,
                 MODE_THREAD_BOARD, MODE_CUSTOM):
        assert EMPTY_REASONS[mode]
    assert simple_selection(MODE_ACTIVE, active=None) == []
    assert target_keys([]) == set()
    assert dedupe_choices([active, active, None]) == [active]


def test_log_board_choices_scan(tmp_path):
    _make_logs(tmp_path)
    # setting.idb から板URLも読む（お気に入りの寄せ用）
    folder = tmp_path / "2ch" / "カテゴリA" / "同名板"
    (folder / "setting.idb").write_bytes(
        "https://a.5ch.io/same/SETTING.TXT\r\n\r\n".encode("cp932"))
    choices = log_board_choices(tmp_path)
    paths = {c.board_path for c in choices}
    assert paths == {"2ch/カテゴリA/同名板", "2ch/カテゴリB/同名板",
                     "2ch/カテゴリA/別板"}
    by_path = {c.board_path: c for c in choices}
    assert by_path["2ch/カテゴリA/同名板"].url == "https://a.5ch.io/same/"
    assert by_path["2ch/カテゴリA/同名板"].category == "カテゴリA"


def test_search_dialog_board_selection_wiring():
    dialog = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    # 簡易選択1〜5と追加候補／検索対象／追加・削除
    for text in ("追加候補(S)", "検索対象(L)", "追加(A)", "削除(D)",
                 "簡易選択", "全取得ログ（全板）"):
        assert text in dialog, text
    boards = (ROOT / "searchboards.py").read_text(encoding="utf-8")
    for text in ("1 アクティブな板", "2 タブで開いている板",
                 "3 お気に入りの板", "4 全取得ログ",
                 "5 アクティブなスレの板"):
        assert text in boards, text
    # 検索へ対象板を渡し、対象なしは理由表示で止める
    assert "boards=target_keys(self._target_choices)" in dialog
    assert "_empty_target_reason" in dialog
    # 手動追加／削除は手動モードになり、ラジオ再入で対象を
    # 作り直さない（blockSignals）
    assert "MODE_CUSTOM" in dialog
    assert "blockSignals(True)" in dialog
    # 既定は全取得ログ（従来の全件検索を変えない）
    assert "_apply_simple_mode(MODE_ALL)" in dialog
    # dialogs.py からは再エクスポートで従来の入口を保つ
    dialogs = (ROOT / "dialogs.py").read_text(encoding="utf-8")
    assert "from .search_dialog import SearchDialog" in dialogs
    # 結果ジャンプは board_path のフォルダを優先する
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'getattr(hit, "board_path", "")' in app
    # 履歴は従来通り確定時だけ（板選択で汚さない）
    assert dialog.count("_record_search_history") == 2
    choice = BoardChoice(name="板", board_path="2ch/カテゴリ/板")
    assert choice.key == "2ch/カテゴリ/板"


def test_old_layout_board_does_not_leak_to_same_name(tmp_path):
    # 旧配置 <log_dir>/同名板 と 2ch/カテゴリB/同名板
    _write_dat(tmp_path / "同名板", "1700000000", "旧配置のスレ",
               "共通の話題です")
    _write_dat(tmp_path / "2ch" / "カテゴリB" / "同名板",
               "1700000000", "Bのスレ", "共通の話題です")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    hits = searcher.instant_search("共通の話題", boards={"同名板"})
    assert [h.title for h in hits] == ["旧配置のスレ"]
    # 文字列をそのまま渡しても1文字ずつに分解されない
    assert len(searcher.instant_search(
        "共通の話題", boards="同名板")) == 1


def test_orphan_index_rows_purged(tmp_path):
    searcher = _make_logs(tmp_path)
    # files と実datがずれた状態（移行・フォルダ移動相当）:
    # datを消して files 行も消すと、旧実装では幽霊が残った
    gone = tmp_path / "2ch" / "カテゴリA" / "別板" / "1700000001.dat"
    gone.unlink()
    searcher.db.execute("DELETE FROM files WHERE path LIKE ?",
                        ("%1700000001.dat",))
    searcher.db.commit()
    searcher.index_all()
    hits = searcher.instant_search("共通の話題")
    assert {h.title for h in hits} == {"Aのスレ", "Bのスレ"}
    assert searcher.search_threads("別板") == []


def test_concurrent_index_and_search(tmp_path):
    # 索引更新（別スレッド）と検索が競合しても malformed に
    # ならず、並行 index_all でも重複行が残らない
    import threading
    for board in range(10):
        for dat in range(5):
            _write_dat(
                tmp_path / "2ch" / "カテゴリ" / f"板{board}",
                f"17000000{dat:02d}", f"スレ{board}-{dat}",
                "共通の話題です")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert len(searcher.instant_search(
        "共通の話題", limit=1000)) == 50
    # 全datを書き換えて再索引が必要な状態にする
    for dat_path in tmp_path.rglob("*.dat"):
        dat_path.write_bytes(dat_path.read_bytes() + b"\n")
    errors = []

    def run_index():
        try:
            searcher.index_all()
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=run_index) for _ in range(3)]
    for thread in threads:
        thread.start()
    while any(t.is_alive() for t in threads):
        hits = searcher.instant_search("共通の話題", limit=1000)
        assert len(hits) == 50  # 更新前スナップショットで欠けない
    for thread in threads:
        thread.join()
    assert errors == []
    assert len(searcher.instant_search(
        "共通の話題", limit=1000)) == 50


def test_board_url_from_log_prefers_newest(tmp_path):
    import os
    from openjane.searchboards import _board_url_from_log
    folder = tmp_path / "2ch" / "カテゴリ" / "板"
    folder.mkdir(parents=True)
    # 古い setting.idb（移転前URL）と新しい idx（移転後URL）
    (folder / "setting.idb").write_bytes(
        "https://old.5ch.io/board/SETTING.TXT\r\n".encode("cp932"))
    idx_lines = ["題", "", "1", "0", "",
                 "https://new.5ch.io/board", "0", "0", "", "",
                 "1", "1", "0"]
    (folder / "1700000000.idx").write_bytes(
        ("\r\n".join(idx_lines) + "\r\n").encode("cp932"))
    os.utime(folder / "setting.idb", (1000, 1000))
    os.utime(folder / "1700000000.idx", (2000, 2000))
    assert _board_url_from_log(folder) == "https://new.5ch.io/board/"
    # 壊れた新しい idx があっても読める idx へ落ちる
    (folder / "1700000001.idx").write_bytes(b"broken\r\n")
    os.utime(folder / "1700000001.idx", (3000, 3000))
    assert _board_url_from_log(folder) == "https://new.5ch.io/board/"


def test_search_dialog_adjacent_wiring():
    dialog = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    boards = (ROOT / "searchboards.py").read_text(encoding="utf-8")
    # URL正規化で寄せる／空URLの幻板を作らない（材料作りは
    # ワーカースレッド側の searchboards へ移した）
    assert "normalize_board_url" in boards
    assert 'not getattr(board, "url", "")' in boards
    # local:// は board_path で同一性を保つ
    assert "by_path.get(key)" in boards
    # フィルタで隠れた選択を混入させない
    assert "item.isHidden()" in dialog
    # 索引失敗の理由表示・開き直しで最新化
    assert "format_index_error" in dialog
    assert "def refresh_on_reopen" in dialog
    # 履歴は実行済みクエリだけ
    assert "_executed_query" in dialog
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    # ダイアログは1つだけ使い回す／local:// に board_path
    assert "_search_dialog" in (ROOT / "findops.py").read_text(
        encoding="utf-8")
    assert 'f"local://{local_key}/"' in app
    assert "thread.res_count = len(thread.res_list)" in app


def test_phrase_and_case_sensitive_not_lost_in_fast_path(tmp_path):
    # FTS即答経路はフレーズ（"..."）を空白分割で壊し、
    # 大文字小文字の区別もできない。板選択と併用しても
    # 走査経路へ回って正しく当たること
    _write_dat(tmp_path / "2ch" / "カテゴリA" / "板",
               "1700000000", "題", "Hello World です")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    boards = {"2ch/カテゴリA/板"}
    assert len(searcher.instant_search(
        '"Hello World"', boards=boards)) == 1
    assert searcher.instant_search(
        '"World Hello"', boards=boards) == []
    assert len(searcher.instant_search(
        "Hello", case_sensitive=True, boards=boards)) == 1
    assert searcher.instant_search(
        "HELLO", case_sensitive=True, boards=boards) == []
    # 区別なしの単純ANDは従来通り当たる
    assert len(searcher.instant_search(
        "HELLO", boards=boards)) == 1


def test_resolve_board_includes_external_boards():
    # 再起動後（registry未登録）でも外部板の正式名・カテゴリで
    # ログフォルダを決められるよう、板解決候補に外部板を含める
    boardops = (ROOT / "boardops.py").read_text(encoding="utf-8")
    assert boardops.count('"external_boards"') >= 2
    from openjane.model import resolve_board
    incoming = Board(name="", url="https://example.test/xyz/")
    external = Board(name="○○板", url=incoming.url,
                     category="外部板")
    assert resolve_board(incoming, [external]) is external
