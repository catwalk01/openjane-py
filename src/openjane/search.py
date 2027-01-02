"""過去ログ検索 — 索引方式と走査方式の選択式。

既定は事前インデックス式のDB検索。設定で走査方式を選ぶと
索引を作らず、検索のたびに dat を直接走査する（並列＋
バイト列の事前絞り込み。外部バイナリには依存しない）。
走査方式は索引の容量がゼロで構築待ちも無い代わり、
検索1回ごとに全datを読む分だけ待ちが長くなる。板・時期・
本文／タイトル範囲・上限などの絞り込みは両方式で共通。

旧 OpenJane の grep 検索（UGrepDlg.pas）は全 dat を毎回走査していた。
ここでは dat の本文をあらかじめ SQLite FTS5（trigram）へ
インデックス化しておき、検索はそのDBを引く。ファイル名だけを
索引する仕組みとは違い、本文全文の索引を構築する分、初回の
構築には時間がかかる。構築中も段階的に確定した分は検索でき、
まだ索引されていない dat は当たらない。2回目以降はファイルの
mtime/size で差分だけ再インデックスする。

索引DB（search.db）は dat から作り直せる派生データなので、
本文そのものは保持しない（contentless＋detail=none）。
以前は板名・dat名・タイトル・名前・本文を全レス行に複製して
保持していたため、ログ約10GBで索引が約40GBまで膨らんだ。
今は名前＋本文の trigram 索引だけを持ち、タイトル・板名は
スレ単位の表、ヒットの本文・名前・日付IDは dat から読む。
3文字未満の語・正規表現は trigram で引けないので dat を
走査する（バイト列の事前絞り込み＋キャンセル付き）。

ログ配置（Jane 互換）: <log_root>/<板名>/<スレッドキー>.dat
"""

from __future__ import annotations

import math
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
from .query import Query, Term, parse_query
from .render import body_to_text
from .searchlimit import DEFAULT_LOG_SEARCH_LIMIT
from .searchmode import MODE_SCAN, sanitize_log_search_mode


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
        "空きを増やしてから、検索窓を開き直してください。"
        "索引DB（search.db）はログから作り直せる派生データ"
        "なので、アプリを終了して search.db を削除しても"
        "ログ自体は消えません（次回検索時に作り直します）"
        "（古い索引で検索します。元のエラー: "
        f"{message}）")

