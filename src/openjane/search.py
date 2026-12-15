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
from .query import Query, parse_query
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
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY, mtime REAL, size INTEGER);
            CREATE VIRTUAL TABLE IF NOT EXISTS res_fts USING fts5(
                board, dat_name, title, name, body,
                tokenize = 'trigram');
            CREATE TABLE IF NOT EXISTS res_meta (
                rowid INTEGER PRIMARY KEY, res_number INTEGER,
                date_id TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS threads (
                board TEXT, dat_name TEXT, title TEXT,
                res_count INTEGER, PRIMARY KEY (board, dat_name));
            """)
        # 旧DBへの列追加
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(res_meta)")]
        if "date_id" not in cols:
            self.db.execute(
                "ALTER TABLE res_meta ADD COLUMN date_id TEXT DEFAULT ''")
        # v2: 名前・タイトルの実体参照（&quot; / &#127994; 等）をほどいて
        # 索引するようになった。旧索引のままだと絵文字・引用符で
        # 検索しても当たらないので、差分判定を捨てて再索引させる。
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            self.db.execute("DELETE FROM files")
            self.db.execute("PRAGMA user_version = 2")
            self.db.commit()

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
        self.db.execute(
            "INSERT OR REPLACE INTO threads VALUES (?, ?, ?, ?)",
            (board, dat_name, title, len(res_list)))
        for res in res_list:
            cur = self.db.execute(
                "INSERT INTO res_fts (board, dat_name, title, name, body) "
                "VALUES (?, ?, ?, ?, ?)",
                (board, dat_name, title, res.name, body_to_text(res.body)))
            self.db.execute("INSERT INTO res_meta VALUES (?, ?, ?)",
                            (cur.lastrowid, res.number, res.date_id))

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

    @staticmethod
    def _res_date(dat_name: str, date_id: str):
        """レス日付（date_id優先、なければスレ作成日時）。"""
        import datetime as _dt
        import re as _re
        m = _re.search(r"(\d{4})/(\d{1,2})/(\d{1,2})", date_id or "")
        if m:
            try:
                return _dt.date(int(m.group(1)), int(m.group(2)),
                                int(m.group(3)))
            except ValueError:
                pass
        try:
            return _dt.datetime.fromtimestamp(int(dat_name)).date()
        except (ValueError, OverflowError, OSError):
            return None

    def instant_search(self, query_text: str, regex_mode: bool = False,
                       case_sensitive: bool = False,
                       limit: int = 300,
                       date_from=None, date_to=None,
                       scope: str = "all") -> list[Hit]:
        """検索。演算子・フィールド指定・正規表現対応。

        単純なAND検索はFTS5で即答し、複雑なクエリは
        インデックス済みテキストを走査する（dat再読込なし）。
        """
        query = parse_query(query_text, regex_mode, case_sensitive)
        if not regex_mode and len(query.groups) == 1 and all(
                not t.field and not t.negate and len(t.text) >= 3
                for t in query.groups[0]):
            if date_from is None and date_to is None and scope == "all":
                return self.search(query_text, limit)
        hits: list[Hit] = []
        rows = self.db.execute(
            """
            SELECT f.board, f.dat_name, m.res_number, f.title, f.name,
                   f.body, m.date_id
            FROM res_fts AS f JOIN res_meta AS m ON m.rowid = f.rowid
            """)
        for board, dat_name, number, title, name, body, date_id in rows:
            fields = {"title": title, "board": board, "name": name,
                      "id": date_id, "body": body, "ext": "dat"}
            if scope == "body":
                fields["title"] = ""
            elif scope == "title":
                fields["body"] = ""
                fields["name"] = ""
            if date_from is not None or date_to is not None:
                res_date = self._res_date(dat_name, date_id)
                if res_date is None:
                    continue
                if date_from is not None and res_date < date_from:
                    continue
                if date_to is not None and res_date > date_to:
                    continue
            if query.matches(fields):
                hits.append(Hit(board=board, dat_name=dat_name,
                                res_number=number, title=title, name=name,
                                snippet=self._snippet(body, query)))
                if len(hits) >= limit:
                    break
        return hits

    @staticmethod
    def _snippet(body: str, query: Query, width: int = 60) -> str:
        flat = body.replace("\n", " ")
        if query.regex is not None:
            m = query.regex.search(flat)
            pos = m.start() if m else 0
        else:
            pos = 0
            for group in query.groups:
                for term in group:
                    found = flat.lower().find(term.text.lower())
                    if found >= 0:
                        pos = found
                        break
        start = max(0, pos - width // 3)
        return ("…" if start else "") + flat[start:start + width] + "…"

    def search_threads(self, query_text: str) -> list[tuple[str, str, str, int]]:
        """スレッドタイトルの即時検索（board, dat_name, title, res_count）。"""
        query = parse_query(query_text)
        rows = self.db.execute(
            "SELECT board, dat_name, title, res_count FROM threads")
        return [r for r in rows
                if query.matches({"title": r[2], "board": r[0]})]
