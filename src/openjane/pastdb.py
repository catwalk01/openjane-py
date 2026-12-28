"""過去ログ一覧のデータベースキャッシュ。

板フォルダの dat/idx を毎回走査せず、板ごとのスレタイ・
レス数・日付・ファイル指紋を SQLite に保持する。DB は
ログフォルダ直下の ``OpenJaneBoard.db``（既存Janeの
BoardDB.db とは別名。Jane側のファイルを上書きしない）。
プロファイルでログを分ければ DB も分かれ、ログを共有
すれば DB も共有される。カスタムログフォルダ指定時は
そのフォルダ直下に置く。

変更検知は板フォルダの更新時刻（mtime）だけを見る。
mtime が変わっていても全再構築はせず、dat の名前集合と
DB のキーを比べて増えた分だけ読み、消えた分だけ行を
消す（subject.txt の保存だけでもフォルダ mtime は変わる
ため）。自前で保存・削除した dat は upsert／delete で
その1行だけ DB へ反映する。既存 dat/idx の中身だけを
外部で書き換えた場合は検知できないので、そのときは
「ボードを再構成」で作り直す。
"""

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from .dat import decode, parse_dat_line
from .model import Thread

DB_FILENAME = "OpenJaneBoard.db"
# 既存Jane側のDB。形式が違う（あちらは既読位置等まで持つ）
# ため互換性は無く、こちらでは開く・書く・消すのいずれも
# しない。検出は共有時の警告表示のためだけに使う
JANE_BOARD_DB_FILENAME = "BoardDB.db"
_SCHEMA_VERSION = 1


_JANE_BOARD_DB_NAMES = {
    JANE_BOARD_DB_FILENAME.casefold(),
    JANE_BOARD_DB_FILENAME.casefold() + "-wal",
    JANE_BOARD_DB_FILENAME.casefold() + "-shm",
    JANE_BOARD_DB_FILENAME.casefold() + "-journal",
}
# 板フォルダではない既知フォルダ（配下のコピーで警告しない）
_NON_BOARD_DIRS = {
    "vwcache", "config", "profiles", "backups", "skin",
    "susie", "sound", "import-backups", "__pycache__",
}


def _board_db_in(folder: Path) -> Path | None:
    # 本体だけでなくサイドカーだけ残った状態も検出する
    # （移行でフォルダごと動かすとジャーナルが離れるため）
    for name in (JANE_BOARD_DB_FILENAME,
                 JANE_BOARD_DB_FILENAME + "-wal",
                 JANE_BOARD_DB_FILENAME + "-shm",
                 JANE_BOARD_DB_FILENAME + "-journal"):
        exact = folder / name
        try:
            if exact.is_file():
                return exact
        except OSError:
            return exact
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.casefold() in _JANE_BOARD_DB_NAMES:
                    try:
                        if entry.is_file():
                            return Path(entry.path)
                    except OSError:
                        return Path(entry.path)
    except OSError:
        pass
    return None


def _child_dir(folder: Path, name: str) -> Path | None:
    exact = folder / name
    try:
        if exact.is_dir():
            return exact
    except OSError:
        return None
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.casefold() == name.casefold():
                    try:
                        if entry.is_dir():
                            return Path(entry.path)
                    except OSError:
                        return None
    except OSError:
        pass
    return None


def find_jane_board_db(log_dir) -> Path | None:
    """ログフォルダ内にある既存Janeの BoardDB.db を探す。

    Jane側は板フォルダごと（Logs/2ch/<カテゴリ>/<板名>/）に
    BoardDB.db を置く。指定が Jane ルートでも Logs 自体でも
    2ch 自体でも当たるよう、その形だけを浅く見る（dat の
    ある深さまで走査しない）。大文字小文字違いも拾う。
    見つからなければ None。
    """
    if not str(log_dir or "").strip():
        return None
    base = Path(log_dir)
    roots = [base]
    for name in ("Logs", "Log"):
        child = _child_dir(base, name)
        if child is not None:
            roots.append(child)
    for root in roots:
        found = _board_db_in(root)
        if found is not None:
            return found
        # root が 2ch 自体ならカテゴリ直下、Logs なら
        # 2ch/<カテゴリ>/<板名> の両形を見る
        containers = [root]
        two_ch = _child_dir(root, "2ch")
        if two_ch is not None:
            containers.append(two_ch)
        for container in containers:
            try:
                categories = [Path(e.path) for e in
                              os.scandir(container)
                              if e.is_dir()
                              and e.name.casefold()
                              not in _NON_BOARD_DIRS]
            except OSError:
                continue
            for category in categories:
                # カテゴリ階層なし（Logs/<板>/BoardDB.db）や
                # カテゴリフォルダ自体を指定した場合も拾う
                found = _board_db_in(category)
                if found is not None:
                    return found
                try:
                    boards = [Path(e.path) for e in
                              os.scandir(category)
                              if e.is_dir()
                              and e.name.casefold()
                              not in _NON_BOARD_DIRS]
                except OSError:
                    continue
                for board in boards:
                    found = _board_db_in(board)
                    if found is not None:
                        return found
    return None


