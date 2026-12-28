"""前スレをたどる過去ログのバックグラウンド取得。

タブを開かず、>>1〜>>N（設定）の前スレリンクを1本ずつ
たどって dat を保存する。サーバー負荷を避けるため同時取得は
1件だけ、取得間隔（設定秒）を空ける。既にログがある分は
取得せず >>1 だけ読んで次へ進む。1回でたどるスレッド数の
上限（設定）は新規取得・既存分を合わせて数える。
スレを開いただけでは始めず、右クリック等で自分で選んだ
ときだけ開始する。既読・履歴は付けない。
"""

from __future__ import annotations

import time
from types import SimpleNamespace

from PySide6.QtCore import QTimer

from .asyncutil import _fail_reason, run_async
from .dat import decode, parse_dat_line, split_incomplete_dat_tail
from .logdeleteconfirm import thread_identity, thread_key_in
from .model import Thread
from .net import fetch
from .pastfetch import (
    extract_previous_thread, past_fetch_limit_reached,
    sanitize_past_fetch_interval, sanitize_past_fetch_max,
    sanitize_past_fetch_search_res)

# 既存ログだけをたどる分は、GUIを塞がないよう小分けにする
_LOCAL_BATCH = 5


class PastFetchOpsMixin:
    # --- 入口 ---------------------------------------------------

    def past_fetch_action(self) -> None:
        """表示中／選択中スレから、明示選択でだけ開始する。"""
        target = None
        finder = getattr(self, "_next_thread_target", None)
        if callable(finder):
            target = finder()
        if target is None:
            target = getattr(self, "current_thread", None)
        self.start_past_fetch(target, manual=True)

    def past_fetch_stop_action(self) -> None:
        self.stop_past_fetch("停止しました")

    def _past_fetch_head_res(self, res_list):
        """前スレリンク探索に要る冒頭だけを保持する。

        1000レス全文をコピー／保持すると、取得のたびに
        GUIスレッドで無駄な仕事になる。
        """
        limit = sanitize_past_fetch_search_res(getattr(
            self.settings, "past_thread_search_res", 5))
        return list(res_list or [])[:limit]

    def start_past_fetch(self, thread, manual: bool = True) -> bool:
        if not manual:
            # スレを開いただけで始まる自動取得は廃止。
            # 右クリック等の明示選択（manual=True）だけが入口
            return False
        if thread is None or not getattr(thread, "board_url", "") \
                or not getattr(thread, "dat_name", ""):
            if manual:
                self.statusBar().showMessage(
                    "過去ログを取得するスレがありません")
            return False
        if thread.board_url.startswith("local://"):
            if manual:
                self.statusBar().showMessage(
                    "ログ検索結果からは過去ログを取得できません"
                    "（元の板から開き直してください）")
            return False
        # 明示的に過去ログを集める以上、一覧に出る形にする。
        # 表示オフのままだと取得できても一覧に反映されず、
        # 手動更新でも理由が見えないことがあった
        if not getattr(self.settings,
                       "show_past_logs_in_list", False):
            turn_on = getattr(self, "set_show_past_logs", None)
            if callable(turn_on):
                turn_on(True)
        start = Thread(
            board_url=thread.board_url
            if thread.board_url.endswith("/")
            else thread.board_url + "/",
            dat_name=str(thread.dat_name).removesuffix(".dat"),
            title=thread.title or "")
        # 開いているタブの取得済み本文があればそれを使う
        opened = self._past_fetch_open_thread(start)
        if opened is not None and opened.res_list:
            start.title = opened.title or start.title
            start.res_list = self._past_fetch_head_res(opened.res_list)
        elif getattr(thread, "res_list", None):
            start.res_list = self._past_fetch_head_res(thread.res_list)
        state = getattr(self, "_past_fetch_state", None)
        if state is not None:
            queue = state["queue"]
            identity = thread_identity(start.board_url,
                                       start.dat_name)
            if identity != state["start_identity"] and all(
                    thread_identity(t.board_url, t.dat_name)
                    != identity for t, _m in queue):
                queue.append((start, manual))
                if manual:
                    self.statusBar().showMessage(
                        "過去ログ取得中です。終わったら"
                        f"「{start.title or start.dat_name}」"
                        "から続けます")
            elif manual:
                self.statusBar().showMessage(
                    "そのスレの過去ログを既に取得中です")
            return True
        self._past_fetch_begin(start, manual)
        return True

    def _past_fetch_begin(self, start, manual: bool) -> None:
        self._past_fetch_generation = getattr(
            self, "_past_fetch_generation", 0) + 1
        state = {
            "generation": self._past_fetch_generation,
            "manual": manual,
            "start": start,
            "start_identity": thread_identity(
                start.board_url, start.dat_name),
            "current": start,
            "current_res": list(start.res_list),
            "visited": {thread_identity(
                start.board_url, start.dat_name)},
            "fetched": 0,
            "existing": 0,
            "queue": [],
            "timer": None,
            "inflight": False,
            "last_fetch_at": 0.0,
            "epoch": getattr(self, "_log_clean_epoch", 0),
            "waiting_title": "",
            "board_urls": {start.board_url},
            "last_refresh_at": 0.0,
        }
        self._past_fetch_state = state
        self._past_fetch_progress("開始します")
        # 現在スレ自体が未取得なら、まずそれを取る（タブは開かない）
        if not state["current_res"]:
            local = self._past_fetch_local_res(start)
            if local:
                state["current_res"] = local
            else:
                self._past_fetch_schedule_fetch(start, is_start=True)
                return
        self._past_fetch_advance()

    def stop_past_fetch(self, reason: str = "") -> None:
        state = getattr(self, "_past_fetch_state", None)
        if state is None:
            if reason:
                self.statusBar().showMessage(
                    "過去ログ取得は実行されていません")
            return
        timer = state.get("timer")
        if timer is not None:
            timer.stop()
        queued = len(state.get("queue") or [])
        self._past_fetch_generation = getattr(
            self, "_past_fetch_generation", 0) + 1
        self._past_fetch_state = None
        self._past_fetch_hide_progress()
        self._past_fetch_sync_actions()
        note = self._past_fetch_refresh_list(state)
        if queued:
            # 停止は待機分も取り消す。無言で消さない
            note = (f"待機{queued}件も取り消しました"
                    + (f"／{note}" if note else ""))
        if reason:
            self.statusBar().showMessage(
                f"過去ログ取得を{reason}"
                f"（取得{state['fetched']}件・"
                f"既存{state['existing']}件）"
                + (f"／{note}" if note else ""))

    # --- たどる -------------------------------------------------

    def _past_fetch_limit(self) -> int:
        return sanitize_past_fetch_max(getattr(
            self.settings, "past_thread_fetch_max", 10000))

    def _past_fetch_limit_hit(self, state) -> bool:
        return past_fetch_limit_reached(
            state["fetched"], state["existing"],
            self._past_fetch_limit())

    def _past_fetch_finish_limit(self) -> None:
        self._past_fetch_finish(
            f"取得上限（1回{self._past_fetch_limit()}件）に"
            "達したため終了しました")

    def _past_fetch_advance(self) -> None:
        state = getattr(self, "_past_fetch_state", None)
        if state is None:
            return
        if state["epoch"] != getattr(self, "_log_clean_epoch", 0):
            self._past_fetch_finish(
                "ログ一括削除があったため停止しました")
            return
        search_res = sanitize_past_fetch_search_res(getattr(
            self.settings, "past_thread_search_res", 5))
        for _ in range(_LOCAL_BATCH):
            current = state["current"]
            prev = extract_previous_thread(
                current, state["current_res"], search_res)
            if prev is None:
                self._past_fetch_finish(
                    f"前スレリンクが>>{search_res}までに"
                    "見つからず終了しました")
                return
            prev.board_url = self._past_fetch_known_board_url(
                prev, current.board_url)
            identity = thread_identity(prev.board_url,
                                       prev.dat_name)
            if identity in state["visited"]:
                self._past_fetch_finish(
                    "前スレリンクが循環したため終了しました")
                return
            if self._past_fetch_limit_hit(state):
                self._past_fetch_finish_limit()
                return
            state["visited"].add(identity)
            state.setdefault("board_urls", set()).add(
                prev.board_url)
            if thread_key_in(
                    getattr(self, "_log_deleted_keys", set()),
                    prev.board_url, prev.dat_name):
                self._past_fetch_finish(
                    "削除済みログへ当たったため終了しました"
                    "（復活させません）")
                return
            opened = self._past_fetch_open_thread(prev)
            if opened is not None and opened.res_list:
                prev.title = opened.title or prev.title
                state["existing"] += 1
                state["current"] = prev
                state["current_res"] = self._past_fetch_head_res(opened.res_list)
                continue
            local = self._past_fetch_local_res(prev)
            if local:
                prev.title = local[0].title or prev.title
                state["existing"] += 1
                state["current"] = prev
                state["current_res"] = local
                continue
            state["current"] = prev
            state["current_res"] = []
            self._past_fetch_schedule_fetch(prev)
            return
        # 既存ログが大量でも画面を塞がない
        self._past_fetch_progress(
            f"既存ログをたどっています（{state['existing']}件）")
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._past_fetch_advance)
        state["timer"] = timer
        timer.start(0)

    def _past_fetch_schedule_fetch(self, thread,
                                   is_start: bool = False) -> None:
        state = self._past_fetch_state
        interval = sanitize_past_fetch_interval(getattr(
            self.settings, "past_thread_fetch_interval", 10))
        wait = 0.0
        if state["last_fetch_at"]:
            wait = max(0.0, interval - (
                time.monotonic() - state["last_fetch_at"]))
        state["waiting_title"] = thread.title or thread.dat_name
        if wait > 0:
            self._past_fetch_progress(
                f"次を取得するまで{wait:.0f}秒待ちます"
                f"（間隔{interval}秒）")
        else:
            self._past_fetch_progress("取得中…")
        timer = QTimer(self)
        timer.setSingleShot(True)
        generation = state["generation"]
        timer.timeout.connect(
            lambda: self._past_fetch_fetch_now(
                generation, thread, is_start))
        state["timer"] = timer
        timer.start(int(wait * 1000))

    def _past_fetch_fetch_now(self, generation, thread,
                              is_start: bool) -> None:
        state = getattr(self, "_past_fetch_state", None)
        if state is None or state["generation"] != generation:
            return
        # 待っている間にログ削除・一括削除・他経路の取得が
        # あったら、取り直して復活／二重取得しない
        if state["epoch"] != getattr(self, "_log_clean_epoch", 0):
            self._past_fetch_finish(
                "ログ一括削除があったため停止しました")
            return
        if not is_start and thread_key_in(
                getattr(self, "_log_deleted_keys", set()),
                thread.board_url, thread.dat_name):
            self._past_fetch_finish(
                "削除済みログへ当たったため終了しました"
                "（復活させません）")
            return
        if not is_start and self._past_fetch_limit_hit(state):
            # 間隔待ちの間に設定で上限を下げられた場合も、
            # 上限を超えて取りに行かない
            self._past_fetch_finish_limit()
            return
        refreshing = getattr(self, "_refreshing_threads", set())
        if not is_start and any(
                thread_identity(b, d) == thread_identity(
                    thread.board_url, thread.dat_name)
                for b, d in list(refreshing)):
            # 開いているタブが同じスレを取得中。二重取得せず
            # 少し待って結果（ローカルログ）を使う
            state["wait_count"] = state.get("wait_count", 0) + 1
            if state["wait_count"] > 120:
                self._past_fetch_finish(
                    "開いているタブの取得が終わらないため"
                    "終了しました")
                return
            self._past_fetch_progress(
                "開いているタブの取得完了を待っています")
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(
                lambda: self._past_fetch_fetch_now(
                    generation, thread, is_start))
            state["timer"] = timer
            timer.start(1000)
            return
        state["wait_count"] = 0
        opened = self._past_fetch_open_thread(thread)
        if opened is not None and opened.res_list and not is_start:
            state["existing"] += 1
            state["current"] = thread
            state["current_res"] = self._past_fetch_head_res(opened.res_list)
            self._past_fetch_advance()
            return
        local = self._past_fetch_local_res(thread)
        if local and not is_start:
            state["existing"] += 1
            state["current"] = thread
            state["current_res"] = local
            self._past_fetch_advance()
            return
        state["inflight"] = True
        state["last_fetch_at"] = time.monotonic()
        self._past_fetch_progress(
            f"取得中: {thread.title or thread.dat_name}")
        proxy = getattr(self.settings, "proxy_url", "") or ""

        def job():
            result = fetch(thread.dat_url, proxy=proxy)
            if result.status in (200, 206) and result.body:
                return result.body, "", result.last_modified
            if result.status in (302, 403, 404, 410):
                raw = self._fetch_kako(thread)
                if raw:
                    return raw, "", None
                return None, ("DAT落ちで過去ログ倉庫にも"
                              "見つかりませんでした"), None
            return None, (f"取得できませんでした"
                          f"（{_fail_reason(result)}）"), None

        run_async(
            self, job,
            lambda r: self._past_fetch_fetched(
                generation, thread, r, is_start),
            on_error=lambda m: self._past_fetch_fetched(
                generation, thread,
                (None, f"取得できませんでした（{m}）", None),
                is_start))

    def _past_fetch_fetched(self, generation, thread, packed,
                            is_start: bool) -> None:
        state = getattr(self, "_past_fetch_state", None)
        if state is None or state["generation"] != generation:
            return  # 停止・終了後に届いた分は保存しない
        state["inflight"] = False
        raw, reason, last_modified = packed
        if state["epoch"] != getattr(self, "_log_clean_epoch", 0):
            self._past_fetch_finish(
                "ログ一括削除があったため停止しました")
            return
        if not is_start and thread_key_in(
                getattr(self, "_log_deleted_keys", set()),
                thread.board_url, thread.dat_name):
            self._past_fetch_finish(
                "取得中にログ削除されたため保存せず終了しました")
            return
        if raw:
            raw, incomplete = split_incomplete_dat_tail(raw)
            if incomplete:
                last_modified = None
        # 全文をparse_datしない。次へたどるのに要るのは冒頭
        # search_res レスと総レス数だけ。1000レス級を1件ごと
        # GUIスレッドで全文解析すると、表示中スレの読み込み
        # まで引っかかる
        res_list, res_count = self._past_fetch_dat_head(raw)
        if not res_list or not res_count:
            self._past_fetch_finish(
                f"「{thread.title or thread.dat_name}」で"
                f"終了しました: {reason or 'レスがありません'}")
            return
        thread.title = res_list[0].title or thread.title
        # 既存ログより短いdatで上書きしない。既存分も全文
        # 解析せず idx のレス数（無ければ改行数）で比べる
        existing_count = self._past_fetch_existing_count(thread)
        if res_count >= existing_count:
            try:
                self._save_dat_and_record(
                    thread, raw, thread.title,
                    res_count, last_modified)
            except OSError as e:
                self._past_fetch_finish(
                    f"ログを保存できませんでした: {e}")
                return
        if not is_start:
            state["fetched"] += 1
        state["current"] = thread
        state["current_res"] = res_list
        self._past_fetch_progress(
            f"取得しました: {thread.title}")
        self._past_fetch_advance()
        # 完了まで待たず、取得済み分を表示中の一覧へ足す。
        # 数千件を間隔を空けてたどる間、完了時だけの反映
        # では「取得できていない」ように見える
        if getattr(self, "_past_fetch_state", None) is state:
            self._past_fetch_maybe_refresh_list(state)

    def _past_fetch_dat_head(self, raw):
        """取得datの冒頭レスと総レス数（全文解析しない）。"""
        if not raw:
            return [], 0
        limit = sanitize_past_fetch_search_res(getattr(
            self.settings, "past_thread_search_res", 5))
        # 先頭 limit 行だけ切り出す（split の上限付き）
        head_lines = raw.split(b"\n", limit)[:limit]
        res_list = []
        for i, raw_line in enumerate(head_lines, start=1):
            if not raw_line:
                continue
            res = parse_dat_line(
                decode(raw_line).rstrip("\r"), i)
            if res is not None:
                res_list.append(res)
        if not res_list:
            return [], 0
        count = raw.count(b"\n")
        if not raw.endswith(b"\n"):
            count += 1
        return res_list, count

    def _past_fetch_existing_count(self, thread) -> int:
        """既存ログのレス数（idx優先、全文解析しない）。"""
        count = 0
        opened = self._past_fetch_open_thread(thread)
        if opened is not None:
            count = max(count, len(opened.res_list),
                        int(getattr(opened, "res_count", 0) or 0))
        try:
            dat_path = self.log_path(thread)
        except (OSError, AttributeError):
            return count
        idx_path = dat_path.with_suffix(".idx")
        try:
            with open(idx_path, "rb") as f:
                lines = f.read(65536).decode(
                    "cp932", errors="replace").splitlines()
            if len(lines) > 2:
                count = max(count, int(lines[2].strip()))
                return count
        except (OSError, ValueError):
            pass
        try:
            lines = 0
            last = b""
            with open(dat_path, "rb") as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    lines += chunk.count(b"\n")
                    last = chunk[-1:]
            if last and last != b"\n":
                lines += 1
            count = max(count, lines)
        except OSError:
            pass
        return count

    # 取得中の逐次反映の間隔。一覧詰め直しを毎件やると
    # 大きい板で重いので、数秒に1回へ間引く
    _PAST_FETCH_REFRESH_SECONDS = 5.0

    def _past_fetch_maybe_refresh_list(self, state) -> None:
        """取得中に、表示中の一覧へ取得済み分を逐次足す。"""
        if not state.get("fetched"):
            return
        now = time.monotonic()
        # 一覧が大きい板では詰め直し自体が重い（19万件級で
        # 行レコード生成・ソート当て直し）。逐次反映の間隔を
        # 広げ、完了時の反映で必ずそろえる
        total = getattr(self, "_thread_list_display_total", 0) \
            or 0
        interval = 30.0 if total > 50000 \
            else self._PAST_FETCH_REFRESH_SECONDS
        if now - state.get("last_refresh_at", 0.0) < interval:
            return
        note = self._past_fetch_refresh_list(
            state, incremental=True)
        if note:
            state["last_refresh_at"] = now

    def _past_fetch_refresh_list(self, state,
                                 incremental: bool = False) -> str:
        """取得分をスレ一覧／過去ログ一覧へ反映し直す。

        保存だけでは表示中の一覧は詰め直されず、走査中だった
        過去ログ一覧の古い結果がメモリキャッシュへ入ると、
        取得できたのに一覧に出ないままになる。完了／停止時に
        メモリキャッシュを捨てて（DBは差分同期に任せる）、
        表示中の板なら一覧を出し直す。表示オフなら理由を返す。
        incremental=True（取得中の逐次反映）ではキャッシュを
        捨てず、保存時に1件ずつ足したメモリキャッシュで
        詰め直すだけにする（毎回DBを読み直さない）。走査中
        は完了コールバックに任せて何もしない（コールバック
        を積み増やさない）。理由は出さず空を返す。
        """
        if not state or not (state.get("fetched")
                             or state.get("existing")):
            return ""
        if getattr(self, "_app_closing", False):
            # 終了処理中に一覧走査・再表示を始めない
            return ""
        board_urls = set(state.get("board_urls") or ())
        start = state.get("start")
        if start is not None and getattr(start, "board_url", ""):
            board_urls.add(start.board_url)
        try:
            if not incremental and (state.get("fetched")
                                    or state.get("existing")):
                invalidate = getattr(
                    self, "_invalidate_past_cache", None)
                if callable(invalidate):
                    for url in board_urls:
                        invalidate(url, database=False)
            from .pastlog import is_past_board, real_board_url
            current = getattr(self, "current_board", None)
            if current is None:
                return ""
            current_real = real_board_url(
                getattr(current, "url", ""))
            from .postguard import normalize_board_url
            wanted = {normalize_board_url(u) for u in board_urls}
            if normalize_board_url(current_real) not in wanted:
                return ""
            if incremental and self._past_fetch_scan_pending(
                    current):
                # 走査完了のコールバックが詰め直す。ここで
                # 要求を積むと完了時に何度も詰め直す
                return ""
            if is_past_board(current):
                show = getattr(self, "_show_past_log_list", None)
                if callable(show):
                    show(current, announce=False)
                    if not incremental and \
                            self._past_fetch_scan_pending(current):
                        return ("取得分を過去ログ一覧へ"
                                "読み込み中です")
                    return "過去ログ一覧へ反映しました"
                return ""
            if not getattr(self.settings,
                           "show_past_logs_in_list", False):
                if incremental:
                    return ""
                return ("過去ログ表示がオフのためスレ一覧には"
                        "出ません（スレ覧→「スレ一覧に過去ログも"
                        "表示する」か過去ログ一覧で見られます）")
            source = getattr(self, "_thread_list_source", None)
            if source is not None and source != current.url:
                if incremental:
                    return ""
                return ("別のリストを表示中のため、板タブの"
                        "スレ一覧を開いたときに反映されます")
            ensure = getattr(self, "_ensure_past_logs", None)
            if callable(ensure):
                ensure(current)
                if not incremental and \
                        self._past_fetch_scan_pending(current):
                    # まだ読み込み中。「反映しました」と
                    # 言い切らない（完了時に一覧へ足される）
                    return "取得分をスレ一覧へ読み込み中です"
                return "スレ一覧へ反映しました"
        except Exception as e:  # noqa: BLE001 - 理由を出す
            return f"一覧へ反映できませんでした: {e}"
        return ""

    def _past_fetch_scan_pending(self, board) -> bool:
        pending = getattr(self, "_past_scan_pending", None)
        if callable(pending):
            try:
                return bool(pending(board))
            except Exception:  # noqa: BLE001
                return False
        return False

    def _past_fetch_finish(self, message: str) -> None:
        state = getattr(self, "_past_fetch_state", None)
        if state is None:
            return
        queue = list(state["queue"])
        fetched, existing = state["fetched"], state["existing"]
        timer = state.get("timer")
        if timer is not None:
            timer.stop()
        self._past_fetch_state = None
        self._past_fetch_hide_progress()
        self._past_fetch_sync_actions()
        note = self._past_fetch_refresh_list(state)
        self.statusBar().showMessage(
            f"過去ログ取得: {message}"
            f"（取得{fetched}件・既存{existing}件）"
            + (f"／{note}" if note else ""))
        # 待機分を順に始める。開始直後に同期終了する分
        # （前スレリンクなし等）があると、その終了処理は
        # 新しい状態の空キューしか見ないため、残りをここで
        # 引き継がないと待機分が無言で消える
        while queue:
            start, manual = queue.pop(0)
            self._past_fetch_begin(start, manual)
            if getattr(self, "_past_fetch_state", None) \
                    is not None:
                if queue:
                    self._past_fetch_state["queue"] = queue
                break

    # --- 補助 ---------------------------------------------------

    def _past_fetch_open_thread(self, thread):
        identity = thread_identity(thread.board_url,
                                   thread.dat_name)
        for opened, _view in list(
                getattr(self, "tabs", {}).values()):
            if thread_identity(opened.board_url,
                               opened.dat_name) == identity:
                return opened
        return None

    def _past_fetch_known_board_url(self, thread,
                                    current_board_url="") -> str:
        """既知の板URLへ寄せる（結果は覚える）。

        寄せ先探索は板一覧全体（千件超）の正規化を伴うため、
        前スレをたどるたびに繰り返すと取得が重くなる。
        同じ板の前スレ（大半）は現在の板URLをそのまま使い、
        別板でも一度解決した結果を再利用する。
        """
        from .postguard import normalize_board_url
        wanted = normalize_board_url(thread.board_url)
        if current_board_url and \
                normalize_board_url(current_board_url) == wanted:
            return current_board_url
        cache = getattr(self, "_past_fetch_board_url_cache", None)
        if not isinstance(cache, dict):
            cache = self._past_fetch_board_url_cache = {}
        if wanted in cache:
            return cache[wanted]
        resolver = getattr(self, "_res_url_board_url", None)
        resolved = resolver(SimpleNamespace(
            board_url=thread.board_url,
            dat_name=thread.dat_name)) if callable(resolver) \
            else thread.board_url
        if len(cache) > 64:
            cache.clear()
        cache[wanted] = resolved
        return resolved

    def _past_fetch_local_res(self, thread):
        """既存ログの先頭 search_res レスだけ読む。

        全文解析はしない（前スレリンクは冒頭にしか要らない）。
        ログが無い／壊れている場合は空リスト。
        """
        limit = sanitize_past_fetch_search_res(getattr(
            self.settings, "past_thread_search_res", 5))
        try:
            path = self.log_path(thread)
            lines = []
            with open(path, "rb") as f:
                for _ in range(limit):
                    line = f.readline()
                    if not line:
                        break
                    lines.append(line)
        except (OSError, AttributeError):
            return []
        if not lines:
            return []
        res_list = []
        for i, raw_line in enumerate(lines, start=1):
            res = parse_dat_line(
                decode(raw_line).rstrip("\r\n"), i)
            if res is not None:
                res_list.append(res)
        return res_list

    def _past_fetch_progress(self, message: str) -> None:
        state = getattr(self, "_past_fetch_state", None)
        if state is None:
            return
        text = (f"過去ログ取得中 取得{state['fetched']}件"
                f"・既存{state['existing']}件"
                f"／上限{self._past_fetch_limit()}件: {message}")
        label = getattr(self, "_past_fetch_label", None)
        if label is None:
            from PySide6.QtWidgets import QLabel, QPushButton
            label = self._past_fetch_label = QLabel(self)
            button = QPushButton("停止", self)
            button.setToolTip("過去ログのバックグラウンド取得を停止")
            button.clicked.connect(
                lambda _checked=False: self.stop_past_fetch(
                    "停止しました"))
            self._past_fetch_stop_button = button
            bar = self.statusBar()
            bar.addPermanentWidget(label)
            bar.addPermanentWidget(button)
        label.setText(text)
        label.show()
        self._past_fetch_stop_button.show()
        self._past_fetch_sync_actions()

    def _past_fetch_hide_progress(self) -> None:
        for name in ("_past_fetch_label",
                     "_past_fetch_stop_button"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.hide()

    def _past_fetch_sync_actions(self) -> None:
        running = getattr(self, "_past_fetch_state", None) \
            is not None
        actions = getattr(self, "actions", {}) or {}
        stop = actions.get("past_fetch_stop")
        if stop is not None:
            stop.setEnabled(running)
