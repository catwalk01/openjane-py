"""search.db が40GB級に膨らむ件の回帰テスト。

旧形式は板名・dat名・タイトル・名前・本文を全レス行に複製
して保持していたため、ログ約10GBで索引が約40GBになった。
新形式（v4）は本文を保持しない contentless 索引で、旧DBは
ファイルごと捨てて作り直す。
"""

import random
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import LogSearch

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _write_dat(path, title, bodies):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for i, body in enumerate(bodies):
        lines.append(
            f"名無し<>sage<>2026/01/01(木) 00:00:{i % 60:02d} "
            f"ID:Aaa{i}<> {body} <>{title if i == 0 else ''}")
    path.write_bytes(("\n".join(lines) + "\n").encode("cp932"))


def test_index_does_not_store_body(tmp_path):
    marker = "唯一無二の長い本文マーカー文字列ですこれは複製されない"
    _write_dat(tmp_path / "板A" / "1700000000.dat", "題名",
               [marker, "別の本文です"])
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert searcher.instant_search("唯一無二の長い本文")
    searcher.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    raw = (tmp_path / "search.db").read_bytes()
    # trigram 索引には断片しか無いので本文そのものは入らない
    assert marker.encode("utf-8") not in raw
    sql = searcher.db.execute(
        "SELECT sql FROM sqlite_schema WHERE name = 'res_fts'"
    ).fetchone()[0]
    assert "content" in sql and "detail" in sql
    assert searcher.db.execute(
        "PRAGMA user_version").fetchone()[0] == 4
    assert searcher.db.execute(
        "PRAGMA auto_vacuum").fetchone()[0] == 2  # INCREMENTAL


def test_index_size_is_near_log_size(tmp_path):
    # 合成ログで索引がログの数倍にならないこと
    # （旧形式は同じ条件で約4倍だった）
    random.seed(7)
    words = ("今日 天気 動画 配信 ゲーム 音楽 映画 猫 犬 山 川 海 "
             "コーヒー パソコン 写真 旅行 温泉 祭り 桜 星 月 風 "
             "森 島 橋 駅 港 船 本屋 市場 公園 歌 小説 漫画").split()
    total_dat = 0
    for t in range(200):
        bodies = []
        for _ in range(100):
            body = ""
            while len(body) < 70:
                body += random.choice(words) + random.choice(
                    ["は", "が", "を", "に", "の", "、", "。", "だね"])
            bodies.append(body)
        path = tmp_path / "板A" / f"{1700000000 + t}.dat"
        _write_dat(path, f"スレ{t}の題名です", bodies)
        total_dat += path.stat().st_size
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    searcher.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db_size = (tmp_path / "search.db").stat().st_size
    assert db_size < total_dat * 1.8, (db_size, total_dat)
    assert searcher.instant_search("コーヒー")


def test_old_huge_db_is_discarded_and_rebuilt(tmp_path):
    _write_dat(tmp_path / "板A" / "1700000000.dat", "題名",
               ["探す本文です"])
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
                               date_id TEXT DEFAULT '',
                               board_path TEXT DEFAULT '');
        CREATE TABLE threads (board TEXT, dat_name TEXT,
                              title TEXT, res_count INTEGER,
                              board_path TEXT DEFAULT '',
                              PRIMARY KEY (board_path, dat_name));
        PRAGMA user_version = 3;
        """)
    # 肥大した旧索引の代わりに大きめの行を入れておく
    db.execute(
        "INSERT INTO res_fts VALUES ('板A', '1700000000', '題名',"
        " '名無し', ?)", ("旧本文" * 50000,))
    db.commit()
    db.close()
    old_size = (tmp_path / "search.db").stat().st_size
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    assert "削除して" in searcher.migration_notice
    assert "ログ自体は消えていません" in searcher.migration_notice
    searcher.index_all()
    assert searcher.instant_search("探す本文")
    assert searcher.instant_search("旧本文") == []
    searcher.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert (tmp_path / "search.db").stat().st_size < old_size


def test_corrupt_db_is_rebuilt(tmp_path):
    _write_dat(tmp_path / "板A" / "1700000000.dat", "題名",
               ["探す本文です"])
    (tmp_path / "search.db").write_bytes(b"not a database" * 100)
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert searcher.instant_search("探す本文")


def test_short_and_regex_search_scan_dat(tmp_path):
    # 3文字未満・正規表現は索引で引けないので dat 走査。
    # タグを挟んで連結する一致も落とさない
    _write_dat(tmp_path / "板A" / "1700000000.dat", "題名",
               ["猫が好きです", "<b>祭り</b>だね", "関係ない本文"])
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert len(searcher.instant_search("猫")) == 1
    assert len(searcher.instant_search("祭りだ")) == 1
    assert len(searcher.instant_search(
        "猫|祭り", regex_mode=True)) == 2
    assert searcher.instant_search(
        "猫", is_cancelled=lambda: True) == []


def test_deleted_thread_leaves_no_ghost(tmp_path):
    _write_dat(tmp_path / "板A" / "1700000000.dat", "題名",
               ["消える本文です"])
    _write_dat(tmp_path / "板A" / "1700000001.dat", "別題名",
               ["残る本文です"])
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert searcher.instant_search("消える本文")
    (tmp_path / "板A" / "1700000000.dat").unlink()
    searcher.index_all()
    assert searcher.instant_search("消える本文") == []
    assert searcher.instant_search("残る本文")
    assert searcher.search_threads("題名") == [
        ("板A", "1700000001", "別題名", 1)]


def test_dialog_shows_migration_notice():
    body = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    assert "migration_notice" in body