def jane_board_db_warning(log_dir) -> str:
    """BoardDB.db 検出時の共有警告。無ければ空文字。"""
    if find_jane_board_db(log_dir) is None:
        return ""
    return ("Jane側の BoardDB.db を検出しました。"
            "データベース形式に互換性は無く、こちらは"
            " OpenJaneBoard.db だけを使い BoardDB.db には"
            "触りません。同じ Logs の同時共有は未保証のため、"
            "同時起動せず、共有前にバックアップを取ってください")
_IDX_HEAD_BYTES = 65536
_DAT_FIRST_LINE_BYTES = 1024 * 1024


class PastLogCancelled(Exception):
    """過去ログDB構築のキャンセル。"""


@dataclass(frozen=True, slots=True)
class PastLogRecord:
    dat_key: str
    title: str
    res_count: int
    thread_date: int
    dat_size: int
    dat_mtime_ns: int
    idx_size: int
    idx_mtime_ns: int

    def to_thread(self, board_url: str) -> Thread:
        return Thread(
            board_url=board_url, dat_name=self.dat_key,
            title=self.title or self.dat_key,
            res_count=self.res_count,
            dat_dropped=True, past_log=True)


def folder_fingerprint(folder) -> int | None:
    """板フォルダの更新時刻（変更検知用）。無ければ None。"""
    try:
        return Path(folder).stat().st_mtime_ns
    except OSError:
        return None


def _idx_title_count(idx_path: Path) -> tuple[str, int]:
    # 必要なのは先頭3行（スレタイ・Last-Modified・レス数）
    # だけ。idx全体は読まない。長いスレタイでも3行目へ
    # 届くよう上限は広めに取る（それでも有界）
    try:
        with idx_path.open("rb") as fh:
            raw = fh.read(_IDX_HEAD_BYTES)
    except OSError:
        return "", 0
    lines = raw.decode("cp932", errors="replace").splitlines()
    title = lines[0].strip() if lines else ""
    count = 0
    if len(lines) > 2:
        try:
            count = int(lines[2].strip())
        except ValueError:
            count = 0
    # 壊れたidxの異常なレス数（桁数だけ巨大等）を一覧へ
    # そのまま出さない。subject.txt 側の上限と揃える
    if not 0 <= count <= 999_999_999:
        count = 0
    return title, count


def idx_title_broken(title: str) -> bool:
    """idxスレタイが壊れているか（空・置換文字・私用領域）。

    cp932で読めないバイト列は置換文字でなく私用領域の文字に
    なることがある（0xFF等）。そのまま一覧へ出さず dat 先頭行
    へ落とすための判定。
    """
    return not title or any(
        ch == "\ufffd" or "\ue000" <= ch <= "\uf8ff"
        for ch in title)


def _dat_title(dat_path: Path) -> str:
    """dat先頭行だけ読んでタイトルを返す（全体は読まない）。

    改行の無い巨大dat（壊れたファイル等）で readline() が
    全体を読みに行かないよう上限付きで読む。上限を超えて
    先頭行が終わらない場合は、途中で切れたタイトルを
    正として idx へ書き戻さないよう空を返す。
    """
    try:
        with dat_path.open("rb") as fh:
            raw = fh.read(_DAT_FIRST_LINE_BYTES + 1)
    except OSError:
        return ""
    newline = raw.find(b"\n")
    if newline < 0 and len(raw) > _DAT_FIRST_LINE_BYTES:
        return ""
    first = raw if newline < 0 else raw[:newline]
    res = parse_dat_line(decode(first).rstrip("\r"), 1)
    return res.title.strip() if res is not None else ""


