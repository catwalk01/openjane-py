"""過去ログ検索 — 事前インデックス式のDB検索。

旧 OpenJane の grep 検索（UGrepDlg.pas）は全 dat を毎回走査していた。
ここでは dat の本文をあらかじめ SQLite FTS5（trigram）へ
インデックス化しておき、検索はそのDBを引く。ファイル名だけを
索引する仕組みとは違い、本文全文の索引を構築する分、初回の
構築には時間がかかる。構築中も段階的に確定した分は検索でき、
まだ索引されていない dat は当たらない。2回目以降はファイルの
mtime/size で差分だけ再インデックスする。

ログ配置（Jane 互換）: <log_root>/<板名>/<スレッドキー>.dat
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .dat import parse_dat
from .paths import CONFIG_DIRS, CONFIG_FILES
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
    # ログフォルダ相対パス（板選択の絞り込み・結果ジャンプ用。
    # 同名板がカテゴリ違いである場合もこちらで区別する）
    board_path: str = ""
    # スレビュー形式の結果表示用（本文全文と日付ID）。
    # スニペットだけでは改行が潰れて読みにくい
    body: str = ""
    date_id: str = ""


def format_index_progress(event) -> str:
    """索引更新の進捗表示文（検索ダイアログの専用欄用）。

    event は (段階, 処理済み, 総件数またはNone, 更新済み件数)。
    走査段階は総件数がまだ分からないので走査件数と更新対象
    件数を出し、更新段階は総件数が決まっているので割合まで
    出す（いつ終わるか分かるように）。
    """
    phase, done, total, updated = event
    if phase == "scan":
        return (f"索引を更新中… 走査 {done:,}件"
                f"（更新対象 {updated:,}件）")
    if phase == "cleanup":
        if total:
            percent = done * 100 // total
            return (f"索引を更新中… 掃除 {done:,} / "
                    f"{total:,}件（{percent}%）")
        return "索引を更新中… 掃除しています"
    if total:
        percent = done * 100 // total
        return (f"索引を更新中… 更新 {done:,} / "
                f"{total:,}件（{percent}%）")
    return "索引を更新中… 更新対象はありません"



def _format_bytes(size: int) -> str:
    """切り分け用の大きさ表示（小さい分を0MBに潰さない）。"""
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f}GB"
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.0f}MB"
    if size >= 1024:
        return f"{size / 1024:.0f}KB"
    return f"{size}B"


def format_index_error(message: str, db_path=None) -> str:
    """索引更新の失敗を、対処が分かる文面にする（コピー用）。

    database or disk is full は、実ディスクの空き不足のほか、
    WALファイルの肥大でも出る。空き容量と索引DB／WALの大きさを
    添えて、どちらか切り分けられるようにする。
    """
    if "database or disk is full" not in message:
        return f"索引の更新に失敗しました: {message}（古い索引で検索します）"
    details = []
    if db_path and str(db_path) != ":memory:":
        path = Path(db_path)
        try:
            free = shutil.disk_usage(path.parent).free
            details.append(f"空き容量 {_format_bytes(free)}")
        except OSError:
            pass
        for label, candidate in (
                ("索引DB", path),
                ("WAL", Path(str(path) + "-wal"))):
            try:
                size = candidate.stat().st_size
            except OSError:
                continue
            if size:
                details.append(f"{label} {_format_bytes(size)}")
    detail = f"（{'／'.join(details)}）" if details else ""
    return (
        "索引の更新に失敗しました: 保存先の空き容量が足りない"
        f"可能性があります{detail}。ログフォルダのあるドライブの"
        "空きを増やしてから、検索窓を開き直してください"
        "（古い索引で検索します。元のエラー: "
        f"{message}）")

class LogSearch:
    def __init__(self, log_root: str | Path, db_path: str | Path,
                 config_dir: str | Path | None = None):
        self.log_root = Path(log_root)
        self.config_dir = Path(config_dir) if config_dir else None
        self.db_path = str(db_path)
        # 索引更新（ワーカースレッド）と検索（GUIスレッド）が
        # 同じ接続を共有すると、未コミットの削除・挿入が検索に
        # 見えたり database disk image is malformed になったり
        # する。索引側は専用接続＋WALで分け、検索は更新前の
        # スナップショットを読む。索引同士はロックで直列化する
        # （並行すると重複行が残る）。:memory: は接続を分け
        # られないので共有接続＋ロックで直列化する
        self._index_lock = threading.Lock()
        self._search_lock = threading.RLock()
        # 直近の索引更新で飛ばした dat の理由（表示用）
        self.last_index_errors: list[str] = []
        self.db = sqlite3.connect(self.db_path,
                                  check_same_thread=False)
        if self.db_path != ":memory:":
            try:
                self.db.execute("PRAGMA journal_mode = WAL")
                # WALが際限なく育って空き容量を圧迫しないよう、
                # チェックポイント後の上限を付ける
                self.db.execute(
                    "PRAGMA journal_size_limit = 67108864")
            except sqlite3.Error:
                pass  # WAL不可の置き場所でも従来動作で続ける
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY, mtime REAL, size INTEGER);
            CREATE VIRTUAL TABLE IF NOT EXISTS res_fts USING fts5(
                board, dat_name, title, name, body,
                tokenize = 'trigram');
            CREATE TABLE IF NOT EXISTS res_meta (
                rowid INTEGER PRIMARY KEY, res_number INTEGER,
                date_id TEXT DEFAULT '', board_path TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS threads (
                board TEXT, dat_name TEXT, title TEXT,
                res_count INTEGER, board_path TEXT DEFAULT '',
                PRIMARY KEY (board_path, dat_name));
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY, value TEXT);
            """)
        # 旧DBへの列追加
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(res_meta)")]
        if "date_id" not in cols:
            self.db.execute(
                "ALTER TABLE res_meta ADD COLUMN date_id TEXT DEFAULT ''")
        # v3: 板選択の絞り込み用に board_path（ログフォルダ相対
        # パス）を持つ。旧threadsは主キーが (board, dat_name) で
        # 同名板・同datが衝突するので、列追加と主キー付け替えを
        # してから差分判定を捨てて再索引させる（v2の再索引理由
        # ＝名前・タイトルの実体参照をほどく変更もこれで兼ねる）。
        meta_cols = [r[1] for r in
                     self.db.execute("PRAGMA table_info(res_meta)")]
        if "board_path" not in meta_cols:
            self.db.execute(
                "ALTER TABLE res_meta ADD COLUMN "
                "board_path TEXT DEFAULT ''")
        thread_cols = [r[1] for r in
                       self.db.execute("PRAGMA table_info(threads)")]
        if "board_path" not in thread_cols:
            self.db.executescript(
                """
                CREATE TABLE threads_new (
                    board TEXT, dat_name TEXT, title TEXT,
                    res_count INTEGER, board_path TEXT DEFAULT '',
                    PRIMARY KEY (board_path, dat_name));
                INSERT OR REPLACE INTO threads_new
                    (board, dat_name, title, res_count, board_path)
                    SELECT board, dat_name, title, res_count, ''
                    FROM threads;
                DROP TABLE threads;
                ALTER TABLE threads_new RENAME TO threads;
                """)
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version < 3:
            # files だけ消して再索引させると、移行前に削除済みの
            # dat の行が孤児として残り全板検索に幽霊ヒットが出る。
            # 索引全体を捨てて作り直す
            self.db.execute("DELETE FROM files")
            self.db.execute("DELETE FROM res_fts")
            self.db.execute("DELETE FROM res_meta")
            self.db.execute("DELETE FROM threads")
            self.db.execute("PRAGMA user_version = 3")
            self.db.commit()
        # 別のログフォルダ用に作られた search.db を手動コピー
        # した場合、旧datの本文が検索ヒットとして残らないよう
        # 索引を捨てる（実datから再索引される）。
        # 起動時に files 全行を resolve すると、10GB級ログ
        # （数万dat）で数秒固まるため、判定は meta に記録した
        # log_root との比較だけにする。meta の無い旧DBは
        # files の先頭1件だけを文字列で照合して移行する
        # （残りの孤児行は index_all が掃除する）。
        try:
            root_key = os.path.normcase(
                str(self.log_root.resolve()))
            row = self.db.execute(
                "SELECT value FROM meta WHERE key = 'log_root'"
            ).fetchone()
            # 既定ログフォルダの Log→Logs リネームは同じ
            # ログ置き場として扱い、索引を捨てて数GB分を
            # 再索引しない。files の絶対パスだけ付け替える
            sibling_name = {"log": "Logs", "logs": "Log"}.get(
                self.log_root.name.casefold())
            sibling_key = os.path.normcase(str(
                self.log_root.with_name(sibling_name))) \
                if sibling_name else None

            def under(key: str, root: str) -> bool:
                return key == root or key.startswith(root + os.sep)

            renamed = False
            stale = False
            if row is not None:
                renamed = sibling_key is not None \
                    and row[0] == sibling_key
                stale = row[0] != root_key and not renamed
            else:
                sample = self.db.execute(
                    "SELECT path FROM files LIMIT 1").fetchone()
                if sample is not None:
                    path_key = os.path.normcase(
                        os.path.abspath(sample[0]))
                    renamed = sibling_key is not None \
                        and Path(sample[0]).is_absolute() \
                        and under(path_key, sibling_key)
                    stale = not Path(sample[0]).is_absolute() \
                        or not (under(path_key, root_key)
                                or renamed)
            if renamed and not stale and sibling_key:
                updates = []
                for (path_text,) in self.db.execute(
                        "SELECT path FROM files").fetchall():
                    path_key = os.path.normcase(
                        os.path.abspath(path_text))
                    if under(path_key, sibling_key):
                        updates.append((
                            str(self.log_root) + path_text[
                                len(sibling_key):], path_text))
                self.db.executemany(
                    "UPDATE files SET path = ? WHERE path = ?",
                    updates)
            if stale:
                self.db.execute("DELETE FROM files")
                self.db.execute("DELETE FROM res_fts")
                self.db.execute("DELETE FROM res_meta")
                self.db.execute("DELETE FROM threads")
            self.db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('log_root', ?)",
                (root_key,))
            self.db.commit()
        except sqlite3.Error:
            self.db.rollback()

    def _board_path(self, dat_path: Path) -> str:
        """dat の親フォルダをログルート相対パス（posix）で返す。"""
        try:
            return dat_path.parent.relative_to(self.log_root).as_posix()
        except ValueError:
            return dat_path.parent.name

    def _delete_index(self, db, board: str, board_path: str,
                      dat_name: str) -> None:
        """1スレ分の索引を消す。

        board_path 未記録の旧行（v3移行直後）は板名＋datで拾う。
        ただし同名板の新行まで消さないよう、旧行は
        board_path='' のものだけに限る。
        """
        # dat_name の等値検索は FTS5 の列フィルタで候補を絞る。
        # 素の WHERE f.dat_name = ? は索引が無く全レス走査に
        # なり、dat ごとに呼ぶ再索引が二乗オーダーになって
        # 数千datでも終わらなかった（19万件規模では索引が
        # 一生完成せず検索が当たらない）。trigram のフレーズ
        # 一致は部分文字列なので、候補を完全一致で確かめる
        if len(dat_name) >= 3 and '"' not in dat_name:
            rows = db.execute(
                "SELECT f.rowid, f.dat_name, f.board, m.board_path "
                "FROM res_fts AS f "
                "JOIN res_meta AS m ON m.rowid = f.rowid "
                "WHERE res_fts MATCH ?",
                (f'dat_name:"{dat_name}"',)).fetchall()
            old = [(rowid,) for rowid, name, fboard, mpath in rows
                   if name == dat_name
                   and (mpath == board_path
                        or (mpath == "" and fboard == board))]
        else:
            old = db.execute(
                "SELECT f.rowid FROM res_fts AS f "
                "JOIN res_meta AS m ON m.rowid = f.rowid "
                "WHERE f.dat_name = ? AND (m.board_path = ? OR "
                "(m.board_path = '' AND f.board = ?))",
                (dat_name, board_path, board)).fetchall()
        db.executemany("DELETE FROM res_fts WHERE rowid = ?", old)
        db.executemany("DELETE FROM res_meta WHERE rowid = ?", old)
        db.execute(
            "DELETE FROM threads WHERE dat_name = ? AND "
            "(board_path = ? OR (board_path = '' AND board = ?))",
            (dat_name, board_path, board))

    def clear_all(self) -> None:
        """索引を空にする（datログ一括削除用）。

        DBファイル自体は開いたままなので消さず、中身だけ
        落とす。索引更新・検索と競合しないよう両ロックを取る。
        DELETE だけだと本文が空きページや WAL に残るので、
        VACUUM と WAL チェックポイントで実体も消す。
        """
        with self._index_lock, self._search_lock:
            try:
                self.db.execute("DELETE FROM files")
                self.db.execute("DELETE FROM res_fts")
                self.db.execute("DELETE FROM res_meta")
                self.db.execute("DELETE FROM threads")
                self.db.commit()
            except sqlite3.Error:
                self.db.rollback()
                raise
            if self.db_path != ":memory:":
                self.db.execute("VACUUM")
                self.db.execute(
                    "PRAGMA wal_checkpoint(TRUNCATE)")

    def index_all(self, progress=None) -> int:
        """変更のあった dat だけ再インデックスする。処理したファイル数を返す。

        消えた dat の索引も掃除する（残すと板選択で絞っても
        実在しないスレが当たり、ジャンプで失敗する）。
        索引同士は直列化し、検索とは接続を分ける（WAL）。
        途中で消えた／読めない dat はそのファイルだけ飛ばし、
        全体を未コミットのまま中断しない。
        progress は (段階, 処理済み, 総件数, 更新済み) を受け取る
        任意のコールバック。間引いて呼ぶので更新自体は遅くならず、
        コールバック側の例外でも索引を止めない。
        """
        if not self.log_root.is_dir():
            return 0
        with self._index_lock:
            if self.db_path == ":memory:":
                with self._search_lock:
                    return self._index_all(self.db, progress)
            for attempt in range(2):
                db = sqlite3.connect(self.db_path,
                                     check_same_thread=False)
                try:
                    db.execute("PRAGMA busy_timeout = 5000")
                    # 初回構築の挿入を速くする（接続限りの設定）。
                    # 索引DBは壊れても作り直せるので、WAL＋NORMALで
                    # コミットごとの同期を減らす。キャッシュと
                    # mmapは大きくしすぎない（メモリ圧迫と、
                    # 一時領域の肥大でfullに見える入口を減らす）
                    db.execute("PRAGMA synchronous = NORMAL")
                    db.execute("PRAGMA cache_size = -32768")
                    db.execute("PRAGMA temp_store = MEMORY")
                    db.execute("PRAGMA mmap_size = 67108864")
                    db.execute(
                        "PRAGMA journal_size_limit = 67108864")
                    # 前回までのWALが残っていると、それだけで
                    # 空き容量を圧迫してfullになる。始める前に
                    # 畳める分は畳む（検索中の読み手が居れば
                    # 畳めない分はそのまま）
                    self._checkpoint_wal(db)
                    changed = self._index_all(db, progress)
                    # 終わったらWALを畳んで次回へ持ち越さない
                    self._checkpoint_wal(db)
                    return changed
                except sqlite3.OperationalError as exc:
                    try:
                        db.rollback()
                    except sqlite3.Error:
                        pass
                    # fullの主因がWAL肥大なら、畳んで空きが
                    # 戻った分だけ1回だけ再試行する。段階
                    # コミット済みの分は差分判定で飛ぶので、
                    # やり直しは残りだけになる。空きが戻ら
                    # なければ実ディスク不足として知らせる
                    if attempt == 0 and "database or disk is full" \
                            in str(exc) \
                            and self._checkpoint_wal(db) > 0:
                        continue
                    raise
                finally:
                    db.close()
            return 0  # 到達しない（再試行は2回目で返すか投げる）

    def _checkpoint_wal(self, db) -> int:
        """WALを畳み、ファイルが縮んだバイト数を返す。

        読み手が居て畳めない・WALでない場合は0。失敗しても
        索引自体は止めない。
        """
        wal = Path(self.db_path + "-wal")
        try:
            before = wal.stat().st_size
        except OSError:
            before = 0
        try:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            return 0
        try:
            after = wal.stat().st_size
        except OSError:
            after = 0
        return max(0, before - after)

    def _iter_dat_files(self):
        """dat ファイルを (DirEntry, 板フォルダ相対パス) で辿る。

        以前は os.walk＋Path 化して dat ごとに非ログ判定
        （Path の相対計算・正規化）と板パス計算（relative_to）
        を呼んでいた。5万件の合成ログで無変更の再走査が約5秒
        かかり、その大半がこの Path 演算だった（実測）。ここでは
        scandir の DirEntry をそのまま使い（Windows では stat が
        列挙時の情報で済む）、相対パスは辿りながら文字列で持ち、
        ログでないフォルダ（旧設定・VwCache・config 等）は
        入口で枝刈りして dat ごとの判定を無くす。
        """
        excluded_root = {name.casefold() for name in CONFIG_DIRS} \
            | {"skin", "vwcache", "profiles"}
        legacy_root_files = {name.casefold()
                             for name in CONFIG_FILES}
        root_key = os.path.normcase(
            os.path.abspath(str(self.log_root)))
        config_key = None
        if self.config_dir:
            key = os.path.normcase(
                os.path.abspath(str(self.config_dir)))
            if key != root_key:
                config_key = key
        stack = [(str(self.log_root), "")]
        while stack:
            dirpath, rel = stack.pop()
            try:
                with os.scandir(dirpath) as entries:
                    for entry in entries:
                        name = entry.name
                        try:
                            is_dir = entry.is_dir(
                                follow_symlinks=False)
                        except OSError:
                            continue
                        if is_dir:
                            if not rel and name.casefold() \
                                    in excluded_root:
                                continue
                            if config_key is not None and \
                                    os.path.normcase(os.path.abspath(
                                        entry.path)) == config_key:
                                continue
                            stack.append((
                                entry.path,
                                f"{rel}/{name}" if rel else name))
                        elif name.lower().endswith(".dat"):
                            if not rel and name.casefold() \
                                    in legacy_root_files:
                                continue  # Log直下の旧設定dat
                            yield entry, rel or "."
            except OSError:
                continue  # 読めないフォルダは次回に回す

    def _index_all(self, db, progress=None) -> int:
        # 板絞り込み（board_path IN ...）が全レス走査にならない
        # よう索引を張る。作成はワーカースレッドのここで行い、
        # 起動時（GUIスレッド）には作らない
        db.execute(
            "CREATE INDEX IF NOT EXISTS res_meta_board_path "
            "ON res_meta (board_path)")
        db.commit()
        self.last_index_errors = []
        # files を先に読み切る。dat ごとに SELECT すると
        # 19万件で19万回の問い合わせになる
        known = {path: (mtime, size) for path, mtime, size in
                 db.execute("SELECT path, mtime, size FROM files")}
        changed = 0
        seen_keys: set[tuple[str, str]] = set()
        seen_paths: set[str] = set()
        # 進捗通知は時間で間引く（datごとにGUIへ送ると更新
        # 自体が遅くなる）。段階の切り替わりと最後は必ず送る
        last_report = [0.0]

        def report(phase, done, total, updated, force=False):
            if progress is None:
                return
            now = time.monotonic()
            if not force and now - last_report[0] < 0.25:
                return
            last_report[0] = now
            try:
                progress((phase, done, total, updated))
            except Exception:  # noqa: BLE001 - 表示側で索引を止めない
                pass

        # 既存スレのキー集合と次の rowid は、変更が見つかった
        # ときだけ1回読む。新規 dat ごとに旧索引の削除照会
        # （FTS MATCH）と MAX(rowid) 採番をしていた頃は、初回
        # 構築が dat ごとに8回の execute になって5万件で
        # 80秒超かかった（実測）。挿入もまとめて一括で行う
        thread_keys: set[tuple[str, str]] | None = None
        next_rowid: int | None = None
        pending_fts: list[tuple] = []
        pending_meta: list[tuple] = []
        pending_threads: list[tuple] = []
        pending_files: list[tuple] = []

        def flush() -> None:
            if not pending_files:
                return
            db.executemany(
                "INSERT OR REPLACE INTO threads "
                "VALUES (?, ?, ?, ?, ?)", pending_threads)
            db.executemany(
                "INSERT INTO res_fts "
                "(rowid, board, dat_name, title, name, body) "
                "VALUES (?, ?, ?, ?, ?, ?)", pending_fts)
            db.executemany(
                "INSERT INTO res_meta VALUES (?, ?, ?, ?)",
                pending_meta)
            db.executemany(
                "INSERT OR REPLACE INTO files VALUES (?, ?, ?)",
                pending_files)
            # 最後まで未コミットだと、長時間の初回構築中ずっと
            # 検索が空／古いままになる。段階的に確定して
            # 構築済みの分から検索へ反映していく
            db.commit()
            pending_fts.clear()
            pending_meta.clear()
            pending_threads.clear()
            pending_files.clear()

        # 先に走査して更新対象を数え切る。走査と更新を混ぜると
        # 総件数が最後まで分からず「いつ終わるか」が示せない。
        # 対象外（無変更）は溜めないので、通常の差分更新では
        # メモリはほぼ増えない（初回構築だけ全件分のパスを持つ）
        todo: list[tuple] = []
        scanned = 0
        report("scan", 0, None, 0, force=True)
        for entry, board_path in self._iter_dat_files():
            path_text = entry.path
            dat_name = entry.name[:-4]
            seen_keys.add((board_path, dat_name))
            seen_paths.add(path_text)
            scanned += 1
            try:
                stat = entry.stat()
            except OSError:
                report("scan", scanned, None, len(todo))
                continue  # 索引中に消えた分は次回に回す
            row = known.get(path_text)
            if row and row[0] == stat.st_mtime \
                    and row[1] == stat.st_size:
                report("scan", scanned, None, len(todo))
                continue
            todo.append((path_text, board_path, dat_name,
                         stat.st_mtime, stat.st_size))
            report("scan", scanned, None, len(todo))
        total = len(todo)
        report("update", 0, total, 0, force=True)
        for processed, (path_text, board_path, dat_name,
                        mtime, size) in enumerate(todo, 1):
            board = board_path.rsplit("/", 1)[-1] \
                if board_path != "." else self.log_root.name
            # 先に読んで行まで作ってから旧索引を消す。壊れた
            # dat 1件で全体が巻き戻って索引が一生完成しない
            # 状態にせず、そのファイルだけ飛ばして記録する
            # （読めないときに旧索引だけ消えて検索から丸ごと
            # 消えることもない）。DB自体の障害は flush 側で
            # 例外になって全体を止めて知らせる
            try:
                with open(path_text, "rb") as handle:
                    res_list = parse_dat(handle.read())
                title = res_list[0].title if res_list else ""
                bodies = [body_to_text(res.body)
                          for res in res_list]
            except Exception as exc:  # noqa: BLE001 - 1件だけ飛ばす
                if len(self.last_index_errors) < 20:
                    self.last_index_errors.append(
                        f"{dat_name}.dat: "
                        f"{type(exc).__name__}: {exc}")
                report("update", processed, total, changed)
                continue
            if thread_keys is None:
                thread_keys = {
                    (path or "", name) for path, name in db.execute(
                        "SELECT board_path, dat_name FROM threads")}
                next_rowid = max(
                    db.execute(
                        "SELECT COALESCE(MAX(rowid), 0) "
                        "FROM res_meta").fetchone()[0],
                    db.execute(
                        "SELECT COALESCE(MAX(rowid), 0) "
                        "FROM res_fts").fetchone()[0]) + 1
            key = (board_path, dat_name)
            if key in thread_keys or ("", dat_name) in thread_keys:
                # 既存行がある分だけ旧索引を消す。新規 dat の
                # 削除照会を省くのが初回構築の高速化の要
                flush()
                self._delete_index(db, board, board_path, dat_name)
            thread_keys.add(key)
            pending_threads.append(
                (board, dat_name, title, len(res_list), board_path))
            for res, body in zip(res_list, bodies):
                pending_fts.append(
                    (next_rowid, board, dat_name, title,
                     res.name, body))
                pending_meta.append(
                    (next_rowid, res.number, res.date_id,
                     board_path))
                next_rowid += 1
            pending_files.append((path_text, mtime, size))
            changed += 1
            if len(pending_files) >= 2000 \
                    or len(pending_fts) >= 50000:
                flush()
            report("update", processed, total, changed)
        flush()
        report("update", total, total, changed, force=True)
        # 消えた dat の索引掃除。実在確認の stat を files 全件に
        # 掛けず、走査で見えたパスとの差分で決める
        deleted_paths = [path_text for path_text in known
                         if path_text not in seen_paths]
        deleted = 0
        if deleted_paths:
            report("cleanup", 0, len(deleted_paths), changed,
                   force=True)
        for path_text in deleted_paths:
            dat_path = Path(path_text)
            self._delete_index(db, dat_path.parent.name,
                               self._board_path(dat_path),
                               dat_path.stem)
            db.execute("DELETE FROM files WHERE path = ?",
                       (path_text,))
            changed += 1
            deleted += 1
            report("cleanup", deleted, len(deleted_paths),
                   changed,
                   force=deleted == len(deleted_paths))
        # files 行だけ先に消えた孤児（移行・フォルダ移動等）は
        # 差分削除では見つからない。threads の件数が実datの
        # キー数より多いときも孤児掃除へ入る（件数だけなら
        # 主キー索引の走査で済み、無変更の再走査でも軽い）
        thread_count = db.execute(
            "SELECT COUNT(*) FROM threads").fetchone()[0]
        if deleted or thread_count > len(seen_keys):
            # files と実datがずれた孤児行も掃除する。実在する
            # dat のキーに無い行は幽霊ヒットになる。ただし
            # この走査（threads 全件＋res_meta と res_fts の
            # 結合）は数百万レスでは重く、無変更の再走査の
            # たびに回すと検索窓を開くたび待たされる
            orphans = [(board_path, dat_name)
                       for board_path, dat_name in db.execute(
                           "SELECT DISTINCT board_path, dat_name "
                           "FROM threads").fetchall()
                       if (board_path, dat_name) not in seen_keys]
            if orphans:
                report("cleanup", 0, len(orphans), changed,
                       force=True)
            for done_count, (board_path, dat_name) in \
                    enumerate(orphans, 1):
                board = board_path.rsplit("/", 1)[-1] \
                    if board_path else ""
                self._delete_index(db, board, board_path, dat_name)
                changed += 1
                report("cleanup", done_count, len(orphans),
                       changed,
                       force=done_count == len(orphans))
            # threads に無い res 行だけの孤児も落とす
            stray = [rowid for (rowid,) in db.execute(
                "SELECT m.rowid FROM res_meta AS m "
                "LEFT JOIN res_fts AS f ON f.rowid = m.rowid "
                "WHERE f.rowid IS NULL").fetchall()]
            for rowid in stray:
                db.execute(
                    "DELETE FROM res_meta WHERE rowid = ?",
                    (rowid,))
        db.commit()
        return changed

    def _index_file(self, db, dat_path: Path) -> None:
        board = dat_path.parent.name
        board_path = self._board_path(dat_path)
        dat_name = dat_path.stem
        # 先に読んでから旧索引を消す（読めないときに旧索引だけ
        # 消えて検索から丸ごと消えないように）
        res_list = parse_dat(dat_path.read_bytes())
        bodies = [body_to_text(res.body) for res in res_list]
        self._delete_index(db, board, board_path, dat_name)
        title = res_list[0].title if res_list else ""
        db.execute(
            "INSERT OR REPLACE INTO threads VALUES (?, ?, ?, ?, ?)",
            (board, dat_name, title, len(res_list), board_path))
        if not res_list:
            return
        # rowid を明示して一括挿入する。レスごとに2回 execute
        # すると数百万レスの初回索引が終わらない。索引同士は
        # ロックで直列化されているので採番は競合しない
        base = max(
            db.execute(
                "SELECT COALESCE(MAX(rowid), 0) FROM res_meta"
            ).fetchone()[0],
            db.execute(
                "SELECT COALESCE(MAX(rowid), 0) FROM res_fts"
            ).fetchone()[0])
        db.executemany(
            "INSERT INTO res_fts "
            "(rowid, board, dat_name, title, name, body) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(base + i + 1, board, dat_name, title, res.name, body)
             for i, (res, body) in enumerate(
                 zip(res_list, bodies))])
        db.executemany(
            "INSERT INTO res_meta VALUES (?, ?, ?, ?)",
            [(base + i + 1, res.number, res.date_id, board_path)
             for i, res in enumerate(res_list)])

    @staticmethod
    def _board_filter(boards, board_expr: str, path_expr: str):
        """対象板の絞り込みSQL断片とパラメータ。

        boards=None は全板（断片なし）、空集合は対象なし。
        キーは board_path（ログフォルダ相対パス）だけを見る。
        板名でも当てると、旧配置（board_path=板名）を選んだ
        ときにカテゴリ違いの同名板まで漏れてしまう。
        board_expr は旧呼び出し互換のため残すが使わない。
        """
        if boards is None:
            return "", []
        if isinstance(boards, str):
            boards = {boards}
        keys = sorted({str(b) for b in boards if str(b)})
        if not keys:
            return " AND 1 = 0", []
        marks = ", ".join("?" for _ in keys)
        return f" AND {path_expr} IN ({marks})", keys

    @contextmanager
    def _search_connection(self, is_cancelled=None):
        """検索用接続。ファイルDBは検索ごとに専用接続を開く。

        共有接続＋ロックだと、入力のたびに走る検索が前回の
        長い走査の後ろに並んで固まって見える。WAL なので
        専用接続なら索引更新中でもスナップショットを読める。
        :memory: は接続を分けられないので共有＋ロック。

        キャンセルは progress handler で SQL 実行中にも効かせる。
        fetchmany の合間だけ見ていた頃は、本文 LIKE の全レス
        走査が SQL の中で終わらず、入力のたびに走査スレッドが
        積み重なって固まる／落ちる入口になっていた。
        """
        if self.db_path == ":memory:":
            with self._search_lock:
                if is_cancelled is not None:
                    self.db.set_progress_handler(
                        lambda: 1 if is_cancelled() else 0, 10000)
                try:
                    yield self.db
                finally:
                    if is_cancelled is not None:
                        self.db.set_progress_handler(None, 0)
            return
        db = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            db.execute("PRAGMA busy_timeout = 5000")
            db.execute("PRAGMA cache_size = -65536")
            db.execute("PRAGMA temp_store = MEMORY")
            db.execute("PRAGMA mmap_size = 268435456")
            if is_cancelled is not None:
                db.set_progress_handler(
                    lambda: 1 if is_cancelled() else 0, 10000)
            yield db
        finally:
            db.close()

    @staticmethod
    def _like_pattern(text: str) -> str:
        escaped = (text.replace("\\", "\\\\")
                   .replace("%", "\\%").replace("_", "\\_"))
        return f"%{escaped}%"

    @classmethod
    def _like_clause(cls, columns, text: str):
        """LIKE 事前絞り込みの断片とパラメータ（無ければ None）。

        SQLite の LIKE は ASCII しか大文字小文字を畳まない。
        非ASCIIの大文字小文字を持つ語（全角英字等）は
        Python 側の lower() 一致を取りこぼすので絞り込みに
        使わない（候補は上位集合でなければならない）。
        """
        if any(ord(ch) > 127 and ch.lower() != ch.upper()
               for ch in text):
            return None
        pattern = cls._like_pattern(text)
        clause = "(" + " OR ".join(
            f"{col} LIKE ? ESCAPE '\\'" for col in columns) + ")"
        return clause, [pattern] * len(columns)

    # 検索範囲ごとの FTS 列（instant_search の fields の
    # 消し方と揃える。本文のみでも名前・板名は従来通り対象）
    _SCOPE_COLUMNS = {
        "all": "{board title name body}",
        "body": "{board name body}",
        "title": "{board title}",
    }

    def search(self, query: str, limit: int = 200,
               boards=None, scope: str = "all",
               is_cancelled=None) -> list[Hit]:
        """部分文字列検索。空白区切りは AND。boards で対象板を絞る。

        scope で本文のみ／タイトルのみも FTS の列指定で引く。
        以前は範囲指定のたび候補絞り込み経路へ落ち、本文
        LIKE の全レス走査になっていた（19万件規模では
        終わらず、入力のたび積み重なって落ちる入口）。
        並びは本文一致を重くする。タイトルは全レス行に
        複製されているため、素の rank ではタイトル一致の
        レス行が上限を埋めて本文一致が埋もれる。
        """
        terms = [t for t in query.split() if t]
        if not terms:
            return []
        if is_cancelled is not None and is_cancelled():
            return []
        columns = self._SCOPE_COLUMNS.get(
            scope, self._SCOPE_COLUMNS["all"])
        match = " AND ".join(
            columns + ':"' + t.replace('"', '""') + '"'
            for t in terms)
        board_sql, board_params = self._board_filter(
            boards, "f.board", "m.board_path")
        try:
            with self._search_connection(is_cancelled) as db:
                rows = db.execute(
                    f"""
                    SELECT f.board, f.dat_name, m.res_number, f.title,
                           f.name,
                           snippet(res_fts, 4, '[', ']', '…', 24),
                           m.board_path, f.body, m.date_id
                    FROM res_fts AS f
                    JOIN res_meta AS m ON m.rowid = f.rowid
                    WHERE res_fts MATCH ?{board_sql}
                    ORDER BY bm25(res_fts, 0, 0, 0.2, 1, 5) LIMIT ?
                    """, (match, *board_params, limit)).fetchall()
        except sqlite3.OperationalError:
            if is_cancelled is not None and is_cancelled():
                return []  # 入力が進んだ古い検索の中断は正常系
            raise
        return [Hit(board=r[0] or "", dat_name=r[1] or "",
                    res_number=r[2] or 0, title=r[3] or "",
                    name=r[4] or "", snippet=r[5] or "",
                    board_path=r[6] or "", body=r[7] or "",
                    date_id=r[8] or "") for r in rows]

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

    # date_id（日時・曜日・ID・BE）の文字集合。かな・漢字を
    # 含む通常の検索語は date_id には現れないので、IDだけで
    # 当たる行を拾うための date_id LIKE（res_meta 全走査）を
    # 添える必要がない。添え続けると、日付・演算子指定の
    # 本文検索のたび数百万行の走査が残る
    _DATE_ID_KANJI = "日月火水木金土"

    @classmethod
    def _could_match_date_id(cls, text: str) -> bool:
        return all(ord(ch) < 128 or ch in cls._DATE_ID_KANJI
                   for ch in text)

    def _fts_candidate(self, query, scope: str):
        """3文字以上の肯定語は FTS MATCH で候補を絞る。

        LIKE 候補絞り込みは本文列の全レス走査で、範囲・
        日付・演算子指定の本文検索が19万件規模で終わらず
        入力のたび積み重なっていた。trigram は3文字未満を
        引けないので、その語が混ざる場合は LIKE 経路へ戻す
        （None）。各 OR グループに肯定語が無い場合も、
        MATCH が上位集合にならないので戻す。
        ID（date_id）だけで当たる行を取りこぼさないよう、
        date_id の LIKE を OR で添える。
        """
        scope_columns = self._SCOPE_COLUMNS.get(
            scope, self._SCOPE_COLUMNS["all"])
        field_columns = {"title": "{title}", "board": "{board}",
                         "name": "{name}"}
        groups = []
        id_terms = []
        for group in query.groups:
            clauses = []
            for term in group:
                if term.negate or term.field == "ext":
                    continue
                if not term.field and term.text.lower() in "dat":
                    continue
                if len(term.text) < 3 or '"' in term.text:
                    return None
                if term.field == "id":
                    clauses.append(None)  # date_id LIKE 側で拾う
                    # id: 明示指定は date_id の中身が何であれ拾う
                    id_terms.append((term.text, True))
                    continue
                columns = field_columns.get(term.field,
                                            scope_columns)
                clauses.append(
                    columns + ':"'
                    + term.text.replace('"', '""') + '"')
                if not term.field:
                    id_terms.append((term.text, False))
            if not clauses:
                return None
            real = [c for c in clauses if c]
            groups.append(
                "(" + " AND ".join(real) + ")" if real else None)
        if all(g is None for g in groups):
            return None
        match = " OR ".join(g for g in groups if g)
        # id: だけのグループがあると MATCH 側で拾えない行が
        # 出るため、その場合は LIKE 経路へ戻す
        if any(g is None for g in groups):
            return None
        # MATCH は OR の中では使えないため、rowid の和集合で書く
        sql = (" AND f.rowid IN (SELECT rowid FROM res_fts "
               "WHERE res_fts MATCH ?")
        params: list = [match]
        for text, explicit in dict.fromkeys(id_terms):
            if not explicit and not self._could_match_date_id(text):
                continue  # date_id に現れない語で全走査しない
            like = self._like_clause(("date_id",), text)
            if like is not None:
                sql += (" UNION SELECT rowid FROM res_meta "
                        "WHERE " + like[0])
                params += like[1]
        return sql + ")", params

    def _candidate_filter(self, query, scope: str):
        """候補を絞るSQL断片とパラメータ（上位集合であること）。

        以前は絞り込み無しで全レスを fetchall して Python で
        走査していた。3文字未満の語（入力途中の1〜2文字は
        必ずここを通る）・範囲／日付指定・演算子のたびに
        数百万レスを読み込むため、検索バーへ入れるだけで
        固まった。肯定語は LIKE（C側走査）で候補だけに
        絞り、最終判定は従来通り query.matches で行う。
        否定語・正規表現・ext: は絞り込みに使わない。
        """
        if query.regex is not None or not query.groups:
            return "", []
        fts = self._fts_candidate(query, scope)
        if fts is not None:
            return fts
        field_columns = {
            "title": ("f.title",), "board": ("f.board",),
            "name": ("f.name",), "id": ("m.date_id",),
        }
        unfielded = ["f.board", "m.date_id"]
        if scope != "body":
            unfielded.append("f.title")
        if scope != "title":
            unfielded += ["f.name", "f.body"]
        group_clauses = []
        params: list = []
        for group in query.groups:
            clauses = []
            for term in group:
                if term.negate or term.field == "ext":
                    continue
                # ext の定数 "dat" だけで当たる語は全行が候補
                if not term.field and term.text.lower() in "dat":
                    continue
                columns = field_columns.get(
                    term.field, tuple(unfielded))
                like = self._like_clause(columns, term.text)
                if like is not None:
                    clauses.append(like[0])
                    params += like[1]
            group_clauses.append(
                "(" + " AND ".join(clauses) + ")" if clauses
                else "1 = 1")
        if all(clause == "1 = 1" for clause in group_clauses):
            return "", []
        return " AND (" + " OR ".join(group_clauses) + ")", params

    def instant_search(self, query_text: str, regex_mode: bool = False,
                       case_sensitive: bool = False,
                       limit: int = 300,
                       date_from=None, date_to=None,
                       scope: str = "all", boards=None,
                       is_cancelled=None) -> list[Hit]:
        """検索。演算子・フィールド指定・正規表現対応。

        単純なAND検索はFTS5で即答し、複雑なクエリは
        SQLで候補を絞ってから判定する（dat再読込なし）。
        boards は対象板キーの集合（None=全板、空=対象なし）で、
        検索範囲・日付指定と併用できる。is_cancelled が
        True を返したら途中で打ち切って空を返す（入力が
        進んだ古い検索を最後まで走らせない）。
        """
        query = parse_query(query_text, regex_mode, case_sensitive)
        # 高速経路（FTS）は大文字小文字を区別できず、
        # フレーズ（"..."）も空白分割で壊れる。その場合は
        # 候補絞り込み経路へ回す（区別指定・フレーズが
        # 黙って無視／0件にならないように）
        if not regex_mode and not case_sensitive \
                and len(query.groups) == 1 and all(
                    not t.field and not t.negate
                    and len(t.text) >= 3 and '"' not in t.text
                    for t in query.groups[0]) \
                and [t.text for t in query.groups[0]] \
                == query_text.split() \
                and all(any(ord(ch) > 127 for ch in t.text)
                        for t in query.groups[0]) \
                and not any(
                    self._could_match_date_id(t.text)
                    and any(ch in self._DATE_ID_KANJI
                            for ch in t.text)
                    for t in query.groups[0]):
            # ASCIIだけの語は ID（date_id）だけで当たる行が
            # FTS高速経路から漏れるため候補経路へ回す。
            # 「(木)」のような曜日入りの語も date_id だけで
            # 当たることがある（日付指定時だけ当たって
            # 無指定で0件、という食い違いになる）
            if date_from is None and date_to is None:
                # 本文のみ／タイトルのみも FTS 列指定で即答する
                # （範囲指定のたび本文 LIKE 全走査にしない）
                return self.search(query_text, limit, boards=boards,
                                   scope=scope,
                                   is_cancelled=is_cancelled)
        board_sql, board_params = self._board_filter(
            boards, "f.board", "m.board_path")
        cand_sql, cand_params = self._candidate_filter(query, scope)
        try:
            return self._instant_rows(
                query, scope, board_sql, board_params,
                cand_sql, cand_params, date_from, date_to,
                limit, is_cancelled)
        except sqlite3.OperationalError:
            if is_cancelled is not None and is_cancelled():
                return []
            raise

    def _instant_rows(self, query, scope, board_sql, board_params,
                      cand_sql, cand_params, date_from, date_to,
                      limit, is_cancelled) -> list[Hit]:
        hits: list[Hit] = []
        with self._search_connection(is_cancelled) as db:
            cursor = db.execute(
                f"""
                SELECT f.board, f.dat_name, m.res_number, f.title, f.name,
                       f.body, m.date_id, m.board_path
                FROM res_fts AS f JOIN res_meta AS m ON m.rowid = f.rowid
                WHERE 1 = 1{board_sql}{cand_sql}
                """, (*board_params, *cand_params))
            rows = self._iter_rows(cursor, is_cancelled)
            for (board, dat_name, number, title, name, body, date_id,
                 board_path) in rows:
                # 旧索引の NULL 列で判定・表示が落ちないように
                board, dat_name = board or "", dat_name or ""
                title, name = title or "", name or ""
                body, date_id = body or "", date_id or ""
                number = number or 0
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
                                    snippet=self._snippet(body, query),
                                    board_path=board_path or "",
                                    body=body, date_id=date_id))
                    if len(hits) >= limit:
                        break
        if len(hits) < limit and is_cancelled is not None \
                and is_cancelled():
            # 途中キャンセルで集まった分だけ返すと、呼び出し側で
            # 「全部検索した結果」に見える。打ち切りは空で返す
            return []
        return hits

    @staticmethod
    def _iter_rows(cursor, is_cancelled):
        """カーソルを少しずつ読み、キャンセルで打ち切る。

        全件 fetchall は数百万レスでメモリと時間を食う。
        入力が進んで古くなった検索はここで止める。
        """
        while True:
            if is_cancelled is not None and is_cancelled():
                return
            batch = cursor.fetchmany(1000)
            if not batch:
                return
            yield from batch

    def index_stats(self) -> tuple[int, int]:
        """索引済み dat 数とスレ数（0件の理由表示用）。"""
        try:
            with self._search_connection() as db:
                files = db.execute(
                    "SELECT COUNT(*) FROM files").fetchone()[0]
                threads = db.execute(
                    "SELECT COUNT(*) FROM threads").fetchone()[0]
            return files, threads
        except sqlite3.Error:
            return 0, 0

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

    def search_threads(self, query_text: str,
                       boards=None) -> list[tuple[str, str, str, int]]:
        """スレッドタイトルの即時検索（board, dat_name, title, res_count）。

        boards で対象板を絞れる（instant_search と同じキー）。
        """
        query = parse_query(query_text)
        board_sql, board_params = self._board_filter(
            boards, "board", "board_path")
        # 肯定語は LIKE で候補を絞る（19万スレ全件を
        # Python へ読み込まない）。最終判定は matches
        cand_sql, cand_params = "", []
        if query.regex is None and query.groups:
            groups = []
            for group in query.groups:
                clauses = []
                for term in group:
                    if term.negate or term.field not in ("", "title",
                                                         "board"):
                        continue
                    columns = {"title": ("title",),
                               "board": ("board",)}.get(
                                   term.field, ("title", "board"))
                    like = self._like_clause(columns, term.text)
                    if like is not None:
                        clauses.append(like[0])
                        cand_params += like[1]
                groups.append("(" + " AND ".join(clauses) + ")"
                              if clauses else "1 = 1")
            if not all(g == "1 = 1" for g in groups):
                cand_sql = " AND (" + " OR ".join(groups) + ")"
            else:
                cand_params = []
        with self._search_connection() as db:
            rows = db.execute(
                "SELECT board, dat_name, title, res_count FROM threads "
                f"WHERE 1 = 1{board_sql}{cand_sql}",
                (*board_params, *cand_params)).fetchall()
        # 旧索引の NULL 列で判定が落ちないようにする
        rows = [(r[0] or "", r[1] or "", r[2] or "", r[3] or 0)
                for r in rows]
        return [r for r in rows
                if query.matches({"title": r[2], "board": r[0]})]
