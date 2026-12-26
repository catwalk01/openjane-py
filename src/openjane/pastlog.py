"""過去ログ（dat落ちしたローカルdat）の一覧表示。

現行スレ一覧への混在表示と、過去ログだけの板タブの両方で
使う。過去ログタブは実板と同じURLでは板タブの同一性
（open_boards をURLで引く既存経路）と衝突するので、
URL末尾にフラグメントを付けた仮想板として持つ。スレ自体の
board_url は実板URLのままなので、開く・ログ削除・既読等の
既存経路はそのまま効く。仮想板URLを投稿・板情報等の
実板として使う経路では real_board_url() で戻すこと。
"""

from __future__ import annotations

import os
import time
from dataclasses import replace
from pathlib import Path

from .dat import decode, parse_dat_line, parse_subject
from .model import Board, Thread

PAST_LOG_CATEGORY = "過去ログ"
PAST_LOG_FRAGMENT = "#past-log"


def past_log_off_hint(log_dir_path, show_past) -> str:
    """既存Janeのログフォルダを指定したのに過去ログ表示が
    オフのときの案内。指定しただけでは一覧に出ない（既定
    オフ）ことに気づけるよう、理由とオンにする場所を出す。
    既定フォルダのまま／表示オンでは空（案内しない）。"""
    if show_past or not str(log_dir_path or "").strip():
        return ""
    return ("過去ログは表示オフです"
            "（スレ覧→「スレ一覧に過去ログも表示する」でオン）")


def is_past_board(board) -> bool:
    return board is not None and \
        getattr(board, "category", "") == PAST_LOG_CATEGORY and \
        str(getattr(board, "url", "")).endswith(PAST_LOG_FRAGMENT)


def real_board_url(url: str) -> str:
    url = str(url or "")
    if url.endswith(PAST_LOG_FRAGMENT):
        return url[:-len(PAST_LOG_FRAGMENT)]
    return url


def past_board_url(real_url: str) -> str:
    return real_board_url(real_url) + PAST_LOG_FRAGMENT


def make_past_board(board: Board) -> Board:
    name = board.name or real_board_url(board.url).rstrip(
        "/").rsplit("/", 1)[-1]
    if not name.endswith("（過去ログ）"):
        name = f"{name}（過去ログ）"
    return Board(name=name, url=past_board_url(board.url),
                 category=PAST_LOG_CATEGORY)


_IDX_HEAD_BYTES = 65536
_DAT_FIRST_LINE_BYTES = 1024 * 1024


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


def scan_past_threads(folder, board_url: str,
                      current_keys=(), progress=None) -> list[Thread]:
    """板フォルダのローカルdatから過去ログスレを作る。

    current_keys（現行subjectにあるキー）は除く。スレタイ・
    レス数は .idx の先頭3行だけから取り、idxが無い／壊れて
    いるときは dat の先頭行からスレタイだけ取る。dat本文は
    一切読まない（レス数を数えるために全datを読みに行くと
    10GB級で数十秒〜分単位かかり、一覧へ反映されない）。
    idxでレス数が分からないスレはレス数0（空欄表示）で出す。
    新しいスレ（キー降順）から並べる。
    """
    folder = Path(folder)
    current = {str(k) for k in current_keys or ()}
    dats: list[tuple[str, int]] = []
    idx_keys: set[str] = set()
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name
                if name.endswith(".dat"):
                    key = name[:-4]
                    if not key.isdigit() or key in current:
                        continue
                    try:
                        # 123.dat という名のフォルダ等を
                        # スレとして出さない
                        if not entry.is_file():
                            continue
                        size = entry.stat().st_size
                    except OSError:
                        continue
                    if size > 0:
                        dats.append((key, size))
                elif name.endswith(".idx"):
                    try:
                        if entry.is_file():
                            idx_keys.add(name[:-4])
                    except OSError:
                        continue
    except FileNotFoundError:
        return []
    # 権限エラー等は「過去ログはありません」に化けさせず
    # 呼び出し側の失敗表示（理由付き）へ回す
    threads: list[Thread] = []
    for done, (key, _size) in enumerate(dats, 1):
        title, count = ("", 0)
        if key in idx_keys:
            title, count = _idx_title_count(folder / f"{key}.idx")
        if not count:
            # idxが無い／壊れている（レス数が読めない）ときは
            # dat 先頭行のスレタイを正とする（本文は読まない）
            title = _dat_title(folder / f"{key}.dat") or title
        threads.append(Thread(
            board_url=board_url, dat_name=key,
            title=title or key, res_count=count,
            dat_dropped=True, past_log=True))
        if progress is not None and done % 2000 == 0:
            progress(done)
    threads.sort(key=lambda t: (int(t.dat_name), t.dat_name),
                 reverse=True)
    return threads


