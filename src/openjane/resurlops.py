"""レス番付きスレURLのホバーポップアップとジャンプ。

…/test/read.cgi/板/キー/841 のようなURLにホバーすると
そのレス（841-850 等の範囲も）をポップアップする。
取得済み（開いているタブ／ローカルログ）があればそれを
使い、無ければ設定 res_url_popup_prefetch（既定オン）の
ときだけ先読み取得する。オフでは表示しただけでサーバーへ
取りに行かない。クリックではそのスレを開いてそのレスへ
ジャンプする（既に開いていればそのタブでジャンプ）。
"""

from __future__ import annotations

import html
import time

from PySide6.QtCore import QTimer

from .asyncutil import _fail_reason, run_async
from .dat import parse_dat, split_incomplete_dat_tail
from .logdeleteconfirm import thread_identity, thread_key_in
from .model import Thread
from .net import fetch
from .skin import aboon_label, count_ids, id_ordinals
from .urlinput import parse_url_input, resolve_res_range

# 範囲ポップアップの件数はID・アンカー・レス番号と共通設定
# （既定7。超えた分は件数だけ示す）
# 先読み結果を再利用する秒数（新着で古くなり続けないよう短め）
_PREFETCH_TTL = 120.0
# 取得失敗を覚えておく秒数（ホバーのたびに取り直さない）
_PREFETCH_FAIL_TTL = 30.0
# ホバー直後の通過で取得しないための待ち（ms）
_PREFETCH_DELAY_MS = 250


def parse_res_url(url_text: str):
    """レス番付きスレURLなら UrlTarget、そうでなければ None。"""
    if not url_text or not url_text.lower().startswith(
            ("http://", "https://")):
        return None
    target = parse_url_input(url_text)
    if target.kind == "thread" and target.has_res_spec:
        return target
    return None


def res_url_key(target):
    """ポップアップ段の同一対象キー（元スレに依らず同じ）。"""
    return ("resurl",) + thread_identity(
        target.board_url, target.dat_name) + (
            target.res_start, target.res_end)