def _record_from_stats(folder: Path, key: str,
                       dat_size: int, dat_mtime: int,
                       idx_size: int,
                       idx_mtime: int) -> PastLogRecord:
    title, count = ("", 0)
    if idx_size or idx_mtime:
        title, count = _idx_title_count(folder / f"{key}.idx")
    if idx_title_broken(title):
        # idxが無い／壊れているときだけ dat 先頭行の
        # スレタイを正とする（本文は読まない）。レス数が
        # 読めない（0）だけでは dat を開かない（再構成済み
        # idx が数万件あると全 dat オープンで固まる）
        title = _dat_title(folder / f"{key}.dat") or title
    return PastLogRecord(
        dat_key=key, title=title or key, res_count=count,
        thread_date=int(key), dat_size=dat_size,
        dat_mtime_ns=dat_mtime, idx_size=idx_size,
        idx_mtime_ns=idx_mtime)


def _record_for_key(folder: Path,
                    key: str) -> PastLogRecord | None:
    """dat 1件だけ stat してレコード化する（差分追加用）。

    dat が無い／空／ファイルでなければ None。
    """
    dat_path = folder / f"{key}.dat"
    try:
        if not dat_path.is_file():
            return None
        dat_stat = dat_path.stat()
    except OSError:
        return None
    if dat_stat.st_size <= 0:
        return None
    idx_size = idx_mtime = 0
    try:
        idx_stat = (folder / f"{key}.idx").stat()
        idx_size, idx_mtime = idx_stat.st_size, idx_stat.st_mtime_ns
    except OSError:
        pass
    return _record_from_stats(
        folder, key, dat_stat.st_size, dat_stat.st_mtime_ns,
        idx_size, idx_mtime)


def scan_past_records(folder, progress=None,
                      is_cancelled=None,
                      existing=None) -> list[PastLogRecord]:
    """板フォルダのローカルdatを走査してレコード化する。

    スレタイ・レス数は .idx の先頭3行だけから取り、idxが
    無い／壊れているときは dat の先頭行からスレタイだけ
    取る。dat本文は一切読まない。progress(done, total)。
    キャンセル時は PastLogCancelled（途中結果は返さない。
    半端な一覧をDBへ保存して固定しないため）。
    existing（datキー→PastLogRecord、DBの前回分）があれば、
    dat/idx の大きさ・更新時刻が同じスレは idx/dat を開かず
    前回のスレタイ・レス数を再利用する（19万件級で1件追加
    しただけの再構築が全件読み直しにならないため）。
    """
    folder = Path(folder)
    dats: dict[str, tuple[int, int]] = {}
    idx_stats: dict[str, tuple[int, int]] = {}
    seen = 0
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                seen += 1
                if seen % 5000 == 0:
                    # 列挙だけでも19万件級では時間がかかる。
                    # 進捗とキャンセルをこの段階でも効かせる
                    if is_cancelled is not None and is_cancelled():
                        raise PastLogCancelled
                    if progress is not None:
                        progress(0, 0)
                name = entry.name
                if name.endswith(".dat"):
                    key = name[:-4]
                    if not key.isdigit():
                        continue
                    try:
                        # 123.dat という名のフォルダ等を
                        # スレとして出さない
                        if not entry.is_file():
                            continue
                        stat = entry.stat()
                    except OSError:
                        continue
                    if stat.st_size > 0:
                        dats[key] = (stat.st_size,
                                     stat.st_mtime_ns)
                elif name.endswith(".idx"):
                    key = name[:-4]
                    if not key.isdigit():
                        continue
                    try:
                        if entry.is_file():
                            stat = entry.stat()
                            idx_stats[key] = (stat.st_size,
                                              stat.st_mtime_ns)
                    except OSError:
                        continue
    except FileNotFoundError:
        return []
    # 権限エラー等は「過去ログはありません」に化けさせず
    # 呼び出し側の失敗表示（理由付き）へ回す
    records: list[PastLogRecord] = []
    total = len(dats)
    for done, key in enumerate(sorted(
            dats, key=lambda k: (int(k), k), reverse=True), 1):
        if is_cancelled is not None and is_cancelled():
            raise PastLogCancelled
        dat_size, dat_mtime = dats[key]
        idx_size, idx_mtime = idx_stats.get(key, (0, 0))
        old = existing.get(key) if existing else None
        if old is not None and old.dat_size == dat_size \
                and old.dat_mtime_ns == dat_mtime \
                and old.idx_size == idx_size \
                and old.idx_mtime_ns == idx_mtime:
            records.append(old)
            if progress is not None and (done % 2000 == 0
                                         or done == total):
                progress(done, total)
            continue
        records.append(_record_from_stats(
            folder, key, dat_size, dat_mtime,
            idx_size, idx_mtime))
        if progress is not None and (done % 2000 == 0
                                     or done == total):
            progress(done, total)
    return records