def rebuild_board_index(folder, board_url: str = "",
                        progress=None, is_cancelled=None) -> dict:
    """ボードを再構成: 板フォルダの dat から idx を作り直す。

    Jane の「ボードを再構成／インデックスを再構築」に相当。
    dat があるのに idx が無い／壊れているスレを、dat 先頭行
    のスレタイ（と読める範囲の既存 idx）から idx を生成して
    一覧に出せるようにする。dat 本文は一切読まない（先頭行
    だけ。レス数は既存 idx で読める分だけ引き継ぎ、分から
    ない分は 0＝空欄）。正常な idx は触らない。孤立した
    idx（dat 無し）は消さない。progress(done, total)、
    is_cancelled() で途中停止でき、済んだ分は有効なまま残る。
    """
    folder = Path(folder)
    keys: list[str] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name
                if not name.endswith(".dat"):
                    continue
                key = name[:-4]
                if not key.isdigit():
                    continue
                try:
                    if entry.is_file() \
                            and entry.stat().st_size > 0:
                        keys.append(key)
                except OSError:
                    continue
    except FileNotFoundError:
        return {"total": 0, "created": 0, "repaired": 0,
                "kept": 0, "skipped": 0, "cancelled": False,
                "error": "", "folder": str(folder)}
    # 権限エラー等は「datがありません」に化けさせず、
    # 呼び出し側の失敗表示（理由付き）へ回す
    keys.sort(key=lambda k: (int(k), k), reverse=True)
    result = {"total": len(keys), "created": 0, "repaired": 0,
              "kept": 0, "skipped": 0, "cancelled": False,
              "error": "", "folder": str(folder)}
    now = int(time.time())
    for done, key in enumerate(keys, 1):
        if is_cancelled is not None and is_cancelled():
            result["cancelled"] = True
            break
        idx_path = folder / f"{key}.idx"
        existed = idx_path.is_file()
        title, count = _idx_title_count(idx_path) if existed \
            else ("", 0)
        dat_title = _dat_title(folder / f"{key}.dat")
        # スレタイがdat先頭行と一致するidxは正常（レス数0は
        # 「分からない」として再生成しない。毎回書き直すと
        # 数万datで無駄になる）
        if existed and title and (not dat_title
                                  or title == dat_title):
            result["kept"] += 1
        else:
            title = dat_title or title
            if not title:
                result["skipped"] += 1
                if not result["error"]:
                    result["error"] = (
                        f"{key}.dat の先頭行からスレタイを"
                        "読めませんでした")
            else:
                last_modified = ""
                if existed:
                    try:
                        with idx_path.open("rb") as fh:
                            raw = fh.read(_IDX_HEAD_BYTES)
                        lines = raw.decode(
                            "cp932", errors="replace").splitlines()
                        if len(lines) > 1:
                            last_modified = lines[1].strip()
                    except OSError:
                        pass
                lines = [title, last_modified, str(count), "0", "",
                         str(board_url or "").rstrip("/"),
                         "0", "0", "", "", str(now), str(now), "0"]
                # 既存Janeフォルダ側の同名ファイルや並行実行と
                # 衝突しない一時名にする（datは触らずidxだけ）
                tmp = folder / (
                    f"{key}.idx.tmp-{os.getpid()}-"
                    f"{time.time_ns()}")
                try:
                    tmp.write_bytes(("\r\n".join(lines) + "\r\n")
                                    .encode("cp932",
                                            errors="replace"))
                    os.replace(tmp, idx_path)
                except OSError as e:
                    result["skipped"] += 1
                    if not result["error"]:
                        result["error"] = (
                            f"{key}.idx を書けませんでした: {e}")
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                else:
                    result["repaired" if existed
                           else "created"] += 1
        if progress is not None and (done % 200 == 0
                                     or done == len(keys)):
            progress(done, len(keys))
    return result


