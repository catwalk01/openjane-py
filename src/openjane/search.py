"""過去ログ検索 — SQLite FTS5（trigram）による全文検索。

旧 OpenJane の grep 検索（UGrepDlg.pas）は全 dat を毎回走査していた。
ここでは dat を一度インデックス化し、trigram トークナイザで
日本語の部分文字列検索を高速に行う。ファイルの mtime/size で
差分だけ再インデックスする。

ログ配置（Jane 互換）: <log_root>/<板名>/<スレッドキー>.dat
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .dat import parse_dat
from .render import body_to_text


@dataclass
class Hit:
    board: str
    dat_name: str
    res_number: int
    title: str
    name: str
    snippet: str


class LogSearch:
    def __init__(self, log_root: str | Path, db_path: str | Path):
        self.log_root = Path(log_root)
        self.db = sqlite3.connect(str(db_path))
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY, mtime REAL, size INTEGER);
            CREATE VIRTUAL TABLE IF NOT EXISTS res_fts USING fts5(
                board, dat_name, title, name, body,
                tokenize = 'trigram');
            CREATE TABLE IF NOT EXISTS res_meta (
                rowid INTEGER PRIMARY KEY, res_number INTEGER);
            """)

    def index_all(self) -> int:
        """変更のあった dat だけ再インデックスする。処理したファイル数を返す。"""
        changed = 0
        for dat_path in sorted(self.log_root.rglob("*.dat")):
            stat = dat_path.stat()
            row = self.db.execute(
                "SELECT mtime, size FROM files WHERE path = ?",
                (str(dat_path),)).fetchone()
            if row and row[0] == stat.st_mtime and row[1] == stat.st_size:
                continue
            self._index_file(dat_path)
            self.db.execute(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?)",
                (str(dat_path), stat.st_mtime, stat.st_size))
            changed += 1
        self.db.commit()
        return changed

    def _index_file(self, dat_path: Path) -> None:
        board = dat_path.parent.name
        dat_name = dat_path.stem
        # 旧インデックスを消す
        old = self.db.execute(
            "SELECT rowid FROM res_fts WHERE board = ? AND dat_name = ?",
            (board, dat_name)).fetchall()
        for (rowid,) in old:
            self.db.execute("DELETE FROM res_fts WHERE rowid = ?", (rowid,))
            self.db.execute("DELETE FROM res_meta WHERE rowid = ?", (rowid,))
        res_list = parse_dat(dat_path.read_bytes())
        title = res_list[0].title if res_list else ""
        for res in res_list:
            cur = self.db.execute(
                "INSERT INTO res_fts (board, dat_name, title, name, body) "
                "VALUES (?, ?, ?, ?, ?)",
                (board, dat_name, title, res.name, body_to_text(res.body)))
            self.db.execute("INSERT INTO res_meta VALUES (?, ?)",
                            (cur.lastrowid, res.number))

    def search(self, query: str, limit: int = 200) -> list[Hit]:
        """部分文字列検索。空白区切りは AND。"""
        terms = [t for t in query.split() if t]
        if not terms:
            return []
        match = " AND ".join(f'"{t}"' for t in terms)
        rows = self.db.execute(
            """
            SELECT f.board, f.dat_name, m.res_number, f.title, f.name,
                   snippet(res_fts, 4, '[', ']', '…', 24)
            FROM res_fts AS f JOIN res_meta AS m ON m.rowid = f.rowid
            WHERE res_fts MATCH ?
            ORDER BY rank LIMIT ?
            """, (match, limit)).fetchall()
        return [Hit(board=r[0], dat_name=r[1], res_number=r[2],
                    title=r[3], name=r[4], snippet=r[5]) for r in rows]