class LogSearch:
    def __init__(self, log_root: str | Path, db_path: str | Path,
                 config_dir: str | Path | None = None,
                 mode: str = "index"):
        self.log_root = Path(log_root)
        self.config_dir = Path(config_dir) if config_dir else None
        self.db_path = str(db_path)
        # 検索方式。走査方式では索引DBを開かず・作らず・
        # 旧形式の削除もしない（容量ゼロ・構築待ちなし。
        # 既存の search.db は自動削除しないので、索引方式へ
        # 戻せばそのまま使える。不要なら終了後に手で消せる）
        self.mode = sanitize_log_search_mode(mode)
        self.db = None
        self._db_init_lock = threading.Lock()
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
        # 直近の走査方式検索で見た dat 数・読めなかった dat 数
        # （0件の理由表示用）。検索ワーカーごとに持つ
        self._scan_stats_local = threading.local()
        # 旧形式の索引DBを捨てて作り直したときの案内
        # （検索ダイアログが1回だけ表示する）
        self.migration_notice = ""
        if self.mode != MODE_SCAN:
            self._ensure_db()

    def set_mode(self, mode) -> None:
        """設定の検索方式を反映する（設定保存時に呼ぶ）。

        起動時の方式のままにすると、走査へ切り替えた後も
        clear_all 等が既存 search.db を空にしたり、索引へ
        切り替えた後も search_threads が走査のままになる。
        既存 search.db 自体は消さない（戻せばそのまま使える）。
        """
        self.mode = sanitize_log_search_mode(mode)

    @property
    def last_scan_stats(self) -> tuple[int, int]:
        return getattr(self._scan_stats_local, "stats", (0, 0))

    def _ensure_db(self):
        """索引DBを開く（索引方式で初めて必要になったとき）。

        走査方式で起動した後に設定で索引方式へ切り替えても
        使えるよう、遅延初期化にする。索引更新と検索が
        同時に来ても二重に開かない。
        """
        if self.db is not None:
            return self.db
        with self._db_init_lock:
            if self.db is not None:
                return self.db
            self._open_db()
            return self.db

    def _open_db(self) -> None:
        if self.db_path != ":memory:":
            self._discard_old_index_db()
        self.db = sqlite3.connect(self.db_path,
                                  check_same_thread=False)
        # v4: 本文を保持しない contentless 索引。旧形式
        # （全レス行へ板名・dat名・タイトル・本文を複製）は
        # ログ約10GBで索引約40GBまで膨らんだため、旧DBは
        # 上でファイルごと捨てて作り直す（search.db は dat
        # から再構築できる派生データで、ログ自体は消えない）。
        # auto_vacuum は表を作る前、WAL化よりも前に付けないと
        # 効かない（実測）。削除で空いたページを増分回収して、
        # 消しても縮まない状態にしない
        try:
            self.db.execute("PRAGMA auto_vacuum = INCREMENTAL")
        except sqlite3.Error:
            pass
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
            CREATE TABLE IF NOT EXISTS threads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                board TEXT, dat_name TEXT, title TEXT,
                res_count INTEGER, board_path TEXT DEFAULT '',
                UNIQUE (board_path, dat_name));
            CREATE TABLE IF NOT EXISTS res_meta (
                rowid INTEGER PRIMARY KEY, thread_id INTEGER,
                res_number INTEGER, date_id TEXT DEFAULT '');
            CREATE INDEX IF NOT EXISTS res_meta_thread
                ON res_meta (thread_id);
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY, value TEXT);
            """)
        self._create_fts(self.db)
        version = self.db.execute(
            "PRAGMA user_version").fetchone()[0]
        if version < 4:
            self.db.execute("PRAGMA user_version = 4")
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
                self._delete_all_fts(self.db)
                self.db.execute("DELETE FROM res_meta")
                self.db.execute("DELETE FROM threads")
            self.db.execute(
                "INSERT OR REPLACE INTO meta VALUES ('log_root', ?)",
                (root_key,))
            self.db.commit()
        except sqlite3.Error:
            self.db.rollback()

    @staticmethod
    def _create_fts(db) -> None:
        try:
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS res_fts "
                "USING fts5(text, tokenize = 'trigram', "
                "content = '', contentless_delete = 1, "
                "detail = none)")
        except sqlite3.Error:
            # contentless_delete 非対応の古い SQLite では
            # 削除できない索引行が残るが、res_meta との結合で
            # 検索には出ない。起動不能にはしない
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS res_fts "
                "USING fts5(text, tokenize = 'trigram', "
                "content = '', detail = none)")

    @classmethod
    def _delete_all_fts(cls, db) -> None:
        try:
            db.execute("DELETE FROM res_fts")
        except sqlite3.Error:
            db.execute("DROP TABLE IF EXISTS res_fts")
            cls._create_fts(db)

    def _board_path(self, dat_path: Path) -> str:
        """dat の親フォルダをログルート相対パス（posix）で返す。"""
        try:
            return dat_path.parent.relative_to(self.log_root).as_posix()
        except ValueError:
            return dat_path.parent.name

    def _discard_old_index_db(self) -> None:
        """旧形式・壊れた索引DBをファイルごと捨てる。

        旧形式（v3以前）は本文複製で数十GBになり得る。
        中身を DELETE＋VACUUM で縮めようとすると、空き容量が
        無い状態では VACUUM 自体が失敗し、起動時に長時間
        固まる。search.db は dat から作り直せる派生データ
        なので、ファイルごと消して容量を即座に解放する。
        消せない場合（別プロセスが開いている等）は名前を
        変えて退避し、それも駄目なら中身を落として続ける。
        """
        path = Path(self.db_path)
        try:
            size = path.stat().st_size
        except OSError:
            return
        if size == 0:
            return
        old = False
        try:
            # 読み取り専用で開くと WAL の回復ができず、正常な
            # 新形式DBまで「読めない」と誤判定し得るので通常
            # 接続で確かめる（パスに ? 等があっても壊れない）
            probe = sqlite3.connect(str(path))
            try:
                probe.execute("PRAGMA busy_timeout = 2000")
                version = probe.execute(
                    "PRAGMA user_version").fetchone()[0]
                row = probe.execute(
                    "SELECT sql FROM sqlite_schema "
                    "WHERE name = 'res_fts'").fetchone()
                # 本文複製の旧形式は content 指定が無い。
                # 版数だけ進んでしまった中途半端な移行も拾う
                old = row is not None and (
                    version < 4
                    or "content" not in (row[0] or "").lower())
            finally:
                probe.close()
        except sqlite3.Error as exc:
            if "locked" in str(exc):
                return  # 別プロセス使用中は触らない
            old = True  # 読めない索引は作り直す（ログは無事）
        if not old:
            return
        freed = size
        for suffix in ("-wal", "-shm"):
            try:
                freed += Path(str(path) + suffix).stat().st_size
            except OSError:
                pass
        removed = True
        for candidate in (path, Path(str(path) + "-wal"),
                          Path(str(path) + "-shm")):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                removed = False
        if not removed and path.exists():
            # 開いているプロセスがある等で消せない場合は
            # 退避して新しい索引を作る。退避ファイルは
            # ログではないので手で消してよい旨を案内する
            aside = Path(str(path) + ".old")
            try:
                path.replace(aside)
                # WAL/SHM を残すと新しいDBが旧WALを読んで
                # 壊れるので一緒に退避／削除する
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(str(path) + suffix)
                    try:
                        sidecar.replace(
                            Path(str(aside) + suffix))
                    except OSError:
                        pass
                self.migration_notice = (
                    "旧形式の検索索引を "
                    f"{aside.name} へ退避して作り直します"
                    f"（{_format_bytes(freed)}）。退避ファイルは"
                    "ログではないので、削除して構いません")
                return
            except OSError:
                pass
            try:
                db = sqlite3.connect(self.db_path)
                try:
                    db.executescript(
                        "DROP TABLE IF EXISTS res_fts;"
                        "DROP TABLE IF EXISTS res_meta;"
                        "DROP TABLE IF EXISTS threads;"
                        "DROP TABLE IF EXISTS files;"
                        "PRAGMA user_version = 0;")
                    db.commit()
                finally:
                    db.close()
            except sqlite3.Error:
                pass
            self.migration_notice = (
                "旧形式の検索索引を作り直します"
                "（ファイルは消せなかったため中身だけ"
                "落としました。空き容量が戻らない場合は、"
                "アプリ終了後に search.db を削除してください）")
            return
        self.migration_notice = (
            "旧形式の検索索引"
            f"（{_format_bytes(freed)}）を削除して、"
            "小さい形式で作り直します"
            "（ログ自体は消えていません）")

    def _delete_thread_index(self, db, thread_id) -> None:
        """スレ1件分の索引行を消す（threads 行は呼び出し側）。"""
        old = db.execute(
            "SELECT rowid FROM res_meta WHERE thread_id = ?",
            (thread_id,)).fetchall()
        try:
            db.executemany(
                "DELETE FROM res_fts WHERE rowid = ?", old)
        except sqlite3.Error:
            # contentless_delete 非対応の古い SQLite では
            # 索引行だけ残るが、res_meta を消せば検索には
            # 出ない（幽霊ヒットにはならない）
            pass
        db.execute(
            "DELETE FROM res_meta WHERE thread_id = ?",
            (thread_id,))

    def _delete_index(self, db, board_path: str,
                      dat_name: str) -> None:
        """1スレ分の索引を消す。"""
        row = db.execute(
            "SELECT id FROM threads WHERE board_path = ? "
            "AND dat_name = ?", (board_path, dat_name)).fetchone()
        if row is None:
            return
        self._delete_thread_index(db, row[0])
        db.execute("DELETE FROM threads WHERE id = ?", (row[0],))

    def clear_all(self) -> None:
        """索引を空にする（datログ一括削除用）。

        DBファイル自体は開いたままなので消さず、中身だけ
        落とす。索引更新・検索と競合しないよう両ロックを取る。
        DELETE だけだと本文が空きページや WAL に残るので、
        VACUUM と WAL チェックポイントで実体も消す。
        """
        if self.mode == MODE_SCAN or self.db is None:
            # 走査方式では、索引を開いたことがあっても既存の
            # search.db には触らない（設定の案内通り自動削除
            # せず、索引方式へ戻したときの差分更新で消えた
            # dat の索引は掃除される）
            return
        with self._index_lock, self._search_lock:
            try:
                self.db.execute("DELETE FROM files")
                self._delete_all_fts(self.db)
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

    def index_all(self, progress=None, mode=None) -> int:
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
        if sanitize_log_search_mode(
                mode if mode is not None else self.mode) \
                == MODE_SCAN:
            return 0  # 走査方式は索引を作らない
        if not self.log_root.is_dir():
            return 0
        self._ensure_db()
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
        thread_ids: dict[tuple[str, str], int] | None = None
        next_rowid: int | None = None
        next_thread_id: int | None = None
        pending_fts: list[tuple] = []
        pending_meta: list[tuple] = []
        pending_threads: list[tuple] = []
        pending_files: list[tuple] = []

        def flush() -> None:
            if not pending_files:
                return
            db.executemany(
                "INSERT OR REPLACE INTO threads "
                "(id, board, dat_name, title, res_count, "
                "board_path) VALUES (?, ?, ?, ?, ?, ?)",
                pending_threads)
            db.executemany(
                "INSERT INTO res_fts (rowid, text) VALUES (?, ?)",
                pending_fts)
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
            if thread_ids is None:
                thread_ids = {
                    (path or "", name): tid
                    for tid, path, name in db.execute(
                        "SELECT id, board_path, dat_name "
                        "FROM threads")}
                next_rowid = max(
                    db.execute(
                        "SELECT COALESCE(MAX(rowid), 0) "
                        "FROM res_meta").fetchone()[0],
                    db.execute(
                        "SELECT COALESCE(MAX(rowid), 0) "
                        "FROM res_fts").fetchone()[0]) + 1
                # AUTOINCREMENT の採番を再利用しない。削除済み
                # スレの id を使い回すと、消し残した索引行と
                # 新スレが混ざる
                seq = db.execute(
                    "SELECT seq FROM sqlite_sequence "
                    "WHERE name = 'threads'").fetchone()
                next_thread_id = max(
                    (seq[0] if seq else 0),
                    max(thread_ids.values(), default=0)) + 1
            key = (board_path, dat_name)
            thread_id = thread_ids.get(key)
            if thread_id is not None:
                # 既存行がある分だけ旧索引を消す。新規 dat の
                # 削除照会を省くのが初回構築の高速化の要。
                # スレidは維持し、レス行だけ入れ替える
                flush()
                self._delete_thread_index(db, thread_id)
            else:
                thread_id = next_thread_id
                next_thread_id += 1
                thread_ids[key] = thread_id
            pending_threads.append(
                (thread_id, board, dat_name, title,
                 len(res_list), board_path))
            for res, body in zip(res_list, bodies):
                # 名前＋本文だけを索引する。タイトル・板名は
                # スレ単位の表で引き、本文自体は保持しない
                # （全レス複製が40GB級の肥大の主因だった）
                pending_fts.append(
                    (next_rowid, f"{res.name}\n{body}"))
                pending_meta.append(
                    (next_rowid, thread_id, res.number,
                     res.date_id))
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
            self._delete_index(db, self._board_path(dat_path),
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
                           "SELECT board_path, dat_name "
                           "FROM threads").fetchall()
                       if (board_path, dat_name) not in seen_keys]
            if orphans:
                report("cleanup", 0, len(orphans), changed,
                       force=True)
            for done_count, (board_path, dat_name) in \
                    enumerate(orphans, 1):
                self._delete_index(db, board_path, dat_name)
                changed += 1
                report("cleanup", done_count, len(orphans),
                       changed,
                       force=done_count == len(orphans))
            # threads に無い res 行だけの孤児も落とす
            stray = [rowid for (rowid,) in db.execute(
                "SELECT m.rowid FROM res_meta AS m "
                "LEFT JOIN threads AS t ON t.id = m.thread_id "
                "WHERE t.id IS NULL").fetchall()]
            try:
                db.executemany(
                    "DELETE FROM res_fts WHERE rowid = ?",
                    [(rowid,) for rowid in stray])
            except sqlite3.Error:
                pass  # 古いSQLiteでは索引行だけ残る（検索外）
            db.executemany(
                "DELETE FROM res_meta WHERE rowid = ?",
                [(rowid,) for rowid in stray])
        db.commit()
        if deleted or thread_count > len(seen_keys):
            # 削除で空いたページを回収する。しないとログを
            # 消しても索引DBだけ大きいまま残る。全量VACUUMは
            # 重いので増分回収を上限付きで行う
            try:
                db.execute("PRAGMA incremental_vacuum(8192)")
                db.commit()
            except sqlite3.Error:
                pass
        return changed

    def _index_file(self, db, dat_path: Path) -> None:
        board = dat_path.parent.name
        board_path = self._board_path(dat_path)
        dat_name = dat_path.stem
        # 先に読んでから旧索引を消す（読めないときに旧索引だけ
        # 消えて検索から丸ごと消えないように）
        res_list = parse_dat(dat_path.read_bytes())
        bodies = [body_to_text(res.body) for res in res_list]
        row = db.execute(
            "SELECT id FROM threads WHERE board_path = ? "
            "AND dat_name = ?", (board_path, dat_name)).fetchone()
        if row is not None:
            thread_id = row[0]
            self._delete_thread_index(db, thread_id)
            db.execute(
                "UPDATE threads SET board = ?, title = ?, "
                "res_count = ? WHERE id = ?",
                (board, res_list[0].title if res_list else "",
                 len(res_list), thread_id))
        else:
            cursor = db.execute(
                "INSERT INTO threads "
                "(board, dat_name, title, res_count, board_path) "
                "VALUES (?, ?, ?, ?, ?)",
                (board, dat_name,
                 res_list[0].title if res_list else "",
                 len(res_list), board_path))
            thread_id = cursor.lastrowid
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
            "INSERT INTO res_fts (rowid, text) VALUES (?, ?)",
            [(base + i + 1, f"{res.name}\n{body}")
             for i, (res, body) in enumerate(
                 zip(res_list, bodies))])
        db.executemany(
            "INSERT INTO res_meta VALUES (?, ?, ?, ?)",
            [(base + i + 1, thread_id, res.number, res.date_id)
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
        self._ensure_db()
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

    # --- 候補抽出 -------------------------------------------------
    # 索引は名前＋本文の trigram だけ（detail=none のため列指定
    # もフレーズも引けない）。検索語を trigram の AND に分解して
    # 候補を絞り、最終判定は dat を読んで行う。タイトル・板名は
    # スレ単位の表、ID・日付は res_meta の date_id で候補を絞る。
    # 3文字未満・正規表現・否定だけのクエリは trigram で引け
    # ないので dat 走査へ回す（_scan_search）。

    @staticmethod
    def _trigram_match(text: str):
        """検索語の trigram AND 式（引けなければ None）。"""
        if len(text) < 3 or '"' in text:
            return None
        trigrams = list(dict.fromkeys(
            text[i:i + 3] for i in range(len(text) - 2)))
        return "(" + " AND ".join(
            f'"{tri}"' for tri in trigrams) + ")"

    @staticmethod
    def _ext_term_matches(term, case_sensitive: bool) -> bool:
        """ext: 語が定数 "dat" に当たるか（最終判定と同じ規則）。"""
        if case_sensitive:
            return term.text in "dat"
        return term.text.lower() in "dat"

    def _term_candidate(self, term, scope: str,
                        case_sensitive: bool = False):
        """肯定語1つの候補条件（上位集合）。引けなければ None。"""
        if term.field == "ext":
            # 拡張子は定数なので当たるかどうかが決まる。
            # 当たらない語（ext:txt 等）を 1 = 1 にすると
            # 候補が絞れず dat 全走査へ落ち、0件のために
            # 全ログを解析してしまう
            if self._ext_term_matches(term, case_sensitive):
                return "1 = 1", []
            return "1 = 0", []
        if term.field in ("title", "board"):
            like = self._like_clause((term.field,), term.text)
            if like is None:
                return None
            return (f"m.thread_id IN (SELECT id FROM threads "
                    f"WHERE {like[0]})", like[1])
        if term.field == "id":
            like = self._like_clause(("m.date_id",), term.text)
            if like is None:
                return None
            return like
        if term.field == "name":
            match = self._trigram_match(term.text)
            if match is None:
                return None
            return ("m.rowid IN (SELECT rowid FROM res_fts "
                    "WHERE res_fts MATCH ?)", [match])
        # フィールド無指定
        if term.text.lower() in "dat":
            return "1 = 1", []  # ext の定数 "dat" で全行一致
        parts: list[str] = []
        params: list = []
        if scope != "title":
            match = self._trigram_match(term.text)
            if match is None:
                return None
            parts.append(
                "m.rowid IN (SELECT rowid FROM res_fts "
                "WHERE res_fts MATCH ?)")
            params.append(match)
        if scope != "body":
            like = self._like_clause(
                ("title", "board"), term.text)
            if like is None:
                return None
            parts.append(
                "m.thread_id IN (SELECT id FROM threads "
                f"WHERE {like[0]})")
            params += like[1]
        if self._could_match_date_id(term.text):
            like = self._like_clause(("m.date_id",), term.text)
            if like is None:
                return None
            parts.append(like[0])
            params += like[1]
        if not parts:
            return None
        return "(" + " OR ".join(parts) + ")", params

    def _candidate_filter(self, query, scope: str):
        """候補を絞るSQL断片とパラメータ（上位集合であること）。

        引けないクエリ（3文字未満の語・否定だけ・正規表現）は
        None を返し、呼び出し側が dat 走査へ回す。本文 LIKE の
        全レス走査に落とすと19万件規模で終わらず、入力のたび
        積み重なって固まる／落ちる入口になっていた。
        """
        if query.regex is not None or not query.groups:
            return None
        group_clauses = []
        params: list = []
        for group in query.groups:
            clauses = []
            for term in group:
                if term.negate:
                    # 否定は通常候補で絞れないが、ext: だけは
                    # 定数相手で決まる（!ext:dat は常に不一致。
                    # 絞らないと否定だけのクエリとして全走査する）
                    if term.field == "ext" and \
                            self._ext_term_matches(
                                term, query.case_sensitive):
                        clauses.append("1 = 0")
                    continue
                candidate = self._term_candidate(
                    term, scope, query.case_sensitive)
                if candidate is None:
                    return None
                if candidate[0] != "1 = 1":
                    clauses.append(candidate[0])
                    params += candidate[1]
            if not clauses:
                return None
            group_clauses.append(
                "(" + " AND ".join(clauses) + ")")
        return " AND (" + " OR ".join(group_clauses) + ")", params

    # 旧名（テスト・呼び出し互換）
    def _fts_candidate(self, query, scope: str):
        return self._candidate_filter(query, scope)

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
    # 添える必要がない
    _DATE_ID_KANJI = "日月火水木金土"

    @classmethod
    def _could_match_date_id(cls, text: str) -> bool:
        return all(ord(ch) < 128 or ch in cls._DATE_ID_KANJI
                   for ch in text)

    # --- ヒット構築（本文は dat から読む） -----------------------

    def _dat_path(self, board_path: str, dat_name: str) -> Path:
        if board_path and board_path != ".":
            return self.log_root / board_path / f"{dat_name}.dat"
        return self.log_root / f"{dat_name}.dat"

    def _load_thread(self, cache: dict, board_path: str,
                     dat_name: str):
        """dat を読んで (タイトル, レス一覧)。読めなければ None。

        候補はスレ順に寄ることが多いので直近分だけ保持する。
        全候補分の本文をメモリへ溜めない。
        """
        key = (board_path, dat_name)
        if key in cache:
            value = cache.pop(key)
            cache[key] = value
            return value
        try:
            res_list = parse_dat(
                self._dat_path(board_path, dat_name).read_bytes())
        except (OSError, ValueError):
            res_list = None
        value = None if res_list is None else (
            res_list[0].title if res_list else "", res_list)
        cache[key] = value
        while len(cache) > 8:
            cache.pop(next(iter(cache)))
        return value

    @staticmethod
    def _fields(board, title, name, date_id, body, scope):
        fields = {"title": title, "board": board, "name": name,
                  "id": date_id, "body": body, "ext": "dat"}
        if scope == "body":
            fields["title"] = ""
        elif scope == "title":
            fields["body"] = ""
            fields["name"] = ""
        return fields

    def _make_hit(self, board, dat_name, board_path, title,
                  res, body, query) -> Hit:
        return Hit(board=board, dat_name=dat_name,
                   res_number=res.number, title=title,
                   name=res.name,
                   snippet=self._snippet(body, query),
                   board_path=board_path, body=body,
                   date_id=res.date_id)

    def _date_ok(self, dat_name, date_id, date_from, date_to):
        if date_from is None and date_to is None:
            return True
        res_date = self._res_date(dat_name, date_id)
        if res_date is None:
            return False
        if date_from is not None and res_date < date_from:
            return False
        return date_to is None or res_date <= date_to

    def _execute_query(self, query, scope, boards, date_from,
                       date_to, limit, is_cancelled,
                       mode=None) -> list[Hit]:
        # 呼び出し側が上限+1件を要求して打ち切り有無を判定
        # するため、ここでは設定範囲へ丸めず正の整数だけ守る。
        # NaN／Infinity は int 化で例外になるので既定へ寄せる
        if isinstance(limit, bool) \
                or not isinstance(limit, (int, float)) \
                or (isinstance(limit, float)
                    and not math.isfinite(limit)):
            limit = DEFAULT_LOG_SEARCH_LIMIT
        else:
            limit = max(1, int(limit))
        if is_cancelled is not None and is_cancelled():
            return []
        if sanitize_log_search_mode(
                mode if mode is not None else self.mode) \
                == MODE_SCAN:
            return self._scan_files_search(
                query, scope, boards, date_from, date_to,
                limit, is_cancelled)
        candidate = self._candidate_filter(query, scope)
        if candidate is None:
            return self._scan_search(
                query, scope, boards, date_from, date_to,
                limit, is_cancelled)
        cand_sql, cand_params = candidate
        # 本文・名前で当たる分を先に出す。タイトルはスレ単位
        # なので、タイトルだけの一致を先に並べると上限を埋めて
        # 本文一致が埋もれる（旧索引でタイトル複製が上限を
        # 埋めたのと同じ問題）
        phases = [("", [])]
        if scope == "all" and len(query.groups) == 1 and all(
                not t.field and not t.negate
                and self._trigram_match(t.text) is not None
                for t in query.groups[0]):
            match = " AND ".join(
                self._trigram_match(t.text)
                for t in query.groups[0])
            phases = [
                (" AND m.rowid IN (SELECT rowid FROM res_fts "
                 "WHERE res_fts MATCH ?)", [match]),
                (" AND m.rowid NOT IN (SELECT rowid FROM res_fts "
                 "WHERE res_fts MATCH ?)", [match]),
            ]
        board_sql, board_params = self._board_filter(
            boards, "t.board", "t.board_path")
        hits: list[Hit] = []
        cache: dict = {}
        try:
            with self._search_connection(is_cancelled) as db:
                for extra_sql, extra_params in phases:
                    if len(hits) >= limit:
                        break
                    cursor = db.execute(
                        "SELECT m.res_number, m.date_id, t.board, "
                        "t.dat_name, t.title, t.board_path "
                        "FROM res_meta AS m "
                        "JOIN threads AS t ON t.id = m.thread_id "
                        f"WHERE 1 = 1{board_sql}{cand_sql}"
                        f"{extra_sql} ORDER BY m.rowid",
                        (*board_params, *cand_params,
                         *extra_params))
                    for (number, date_id, board, dat_name, title,
                         board_path) in self._iter_rows(
                             cursor, is_cancelled,
                             batch_size=max(50, min(
                                 1000, (limit - len(hits)) * 4))):
                        # バッチの内側でもキャンセルを見る。
                        # 見ないと入力が進んだ古い検索が候補の
                        # dat確認を上限まで続けてしまう
                        if is_cancelled is not None \
                                and is_cancelled():
                            return []
                        if not self._date_ok(
                                dat_name or "", date_id or "",
                                date_from, date_to):
                            continue
                        loaded = self._load_thread(
                            cache, board_path or "", dat_name or "")
                        if loaded is None:
                            continue  # 消えた dat の幽霊ヒット
                        _dat_title, res_list = loaded
                        res = None
                        if number and 1 <= number <= len(res_list) \
                                and res_list[number - 1].number \
                                == number:
                            res = res_list[number - 1]
                        else:
                            for candidate_res in res_list:
                                if candidate_res.number == number:
                                    res = candidate_res
                                    break
                        if res is None:
                            continue
                        body = body_to_text(res.body)
                        fields = self._fields(
                            board or "", title or "", res.name,
                            res.date_id, body, scope)
                        if query.matches(fields):
                            hits.append(self._make_hit(
                                board or "", dat_name or "",
                                board_path or "", title or "",
                                res, body, query))
                            if len(hits) >= limit:
                                break
        except sqlite3.OperationalError:
            if is_cancelled is not None and is_cancelled():
                return []
            raise
        if len(hits) < limit and is_cancelled is not None \
                and is_cancelled():
            # 途中キャンセルで集まった分だけ返すと「全部検索
            # した結果」に見える。打ち切りは空で返す
            return []
        return hits

    # --- dat 走査（3文字未満・正規表現・否定だけ） ---------------

    @staticmethod
    def _entity_form_in_raw(text: str, haystack: bytes) -> bool:
        """語中のどれかの文字の実体参照形が生バイト列に在るか。

        b"&" がある dat 全部を解析へ回すと &gt;&gt; アンカーの
        ある大半の dat で事前絞り込みが死ぬので、語の文字に
        対応する参照形（10進・16進・名前付き）だけを見る。
        haystack は大小畳み込み済みの場合があるので参照形も
        小文字で比べる（名前付き参照は小文字が正だが、大文字
        混じりもほどく側が拾う場合に備える）。
        """
        if b"&" not in haystack:
            return False
        from html.entities import codepoint2name
        import re as _re
        lowered = haystack.lower()
        for ch in set(text):
            code = ord(ch)
            # 先行ゼロ付き（&#012356;）もほどく側は拾う
            if _re.search(
                    rb"&#0*" + str(code).encode("ascii") + rb";"
                    rb"|&#x0*" + format(code, "x").encode("ascii")
                    + rb";", lowered):
                return True
            name = codepoint2name.get(code)
            if name and f"&{name};".encode("ascii") in lowered:
                return True
        return False

    @classmethod
    def _raw_might_match(cls, query, raw: bytes,
                         board: str, title: str) -> bool:
        """dat のバイト列に肯定語が入り得るか（事前絞り込み）。

        読んで解析する前に落とすための判定で、落とし過ぎては
        いけない。title=None は走査方式でタイトルがまだ
        分からない場合で、タイトルは dat の1行目にあるため
        バイト列の判定に回す。タグ・実体参照を挟んで本文テキスト上だけ
        連結する一致（<b>祭り</b>だ 等）は生バイト列に語が
        無いので、語を二分して両側が在れば解析へ回す。
        """
        if query.regex is not None:
            return True
        # 大小畳み込みが要るのはASCII英字を含む語だけ。
        # 日本語の語で dat 全体を lower() コピーすると、
        # 走査方式では全ログ分のコピーが検索のたびに走る
        raw_lower = None

        def folded() -> bytes:
            nonlocal raw_lower
            if raw_lower is None:
                raw_lower = raw.lower()
            return raw_lower

        for group in query.groups:
            ok = True
            for term in group:
                if term.negate or term.field == "ext":
                    continue
                if term.field == "title" and title is not None:
                    if term.text.lower() not in title.lower():
                        ok = False
                        break
                    continue
                if term.field == "board":
                    if term.text.lower() not in board.lower():
                        ok = False
                        break
                    continue
                if not term.field and (
                        (title is not None
                         and term.text.lower() in title.lower())
                        or term.text.lower() in board.lower()):
                    continue
                if not term.field \
                        and term.text.lower() in "dat":
                    # 拡張子の定数 "dat" で全レス一致する語は
                    # 生バイト列に無くても落とさない
                    continue
                if any(ord(ch) > 127 and ch.lower() != ch.upper()
                       for ch in term.text):
                    # 全角英字等はバイト列の大小畳み込みで
                    # 判定できないので解析へ回す
                    continue
                try:
                    needle = term.text.encode("cp932")
                except UnicodeEncodeError:
                    continue  # 判定できない語は解析へ回す
                if any(65 <= byte <= 90 or 97 <= byte <= 122
                       for byte in needle):
                    haystack = folded()
                    needle = needle.lower()
                else:
                    haystack = raw
                if needle in haystack:
                    continue
                if cls._entity_form_in_raw(term.text, haystack):
                    # 実体参照（&#12354; / &gt; 等）で書かれた
                    # 本文・タイトルは、ほどいた後のテキストで
                    # 一致しても生バイト列に語が無い。先頭・末尾
                    # 文字自体が無い場合も含め、解析へ回す
                    # （索引方式はほどいた後を持つので当たる）
                    continue
                # 二分判定は語の長さ回だけ全走査するので、
                # 先頭・末尾の文字が在る場合だけに絞る
                # （タグ・実体参照を挟んでも両端は生バイト列に
                # 残る。無い語はここで即落とせる）
                try:
                    head = term.text[:1].encode("cp932")
                    tail = term.text[-1:].encode("cp932")
                except UnicodeEncodeError:
                    continue
                if haystack is not raw:
                    head, tail = head.lower(), tail.lower()
                if head not in haystack or tail not in haystack:
                    ok = False
                    break
                # タグ・実体参照を挟んだ連結一致の可能性
                split_ok = False
                for cut in range(1, len(term.text)):
                    try:
                        left = term.text[:cut].encode(
                            "cp932").lower()
                        right = term.text[cut:].encode(
                            "cp932").lower()
                    except UnicodeEncodeError:
                        split_ok = True
                        break
                    if left in haystack and right in haystack:
                        split_ok = True
                        break
                if not split_ok:
                    ok = False
                    break
            if ok:
                return True
        return not query.groups

    def _scan_one_thread(self, query, scope, board, dat_name,
                         title, board_path, date_from, date_to,
                         limit, is_cancelled,
                         unreadable=None) -> list[Hit]:
        """dat 1件を走査してヒットを返す（title=None は未取得）。

        バイト列の事前絞り込みで大半の dat は解析しない。
        時期判定はレス日付だけで行う。dat名＝作成時刻とみなして
        読む前に落とすと、改名・持ち込みログや dat名が作成
        時刻でない外部板で、索引方式（レス日付判定）と結果が
        食い違う。unreadable は読めなかった dat の記録用
        リスト（0件の理由表示。並列ワーカーから append する）。
        """
        try:
            raw = self._dat_path(board_path, dat_name).read_bytes()
        except OSError:
            if unreadable is not None:
                unreadable.append(dat_name)
            return []
        if not self._raw_might_match(query, raw, board, title):
            return []
        try:
            res_list = parse_dat(raw)
        except ValueError:
            if unreadable is not None:
                unreadable.append(dat_name)
            return []
        if title is None:
            title = res_list[0].title if res_list else ""
        hits: list[Hit] = []
        for res in res_list:
            if is_cancelled is not None and is_cancelled():
                break
            if not self._date_ok(dat_name, res.date_id,
                                 date_from, date_to):
                continue
            body = body_to_text(res.body)
            fields = self._fields(
                board, title, res.name, res.date_id, body, scope)
            if query.matches(fields):
                hits.append(self._make_hit(
                    board, dat_name, board_path, title,
                    res, body, query))
                if len(hits) >= limit:
                    break
        return hits

    def _scan_search(self, query, scope, boards, date_from,
                     date_to, limit, is_cancelled) -> list[Hit]:
        """索引で引けないクエリを dat 走査で答える。

        索引済みスレだけを対象にし（未索引は従来通り対象外）、
        バイト列の事前絞り込みで大半の dat は解析しない。
        キャンセルは dat ごと・レスごとに効く。
        """
        board_sql, board_params = self._board_filter(
            boards, "board", "board_path")
        hits: list[Hit] = []
        # 全スレを fetchall すると上限が小さくても19万件分の
        # 行を作ってしまう。カーソルを少しずつ読み、上限に
        # 達したら接続ごと閉じて走査を打ち切る
        with self._search_connection(is_cancelled) as db:
            cursor = db.execute(
                "SELECT board, dat_name, title, board_path "
                f"FROM threads WHERE 1 = 1{board_sql} ORDER BY id",
                board_params)
            for board, dat_name, title, board_path in \
                    self._iter_rows(cursor, is_cancelled):
                if len(hits) >= limit:
                    break
                if is_cancelled is not None and is_cancelled():
                    break
                hits += self._scan_one_thread(
                    query, scope, board or "", dat_name or "",
                    title or "", board_path or "", date_from,
                    date_to, limit - len(hits), is_cancelled)
            if len(hits) < limit and is_cancelled is not None \
                    and is_cancelled():
                return []
            return hits[:limit]

    def _scan_files_search(self, query, scope, boards, date_from,
                           date_to, limit,
                           is_cancelled) -> list[Hit]:
        """走査方式: 索引を使わず dat ファイルを直接走査する。

        索引を作らないので容量ゼロ・構築待ちなし。その分
        検索のたびに全datを読むため、並列（読み込み＋
        バイト列の事前絞り込み）と上限での打ち切りで
        待ちを抑える。結果の並びは板パス・dat名順で
        安定させる（並列でも順序が毎回変わらない）。
        板・時期・本文／タイトル範囲・演算子・正規表現・
        上限の絞り込みは索引方式と同じ判定を通す。
        """
        if boards is not None:
            if isinstance(boards, str):
                boards = {boards}
            board_keys = {str(b) for b in boards if str(b)}
            if not board_keys:
                return []
        else:
            board_keys = None
        if not self.log_root.is_dir():
            self._scan_stats_local.stats = (0, 0)
            return []
        entries = []
        for entry, board_path in self._iter_dat_files():
            if board_keys is not None \
                    and board_path not in board_keys:
                continue
            entries.append((board_path, entry.name[:-4]))
            if is_cancelled is not None and is_cancelled():
                return []
        entries.sort()
        unreadable: list = []
        self._scan_stats_local.stats = (len(entries), 0)
        hits: list[Hit] = []
        workers = max(1, min(8, (os.cpu_count() or 2)))
        batch_size = workers * 16

        def scan(entry):
            if is_cancelled is not None and is_cancelled():
                return []
            board_path, dat_name = entry
            board = board_path.rsplit("/", 1)[-1] \
                if board_path != "." else self.log_root.name
            return self._scan_one_thread(
                query, scope, board, dat_name, None, board_path,
                date_from, date_to, limit, is_cancelled,
                unreadable=unreadable)

        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for start in range(0, len(entries), batch_size):
                if len(hits) >= limit:
                    break
                if is_cancelled is not None and is_cancelled():
                    return []
                batch = entries[start:start + batch_size]
                # map は入力順に返すので並びが安定する。
                # 上限に達したら次の束は走査しない
                for found in pool.map(scan, batch):
                    hits += found
                    if len(hits) >= limit:
                        break
        self._scan_stats_local.stats = (
            len(entries), len(unreadable))
        if len(hits) < limit and is_cancelled is not None \
                and is_cancelled():
            return []
        return hits[:limit]

    def search(self, query: str, limit: int = 200,
               boards=None, scope: str = "all",
               is_cancelled=None, mode=None) -> list[Hit]:
        """部分文字列検索。空白区切りは AND。boards で対象板を絞る。"""
        terms = [t for t in query.split() if t]
        if not terms:
            return []
        parsed = Query(groups=[[Term(text=t) for t in terms]])
        return self._execute_query(
            parsed, scope, boards, None, None, limit,
            is_cancelled, mode=mode)

    def instant_search(self, query_text: str, regex_mode: bool = False,
                       case_sensitive: bool = False,
                       limit: int = DEFAULT_LOG_SEARCH_LIMIT,
                       date_from=None, date_to=None,
                       scope: str = "all", boards=None,
                       is_cancelled=None, mode=None) -> list[Hit]:
        """検索。演算子・フィールド指定・正規表現対応。

        3文字以上の肯定語は trigram 索引で候補を絞って dat で
        確かめ、3文字未満・正規表現・否定だけは dat 走査する。
        boards は対象板キーの集合（None=全板、空=対象なし）で、
        検索範囲・日付指定と併用できる。is_cancelled が
        True を返したら途中で打ち切って空を返す（入力が
        進んだ古い検索を最後まで走らせない）。
        """
        query = parse_query(query_text, regex_mode, case_sensitive)
        return self._execute_query(
            query, scope, boards, date_from, date_to, limit,
            is_cancelled, mode=mode)

    @staticmethod
    def _iter_rows(cursor, is_cancelled, batch_size=1000):
        """カーソルを少しずつ読み、キャンセルで打ち切る。

        全件 fetchall は数百万レスでメモリと時間を食う。
        入力が進んで古くなった検索はここで止める。
        """
        while True:
            if is_cancelled is not None and is_cancelled():
                return
            batch = cursor.fetchmany(max(1, batch_size))
            if not batch:
                return
            yield from batch

    def index_stats(self) -> tuple[int, int]:
        """索引済み dat 数とスレ数（0件の理由表示用）。"""
        if self.mode == MODE_SCAN or self.db is None:
            return 0, 0  # 走査方式では索引を開いていない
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

    def _scan_search_threads(self, query, boards):
        """走査方式のタイトル検索（datの1行目だけ読む）。"""
        if boards is not None:
            if isinstance(boards, str):
                boards = {boards}
            board_keys = {str(b) for b in boards if str(b)}
            if not board_keys:
                return []
        else:
            board_keys = None
        if not self.log_root.is_dir():
            return []
        rows = []
        entries = sorted(
            (board_path, entry.name[:-4])
            for entry, board_path in self._iter_dat_files()
            if board_keys is None or board_path in board_keys)
        for board_path, dat_name in entries:
            board = board_path.rsplit("/", 1)[-1] \
                if board_path != "." else self.log_root.name
            try:
                raw = self._dat_path(
                    board_path, dat_name).read_bytes()
            except OSError:
                continue
            # タイトルは実体参照をほどいた形、レス数は実際の
            # レス行数で数える（改行数＋1だと末尾改行なし・
            # 空datで索引方式とずれる）。索引方式の threads 表
            # も parse_dat 由来なので判定を揃える
            try:
                res_list = parse_dat(raw)
            except ValueError:
                continue
            title = res_list[0].title if res_list else ""
            res_count = len(res_list)
            if query.matches({"title": title, "board": board}):
                rows.append((board, dat_name, title, res_count))
        return rows

    def search_threads(self, query_text: str,
                       boards=None,
                       mode=None) -> list[tuple[str, str, str, int]]:
        """スレッドタイトルの即時検索（board, dat_name, title, res_count）。

        boards で対象板を絞れる（instant_search と同じキー）。
        """
        query = parse_query(query_text)
        if sanitize_log_search_mode(
                mode if mode is not None else self.mode) \
                == MODE_SCAN:
            return self._scan_search_threads(query, boards)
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