def folder_signature(folder) -> tuple:
    """dat/idx の名前・大きさ・更新時刻の指紋（キャッシュ用）。

    1回の scandir で集める（glob 2回＋stat連打だと、ファイル
    数の多い板フォルダで走査そのものより重くなる）。
    """
    items = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name
                if not (name.endswith(".dat")
                        or name.endswith(".idx")):
                    continue
                if not name[:-4].isdigit():
                    continue
                try:
                    if not entry.is_file():
                        continue
                    stat = entry.stat()
                except OSError:
                    continue
                items.append((name, stat.st_size, stat.st_mtime_ns))
    except OSError:
        return ()
    items.sort()
    return tuple(items)


class PastLogOpsMixin:
    """過去ログ表示の切替と過去ログタブ（MainWindowミックスイン）。"""

    # 過去ログ走査は板フォルダの全dat/idxを stat・読みする。
    # 10GB級ログでは起動時（選択中板の表示）に同期実行すると
    # 数秒固まるため、キャッシュがあれば即返し、走査は
    # バックグラウンドで行って完了時に一覧へ足す。
    _PAST_SCAN_FRESH_SECONDS = 30.0

    def _past_cache(self) -> dict:
        cache = getattr(self, "_past_log_cache", None)
        if not isinstance(cache, dict):
            cache = self._past_log_cache = {}
        return cache

    def _filter_past(self, scanned, current_keys,
                     board_url: str = "") -> list[Thread]:
        current = {str(k) for k in current_keys or ()}
        # キャッシュはフォルダ単位。同名板・移転前後等で
        # 同じフォルダを別URLの板が共有しても、行の宛先は
        # 今表示する板のURLへ付け替える（開く・削除が
        # 別板へ向かないように）
        return [replace(t, board_url=board_url or t.board_url)
                for t in scanned
                if t.dat_name not in current
                and not self.ng_filter.is_ng_thread(t.title)]

    def _invalidate_past_cache(self, board_url: str = "") -> None:
        """ログ削除等で過去ログキャッシュを捨てる。

        走査中の結果も世代を進めて捨てる（消えたdatが
        完了コールバックで復活しないように）。
        """
        cache = self._past_cache()
        if not board_url:
            cache.clear()
            gens = getattr(self, "_past_scan_generations", None)
            if isinstance(gens, dict):
                for key in list(gens):
                    gens[key] += 1
            return
        folder = str(self.board_log(
            real_board_url(board_url)).folder)
        cache.pop(folder, None)
        gens = getattr(self, "_past_scan_generations", None)
        if isinstance(gens, dict) and folder in gens:
            gens[folder] += 1

    def _request_past_threads(self, board: Board, current_keys=(),
                              on_ready=None):
        """過去ログを返す。キャッシュが無ければ None を返し、
        バックグラウンド走査の完了時に on_ready(threads) を
        GUIスレッドで呼ぶ。古いキャッシュがあればそれを即
        返しつつ裏で更新し、完了時にも on_ready を呼ぶ。
        """
        real_url = real_board_url(board.url)
        folder = self.board_log(real_url).folder
        key = str(folder)
        cache = self._past_cache()
        entry = cache.get(key)
        immediate = None
        if entry is not None:
            immediate = self._filter_past(
                entry["threads"], current_keys, real_url)
            if time.monotonic() - entry["at"] \
                    < self._PAST_SCAN_FRESH_SECONDS:
                return immediate
        scanning = getattr(self, "_past_scanning", None)
        if not isinstance(scanning, dict):
            scanning = self._past_scanning = {}
        callbacks = scanning.get(key)
        if callbacks is not None:
            if on_ready is not None:
                callbacks.append(
                    (current_keys, on_ready, real_url))
            return immediate
        callbacks = scanning[key] = (
            [(current_keys, on_ready, real_url)]
            if on_ready else [])
        gens = getattr(self, "_past_scan_generations", None)
        if not isinstance(gens, dict):
            gens = self._past_scan_generations = {}
        generation = gens.get(key, 0)

        def work(progress, _is_cancelled):
            signature = folder_signature(folder)
            cached = cache.get(key)
            if cached is not None \
                    and cached["signature"] == signature:
                return signature, cached["threads"]
            return signature, scan_past_threads(
                folder, real_url, progress=progress)

        def done(result):
            scanning.pop(key, None)
            if gens.get(key, 0) != generation:
                return  # 削除等で無効化済み。古い結果は捨てる
            signature, scanned = result
            cache[key] = {"signature": signature,
                          "threads": scanned,
                          "at": time.monotonic()}
            while len(cache) > 8:
                cache.pop(next(iter(cache)))
            for keys, callback, url in callbacks:
                callback(self._filter_past(scanned, keys, url))

        def failed(message):
            scanning.pop(key, None)
            self.statusBar().showMessage(
                f"{board.name}: 過去ログを読み込めませんでした"
                f": {message}（確認先: {folder}）")

        def on_progress(count):
            # 走査が長引いても「読み込み中」のまま無言に
            # ならないよう件数を出す（現在板のときだけ）
            current = getattr(self, "current_board", None)
            if current is not None and \
                    real_board_url(current.url) == real_url:
                self.statusBar().showMessage(
                    f"{board.name}: 過去ログを読み込み中… "
                    f"{count} 件")

        from .asyncutil import run_async_cancellable
        run_async_cancellable(self, work, done, on_error=failed,
                              on_progress=on_progress)
        return immediate

    def _past_threads_for(self, board: Board,
                          current_keys=()) -> list[Thread]:
        """同期版（キャッシュのみ。無ければ空）。

        走査は _request_past_threads が裏で行うので、ここでは
        GUIスレッドでフォルダを走査しない。
        """
        result = self._request_past_threads(board, current_keys)
        return result if result is not None else []

    def _current_subject_keys(self, board: Board) -> set[str]:
        raw_cache = getattr(self, "_subject_raw_cache", None) or {}
        raw = raw_cache.get(real_board_url(board.url))
        if not raw:
            raw = self.board_log(
                real_board_url(board.url)).load_subject()
        return {e.dat_name for e in parse_subject(raw)} if raw \
            else set()

    def _past_log_off_hint(self) -> str:
        """表示オフ案内（カスタムログ指定時のみ、毎回返す）。

        セッション中1回だけだと、案内が他のステータス表示に
        上書きされた後は理由が一切出ず「読み込まない」に
        見えるため、板を開くたびの最終メッセージへ添える。
        """
        return past_log_off_hint(
            getattr(self.settings, "log_dir_path", ""),
            getattr(self.settings,
                    "show_past_logs_in_list", False))

    def _past_scan_pending(self, board) -> bool:
        scanning = getattr(self, "_past_scanning", None)
        if not isinstance(scanning, dict) or board is None:
            return False
        folder = str(self.board_log(
            real_board_url(board.url)).folder)
        return folder in scanning

    def _past_status_note(self, board=None) -> str:
        """最終ステータスへ添える過去ログの状態・理由。

        走査中表示は板取得・subject取得完了のメッセージに
        上書きされやすく、無表示だと未発火に見える。最終
        メッセージ側で必ず添えるための材料。
        """
        if board is None:
            board = getattr(self, "current_board", None)
        if not getattr(self.settings,
                       "show_past_logs_in_list", False):
            return self._past_log_off_hint()
        if board is not None and not is_past_board(board) \
                and self._past_scan_pending(board):
            return f"{board.name}: 過去ログを読み込み中…"
        return ""

    def _append_past_note(self, message: str) -> str:
        """最終メッセージへ過去ログの状態・理由を添える。"""
        note = self._past_status_note()
        if note and note not in message:
            return f"{message}／{note}"
        return message

    def _ensure_past_logs(self, board) -> str:
        """過去ログ走査を確実に発火させ、状態の理由を返す。

        subject が304・取得失敗で _show_subject が呼ばれない
        経路でも走査が走るようにする。表示中のリストが
        その板でないときは上書きせず、その理由を返す。
        """
        if board is None or is_past_board(board):
            return ""
        if not getattr(self.settings,
                       "show_past_logs_in_list", False):
            return self._past_log_off_hint()
        current = getattr(self, "current_board", None)
        if current is None or current.url != board.url:
            return ""
        source = getattr(self, "_thread_list_source", None)
        if source is not None and source != board.url:
            return ("過去ログは板タブの一覧で表示します"
                    "（現在は別のリストを表示中）")
        raw_cache = getattr(self, "_subject_raw_cache", None) or {}
        raw = raw_cache.get(board.url)
        if raw is None:
            raw = self.board_log(board.url).load_subject()
        # 現行一覧（無ければ空）と一緒に過去ログを足す。
        # subject キャッシュが無くても走査は発火する
        self._show_subject(board, raw or b"", display=True)
        return self._past_status_note(board)

    def set_show_past_logs(self, on: bool) -> None:
        """スレ一覧に過去ログも表示する切替（即反映・保存）。"""
        self.settings.show_past_logs_in_list = bool(on)
        action = getattr(self, "past_logs_action", None)
        if action is not None:
            action.setChecked(
                self.settings.show_past_logs_in_list)
        try:
            self.settings.save(self.config_dir / "config.json")
            error = ""
        except OSError as e:
            error = f"（設定を保存できませんでした: {e}）"
        # オンにしたときは現在板の一覧を明示的に出し直して
        # 走査を発火させる。お気に入り・ログ一覧表示中だと
        # _refresh_thread_list_for_ng は何もせず、板タブを
        # 押しても同一板では再読込されず未発火のままになる
        note = ""
        current = getattr(self, "current_board", None)
        if self.settings.show_past_logs_in_list \
                and current is not None \
                and not is_past_board(current):
            raw_cache = getattr(
                self, "_subject_raw_cache", None) or {}
            raw = raw_cache.get(current.url)
            if raw is None:
                raw = self.board_log(current.url).load_subject()
            if raw:
                self._show_subject(current, raw, display=True)
                note = self._past_status_note(current)
            else:
                # subject 未取得でも板を開き直して走査を発火
                self.load_board(current)
                note = self._past_status_note(current)
        else:
            refresh = getattr(
                self, "_refresh_thread_list_for_ng", None)
            if refresh is not None:
                refresh()
        self.statusBar().showMessage(
            ("スレ一覧に過去ログも表示します"
             if self.settings.show_past_logs_in_list else
             "スレ一覧の過去ログ表示を解除しました")
            + (f"／{note}" if note else "") + error)

    def _past_turned_on_from_settings(self) -> None:
        """設定画面でオフ→オンにした直後の走査発火。

        設定反映だけでは、お気に入り等の別リスト表示中に
        走査が走らず同一板タブを押しても再読込されない。
        メニュー切替と同じ set_show_past_logs 経路へ寄せる。
        """
        if getattr(self.settings, "_past_turned_on", False):
            self.settings._past_turned_on = False
            if self.settings.show_past_logs_in_list is True:
                self.set_show_past_logs(True)

    def _past_log_off_hint_once(self) -> str:
        """表示オフ案内をセッション中1回だけ返す。"""
        if getattr(self, "_past_log_off_hint_shown", False):
            return ""
        hint = past_log_off_hint(
            getattr(self.settings, "log_dir_path", ""),
            getattr(self.settings,
                    "show_past_logs_in_list", False))
        if hint:
            self._past_log_off_hint_shown = True
        return hint

    def _log_dir_note(self, previous: str) -> str:
        """設定でログフォルダを変えたときの案内。

        指定しただけでは今のセッションに反映されず（再起動後）、
        過去ログ表示も既定オフ。両方に気づけるよう出す。
        """
        current = getattr(self.settings, "log_dir_path", "")
        if current == previous:
            return ""
        note = "ログフォルダの変更は再起動後に反映されます"
        hint = past_log_off_hint(
            current,
            getattr(self.settings,
                    "show_past_logs_in_list", False))
        return f"{note}。{hint}" if hint else note

    def toggle_past_logs_action(self) -> None:
        self.set_show_past_logs(
            not getattr(self.settings,
                        "show_past_logs_in_list", False))

    def _real_board_for_past(self, board=None,
                             board_url: str = ""):
        """過去ログタブの元になる実板を解決する。無ければ None。"""
        if board is not None and is_past_board(board):
            board_url = real_board_url(board.url)
            board = None
        if board is not None:
            if getattr(board, "category", "") == "外部コマンド":
                return None
            return self._resolve_board(board)
        url = real_board_url(board_url)
        if not url:
            current = getattr(self, "current_board", None)
            if current is None:
                return None
            if is_past_board(current):
                url = real_board_url(current.url)
            elif getattr(current, "category", "") == "外部コマンド":
                return None
            else:
                return self._resolve_board(current)
        known = self.board_registry.get(url)
        if known is not None:
            return known
        for open_board in getattr(self, "open_boards", []):
            if open_board.url == url:
                return open_board
        # 外部板等、カテゴリ・正式名は既知の板へ寄せる
        # （ログフォルダがずれないように）
        return self._resolve_board(Board(
            name=url.rstrip("/").rsplit("/", 1)[-1], url=url))

    def open_past_log_list_new_tab(self, board=None,
                                   board_url: str = "") -> None:
        """過去ログ一覧を新しい板タブで開く（既にあればそこへ）。"""
        real = self._real_board_for_past(board, board_url)
        if real is None:
            self.statusBar().showMessage(
                "過去ログ一覧を開く板がありません"
                "（先に板を開いてください）")
            return
        virtual = make_past_board(real)
        self.show_pane_right_side("list")
        self._show_past_log_list(virtual)

    def rebuild_board_action(self, board=None,
                             board_url: str = "") -> None:
        """ボードを再構成（板フォルダの dat から idx を作り直す）。

        数GB・数万datでも固まらないようワーカー実行で進捗
        ダイアログ＋キャンセル付き。完了後は過去ログ表示を
        オンにしてその板の一覧を出し直し、再構成した過去
        ログがスレ一覧に並ぶようにする。
        """
        real = self._real_board_for_past(board, board_url)
        if real is None:
            self.statusBar().showMessage(
                "ボードを再構成する板がありません"
                "（先に板を開いてください）")
            return
        running = getattr(self, "_board_rebuilding", None)
        if not isinstance(running, set):
            running = self._board_rebuilding = set()
        if real.url in running:
            self.statusBar().showMessage(
                f"{real.name}: ボードを再構成中です")
            return
        # フォルダ解決の覚えを捨てて実配置を探し直す
        # （subject.txt だけの場所に固定されていた場合の回復）
        folder_cache = getattr(self, "_board_folder_cache", None)
        if isinstance(folder_cache, dict):
            for cache_key in [k for k in folder_cache
                              if len(k) > 1 and k[1] == real.url]:
                folder_cache.pop(cache_key, None)
        folder = self.board_log(real.url).folder
        if not folder.is_dir():
            self.statusBar().showMessage(
                f"{real.name}: ログフォルダがありません"
                f"（確認先: {folder}）")
            return
        # 同名板・移転前後等で同じフォルダを共有する別URLの
        # 再構成と並行させない（idxの書き合い防止）
        if str(folder) in running:
            self.statusBar().showMessage(
                f"{real.name}: ボードを再構成中です")
            return
        running.add(real.url)
        running.add(str(folder))
        # 完了時に表示を奪ってよいかは開始時点の現在板で決める。
        # 再構成中に別板へ移っていたら、そちらを上書きしない
        start_current = getattr(self, "current_board", None)
        start_current_url = start_current.url \
            if start_current is not None else ""
        from PySide6.QtWidgets import QProgressDialog
        dialog = QProgressDialog(
            f"{real.name}: ボードを再構成中…", "キャンセル",
            0, 0, self)
        dialog.setWindowTitle("ボードを再構成")
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.show()
        self.statusBar().showMessage(
            f"{real.name}: ボードを再構成中…（{folder}）")

        def work(progress, is_cancelled):
            return rebuild_board_index(
                folder, real.url,
                progress=lambda done, total: progress(
                    (done, total)),
                is_cancelled=is_cancelled)

        def on_progress(value):
            done, total = value
            dialog.setMaximum(total)
            dialog.setValue(done)
            dialog.setLabelText(
                f"{real.name}: ボードを再構成中… "
                f"{done} / {total} 件")

        def finish(result):
            running.discard(real.url)
            running.discard(str(folder))
            dialog.close()
            # 作り直した idx で過去ログを読み直す
            self._invalidate_past_cache(real.url)
            summary = (
                f"{real.name}: ボードを再構成しました"
                f"（dat {result['total']} 件・"
                f"idx新規 {result['created']}・"
                f"修復 {result['repaired']}・"
                f"そのまま {result['kept']}"
                + (f"・読めず {result['skipped']}"
                   if result["skipped"] else "")
                + "）")
            if result.get("error"):
                summary += f"／{result['error']}" \
                    f"（確認先: {folder}）"
            if result["cancelled"]:
                # キャンセル時は表示切替・表示オン化まで
                # 進めない（済んだ分のidxだけ有効）
                self.statusBar().showMessage(
                    f"{real.name}: ボードの再構成を"
                    "キャンセルしました（済んだ分は有効です）"
                    + (f"／{result['error']}"
                       if result.get("error") else ""))
                return
            if not result["total"]:
                self.statusBar().showMessage(
                    f"{real.name}: 再構成するdatがありません"
                    f"（確認先: {folder}）")
                return
            # 再構成中に別板へ移っていたら表示を奪わない。
            # 結果だけ知らせ、次にその板を開いたとき出る
            current = getattr(self, "current_board", None)
            current_url = current.url \
                if current is not None else ""
            if current_url != start_current_url \
                    and real_board_url(current_url) != real.url:
                self.statusBar().showMessage(
                    f"{summary}／次に{real.name}を開いたとき"
                    "過去ログを読み込みます")
                return
            # 再構成した過去ログが一覧に出るよう表示を
            # オンにして、その板の一覧を出し直す
            if current is not None and is_past_board(current) \
                    and real_board_url(current.url) == real.url:
                self._show_past_log_list(current)
            else:
                if current is None or \
                        real_board_url(current.url) != real.url:
                    self.load_board(real)
                if not getattr(self.settings,
                               "show_past_logs_in_list", False):
                    self.set_show_past_logs(True)
                else:
                    self._ensure_past_logs(real)
            self.statusBar().showMessage(
                f"{summary}／過去ログを読み込み中…")

        def failed(message):
            running.discard(real.url)
            running.discard(str(folder))
            dialog.close()
            self.statusBar().showMessage(
                f"{real.name}: ボードを再構成できませんでした"
                f": {message}（確認先: {folder}）")

        from .asyncutil import run_async_cancellable
        cancel_event = run_async_cancellable(
            self, work, finish, on_error=failed,
            on_progress=on_progress)
        dialog.canceled.connect(cancel_event.set)

    def _show_past_log_list(self, virtual: Board,
                            announce: bool = True) -> None:
        """過去ログだけの一覧を板タブとして表示する。"""
        from PySide6.QtWidgets import QWidget

        real_url = real_board_url(virtual.url)
        real = self._real_board_for_past(board_url=real_url)
        if real is not None:
            virtual = make_past_board(real)
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        self.current_board = virtual
        self.url_edit.setText(real_url)
        self.setWindowTitle(f"OpenJane-Py [{virtual.name}]")
        urls = [b.url for b in self.open_boards]
        if virtual.url in urls:
            index = urls.index(virtual.url)
            self.open_boards[index] = virtual
            self.board_tabs.setTabText(index, virtual.name)
            self.board_tabs.setTabToolTip(
                index, f"{virtual.name}\n{real_url}")
            self.board_tabs.setCurrentIndex(index)
        else:
            self.open_boards.append(virtual)
            index = self.board_tabs.addTab(QWidget(), virtual.name)
            self.board_tabs.setTabToolTip(
                index, f"{virtual.name}\n{real_url}")
            self.board_tabs.setCurrentIndex(index)
        current_keys = self._current_subject_keys(virtual)
        # 新着1件開く・板タブ色の材料に過去ログを混ぜない
        self.board_threads = []
        same = getattr(self, "_thread_list_source", None) \
            == virtual.url

        def show(threads, announce=announce):
            # 走査中に別の板へ移っていたら上書きしない
            current = getattr(self, "current_board", None)
            if current is None or current.url != virtual.url:
                return
            self._fill_thread_table(
                threads, preserve_scroll=same, source=virtual.url)
            self.refresh_tab_colors()
            if not announce:
                return
            if threads:
                note = "" if current_keys else \
                    "（現行一覧が未取得のためローカルログ全部）"
                self.statusBar().showMessage(
                    f"{virtual.name}: 過去ログ {len(threads)} 件{note}")
            else:
                folder = self.board_log(real_url).folder
                self.statusBar().showMessage(
                    f"{virtual.name}: 過去ログはありません"
                    "（dat落ちしたローカルdatが無いか、"
                    f"現行スレだけです。確認先: {folder}）")

        threads = self._request_past_threads(
            virtual, current_keys, on_ready=show)
        if threads is None:
            # 空白のまま固まって見えないよう理由を出す
            self._fill_thread_table(
                [], preserve_scroll=same, source=virtual.url)
            self.refresh_tab_colors()
            if announce:
                self.statusBar().showMessage(
                    f"{virtual.name}: 過去ログを読み込み中…")
        else:
            show(threads)

    def open_log_list(self) -> None:
        """ログ一覧を開く（保存済み dat の一覧）。

        全dat走査は10GB級ログで数秒かかるため裏で行い、
        完了時に一覧へ出す（走査中に別のリストへ移って
        いたら上書きしない）。
        """
        self.show_pane_right_side("list")
        self._fill_thread_table([], preserve_scroll=False, source="")
        self.statusBar().showMessage("ログ一覧を読み込み中…")
        from .paths import is_non_log_path
        log_dir, config_dir = self.log_dir, self.config_dir
        generation = getattr(self, "_log_list_generation", 0) + 1
        self._log_list_generation = generation

        def work(progress, _is_cancelled):
            import os
            threads: list[Thread] = []
            for dirpath, _dirs, files in os.walk(log_dir):
                for name in files:
                    if not name.lower().endswith(".dat"):
                        continue
                    dat_file = Path(dirpath) / name
                    if is_non_log_path(dat_file, log_dir, config_dir):
                        continue
                    threads.append(Thread(
                        board_url="", dat_name=dat_file.stem,
                        title=str(dat_file.relative_to(log_dir))))
                    if len(threads) % 5000 == 0:
                        progress(len(threads))
            threads.sort(key=lambda t: t.title)
            return threads

        def done(threads):
            if getattr(self, "_log_list_generation", 0) != generation \
                    or getattr(self, "_thread_list_source",
                               None) != "":
                return
            self._fill_thread_table(threads, preserve_scroll=False,
                                    source="")
            if threads:
                self.statusBar().showMessage(
                    f"ログ {len(threads)} 件")
            else:
                self.statusBar().showMessage(
                    "ログはありません"
                    f"（確認先: {log_dir}）")

        def on_progress(count):
            if getattr(self, "_log_list_generation", 0) == generation \
                    and getattr(self, "_thread_list_source",
                                None) == "":
                self.statusBar().showMessage(
                    f"ログ一覧を読み込み中… {count} 件")

        from .asyncutil import run_async_cancellable
        run_async_cancellable(self, work, done,
                              on_progress=on_progress)

    def _refresh_past_logs_after_delete(
            self, board_url: str) -> None:
        """ログ削除後に表示中の一覧から消えた過去ログを外す。"""
        self._invalidate_past_cache(board_url)
        source = getattr(self, "_thread_list_source", None)
        if source == past_board_url(board_url):
            current = getattr(self, "current_board", None)
            if current is not None and is_past_board(current):
                self._show_past_log_list(current, announce=False)
            return
        if source == board_url and getattr(
                self.settings, "show_past_logs_in_list", False):
            refresh = getattr(
                self, "_refresh_thread_list_for_ng", None)
            if refresh is not None:
                refresh()
