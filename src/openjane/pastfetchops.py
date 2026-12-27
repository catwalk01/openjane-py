"""前スレをたどる過去ログのバックグラウンド取得。

タブを開かず、>>1〜>>N（設定）の前スレリンクを1本ずつ
たどって dat を保存する。サーバー負荷を避けるため同時取得は
1件だけ、取得間隔（設定秒）を空ける。既にログがある分は
取得せず >>1 だけ読んで次へ進む。1回でたどるスレッド数の
上限（設定）は新規取得・既存分を合わせて数え、自動開始・
手動開始のどちらにも効く。既読・履歴は付けない。
"""

from __future__ import annotations

import time
from types import SimpleNamespace

from PySide6.QtCore import QTimer

from .asyncutil import _fail_reason, run_async
from .dat import parse_dat, parse_dat_line, split_incomplete_dat_tail
from .logdeleteconfirm import thread_identity, thread_key_in
from .model import Thread
from .net import fetch
from .pastfetch import (
    extract_previous_thread, past_fetch_limit_reached,
    sanitize_past_fetch_interval, sanitize_past_fetch_max,
    sanitize_past_fetch_search_res)

# 既存ログだけをたどる分は、GUIを塞がないよう小分けにする
_LOCAL_BATCH = 20


class PastFetchOpsMixin:
    # --- 入口 ---------------------------------------------------

    def past_fetch_action(self) -> None:
        """表示中／選択中スレから手動で開始（自動設定と無関係）。"""
        target = None
        finder = getattr(self, "_next_thread_target", None)
        if callable(finder):
            target = finder()
        if target is None:
            target = getattr(self, "current_thread", None)
        self.start_past_fetch(target, manual=True)

    def past_fetch_stop_action(self) -> None:
        self.stop_past_fetch("停止しました")

    def maybe_auto_past_fetch(self, thread) -> None:
        """自動取得オンのとき、開いたスレから1回だけ始める。"""
        if getattr(self.settings, "past_thread_auto_fetch",
                   False) is not True:
            return
        if thread is None or not thread.res_list:
            return
        # 起動時復元・全タブチェックの非表示タブ全部から
        # キューを積まない。表示中スレの取得完了だけが入口
        is_current = getattr(self, "_is_current_thread", None)
        if callable(is_current) and not is_current(thread):
            return
        attempted = getattr(self, "_past_fetch_attempted", None)
        if attempted is None:
            attempted = self._past_fetch_attempted = set()
        identity = thread_identity(thread.board_url,
                                   thread.dat_name)
        if identity in attempted:
            return
        attempted.add(identity)
        self.start_past_fetch(thread, manual=False)

    def start_past_fetch(self, thread, manual: bool = True) -> bool:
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
            start.res_list = list(opened.res_list)
        elif getattr(thread, "res_list", None):
            start.res_list = list(thread.res_list)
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
        self._past_fetch_generation = getattr(
            self, "_past_fetch_generation", 0) + 1
        self._past_fetch_state = None
        self._past_fetch_hide_progress()
        self._past_fetch_sync_actions()
        if reason:
            self.statusBar().showMessage(
                f"過去ログ取得を{reason}"
                f"（取得{state['fetched']}件・"
                f"既存{state['existing']}件）")

    def _past_fetch_sync_settings(self, was_auto: bool) -> None:
        """設定保存後の反映。オン化で現在スレから開始、
        オフ化で自動開始分だけ止める（手動分は続ける）。"""
        auto = getattr(self.settings, "past_thread_auto_fetch",
                       False) is True
        state = getattr(self, "_past_fetch_state", None)
        if was_auto and not auto and state is not None \
                and not state["manual"]:
            self.stop_past_fetch("停止しました（自動取得オフ）")
            return
        if auto and not was_auto:
            thread = getattr(self, "current_thread", None)
            if thread is not None and thread.res_list:
                attempted = getattr(
                    self, "_past_fetch_attempted", None)
                if attempted is not None:
                    attempted.discard(thread_identity(
                        thread.board_url, thread.dat_name))
                self.maybe_auto_past_fetch(thread)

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
            prev.board_url = self._past_fetch_known_board_url(prev)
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
                state["current_res"] = list(opened.res_list)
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
            state["current_res"] = list(opened.res_list)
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
        res_list = parse_dat(raw) if raw else []
        if not res_list:
            self._past_fetch_finish(
                f"「{thread.title or thread.dat_name}」で"
                f"終了しました: {reason or 'レスがありません'}")
            return
        thread.title = res_list[0].title or thread.title
        # 既存ログより短いdatで上書きしない
        existing_count = 0
        opened = self._past_fetch_open_thread(thread)
        if opened is not None:
            existing_count = len(opened.res_list)
        try:
            local_raw = self.log_path(thread).read_bytes()
            existing_count = max(
                existing_count, len(parse_dat(local_raw)))
        except (OSError, AttributeError):
            pass
        if len(res_list) >= existing_count:
            try:
                self._save_dat_and_record(
                    thread, raw, thread.title,
                    len(res_list), last_modified)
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
        self.statusBar().showMessage(
            f"過去ログ取得: {message}"
            f"（取得{fetched}件・既存{existing}件）")
        if queue:
            start, manual = queue.pop(0)
            self._past_fetch_begin(start, manual)
            if queue and self._past_fetch_state is not None:
                self._past_fetch_state["queue"] = queue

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

    def _past_fetch_known_board_url(self, thread) -> str:
        resolver = getattr(self, "_res_url_board_url", None)
        if callable(resolver):
            return resolver(SimpleNamespace(
                board_url=thread.board_url,
                dat_name=thread.dat_name))
        return thread.board_url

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
        from .dat import decode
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