class ResUrlOpsMixin:
    # --- 取得済みスレの解決 -------------------------------------

    def _res_url_board_url(self, target) -> str:
        """既知の板（http/https表記ゆれ含む）の板URLへ寄せる。

        寄せないと先読み保存が別フォルダ（外部板側）へ入り、
        本来のログと二重になる。
        """
        from .postguard import normalize_board_url
        wanted = normalize_board_url(target.board_url)
        candidates = list(getattr(
            self, "board_registry", {}).values())
        candidates += list(getattr(self, "open_boards", []) or [])
        external = getattr(
            getattr(self, "external_boards", None), "boards", [])
        candidates += list(external or [])
        for board in candidates:
            if board is not None and normalize_board_url(
                    board.url) == wanted:
                return board.url
        return target.board_url

    def _res_url_open_thread(self, target):
        """同じスレで開いているタブの Thread（表記ゆれ吸収）。"""
        identity = thread_identity(target.board_url, target.dat_name)
        for thread, _view in list(
                getattr(self, "tabs", {}).values()):
            if thread_identity(thread.board_url,
                               thread.dat_name) == identity:
                return thread
        return None

    def _res_url_cached_thread(self, target):
        """開いているタブ→先読みキャッシュ→ローカルログの順。

        どれも無ければ None（呼び出し側が先読み可否を決める）。
        ローカルログは mtime/サイズが同じ間は再解析しない。
        """
        opened = self._res_url_open_thread(target)
        if opened is not None and opened.res_list:
            return opened
        identity = thread_identity(target.board_url, target.dat_name)
        cache = getattr(self, "_res_url_prefetch_cache", None)
        if cache:
            hit = cache.get(identity)
            if hit is not None:
                thread, fetched_at, epoch = hit
                if epoch == getattr(self, "_log_clean_epoch", 0) \
                        and time.monotonic() - fetched_at \
                        < _PREFETCH_TTL and thread.res_list:
                    return thread
                cache.pop(identity, None)
        thread = Thread(board_url=self._res_url_board_url(target),
                        dat_name=target.dat_name, title="")
        try:
            path = self.log_path(thread)
            stat = path.stat()
        except (OSError, AttributeError):
            return opened
        local_cache = getattr(self, "_res_url_local_cache", None)
        if local_cache is None:
            local_cache = self._res_url_local_cache = {}
        stamp = (str(path), stat.st_mtime_ns, stat.st_size)
        hit = local_cache.get(identity)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        try:
            raw = path.read_bytes()
        except OSError:
            return opened
        raw, _incomplete = split_incomplete_dat_tail(raw)
        thread.res_list = parse_dat(raw)
        if not thread.res_list:
            return opened
        thread.res_count = len(thread.res_list)
        if thread.res_list[0].title:
            thread.title = thread.res_list[0].title
        if len(local_cache) > 32:
            local_cache.clear()
        local_cache[identity] = (stamp, thread)
        return thread

    # --- ホバーポップアップ -------------------------------------

    def show_res_url_popup(self, source_thread, target, level,
                           key, url_text: str) -> bool:
        """レス番付きURLのポップアップ。処理したら True。"""
        if thread_key_in(
                getattr(self, "_log_deleted_keys", set()),
                target.board_url, target.dat_name):
            # 消したログをホバー先読みで復活させない
            self._show_res_url_reason(
                source_thread,
                "このスレのログは削除済みです"
                "（クリックで取り直して開けます）",
                url_text, level, key)
            return True
        thread = self._res_url_cached_thread(target)
        if thread is not None and thread.res_list:
            lo, hi, note = resolve_res_range(
                target.res_start, target.res_end,
                len(thread.res_list))
            if lo:
                self._show_res_range_popup(
                    thread, lo, hi, note, level, key)
                return True
            # 取得済みだが指定レスが無い。先読みオンなら
            # 新着で増えている可能性があるので取り直す
            if not self._res_url_prefetch_enabled():
                self._show_res_url_reason(
                    source_thread, note, url_text, level, key)
                return True
        elif not self._res_url_prefetch_enabled():
            self._show_res_url_reason(
                source_thread,
                "このスレは未取得です"
                "（先読みオフのため取得しません。"
                "クリックで開けます）",
                url_text, level, key)
            return True
        # 先読み: まず理由付きの取得中ポップアップを出し、
        # 少し待ってまだホバー中なら取得する（通過ホバーで
        # サーバーへ行かない）
        self._show_res_url_reason(
            source_thread, "取得中…", url_text, level, key)
        QTimer.singleShot(
            _PREFETCH_DELAY_MS,
            lambda: self._start_res_url_prefetch(
                source_thread, target, level, key, url_text))
        return True

    def _res_url_prefetch_enabled(self) -> bool:
        return getattr(self.settings, "res_url_popup_prefetch",
                       True) is not False

    def _show_res_url_reason(self, source_thread, reason,
                             url_text, level, key) -> None:
        skin = self._skin_for_thread(source_thread) \
            if source_thread is not None else self.skin
        self._show_popup(
            skin.popup_wrap(
                f"{html.escape(reason)}<br>"
                f'<a href="{html.escape(url_text, quote=True)}">'
                f"{html.escape(url_text)}</a>"),
            560, skin=skin, level=level,
            thread=source_thread, key=key)

    def _show_res_range_popup(self, thread, lo, hi, note,
                              level, key) -> None:
        if lo == hi and not note:
            self._show_res_popup_at(thread, lo, level, key)
            return
        skin = self._skin_for_thread(thread)
        numbers = list(range(lo, hi + 1))
        from .popupsize import id_popup_max_res
        limit = id_popup_max_res(getattr(self, "settings", None))
        shown = numbers[:limit]
        my_posts, replies, marked = self._res_mark_numbers(thread)
        kwargs = self._res_color_kwargs(thread)
        counts = count_ids(thread.res_list)
        ordinals = id_ordinals(thread.res_list)
        by_number = {r.number: r for r in thread.res_list}
        body_cache: dict[str, str] = {}

        def body_html(body: str) -> str:
            if body not in body_cache:
                body_cache[body] = self._popup_body_html(body)
            return body_cache[body]

        def make_text(font_size: int):
            title = f"（{thread.title}）" if thread.title else ""
            parts = [self._compact_popup_note(
                f"<b>&gt;&gt;{lo}-{hi}{html.escape(title)}</b>",
                font_size)]
            if note:
                parts.append(self._compact_popup_note(
                    html.escape(note), font_size))
            for number in shown:
                res = by_number.get(number)
                if res is None:
                    continue
                if self._is_ng_res(thread, res):
                    parts.append(aboon_label(
                        number, my_post=number in my_posts,
                        reply=number in replies,
                        marked=number in marked))
                    continue
                parts.append(skin.render_popup_res(
                    res, body_html(res.body),
                    id_color_rules=self._id_color_rules(),
                    id_counts=counts, id_ordinals=ordinals,
                    my_post=number in my_posts,
                    reply=number in replies,
                    marked=number in marked,
                    **self._compact_res_kwargs(kwargs, font_size)))
            if len(numbers) > len(shown):
                parts.append(self._compact_popup_note(
                    f"…他 {len(numbers) - len(shown)} 件"
                    "（クリックでスレを開けます）", font_size))
            return skin.popup_wrap(
                "".join(parts), compact=True,
                compact_font_size=font_size)

        self._show_compact_res_popup(
            thread, level, key, skin, make_text)

    # --- 先読み取得 ---------------------------------------------

    def _start_res_url_prefetch(self, source_thread, target,
                                level, key, url_text) -> None:
        stack = self._popup_stack_list()
        if level >= len(stack) or stack[level]["key"] != key \
                or not stack[level]["widget"].isVisible():
            return  # もうホバーしていない（通過だった）
        if not self._res_url_prefetch_enabled():
            return
        identity = thread_identity(target.board_url,
                                   target.dat_name)
        fails = getattr(self, "_res_url_prefetch_fails", None)
        if fails is None:
            fails = self._res_url_prefetch_fails = {}
        failed = fails.get(identity)
        if failed is not None and \
                time.monotonic() - failed[1] < _PREFETCH_FAIL_TTL:
            self._show_res_url_reason(
                source_thread, failed[0], url_text, level, key)
            return
        inflight = getattr(self, "_res_url_prefetch_inflight", None)
        if inflight is None:
            inflight = self._res_url_prefetch_inflight = {}
        waiters = inflight.get(identity)
        if waiters is not None:
            waiters.append((source_thread, target, level, key,
                            url_text))
            return
        inflight[identity] = [(source_thread, target, level, key,
                               url_text)]
        thread = Thread(board_url=self._res_url_board_url(target),
                        dat_name=target.dat_name, title="")
        proxy = self.settings.proxy_url
        epoch = getattr(self, "_log_clean_epoch", 0)

        def job():
            result = fetch(thread.dat_url, proxy=proxy)
            if result.status in (200, 206) and result.body:
                return result.body, "", False, result.last_modified
            if result.status in (302, 403, 404, 410):
                raw = self._fetch_kako(thread)
                if raw:
                    return raw, "", True, None
                return None, ("DAT落ちスレッド — "
                              "過去ログ倉庫にも"
                              "見つかりませんでした"), True, None
            return None, (f"スレッドを取得できませんでした"
                          f"（{_fail_reason(result)}）"), \
                False, None

        run_async(
            self, job,
            lambda r: self._on_res_url_prefetch(
                identity, thread, r, epoch),
            on_error=lambda m: self._on_res_url_prefetch(
                identity, thread,
                (None, f"スレッドを取得できませんでした（{m}）",
                 False, None), epoch))

    def _on_res_url_prefetch(self, identity, thread, packed,
                             epoch) -> None:
        inflight = getattr(self, "_res_url_prefetch_inflight", {})
        waiters = inflight.pop(identity, [])
        raw, reason, dat_dropped, last_modified = packed
        if raw:
            # 書き込み途中の不完全な最終行は表示・保存しない
            # （ヘッダだけのレスをログへ残さない）
            raw, incomplete = split_incomplete_dat_tail(raw)
            if incomplete:
                last_modified = None
        res_list = parse_dat(raw) if raw else []
        if raw and not res_list:
            reason = "レスが見つかりませんでした"
        if res_list:
            thread.res_list = res_list
            thread.res_count = len(res_list)
            thread.dat_dropped = dat_dropped
            thread.last_modified = last_modified
            if res_list[0].title:
                thread.title = res_list[0].title
            cache = getattr(self, "_res_url_prefetch_cache", None)
            if cache is None:
                cache = self._res_url_prefetch_cache = {}
            if len(cache) > 32:
                cache.clear()
            cache[identity] = (
                thread, time.monotonic(), epoch)
            # ログとして保存し、クリック時に差分取得で済む
            # ようにする。削除済み・一括削除直後は復活させない。
            # 既読・履歴は付けない（読んだことにはしない）
            if epoch == getattr(self, "_log_clean_epoch", 0) \
                    and not thread_key_in(
                        getattr(self, "_log_deleted_keys", set()),
                        thread.board_url, thread.dat_name):
                # 既存ログより短いdatで上書きしない（あぼーん
                # 再作成・倉庫の古い版・競合でログが後退する）
                existing_count = 0
                opened = self._res_url_open_thread(
                    type("T", (), {"board_url": thread.board_url,
                                   "dat_name": thread.dat_name})())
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
                    except OSError:
                        pass  # 保存できなくてもポップアップは出す
        else:
            fails = getattr(self, "_res_url_prefetch_fails", None)
            if fails is None:
                fails = self._res_url_prefetch_fails = {}
            fails[identity] = (reason, time.monotonic())
        for source_thread, target, level, key, url_text in waiters:
            stack = self._popup_stack_list()
            if level >= len(stack) \
                    or stack[level]["key"] != key \
                    or not stack[level]["widget"].isVisible():
                continue  # 取得中に離れた。次回ホバーで使う
            if not res_list:
                self._show_res_url_reason(
                    source_thread, reason, url_text, level, key)
                continue
            lo, hi, note = resolve_res_range(
                target.res_start, target.res_end, len(res_list))
            if lo:
                self._show_res_range_popup(
                    thread, lo, hi, note, level, key)
            else:
                # 存在しないレスへのホバーで全文取得を繰り返さない
                fails = getattr(
                    self, "_res_url_prefetch_fails", None)
                if fails is None:
                    fails = self._res_url_prefetch_fails = {}
                fails[identity] = (note, time.monotonic())
                self._show_res_url_reason(
                    source_thread, note, url_text, level, key)

    # --- クリック／アドレスバー／ドロップで開いてジャンプ -------

    def open_res_url_target(self, target, url_text: str = "",
                            background: bool = False) -> bool:
        """レス番付きスレURLを開き、そのレスへジャンプする。

        background=True では現在のスレ・ペイン・アドレスバーを
        変えず、新しいタブ（既に開いていれば重複タブ）で取得
        する。ジャンプ位置はそのタブに保留し、取得完了時に
        表示中ならその場で、非表示ならタブを表示したときに
        当てる（隠れたタブへスクロールしても位置が残らない
        ため）。抽出解除も、現在のスレを見ている間は行わず
        そのタブを表示したときに行う。
        """
        if not background:
            self.show_pane_right_side("review")
            if target.res_start < 0:
                spec = f"l{-target.res_start}"
            elif target.res_end and \
                    target.res_end != target.res_start:
                spec = f"{target.res_start}-{target.res_end}"
            elif target.res_end == 0 and target.res_start:
                spec = f"{target.res_start}-"
            else:
                spec = str(target.res_start)
            self.url_edit.setText(f"{target.url}{spec}")
        existing = self._res_url_open_thread(target)
        if background:
            if existing is not None:
                view = self.open_thread_new_tab(
                    existing, activate=False)
                thread = getattr(view, "_thread_ref", None) \
                    or existing
            else:
                cached = self._res_url_cached_thread(target)
                thread = cached if cached is not None else Thread(
                    board_url=self._res_url_board_url(target),
                    dat_name=target.dat_name, title="")
            self._set_pending_res_jump(
                target, background=True, thread=thread)
            self.statusBar().showMessage(
                "スレッドをバックグラウンドの新しいタブで"
                f"開きます: {target.url}")
            self.load_thread(thread, activate=False)
            return True
        if existing is not None:
            self.open_tab(existing)
            lo, _hi, _note = resolve_res_range(
                target.res_start, target.res_end,
                len(existing.res_list))
            if lo:
                self._pop_pending_res_jump(
                    thread_identity(target.board_url,
                                    target.dat_name),
                    id(existing))
                self._jump_to_res_url_res(existing, lo)
                return True
            # 未取得／指定レスがまだ無い: 取得してからジャンプ
            self._set_pending_res_jump(target, thread=existing)
            self.load_thread(existing)
            return True
        cached = self._res_url_cached_thread(target)
        thread = cached if cached is not None else Thread(
            board_url=self._res_url_board_url(target),
            dat_name=target.dat_name, title="")
        self._set_pending_res_jump(target, thread=thread)
        self.statusBar().showMessage(
            f"スレッドを開きます: {target.url}")
        self.load_thread(thread)
        return True

    def _set_pending_res_jump(self, target,
                              background: bool = False,
                              thread=None) -> None:
        pending = getattr(self, "_pending_res_jumps", None)
        if pending is None:
            pending = self._pending_res_jumps = {}
        # 重複タブ（バックグラウンドで開いた新しいタブ）宛ての
        # 保留を、既存タブ側の取得完了で解いてしまわないよう
        # 対象Threadごとに保持する（同一スレの別レス番URLを
        # 続けて開いても先のタブの保留を上書きしない）
        identity = thread_identity(target.board_url,
                                   target.dat_name)
        target_id = id(thread) if thread is not None else 0
        entry = pending.get(identity)
        if not isinstance(entry, dict):
            entry = pending[identity] = {}
        entry[target_id] = (
            target.res_start, target.res_end, bool(background),
            target_id)

    def _pop_pending_res_jump(self, identity, target_id) -> None:
        pending = getattr(self, "_pending_res_jumps", None)
        if not pending:
            return
        entry = pending.get(identity)
        if isinstance(entry, dict):
            entry.pop(target_id, None)
            entry.pop(0, None)
            if not entry:
                pending.pop(identity, None)
        else:
            pending.pop(identity, None)

    def _pending_res_jump_spec(self, thread):
        pending = getattr(self, "_pending_res_jumps", None)
        if not pending:
            return None, None
        identity = thread_identity(
            thread.board_url, thread.dat_name)
        entry = pending.get(identity)
        if entry is None:
            return None, None
        if isinstance(entry, dict):
            spec = entry.get(id(thread), entry.get(0))
            if spec is None:
                return None, None
        else:
            spec = entry  # 旧形式
        # 旧形式（2要素）も読めるようにする
        start, end = spec[0], spec[1]
        background = bool(spec[2]) if len(spec) > 2 else False
        target_id = spec[3] if len(spec) > 3 else 0
        if target_id and target_id != id(thread):
            return None, None
        return identity, (start, end, background, target_id)

    def _consume_pending_res_jump(self, thread,
                                  reason: str = "",
                                  from_tab_change: bool = False
                                  ) -> None:
        """保留ジャンプを解く（取得完了／失敗・タブ表示時）。

        バックグラウンド宛てでタブが非表示の間は保留を残し、
        タブを表示したとき（from_tab_change）に当てる。
        タブ表示時点でまだ取得中・指定レス未到達なら保留を
        残し、取得完了側で解く。
        """
        identity, spec = self._pending_res_jump_spec(thread)
        if spec is None:
            return
        start, end, background, target_id = spec
        if reason and not thread.res_list:
            self._pop_pending_res_jump(identity, target_id)
            self.statusBar().showMessage(reason)
            return
        lo, _hi, note = resolve_res_range(
            start, end, len(thread.res_list))
        if not lo:
            if from_tab_change and (
                    (thread.board_url, thread.dat_name)
                    in getattr(self, "_refreshing_threads", set())):
                return  # 取得完了を待つ
            self._pop_pending_res_jump(identity, target_id)
            self.statusBar().showMessage(
                note or "指定レスへジャンプできませんでした")
            return
        if background and not from_tab_change:
            view = next((v for t, v in list(
                getattr(self, "tabs", {}).values())
                if t is thread), None)
            visible = view is not None and (
                not hasattr(view, "isVisible")
                or view.isVisible())
            if not visible:
                return  # タブ表示時に当てる
            # 分割の反対側等で見えている場合は、現在のスレから
            # 移動せずそのタブの中でだけジャンプする。抽出解除は
            # 現在の表示を変えるのでタブ表示時まで保留する
            if self._jump_to_res_url_res(
                    thread, lo, activate=False,
                    clear_extraction=False):
                self._pop_pending_res_jump(identity, target_id)
            return
        if self._jump_to_res_url_res(
                thread, lo, activate=not background):
            self._pop_pending_res_jump(identity, target_id)

    def _apply_pending_res_jump_on_tab_change(self, thread) -> None:
        """タブ表示時にバックグラウンド保留ジャンプを当てる。"""
        if thread is not None:
            self._consume_pending_res_jump(
                thread, from_tab_change=True)

    def _jump_to_res_url_res(self, thread, number: int,
                             activate: bool = True,
                             clear_extraction: bool = True) -> bool:
        view = next((v for t, v in list(
            getattr(self, "tabs", {}).values()) if t is thread),
            None)
        if view is None:
            self.statusBar().showMessage(
                "対象スレのタブが閉じているため"
                "ジャンプできません")
            return False
        if activate:
            group = self._group_of(view) \
                if hasattr(self, "_group_of") else None
            if group is not None:
                group.setCurrentWidget(view)
                self.active_group = group
            else:
                for window in list(
                        getattr(self, "detached_windows", [])):
                    if getattr(window, "view", None) is view:
                        window.show()
                        window.raise_()
                        window.activateWindow()
                        break
        shown = getattr(view, "_visible_res_numbers", None)
        if shown is not None and number not in shown:
            if not clear_extraction:
                return False
            # 抽出で隠れているなら抽出を解除してから飛ぶ
            # （クリックしたのに無反応／理由だけ、にしない）
            cleared = False
            if getattr(self, "popular_only", False):
                cleared = self.clear_popular_on_reload() or cleared
            for flag, toggle in (
                    ("media_only", "toggle_media"),
                    ("link_only", "toggle_link")):
                if getattr(self, flag, False) and hasattr(
                        self, toggle):
                    getattr(self, toggle)(False)
                    cleared = True
            ref_tree = self._ref_tree_for_view(thread, view) \
                if callable(getattr(
                    self, "_ref_tree_for_view", None)) else None
            if ref_tree is not None:
                if self._view_ref_tree_state(view) == ref_tree:
                    view._ref_tree_state = None
                    self._sync_ref_tree_title(thread, view)
                elif getattr(self, "_ref_tree", None) == ref_tree:
                    self._ref_tree = None
                cleared = True
            if cleared:
                self.render_thread_tab(thread)
            shown = getattr(view, "_visible_res_numbers", None)
            if shown is not None and number not in shown:
                # 検索抽出・NG等でまだ隠れている場合は理由を出す
                self.statusBar().showMessage(
                    f">>{number} は現在の表示（抽出・NG等）では"
                    "表示されていません")
                return False
        self.reveal_collapsed_res(thread, number, view=view)
        self.jump_to_res(number, view=view)
        self.statusBar().showMessage(f">>{number} へジャンプしました")
        return True