def _is_corrupt(exc: sqlite3.Error) -> bool:
    message = str(exc).casefold()
    return "malformed" in message or "not a database" in message


class PastLogDatabase:
    """ログフォルダ直下の過去ログDB（板ごとに保持）。"""

    def __init__(self, log_dir):
        self.log_dir = Path(log_dir)
        self.path = self.log_dir / DB_FILENAME

    def board_key(self, folder) -> str:
        """板フォルダの同一性キー（ログフォルダ相対を優先）。"""
        folder = Path(folder)
        try:
            relative = folder.resolve().relative_to(
                self.log_dir.resolve())
            return os.path.normcase(relative.as_posix())
        except (OSError, ValueError):
            return os.path.normcase(str(folder))

    def _root_key(self) -> str:
        try:
            return os.path.normcase(str(self.log_dir.resolve()))
        except OSError:
            return os.path.normcase(str(self.log_dir))

    def _connect(self, create: bool, busy_ms: int = 5000):
        if not create and not self.path.is_file():
            return None
        if create:
            self.log_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self.path), timeout=max(busy_ms, 1) / 1000)
        try:
            conn.execute(f"PRAGMA busy_timeout = {int(busy_ms)}")
            conn.execute("PRAGMA synchronous = NORMAL")
            self._ensure_schema(conn)
        except BaseException:
            conn.close()
            raise
        return conn

    def _ensure_schema(self, conn) -> None:
        # 既に現行形式なら書き込まない（DBヒット毎にcommit
        # したり、読み取り専用DBで失敗したりしないため）
        try:
            version = conn.execute(
                "PRAGMA user_version").fetchone()[0]
            row = conn.execute(
                "SELECT value FROM meta WHERE key = 'log_root'"
            ).fetchone()
            index = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'index' "
                "AND name = 'threads_board_list'").fetchone()
            if version == _SCHEMA_VERSION and row is not None \
                    and row[0] == self._root_key() \
                    and index is not None:
                return
        except sqlite3.Error:
            pass
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS boards (
                board_key TEXT PRIMARY KEY,
                folder TEXT, board_url TEXT,
                folder_mtime_ns INTEGER,
                entry_count INTEGER,
                updated_at_ns INTEGER);
            CREATE TABLE IF NOT EXISTS threads (
                board_key TEXT, dat_key TEXT,
                title TEXT, res_count INTEGER,
                thread_date INTEGER,
                dat_size INTEGER, dat_mtime_ns INTEGER,
                idx_size INTEGER, idx_mtime_ns INTEGER,
                PRIMARY KEY (board_key, dat_key));
            CREATE INDEX IF NOT EXISTS threads_board_date
                ON threads (board_key, thread_date DESC,
                            dat_key DESC);
            -- 一覧表示に要る列だけのカバリングインデックス。
            -- 19万行でもテーブル本体を引かず索引だけで読める
            CREATE INDEX IF NOT EXISTS threads_board_list
                ON threads (board_key, thread_date DESC,
                            dat_key DESC, title, res_count);
            """)
        version = conn.execute(
            "PRAGMA user_version").fetchone()[0]
        if version != _SCHEMA_VERSION:
            # 形式が違うDBはキャッシュとして捨てて作り直す
            conn.execute("DELETE FROM boards")
            conn.execute("DELETE FROM threads")
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'log_root'"
        ).fetchone()
        root = self._root_key()
        if row is None:
            conn.execute(
                "INSERT OR REPLACE INTO meta VALUES ('log_root', ?)",
                (root,))
        elif row[0] != root:
            # 別のログフォルダ用DBを持ち込んだ場合、旧タイトル
            # が幽霊として出ないよう捨てる。既定フォルダの
            # Log→Logs リネームだけは同じ置き場として扱う
            sibling = {"log": "Logs", "logs": "Log"}.get(
                self.log_dir.name.casefold())
            sibling_key = os.path.normcase(str(
                self.log_dir.with_name(sibling))) if sibling else None
            if row[0] == sibling_key:
                conn.execute(
                    "UPDATE meta SET value = ? WHERE key = 'log_root'",
                    (root,))
            else:
                conn.execute("DELETE FROM boards")
                conn.execute("DELETE FROM threads")
                conn.execute(
                    "UPDATE meta SET value = ? WHERE key = 'log_root'",
                    (root,))
        conn.commit()

    def _quarantine(self) -> None:
        """壊れたDBを退避する（キャッシュなので作り直せる）。"""
        stamp = time.strftime("%Y%m%d%H%M%S")
        for suffix in ("", "-wal", "-shm", "-journal"):
            path = Path(str(self.path) + suffix)
            try:
                if path.exists():
                    os.replace(
                        path, Path(f"{path}.broken-{stamp}"))
            except OSError:
                pass

    def load_threads(self, folder, board_url: str):
        """指紋が一致すれば一覧用Threadを直接作って返す。

        中間のレコード生成を挟まない分、19万件級の再起動後
        読み込みが速い。無ければ None。
        """
        fingerprint = folder_fingerprint(folder)
        if fingerprint is None:
            return None
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            key = self.board_key(folder)
            row = conn.execute(
                "SELECT folder_mtime_ns FROM boards "
                "WHERE board_key = ?", (key,)).fetchone()
            if row is None or row[0] != fingerprint:
                return None
            cursor = conn.execute(
                "SELECT dat_key, title, res_count "
                "FROM threads WHERE board_key = ? "
                "ORDER BY thread_date DESC, dat_key DESC",
                (key,))
            return [Thread(board_url=board_url, dat_name=r[0],
                           title=r[1] or r[0], res_count=r[2],
                           dat_dropped=True, past_log=True)
                    for r in cursor]
        finally:
            conn.close()

    def load(self, folder) -> list[PastLogRecord] | None:
        """指紋が一致すればDBから返す。無ければ None。"""
        fingerprint = folder_fingerprint(folder)
        if fingerprint is None:
            return None
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            key = self.board_key(folder)
            row = conn.execute(
                "SELECT folder_mtime_ns FROM boards "
                "WHERE board_key = ?", (key,)).fetchone()
            if row is None or row[0] != fingerprint:
                return None
            return self._load_records(conn, key)
        finally:
            conn.close()

    @staticmethod
    def _load_records(conn, key: str) -> list[PastLogRecord]:
        # 一覧に要る最小メタデータだけを索引から読む。
        # 指紋列（再構築時の再利用材料）は load_any 側だけ
        cursor = conn.execute(
            "SELECT dat_key, title, res_count, thread_date "
            "FROM threads WHERE board_key = ? "
            "ORDER BY thread_date DESC, dat_key DESC",
            (key,))
        return [PastLogRecord(row[0], row[1], row[2], row[3],
                              0, 0, 0, 0) for row in cursor]

    def load_any(self, folder) -> dict:
        """指紋が合わなくても前回分を datキー→レコードで返す。

        再構築時に変わっていないスレを読み直さないための
        再利用材料。無ければ空。
        """
        conn = self._connect(create=False)
        if conn is None:
            return {}
        try:
            key = self.board_key(folder)
            rows = conn.execute(
                "SELECT dat_key, title, res_count, thread_date, "
                "dat_size, dat_mtime_ns, idx_size, idx_mtime_ns "
                "FROM threads WHERE board_key = ?", (key,)).fetchall()
            return {row[0]: PastLogRecord(*row) for row in rows}
        finally:
            conn.close()

    def store(self, folder, board_url: str, records,
              fingerprint: int, scan_started_ns: int = 0) -> bool:
        """走査結果を保存する。走査中に単体更新が入っていたら
        上書きせず False（新しい分を古い走査で消さない）。

        全行を消して入れ直さず、前回分との差分（新規・変更・
        消えた分）だけを書く。19万件の再構成でも書き込みは
        変わった分だけになる。
        """
        records = list(records)
        conn = self._connect(create=True)
        try:
            key = self.board_key(folder)
            with conn:
                row = conn.execute(
                    "SELECT updated_at_ns FROM boards "
                    "WHERE board_key = ?", (key,)).fetchone()
                if row is not None and scan_started_ns \
                        and (row[0] or 0) > scan_started_ns:
                    return False
                existing = {
                    r[0]: tuple(r[1:]) for r in conn.execute(
                        "SELECT dat_key, title, res_count, "
                        "thread_date, dat_size, dat_mtime_ns, "
                        "idx_size, idx_mtime_ns FROM threads "
                        "WHERE board_key = ?", (key,))}
                new_keys = {r.dat_key for r in records}
                conn.executemany(
                    "DELETE FROM threads WHERE board_key = ? "
                    "AND dat_key = ?",
                    ((key, dat_key) for dat_key in existing
                     if dat_key not in new_keys))
                conn.executemany(
                    "INSERT OR REPLACE INTO threads VALUES "
                    "(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ((key, r.dat_key, r.title, r.res_count,
                      r.thread_date, r.dat_size, r.dat_mtime_ns,
                      r.idx_size, r.idx_mtime_ns)
                     for r in records
                     if existing.get(r.dat_key) != (
                         r.title, r.res_count, r.thread_date,
                         r.dat_size, r.dat_mtime_ns,
                         r.idx_size, r.idx_mtime_ns)))
                conn.execute(
                    "INSERT OR REPLACE INTO boards VALUES "
                    "(?, ?, ?, ?, ?, ?)",
                    (key, str(folder), board_url or "",
                     fingerprint, len(records), time.time_ns()))
            return True
        finally:
            conn.close()

    def sync(self, folder, board_url: str,
             progress=None, is_cancelled=None):
        """構築済みの板を差分だけで最新化してレコードを返す。

        フォルダ mtime が変わっていても全走査しない。dat の
        名前集合（stat なしの列挙だけ）と DB のキーを比べ、
        増えた分だけ stat＋idx 先頭を読み、消えた分だけ行を
        消す。名前集合が同じなら指紋だけ更新して DB から
        返す（subject.txt 保存で mtime だけ変わった場合）。
        板が未構築／フォルダが無ければ None（呼び出し側で
        初回構築へ回す）。戻り値 (records, source, db_error)。
        """
        folder = Path(folder)
        fingerprint = folder_fingerprint(folder)
        if fingerprint is None:
            return None
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            key = self.board_key(folder)
            row = conn.execute(
                "SELECT folder_mtime_ns, updated_at_ns "
                "FROM boards WHERE board_key = ?",
                (key,)).fetchone()
            if row is None:
                return None
            if row[0] == fingerprint:
                return self._load_records(conn, key), "db", ""
            updated_at = row[1] or 0
            existing = {r[0] for r in conn.execute(
                "SELECT dat_key FROM threads "
                "WHERE board_key = ?", (key,))}
            # idx無しで取り込んだ行（他アプリがdatだけ書いた
            # 途中を拾った等）。後からidxが来たら読み直す材料
            no_idx = {r[0] for r in conn.execute(
                "SELECT dat_key FROM threads "
                "WHERE board_key = ? AND idx_size = 0 "
                "AND idx_mtime_ns = 0", (key,))}
        finally:
            conn.close()
        names: set[str] = set()
        idx_names: set[str] = set()
        seen = 0
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen += 1
                    if seen % 5000 == 0 and is_cancelled \
                            is not None and is_cancelled():
                        raise PastLogCancelled
                    name = entry.name
                    if name.endswith(".dat") \
                            and name[:-4].isdigit():
                        names.add(name[:-4])
                    elif name.endswith(".idx") \
                            and name[:-4].isdigit():
                        idx_names.add(name[:-4])
        except FileNotFoundError:
            return None
        # dat先行・idx後着: 名前集合が同じでも、idx無し行に
        # idxが来ていたらその行だけ読み直す。しないと
        # レス数0／タイトル=キーのまま指紋が進んで固定される
        refresh = (no_idx & idx_names & names) - (names - existing)
        added = sorted((names - existing) | refresh,
                       key=lambda k: (int(k), k), reverse=True)
        removed = existing - names
        new_records = []
        for done, dat_key in enumerate(added, 1):
            if is_cancelled is not None and is_cancelled():
                raise PastLogCancelled
            record = _record_for_key(folder, dat_key)
            if record is not None:
                new_records.append(record)
            # 数件の差分で構築ダイアログを出さない。大量に
            # 増えたときだけ進捗を出す
            if progress is not None and len(added) > 2000 and (
                    done % 2000 == 0 or done == len(added)):
                progress(done, len(added))
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            with conn:
                row = conn.execute(
                    "SELECT updated_at_ns FROM boards "
                    "WHERE board_key = ?", (key,)).fetchone()
                if row is None:
                    return None
                if (row[0] or 0) != updated_at:
                    # 列挙中に自前の保存・削除が入った。その
                    # 単体反映を古い差分で上書きせず、今のDBを
                    # 返して次回同期に任せる
                    return self._load_records(conn, key), "db", ""
                conn.executemany(
                    "DELETE FROM threads WHERE board_key = ? "
                    "AND dat_key = ?",
                    ((key, dat_key) for dat_key in removed))
                conn.executemany(
                    "INSERT OR REPLACE INTO threads VALUES "
                    "(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ((key, r.dat_key, r.title, r.res_count,
                      r.thread_date, r.dat_size, r.dat_mtime_ns,
                      r.idx_size, r.idx_mtime_ns)
                     for r in new_records))
                count = len(existing) - len(removed) + sum(
                    1 for r in new_records
                    if r.dat_key not in existing)
                conn.execute(
                    "UPDATE boards SET folder = ?, board_url = ?, "
                    "folder_mtime_ns = ?, entry_count = ?, "
                    "updated_at_ns = ? WHERE board_key = ?",
                    (str(folder), board_url or "", fingerprint,
                     count, time.time_ns(), key))
            return self._load_records(conn, key), "sync", ""
        finally:
            conn.close()

    def load_or_build(self, folder, board_url: str,
                      progress=None, is_cancelled=None,
                      force: bool = False):
        """DBヒットなら即返し、構築済みなら差分同期、未構築
        なら走査して保存する。

        戻り値 (records, source, db_error)。source は
        "db" / "sync"（差分だけ反映）/ "scan"（初回・強制）。
        DBへ保存できなくても走査結果は返し、理由を db_error
        に入れる（読み取り専用フォルダ等）。
        """
        folder = Path(folder)
        fingerprint = folder_fingerprint(folder)
        db_error = ""
        if not force and fingerprint is not None:
            try:
                synced = self.sync(
                    folder, board_url, progress=progress,
                    is_cancelled=is_cancelled)
            except PastLogCancelled:
                raise
            except sqlite3.Error as e:
                if _is_corrupt(e):
                    self._quarantine()
                synced = None
                db_error = str(e)
            except OSError as e:
                synced = None
                db_error = str(e)
            if synced is not None:
                return synced
        if progress is not None:
            progress(0, 0)
        scan_started = time.time_ns()
        existing = {}
        try:
            existing = self.load_any(folder)
        except (sqlite3.Error, OSError):
            existing = {}
        records = scan_past_records(
            folder, progress=progress, is_cancelled=is_cancelled,
            existing=existing)
        after = folder_fingerprint(folder)
        if after is not None and after == fingerprint:
            try:
                self.store(folder, board_url, records, after,
                           scan_started_ns=scan_started)
            except sqlite3.Error as e:
                if _is_corrupt(e):
                    self._quarantine()
                    try:
                        self.store(folder, board_url, records,
                                   after,
                                   scan_started_ns=scan_started)
                    except (sqlite3.Error, OSError) as retry_e:
                        db_error = str(retry_e)
                else:
                    db_error = str(e)
            except OSError as e:
                db_error = str(e)
        return records, "scan", db_error

    def load_or_build_threads(self, folder, board_url: str,
                              progress=None, is_cancelled=None,
                              force: bool = False):
        """load_or_build の一覧表示用。DBヒット時はThreadを
        直接作り、走査時はレコードから変換する。"""
        if not force:
            try:
                threads = self.load_threads(folder, board_url)
            except (sqlite3.Error, OSError):
                threads = None
            if threads is not None:
                return threads, "db", ""
        records, source, db_error = self.load_or_build(
            folder, board_url, progress=progress,
            is_cancelled=is_cancelled, force=force)
        return ([r.to_thread(board_url) for r in records],
                source, db_error)

    def invalidate(self, folder=None) -> str:
        """板（または全部）のDB行を捨てる。理由があれば返す。"""
        if not self.path.is_file():
            return ""
        try:
            # GUIスレッドから呼ばれる経路があるため長く待たない
            conn = self._connect(create=False, busy_ms=200)
            if conn is None:
                return ""
            try:
                with conn:
                    if folder is None:
                        conn.execute("DELETE FROM threads")
                        conn.execute("DELETE FROM boards")
                    else:
                        key = self.board_key(folder)
                        conn.execute(
                            "DELETE FROM threads "
                            "WHERE board_key = ?", (key,))
                        conn.execute(
                            "DELETE FROM boards "
                            "WHERE board_key = ?", (key,))
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as e:
            if isinstance(e, sqlite3.Error) and _is_corrupt(e):
                self._quarantine()
                return ""
            return str(e)
        return ""

    def delete_records(self, folder, dat_keys,
                       before_fingerprint,
                       after_fingerprint) -> bool:
        """自前で削除したdatの行だけをDBから消す。

        板全体を捨てて次回全再構築にしないための単体反映。
        未構築の板では何もしない（False）。フォルダ指紋は
        進めない。削除の前後に外部（別アプリ等）の追加が
        混ざっていた場合に指紋を進めると、その追加分を
        見失うため。次回表示の差分同期（名前集合の照合
        だけ、構築表示なし）で指紋が追いつく。
        """
        keys = [str(k).removesuffix(".dat") for k in dat_keys]
        if not keys or not self.path.is_file():
            return False
        try:
            # GUIスレッドで削除のたびに呼ばれる。ロック中なら
            # 待たずに諦める（次回同期で消える）
            conn = self._connect(create=False, busy_ms=200)
        except sqlite3.Error:
            return False
        if conn is None:
            return False
        try:
            key = self.board_key(folder)
            with conn:
                row = conn.execute(
                    "SELECT folder_mtime_ns, entry_count "
                    "FROM boards WHERE board_key = ?",
                    (key,)).fetchone()
                if row is None:
                    return False
                cursor = conn.executemany(
                    "DELETE FROM threads WHERE board_key = ? "
                    "AND dat_key = ?",
                    ((key, dat_key) for dat_key in keys))
                deleted = cursor.rowcount
                conn.execute(
                    "UPDATE boards SET entry_count = ?, "
                    "updated_at_ns = ? WHERE board_key = ?",
                    (max(0, (row[1] or 0) - deleted),
                     time.time_ns(), key))
            return True
        finally:
            conn.close()

    def upsert(self, folder, board_url: str,
               record: PastLogRecord,
               before_fingerprint, after_fingerprint) -> bool:
        """自前で保存したdat1件をDBへ反映する。

        未構築の板を1件だけのDBにして「構築済み」に化け
        させないため、板の行が既にあるときだけ更新する。
        フォルダ指紋は進めない（削除側と同じ理由。外部
        追加の見失い防止）。次回表示の差分同期で追いつく。
        """
        if not self.path.is_file() or after_fingerprint is None:
            return False
        try:
            # GUIスレッドで保存のたびに呼ばれる。ロック中なら
            # 待たずに諦める（次回同期／再構成で直る）
            conn = self._connect(create=False, busy_ms=200)
        except sqlite3.Error:
            return False
        if conn is None:
            return False
        try:
            key = self.board_key(folder)
            with conn:
                row = conn.execute(
                    "SELECT folder_mtime_ns, entry_count "
                    "FROM boards WHERE board_key = ?",
                    (key,)).fetchone()
                if row is None:
                    return False
                existed = conn.execute(
                    "SELECT 1 FROM threads WHERE board_key = ? "
                    "AND dat_key = ?",
                    (key, record.dat_key)).fetchone() is not None
                conn.execute(
                    "INSERT OR REPLACE INTO threads VALUES "
                    "(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (key, record.dat_key, record.title,
                     record.res_count, record.thread_date,
                     record.dat_size, record.dat_mtime_ns,
                     record.idx_size, record.idx_mtime_ns))
                conn.execute(
                    "UPDATE boards SET folder = ?, board_url = ?, "
                    "entry_count = ?, updated_at_ns = ? "
                    "WHERE board_key = ?",
                    (str(folder), board_url or "",
                     (row[1] or 0) + (0 if existed else 1),
                     time.time_ns(), key))
            return True
        finally:
            conn.close()
