"""スレッドタブ・取得・描画（MainWindowミックスイン）。"""

from __future__ import annotations

import html as _html

from PySide6.QtWidgets import QDialog, QMessageBox, QTabWidget

from .asyncutil import _fail_reason, run_async
from .dat import parse_dat, split_incomplete_dat_tail
from .dialogs import NGDialog, ThreadView
from .autoreload import terminal_reason
from .list_order import should_fetch_unread_tab
from .logdeleteconfirm import (discard_thread_key,
                               thread_identity, thread_key_in)
from .model import Board, Thread
from .net import fetch, merge_diff
from .readstate import effective_bookmark
from .render import (body_to_html, body_to_text, has_image_or_video,
                     has_link)
from .skin import (Skin, count_ids, find_child_dir, has_res_html,
                   inject_style_block, skin_for_thread)

# 「選択したスレを全部タブで開く」で確認を出す件数。
# 全選択からの誤クリック対策で、通常の複数選択では出ない
OPEN_SELECTED_CONFIRM_THRESHOLD = 50


class ThreadOpsMixin:
    def _ensure_lazy_tab_loaded(self, view) -> bool:
        """遅延復元タブが表示されたら本文を読み込む。

        起動時はタブ枠だけ作り、.dat 読み込み・スキンHTML構築・
        位置復元はクリックされて初めて行う。同じスレの重複タブが
        取得済みなら、その内容を写して描くだけで取り直さない。
        読み込みを始めたら True。
        """
        if view is None or not getattr(view, "_lazy_pending", False):
            return False
        if getattr(self, "_restoring_session", False):
            # 復元途中のタブ追加で現在タブが移るたびに読み込むと
            # 遅延の意味が無くなる。表示中タブは復元側が即時
            # ロードし、残りは表示された時点でここを通る
            return False
        thread = next((t for t, v in getattr(
            self, "tabs", {}).values() if v is view), None)
        if thread is None:
            thread = getattr(view, "_thread_ref", None)
        if thread is None:
            view._lazy_pending = False
            return False
        # 先に印を外す（load_thread→タブ切替で再入しない）
        view._lazy_pending = False
        if not (thread.res_list or thread.notice):
            source = self._duplicate_source_thread(thread) \
                if hasattr(self, "_duplicate_source_thread") else None
            if source is not None and (source.res_list
                                       or source.notice):
                thread.res_list = list(source.res_list)
                thread.res_count = source.res_count
                thread.notice = source.notice
                thread.dat_dropped = source.dat_dropped
                thread.log_broken = source.log_broken
                thread.last_modified = source.last_modified
                if source.title:
                    thread.title = source.title
                self.render_thread_tab(thread)
                return True
            self.load_thread(thread, activate=False)
            return True
        self.render_thread_tab(thread)
        return True

    def _ensure_visible_lazy_tabs(self) -> None:
        """分割両側で表示中の遅延タブを読み込む。"""
        for group in (getattr(self, "thread_tabs", None),
                      getattr(self, "thread_tabs_b", None)):
            if group is not None and group.count():
                self._ensure_lazy_tab_loaded(group.currentWidget())

    def on_thread_tab_changed(self, _index: int) -> None:
        # キーボードでタブを切り替えても最前面ポップアップが
        # 旧タブの内容のまま残らないよう閉じる
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        # 遅延復元タブは表示された時点で本文を読み込む
        # （分割の反対側で表示中のタブも含む）
        ensure = getattr(self, "_ensure_visible_lazy_tabs", None)
        if ensure is not None:
            ensure()
        # 選択中タブの変化をセッションへ（デバウンス保存）
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        thread = self.current_thread
        if thread is not None:
            self.url_edit.setText(thread.thread_url)
            self.status_info.setText(
                f"{thread.title}  全{thread.res_count}レス")
            # Ctrl+ホイール時に非表示だったタブは旧サイズの
            # 注入CSSが残っているので、表示されたら描き直す
            view = self.active_group.currentWidget()
            if getattr(view, "_font_rerender_pending", False):
                view._font_rerender_pending = False
                try:
                    self.render_thread_tab(thread)
                except Exception:
                    # 失敗したら保留印を戻し、次に表示された
                    # ときに描き直せるようにする
                    view._font_rerender_pending = True
                    raise
            elif view is not None and not getattr(
                    self, "_suppress_find_refresh", False):
                # 重複タブの片方で実行した検索や、オプション変更
                # 時に非表示だったタブのハイライトを、表示された
                # 時点で実行済み検索に合わせる（前の語・旧
                # オプションのまま光らせない／消えたままにしない）。
                # 再描画中のタブ切替では描画後の当て直しに任せる
                refresh = getattr(
                    self, "_refresh_find_highlight", None)
                if refresh is not None:
                    refresh(view, thread)
            # 抽出注記（件数・0件理由）はタブごとの値。前タブの
            # 件数が残らないよう、このビューの注記を出し直す。
            # 注記なしタブでは、直前が抽出注記だったときだけ消す
            # （取得中等の無関係な表示をタブ切替で消さない）
            # 別タブ抽出ではボタン状態と検索語を現在のタブへ
            # 合わせる（元タブで抽出中表示にしない）
            sync_buttons = getattr(
                self, "_sync_find_extract_buttons", None)
            if sync_buttons is not None:
                sync_buttons()
            state_for = getattr(self, "_view_extract_state", None)
            view = self.active_group.currentWidget()
            if state_for is not None and view is not None:
                state = state_for(view)
                edit = getattr(self, "find_edit", None)
                if state is not None and edit is not None \
                        and edit.currentText() != state[1]:
                    edit.blockSignals(True)
                    edit.setEditText(state[1])
                    edit.blockSignals(False)
                    # 縦欄も同じ語へ（信号を止めた写しなので
                    # 鏡写し接続では追随しない）
                    mirror = getattr(
                        self, "_mirror_vertical_text", None)
                    vertical = getattr(
                        self, "vertical_find_edit", None)
                    if mirror is not None and vertical is not None:
                        mirror(vertical, state[1])
            if view is not None and hasattr(view, "_filter_note"):
                note = view._filter_note
                if note or getattr(self, "_filter_note_shown", False):
                    self.statusBar().showMessage(note)
                self._filter_note_shown = bool(note)
            # バックグラウンドで開いたレス番付きリンクの保留
            # ジャンプは、そのタブを表示したときに当てる
            # （保留ジャンプがあるタブでは未読取得を始めない。
            # 明示的なレス指定を最新追従で上書きしないため）
            pending_spec = getattr(
                self, "_pending_res_jump_spec", None)
            had_pending_jump = bool(
                pending_spec is not None
                and pending_spec(thread)[1])
            apply_jump = getattr(
                self, "_apply_pending_res_jump_on_tab_change",
                None)
            if apply_jump is not None:
                apply_jump(thread)
            if not had_pending_jump:
                maybe_fetch = getattr(
                    self, "_maybe_fetch_unread_on_tab_select", None)
                if maybe_fetch is not None:
                    maybe_fetch(thread)

    def _unread_tab_fetch_eligible(self, thread) -> bool:
        """未読タブ選択で取得してよい状態か（予約時・実行時共通）。"""
        if thread is None:
            return False
        board_url = getattr(thread, "board_url", "") or ""
        dat_name = getattr(thread, "dat_name", "") or ""
        pending = getattr(self, "_pending_res_jump_spec", None)
        has_pending_jump = bool(
            pending is not None and pending(thread)[1])
        fetchable = bool(board_url and dat_name) \
            and not board_url.startswith("local://") \
            and not getattr(thread, "log_broken", False) \
            and not getattr(self, "_app_closing", False) \
            and not getattr(
                self, "_suppress_unread_tab_fetch", False) \
            and not has_pending_jump \
            and not thread_key_in(
                getattr(self, "_log_deleted_keys", set()),
                board_url, dat_name)
        read_state = getattr(self, "read_state", None)
        read = read_state.read_count(board_url, dat_name) \
            if read_state is not None and board_url else 0
        total = max(getattr(thread, "res_count", 0) or 0,
                    len(getattr(thread, "res_list", None) or ()))
        return should_fetch_unread_tab(
            enabled=getattr(
                self.settings,
                "fetch_unread_on_tab_select", False) is True,
            read=read, total=total,
            terminal=bool(terminal_reason(thread)),
            refreshing=(board_url, dat_name) in getattr(
                self, "_refreshing_threads", set()),
            restoring=bool(getattr(
                self, "_restoring_session", False)),
            fetchable=fetchable)

    def _view_for_unread_thread(self, thread):
        """未読取得対象スレのビュー（表示中を優先）。"""
        active = getattr(self, "active_group", None)
        view = active.currentWidget() if active is not None else None
        finder = getattr(self, "_thread_for_view", None)
        if view is not None and finder is not None:
            found = finder(view)
            if found is thread or (found is not None
                                   and found.board_url
                                   == thread.board_url
                                   and found.dat_name
                                   == thread.dat_name):
                return view
        for tab_thread, tab_view in getattr(
                self, "tabs", {}).values():
            if tab_thread is thread or (
                    tab_thread.board_url == thread.board_url
                    and tab_thread.dat_name == thread.dat_name):
                return tab_view
        return view

    def _maybe_fetch_unread_on_tab_select(self, thread) -> bool:
        """未読タブを選択したら新着取得する（設定オン時のみ）。

        未読はタブ色・一覧の「新着あり」と同じ材料（既読が
        あり既知レス数が上回る）で見る。未読なし・取得中・
        終端（DAT落ち・1000レス読み込み済み）・起動時復元中・
        ログ検索結果・ログ削除済み・取得失敗表示中・保留
        ジャンプありでは取得しない（選択だけで削除済みログを
        復活させない）。人気レス抽出は解除しない（オート
        リロードと同じ扱い）。

        取得は少し遅らせて予約し、実行時に再判定する。一括
        クローズや高速タブ切替で一瞬だけ選択された中間タブを
        無駄取得せず、最終的に表示中のタブだけ取得するため。
        予約したら True。
        """
        if not self._unread_tab_fetch_eligible(thread):
            return False
        token = getattr(self, "_unread_tab_fetch_token", 0) + 1
        self._unread_tab_fetch_token = token
        view = self._view_for_unread_thread(thread)
        # 予約後に手動取得が始まって速く304で終わっても
        # 二重取得しないよう、取得開始の通し番号を控える。
        # 予約後の明示ジャンプ・検索・手動スクロールも
        # 世代で検出し、取得完了で最新へ引き離さない
        key = (thread.board_url, thread.dat_name)
        serial = getattr(
            self, "_thread_fetch_serials", {}).get(key, 0)
        move_generation = getattr(
            view, "_deliberate_move_generation", 0)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(
            250,
            lambda t=thread, n=token, v=view, s=serial,
            g=move_generation:
            self._fetch_unread_on_tab_select(t, n, v, s, g))
        return True

    def _fetch_unread_on_tab_select(self, thread, token,
                                    view=None, serial=None,
                                    move_generation=None) -> None:
        if token != getattr(self, "_unread_tab_fetch_token", 0):
            return  # 後から別タブが選択された
        current = getattr(self, "current_thread", None)
        is_current = current is not None and (
            current is thread or (
                current.board_url == thread.board_url
                and current.dat_name == thread.dat_name))
        detached_visible = view is not None and any(
            getattr(window, "view", None) is view
            and window.isVisible()
            for window in getattr(self, "detached_windows", []))
        if not is_current and not detached_visible:
            return  # 既に別タブへ移った／閉じられた
        if view is not None and not detached_visible \
                and not view.isVisible():
            return  # 一覧側へ移ってスレビューが見えていない
        key = (thread.board_url, thread.dat_name)
        if serial is not None and getattr(
                self, "_thread_fetch_serials", {}).get(key, 0) \
                != serial:
            return  # 予約後に手動取得等が既に走った（304含む）
        if not self._unread_tab_fetch_eligible(thread):
            return  # 設定オフ・既読化・取得開始等で不要になった
        # 予約後に明示ジャンプ・検索移動・手動スクロール・
        # 抽出切替があったら、取得自体はしても最新追従で
        # その位置から引き離さない
        moved = move_generation is not None and getattr(
            view, "_deliberate_move_generation", 0) \
            != move_generation
        extract_state = getattr(self, "_view_extract_state", None)
        extracting = bool(
            getattr(self, "find_extract_mode", "none") != "none"
            or getattr(self, "popular_only", False)
            or (extract_state is not None and view is not None
                and extract_state(view) is not None))
        self.check_new_only(
            thread, notify_busy=False,
            follow_latest=False if moved or extracting else None)

    def on_thread_tab_clicked(self, group, index: int,
                              already_current: bool = False) -> None:
        """選択中のスレタブを押し直したときの未読取得。

        既に現在タブだと currentChanged が出ないため、分割の
        反対側で現在タブのまま押し直しても操作対象が寄らず
        未読取得も始まらなかった。通常タブバー・多段タブ
        共通でここへ寄せる。別タブへの切替は
        currentChanged 側に任せる。
        """
        if group is None or not 0 <= index < group.count():
            return
        if not already_current and index != group.currentIndex():
            return
        if getattr(self, "active_group", None) is not group:
            self._activate_group(group)
            return
        thread = self.current_thread
        if thread is None:
            return
        pending = getattr(self, "_pending_res_jump_spec", None)
        if pending is not None and pending(thread)[1]:
            return
        maybe_fetch = getattr(
            self, "_maybe_fetch_unread_on_tab_select", None)
        if maybe_fetch is not None:
            maybe_fetch(thread)

    # --- スレッドタブ ---
    @property
    def current_thread(self) -> Thread | None:
        view = self.active_group.currentWidget()
        if view is None:
            return None
        # 束縛済みなら辞書引きで済ませる（タブ切替・再描画の
        # たびに全タブを線形走査しない）
        finder = getattr(self, "_thread_for_view", None)
        if finder is not None:
            return finder(view)
        for thread, tab_view in self.tabs.values():
            if tab_view is view:
                return thread
        return None

    def open_tab(self, thread: Thread,
                 activate: bool = True) -> "ThreadView":
        # activate=False は再描画用。既存タブを前面化しない
        # （起動時復元・全タブ新着チェックで取得完了のたびに
        # 選択中タブが奪われないように）
        for existing, view in self.tabs.values():
            if existing is thread:
                group = self._group_of(view)
                if group is not None and activate:
                    already = group.currentWidget() is view
                    group.setCurrentWidget(view)
                    self.active_group = group
                    # 既に選択中だとタブ切替が起きないので、
                    # 遅延タブはここで読み込む
                    self._ensure_lazy_tab_loaded(view)
                    if already:
                        # 開き直しでも未読取得の入口にする
                        # （currentChanged が出ないため）
                        self.on_thread_tab_clicked(
                            group, group.indexOf(view),
                            already_current=True)
                return view
        key = (thread.board_url, thread.dat_name)
        if key in self.tabs:
            existing, view = self.tabs[key]
            # 同じスレを一覧等から開き直すと Thread は別オブジェクトになる。
            # 空の新規側で既存表示（DAT落ち理由含む）を潰さず、取得済みの
            # 新規側は既存側へ反映する（再描画で古い／真っ白に戻らない）。
            if thread.res_list or thread.notice:
                existing.res_list = thread.res_list
                existing.res_count = thread.res_count
                existing.notice = thread.notice
                existing.dat_dropped = thread.dat_dropped
                existing.log_broken = thread.log_broken
                if thread.title:
                    existing.title = thread.title
            else:
                thread.res_list = existing.res_list
                thread.res_count = existing.res_count
                thread.notice = existing.notice
                thread.dat_dropped = existing.dat_dropped
                thread.log_broken = existing.log_broken
                if not thread.title:
                    thread.title = existing.title
            if thread.last_modified:
                existing.last_modified = thread.last_modified
            else:
                thread.last_modified = existing.last_modified
            group = self._group_of(view)
            if group is not None and activate:
                already = group.currentWidget() is view
                group.setCurrentWidget(view)
                self.active_group = group
                self._ensure_lazy_tab_loaded(view)
                if already:
                    self.on_thread_tab_clicked(
                        group, group.indexOf(view),
                        already_current=True)
            return view
        view = ThreadView(self)
        view.setAcceptDrops(True)
        view.installEventFilter(self)
        view.set_wheel_scroll_multiplier(
            self.settings.wheel_scroll_multiplier)
        view._thread_ref = thread
        view.on_image = self.open_image_viewer
        view.on_thumbnail_placeholder = \
            lambda resource, v=view: \
            self._manual_thumbnail_click(v, resource)
        view.on_image_replace_link = self.open_link_url
        view.on_video = self.open_video_player
        view.on_font_size = lambda delta, t=thread: \
            self.change_thread_font(delta, thread=t)
        view.on_url_exec = lambda url: \
            self.ensure_commands().run_url_exec(url)
        # クリック元ビュー／スレを束縛する。current_thread 経由だと
        # 分離ウィンドウや分割ビューの非アクティブ側で▼▶・レス番号
        # 右クリックを押したとき、メイン側で表示中の別スレに効いて
        # しまう（分離中は current_thread にそのスレが居ない）
        view.on_res_key = lambda payload, t=thread, v=view: \
            self.on_res_key(payload, thread=t, view=v)
        view.on_hover = lambda url: self.on_link_hovered(thread, url)
        view.on_context_menu = lambda pos, anchor="": \
            self.thread_view_menu(view, thread, pos, anchor)
        view.on_escape = self.close_popups
        # ジェスチャもクリック元ビュー／スレに束縛する
        # （分離・分割の反対側で描いてもメイン側の別タブに
        # ログ削除・NG追加等が効かないように）
        view.on_gesture = lambda seq, t=thread, v=view: \
            self.on_gesture(seq, view=v, thread=t, source="thread")
        view.on_external = self.open_external
        view.on_thread_link = self.open_thread_link
        view.on_scroll_position = lambda anchor, t=thread, v=view: \
            self._note_view_position_from_view(t, v, anchor)
        # 新規タブの初回描画で前回見ていた位置へジャンプする
        # （既に開いているタブへの移動では仕込まない）
        self._arm_view_position_restore(thread, view)
        self.tabs[key] = (thread, view)
        index = self.active_group.addTab(
            view, thread.title[:24] or "スレッド")
        self.active_group.setTabToolTip(index, thread.title)
        if activate:
            self.active_group.setCurrentIndex(index)
        self.refresh_tab_colors()
        self._schedule_session_save()
        return view

    def close_tab(self, index: int,
                  group: QTabWidget | None = None,
                  record_position: bool = True) -> bool:
        group = group or self.active_group
        view = group.widget(index)
        history_save_error = None
        if view in self.locked_views:
            self.statusBar().showMessage("ロックされたタブは閉じられません")
            return False
        # 閉じたスレのポップアップが残って、クリックで別タブへ
        # ジャンプしたりしないよう先に閉じる
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        for key, (thread, tab_view) in list(self.tabs.items()):
            if tab_view is view:
                # 閉じる直前の閲覧位置を記録（開き直したとき・
                # 次回起動時にその位置へ戻れるように）
                if view.isVisible() and hasattr(
                        view, "capture_scroll_anchor"):
                    anchor = view.capture_scroll_anchor()
                else:
                    anchor = getattr(
                        view, "_pending_scroll_anchor", None) \
                        or getattr(view, "_scroll_snapshot", None)
                if anchor is not None and record_position \
                        and not self._view_position_filtered(view):
                    # 抽出タブを閉じても元タブの閲覧位置は
                    # そのまま（抽出側の位置で上書きしない）
                    self._note_view_position(thread, anchor)
                # ログ検索結果の local:// タブは取得先が無く
                # 「直前に閉じたスレ」から戻せないので履歴に入れない。
                # ログ削除済みのスレも入れない（Ctrl+Shift+T で
                # 開き直して消したはずのログが復活しないように。
                # 手動で取り直せば印が外れて通常どおり入る）
                if not thread.board_url.startswith("local://") \
                        and not thread_key_in(
                            getattr(self, "_log_deleted_keys",
                                    set()),
                            thread.board_url, thread.dat_name):
                    # 保存に失敗したらメモリ上の履歴も戻す
                    # （開いたままのタブが「最近閉じたスレ」に
                    # 入って次回保存で永続化されないように）
                    prev_entries = list(
                        self.recent_closed.entries)
                    try:
                        self.recent_closed.add(
                            thread.board_url, thread.dat_name,
                            thread.title)
                        self.recent_closed.save(
                            self.config_dir / "RecentlyClosed.dat")
                    except OSError as e:
                        # 履歴を保存できないだけでタブが閉じない
                        # のは本末転倒なので、履歴だけ戻して
                        # 閉じる処理は続け、理由は後で出す
                        self.recent_closed.entries = prev_entries
                        history_save_error = e
                    self._refresh_history_menu()
                del self.tabs[key]
                # そのスレに紐付いた実行済み検索はタブと一緒に
                # 捨てる（開き直したときに復活させない。重複
                # タブが残っていれば findops 側で保持する）
                on_closed = getattr(
                    self, "_on_thread_tab_closed", None)
                if on_closed is not None:
                    on_closed(thread)
                # 同じスレのタブが他に無ければ保留ジャンプも捨てる。
                # バックグラウンド重複タブ宛ての保留は、そのタブを
                # 閉じた時点で捨てる（既存タブが残っていても、
                # 宛先が無い保留を残さない）
                pending_jumps = getattr(
                    self, "_pending_res_jumps", None)
                if pending_jumps:
                    identity = thread_identity(
                        thread.board_url, thread.dat_name)
                    entry = pending_jumps.get(identity)
                    if isinstance(entry, dict):
                        # 閉じたタブ宛ての分だけ捨てる（同一
                        # スレの別タブ宛て保留は残す）
                        entry.pop(id(thread), None)
                        if not any(
                                thread_identity(
                                    t.board_url, t.dat_name)
                                == identity
                                for t, _v in self.tabs.values()):
                            pending_jumps.pop(identity, None)
                        elif not entry:
                            pending_jumps.pop(identity, None)
                    elif entry is not None:
                        target_id = entry[3] \
                            if len(entry) > 3 else 0
                        if target_id == id(thread) or not any(
                                thread_identity(
                                    t.board_url, t.dat_name)
                                == identity
                                for t, _v in self.tabs.values()):
                            pending_jumps.pop(identity, None)
        group.removeTab(index)
        sync_buttons = getattr(
            self, "_sync_find_extract_buttons", None)
        if sync_buttons is not None:
            sync_buttons()
        self.refresh_tab_colors()
        # 分割の片側が空になったら畳んで全幅に戻す
        # （一括クローズ途中でも安全なよう遅延判定）
        schedule_collapse = getattr(
            self, "_schedule_split_collapse", None)
        if schedule_collapse is not None:
            schedule_collapse()
        self._schedule_session_save()
        if history_save_error is not None:
            self.statusBar().showMessage(
                "タブは閉じましたが最近閉じたスレの履歴を"
                f"保存できませんでした: {history_save_error}")
        return True

    def restore_closed_tab(self) -> None:
        """直前に閉じたスレ（RecentlyClosed の先頭）をタブで開き直す。

        開いた履歴は消費するので、繰り返し実行すると古い順に
        さかのぼって戻せる。履歴なし・既に開いている（ロック中含む）
        場合は理由をステータスバーに表示する。
        """
        entries = self.recent_closed.entries
        # 板URL/キーのない壊れた履歴は開けないので捨てて次を探す
        discarded = False
        while entries and not (entries[0].board_url
                               and entries[0].dat_name):
            entries.pop(0)
            discarded = True
        if not entries:
            if discarded:
                # 壊れた履歴だけ残って毎回同じ理由にならないよう
                # 掃除結果も保存する（失敗しても理由表示は出す）
                try:
                    self.recent_closed.save(
                        self.config_dir / "RecentlyClosed.dat")
                except OSError:
                    pass
                self._refresh_history_menu()
            self.statusBar().showMessage(
                "最近閉じたスレの履歴がありません")
            return
        entry = entries.pop(0)
        save_error = None
        try:
            self.recent_closed.save(
                self.config_dir / "RecentlyClosed.dat")
        except OSError as e:
            # 履歴を保存できないだけで開けないのは本末転倒。
            # メモリ上では消費したまま開き、理由を添える
            # （次回起動時に同じ履歴が残る可能性は明示する）
            save_error = e
        self._refresh_history_menu()
        thread = Thread(board_url=entry.board_url,
                        dat_name=entry.dat_name, title=entry.title)
        label = entry.title or entry.dat_name
        existing = self._existing_tab_thread(thread)
        if existing is not None:
            locked = any(tab_view in self.locked_views
                         for tab_thread, tab_view in self.tabs.values()
                         if tab_thread is existing)
            self._open_thread_from_list(thread)
            note = "（ロック中のタブです）" if locked else ""
            if save_error is not None:
                note += (f"（履歴の保存に失敗: {save_error}。"
                         "次回起動時に同じ履歴が残る場合があります）")
            self.statusBar().showMessage(
                f"既に開いているためそのタブへ移動しました{note}: {label}")
            return
        self._open_thread_from_list(thread)
        if self._existing_tab_thread(thread) is None:
            # open_tab の例外等でタブが開いていないのに
            # 「戻しました」と出して履歴だけ消費しない。
            # 先頭へ戻して、次回また試せるようにする
            entries.insert(0, entry)
            try:
                self.recent_closed.save(
                    self.config_dir / "RecentlyClosed.dat")
            except OSError:
                pass
            self._refresh_history_menu()
            self.statusBar().showMessage(
                f"スレを開けなかったため履歴に戻しました: {label}")
            return
        note = ""
        if save_error is not None:
            note = (f"（履歴の保存に失敗: {save_error}。"
                    "次回起動時に同じ履歴が残る場合があります）")
        self.statusBar().showMessage(
            f"直前に閉じたスレを戻しました{note}: {label}")

    def _skin_for_thread(self, thread: Thread) -> Skin:
        """そのスレの描画に使ったスキン（板別スキン含む）。

        render_thread_tab が view.skin に保持する。まだ描画して
        いないスレは既定スキン。
        """
        return skin_for_thread(self.tabs.values(), thread, self.skin)

    def _id_color_rules(self) -> list:
        return list(zip(self.settings.id_color_thresholds,
                        self.settings.id_colors))

    def _anchor_color_rules(self) -> list:
        return list(zip(self.settings.anchor_color_thresholds,
                        self.settings.anchor_colors))

    def _res_color_kwargs(self, thread: Thread | None = None) -> dict:
        """被アンカー色・リンク色・ID基本色の描画引数。

        被アンカー数は人気レス抽出と同じ anchor_counts
        （表示絞り込み前の全レス）で数える。
        """
        from .colors import area_style, date_id_font
        from .tree import anchor_counts
        # ポップアップの実効背景。スキン背景があるときは
        # popup_wrap の地がヒント背景を覆うのでそちらを優先し、
        # 無いときだけヒント（ポップアップ）背景で単発IDの
        # グレー明暗を判定する。本表示の背景上書きは使わない
        skin_bg = ""
        skin_fg = ""
        if thread is not None:
            skin_bg, skin_fg = \
                self._skin_for_thread(thread).base_colors()
        hint = area_style(
            getattr(self.settings, "area_styles", {}), "hint")
        hint_bg = hint["background"]
        date_family, date_size = date_id_font(
            getattr(self.settings, "area_styles", {}))
        return {
            # 投稿日時・ID欄の設定フォント（ポップアップ共通）
            "date_font_family": date_family,
            "date_font_size": date_size,
            "anchor_counts": anchor_counts(thread.res_list)
            if thread is not None else {},
            "anchor_color_rules": self._anchor_color_rules(),
            "link_color": self.settings.link_color,
            "id_base_color": self.settings.id_base_color,
            "background_override": skin_bg or hint_bg,
            # 日時色の継承先。スキン基本文字色があるときは
            # popup_wrap の色がヒント文字色を覆うので渡さない
            "foreground_override": "" if skin_fg
            else hint["font_color"],
        }

    def _res_mark_numbers(self, thread: Thread):
        """(自分のレス, 返信, 重要レス) の番号集合。

        自分・重要は readstate.json の保存値、返信は自分の
        レスへのアンカーから導出する。ログ検索結果
        （local://）は保存先が無いので全部空。
        """
        if not thread.board_url or not thread.dat_name \
                or thread.board_url.startswith("local://"):
            return set(), set(), set()
        from .resmarks import reply_numbers
        my_posts = set(self.read_state.my_posts(
            thread.board_url, thread.dat_name))
        marked = set(self.read_state.marked(
            thread.board_url, thread.dat_name))
        return my_posts, reply_numbers(thread.res_list, my_posts), marked

    def _is_ng_res(self, thread: Thread, res) -> bool:
        """NGで伏せるか。重要レスはあぼーん対象外。

        連鎖NGはスレ全体の返信関係で決まるので、単体判定
        （ポップアップ・右クリック等）でも直接NGだけ見ると
        連鎖分が漏れる。集合をスレへ控えて使い回す
        （ポップアップで何度も呼ばれても O(n^2) にしない）。
        """
        # markedだけ要る。_res_mark_numbers は自分のレスが
        # あると全レスのアンカー解析（返信判定）まで行い、
        # キャッシュ命中時もポップアップのたびに全走査になる
        if not thread.board_url or not thread.dat_name \
                or thread.board_url.startswith("local://"):
            marked = set()
        else:
            marked = set(self.read_state.marked(
                thread.board_url, thread.dat_name))
        if res.number in marked:
            return False
        ng = getattr(self, "ng_filter", None)
        if ng is None:
            return False
        key = (len(thread.res_list),
               thread.res_list[-1].number if thread.res_list else 0,
               frozenset(marked),
               tuple((r.kind, r.pattern) for r in ng.rules),
               ng.chain_enabled, ng.chain_depth)
        cache = getattr(thread, "_ng_numbers_cache", None)
        # リスト自体への参照も控えて同一性で見る。id() だけ
        # だと、再取得で差し替えた同件数の新リストが旧リスト
        # のアドレスを再利用したときに古い集合が当たる
        # （あぼーん化等で本文が変わった再取得で漏れる）
        if cache is None or cache[0] != key \
                or cache[1] is not thread.res_list:
            cache = (key, thread.res_list,
                     ng.ng_numbers(thread.res_list, marked))
            thread._ng_numbers_cache = cache
        return res.number in cache[2]

    def _resolve_pending_my_posts(self, thread: Thread,
                                  fresh: bool = True) -> None:
        """投稿成功後に保留した自分のレス特定を、取得結果で解く。

        X-Resnum が無かった投稿は、再取得した dat の本文一致
        （投稿前より後のレスだけ）で探す。新スレはタイトルと
        1レス目本文の一致で解く。候補が複数なら特定しない
        （同文の他人と区別できない。手動指定に委ねる）。
        """
        pending = getattr(self, "_pending_my_posts", None)
        if not pending or not thread.res_list:
            return
        from .resmarks import find_my_res_number
        remaining = []
        changed = False
        for item in pending:
            if item["board_url"] != thread.board_url:
                remaining.append(item)
                continue
            if item["dat_name"]:
                if item["dat_name"] != thread.dat_name:
                    remaining.append(item)
                    continue
                number = find_my_res_number(
                    thread.res_list, item["message"],
                    name=item["name"],
                    after_number=item["after_number"])
            else:
                # 新スレ: タイトル一致＋1レス目本文一致のときだけ
                first = thread.res_list[0]
                number = 1 if (
                    thread.title == item["subject"]
                    and find_my_res_number(
                        [first], item["message"],
                        name=item["name"]) == 1) else None
                if number is None:
                    remaining.append(item)
                    continue
            if number is not None and self.read_state.set_my_post(
                    thread.board_url, thread.dat_name, number):
                changed = True
            elif number is None and not fresh:
                # 304・取得失敗で古いローカルログを表示した
                # だけの場合は、自分のレスがまだ入っていない
                # のが当然なので保留を捨てない。次の新鮮な
                # 取得で解く
                remaining.append(item)
            # 新鮮な取得で特定できなければ保留は捨てる
            # （後の取得で同文の他人レスを拾う方が誤判定になる）
        self._pending_my_posts = remaining
        if changed:
            try:
                self.read_state.save(
                    self.config_dir / "readstate.json")
            except OSError:
                pass

    def add_favorite(self) -> None:
        # 対象はジェスチャ元スレ（分離・分割の反対側含む）。
        # 板URLはスレ自身のものを使う（一覧側で別板を開いた
        # 状態で実行すると、別板＋このスレのキーという壊れた
        # お気に入りが保存されていた）
        context = getattr(self, "_gesture_context", None) or {}
        thread = context.get("thread")
        if thread is None and context.get("source") != "board":
            thread = self.current_thread
        if thread is not None and thread.board_url \
                and not thread.board_url.startswith("local://") \
                and thread.dat_name:
            add = lambda: self.favorites.add_thread(  # noqa: E731
                thread.title, thread.board_url, thread.dat_name)
            label = thread.title
        elif self.current_board is not None:
            board = self.current_board
            from .pastlog import is_past_board
            if is_past_board(board):
                # 過去ログタブでは実板をお気に入りにする
                board = self._real_board_for_past(board) or board
            add = lambda: self.favorites.add_board(  # noqa: E731
                board.name, board.url)
            label = board.name
        else:
            QMessageBox.information(self, "お気に入り",
                                    "先に板かスレッドを開いてください")
            return
        self._add_favorite_safely(add, label)

    def add_ng(self) -> None:
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        dialog = NGDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            kind, pattern = dialog.rule()
            if pattern:
                # 重複時はその旨を知らせ、保存・再描画は
                # _add_ng_rule 側でまとめて行う
                self._add_ng_rule(kind, pattern)

    # --- スレッド表示 ---
    def _existing_tab_thread(self, thread: Thread) -> Thread | None:
        """同じスレ（板URL+キー）で既に開いているタブの Thread。

        重複タブはキーが (板, キー, id(view)) になるので、
        self.tabs のキー一致だけでなく値側も探す。板URLの
        http/https・末尾スラッシュ・dat_name の ".dat" 有無が
        食い違う同一スレ（履歴と開いているタブ等）を別タブで
        二重に開かないよう、正規化キーで照合する。
        """
        target = thread_identity(thread.board_url, thread.dat_name)
        for existing, _view in self.tabs.values():
            if thread_identity(existing.board_url,
                               existing.dat_name) == target:
                return existing
        return None

    def _open_thread_from_list(self, thread: Thread) -> bool:
        """一覧からスレを開く。既に開いていればそのタブへ移動するだけ
        （重複タブを作らず、再取得もしない）。既存なら True。"""
        # 2ペイン時は右側をスレビューへ寄せる（Jane式）
        self.show_pane_right_side("review")
        existing = self._existing_tab_thread(thread)
        if existing is not None:
            self.open_tab(existing)
            return True
        self.load_thread(thread)
        return False

    def open_selected_threads(self, threads: list[Thread]) -> None:
        """選択したスレを全部タブで開く（表示順・重複なし）。

        全選択（過去ログ19万件級）からの誤クリックで
        タブ生成・取得が件数分走って固まらないよう、
        一定件数を超えたら確認する（既定は開かない）。
        """
        seen: set[tuple[str, str]] = set()
        targets = []
        for thread in threads:
            key = (thread.board_url, thread.dat_name)
            if thread.board_url and thread.dat_name and key not in seen:
                seen.add(key)
                targets.append(thread)
        if not targets:
            self.statusBar().showMessage("開くスレが選択されていません")
            return
        if len(targets) > OPEN_SELECTED_CONFIRM_THRESHOLD:
            confirm = QMessageBox(self)
            confirm.setWindowTitle("選択したスレを全部タブで開く")
            confirm.setText(
                f"選択した{len(targets)}件のスレを全部タブで"
                "開きますか？\nタブの生成と取得が大量に発生し、"
                "しばらく固まる可能性があります。")
            confirm.setStandardButtons(
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No)
            confirm.setDefaultButton(QMessageBox.StandardButton.No)
            if confirm.exec() != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage(
                    f"{len(targets)}件のスレを開くのをやめました")
                return
        existing = sum(1 for t in targets
                       if self._open_thread_from_list(t))
        note = f"（{existing}件は開いていたタブへ移動）" if existing else ""
        self.statusBar().showMessage(
            f"{len(targets)}件のスレをタブで開きました{note}")

    def on_thread_chosen(self, item) -> None:
        thread = self._table_thread(item.row())
        if thread is not None and thread.board_url and thread.dat_name:
            self._open_thread_from_list(thread)

    def _table_thread(self, row: int) -> Thread | None:
        item = self.thread_table.item(row, 1)
        if item is None:
            return None
        thread = item.data(0x0100)
        if isinstance(thread, Thread):
            return thread
        if self.current_board is None:
            return None
        from .pastlog import real_board_url
        return Thread(
            board_url=real_board_url(self.current_board.url),
            dat_name="", title=item.text())

    def _begin_thread_fetch(self, thread: Thread) -> bool:
        """取得ガードを取る。既に取得中なら False。

        load_thread / check_new_only 共通。未読タブ選択取得の
        予約後に始まった取得を、速く304で終わっても実行側が
        検出できるようシリアルもここで進める。
        """
        key = (thread.board_url, thread.dat_name)
        if key in self._refreshing_threads:
            return False
        self._refreshing_threads.add(key)
        serials = getattr(self, "_thread_fetch_serials", None)
        if serials is None:
            serials = self._thread_fetch_serials = {}
        serials[key] = serials.get(key, 0) + 1
        self.refresh_tab_colors()
        return True

    def _fetch_dat_job(self, thread: Thread):
        """ワーカースレッドでローカルdat読み＋差分取得をする。

        従来は GUI スレッドで dat 全体を read_bytes してから
        非同期取得に入っていたため、大きいログでは取得開始
        自体で一瞬固まった。ローカル末尾が書き込み途中の
        不完全行なら、その手前から差分を取り直す。IMS を
        付けると、本文が完成した時刻が同じ秒で 304 になり、
        ヘッダだけのレスが残るため、その場合は IMS を外す。
        戻り値は (完全なローカル分, FetchResult)。
        """
        path = self.log_path(thread)
        last_modified = thread.last_modified
        dat_url = thread.dat_url

        def job():
            old = path.read_bytes() if path.exists() else b""
            old, old_incomplete = split_incomplete_dat_tail(old)
            ims = None if old_incomplete else last_modified
            result = fetch(dat_url,
                           if_modified_since=ims,
                           range_from=len(old) if old else None)
            return old, result

        return job

    def load_thread(self, thread: Thread,
                    follow_latest: bool = False,
                    activate: bool = True,
                    clear_popular: bool = False) -> None:
        # activate=False は全タブチェック・起動時復元用
        # （取得開始のたびに選択中タブを奪わない）
        if thread.board_url.startswith("local://"):
            # ログ検索結果は取得先が無い。取りに行くと失敗して
            # 表示中の検索結果（res_list）が消えてしまうので、
            # タブを開いて理由だけ出す
            try:
                self.open_tab(thread, activate=activate)
            except Exception:  # noqa: BLE001
                pass
            if not thread.res_list and not thread.notice:
                thread.notice = \
                    "ログ検索結果のため取得できません" \
                    "（元の板から開き直してください）"
                self.render_thread_tab(thread)
            self.statusBar().showMessage(
                "ログ検索結果は更新できません"
                "（元の板から開き直してください）")
            return
        # 明示的な取得（全タブチェック・再読み込み等）は遅延
        # 復元の保留を解く。同じスレの重複タブ側の保留は残す
        # （そちらは表示時に取得済み内容を写して描く）
        for tab_thread, view in list(
                getattr(self, "tabs", {}).values()):
            if tab_thread is thread:
                view._lazy_pending = False
        # 手動で開く／取得するのは削除済みログの取り直し意思
        # 表示なので、削除済み印を外す（オートリロードは
        # check_new_only 側で印を見て静かに止める）
        discard_thread_key(
            getattr(self, "_log_deleted_keys", set()),
            thread.board_url, thread.dat_name)
        if clear_popular:
            # 明示的な新着チェック／再読み込みでは人気レス抽出を
            # 解除して全表示に戻す（取得中でも解除する。完了時の
            # 再描画も全表示になる）。スレを開く通常経路では
            # clear_popular を渡さないので抽出は維持される
            self.clear_popular_on_reload()
            # 返信ツリーも明示リロードで解除する（既定動作。
            # 起点レスが隠れて右クリックで解除できない状態を
            # リロードで必ず抜けられるようにする）
            self.clear_ref_tree_on_reload(thread)
        self._step_log(f"load_thread {thread.board_url} {thread.dat_name}")
        try:
            self.open_tab(thread, activate=activate)
            self._step_log("open_tab ok")
        except Exception as e:  # noqa: BLE001
            from .crashlog import append_current_exception
            append_current_exception(
                getattr(self, "log_dir", None))
            self.statusBar().showMessage(
                f"スレッドを開けませんでした: {type(e).__name__}: {e}")
            return
        if not self._begin_thread_fetch(thread):
            self.statusBar().showMessage(
                f"{thread.title} は更新中です")
            return
        self.statusBar().showMessage(f"{thread.title} を取得中…")
        prev_count = len(thread.res_list)
        run_async(self, self._fetch_dat_job(thread),
                  lambda r: self.on_dat(
                      thread, r, follow_latest=follow_latest,
                      prev_count=prev_count),
                  on_error=lambda m: self._thread_refresh_failed(
                      thread, m))
        self._step_log("dat fetch started")

    def _consume_tab_dblclick_suppress(self, from_multi: bool) -> bool:
        """×上/左以外のダブルクリックなら True（更新しない）。"""
        if from_multi:
            return False
        suppress = getattr(self, "_tab_dblclick_suppress", False)
        self._tab_dblclick_suppress = False
        return suppress

    def _on_thread_tab_double_clicked(self, group, index: int,
                                      from_multi: bool = False) -> None:
        """スレタブのダブルクリックでそのスレの新着チェック。"""
        if self._consume_tab_dblclick_suppress(from_multi):
            return
        if group is None or not 0 <= index < group.count():
            self.statusBar().showMessage("更新するスレタブがありません")
            return
        view = group.widget(index)
        thread = next((t for t, v in self.tabs.values() if v is view),
                      None)
        if thread is None:
            self.statusBar().showMessage(
                "このタブのスレが見つからないため更新できません")
            return
        # 1回目のクリックで切替済みのはずだが、多段ボタンや
        # 分割ビューでも対象タブを前面にしてから更新する
        group.setCurrentIndex(index)
        self.active_group = group
        self.show_pane_right_side("review")
        self.check_new_only(thread)

    def _on_board_tab_double_clicked(self, index: int,
                                     from_multi: bool = False) -> None:
        """板タブのダブルクリックでその板のスレ一覧を更新。"""
        if self._consume_tab_dblclick_suppress(from_multi):
            return
        if not 0 <= index < len(self.open_boards):
            self.statusBar().showMessage("更新する板タブがありません")
            return
        board = self.open_boards[index]
        was_current = self.current_board is not None and \
            self.current_board.url == board.url
        # 更新だけでは2ペインの右側を一覧へ寄せない
        # （スレを見ながら板タブをダブルクリックすると
        # スレ欄が閉じてしまうため）
        # 別板のタブなら1回目のクリックの切替で取得が始まっている
        # ので二重に取得しない。表示中の板だけ明示的に更新する
        self.board_tabs.setCurrentIndex(index)
        if not was_current:
            return
        if board.url in self._loading_boards:
            self.statusBar().showMessage(
                f"{board.name} のスレッド一覧を更新中です")
            return
        self.load_board(board)

    def _finish_thread_refresh(self, thread: Thread) -> None:
        self._refreshing_threads.discard(
            (thread.board_url, thread.dat_name))
        self.refresh_tab_colors()

    def _thread_refresh_failed(self, thread: Thread,
                               message: str) -> None:
        self._finish_thread_refresh(thread)
        self.statusBar().showMessage(
            f"{thread.title} の更新に失敗しました: {message}")
        consume = getattr(self, "_consume_pending_res_jump", None)
        if consume is not None:
            consume(thread, reason=(
                f"指定レスへジャンプできませんでした: {message}"))

    def reload_thread(self) -> None:
        if self.current_thread is not None:
            self.load_thread(
                self.current_thread,
                follow_latest=self.settings.follow_latest_on_update,
                clear_popular=True)
        else:
            self.statusBar().showMessage(
                "開いているスレッドはありません")

    def check_new_only(self, thread: Thread | None = None,
                       notify_busy: bool = True,
                       follow_latest: bool | None = None) -> None:
        """更新だけチェック: 差分取得し、新着がなければ再描画しない
        （位置も動かさない）。新着があれば設定
        follow_latest_on_update（既定オフ）に従い最新レスへ
        移動して保持する。オフなら見ていた位置を保持する。

        thread 指定時はそのスレ（タブのダブルクリック更新）、
        無指定時は表示中のスレ。対象なし・更新中は理由を出す
        （オートリロード時は notify_busy=False で静かにする）。

        手動チェック（notify_busy=True）では人気レス抽出を
        解除する（新着なし304でも全表示へ戻る）。オート
        リロードでは読んでいる途中で抽出が消えないよう解除
        しない。
        """
        # QAction.triggered(bool) から直接接続された経路では
        # bool が thread に入る。指定なしとして扱う
        if isinstance(thread, bool):
            thread = None
        thread = thread if thread is not None else self.current_thread
        if thread is None:
            # オートリロード（notify_busy=False）では間隔ごとに
            # ステータスバーを上書きしない
            if notify_busy:
                self.statusBar().showMessage(
                    "開いているスレッドはありません")
            return
        if not thread.board_url or not thread.dat_name:
            if notify_busy:
                self.statusBar().showMessage(
                    "このスレは更新できません（板URL/キーがありません）")
            return
        if thread.board_url.startswith("local://"):
            if notify_busy:
                self.statusBar().showMessage(
                    "ログ検索結果は更新できません"
                    "（元の板から開き直してください）")
            return
        if not notify_busy and self._stop_auto_reload_if_terminal(
                thread):
            # 終端まで読み込み済みなら取り直さずに切る
            return
        if notify_busy:
            self.clear_popular_on_reload()
            self.clear_ref_tree_on_reload(thread)
        deleted = getattr(self, "_log_deleted_keys", set())
        if thread_key_in(deleted, thread.board_url,
                         thread.dat_name) and not notify_busy:
            # オートリロードで削除済みログを取り直さない。
            # 手動チェック（notify_busy=True）は取り直す意思
            # 表示として印を外して進む
            return
        discard_thread_key(deleted, thread.board_url,
                           thread.dat_name)
        if not self._begin_thread_fetch(thread):
            if notify_busy:
                self.statusBar().showMessage(
                    f"{thread.title} は更新中です")
            return
        prev_count = len(thread.res_list)
        self.statusBar().showMessage(f"{thread.title} の新着をチェック中…")
        job = self._fetch_dat_job(thread)

        def done(payload):
            _old, result = payload
            if result.status == 304 and _old:
                import time as _time
                thread.fetched_at = _time.time()
                consume = getattr(
                    self, "_consume_pending_res_jump", None)
                if consume is not None:
                    consume(thread)
                self._finish_thread_refresh(thread)
                if self._stop_auto_reload_if_terminal(thread):
                    return
                self.statusBar().showMessage("新着はありません")
                self._play_sound("no")
                return
            # 304でもローカルが無い場合は on_dat が取り直すので、
            # 終了判定（ガード解除）は on_dat 側に任せる
            stopped = self.on_dat(
                thread, payload,
                follow_latest=self.settings.follow_latest_on_update
                if follow_latest is None else follow_latest,
                prev_count=prev_count)
            new_count = len(thread.res_list) - prev_count
            if new_count > 0 and not stopped:
                self.statusBar().showMessage(f"新着 {new_count} 件")

        run_async(self, job, done,
                  on_error=lambda m: self._thread_refresh_failed(
                      thread, m))

    def _is_current_thread(self, thread: Thread) -> bool:
        """そのスレが操作対象グループで表示中か。"""
        current = self.current_thread
        return current is not None and (
            current is thread or (
                current.board_url == thread.board_url
                and current.dat_name == thread.dat_name))

    def _restore_note_for(self, thread: Thread) -> str:
        """閲覧位置復元の理由（レス減少・新着）を一度だけ返す。"""
        for tab_thread, view in self.tabs.values():
            if tab_thread is thread:
                note = getattr(view, "_restore_position_note", "")
                view._restore_position_note = ""
                return note
        return ""

    def _log_deleted_during_fetch(self, thread: Thread) -> bool:
        """取得中にログ削除されたか（完了で復活させない判定）。"""
        return thread_key_in(
            getattr(self, "_log_deleted_keys", set()),
            thread.board_url, thread.dat_name)

    def on_dat(self, thread: Thread, payload,
               follow_latest: bool = False,
               prev_count: int | None = None,
               _incomplete_retries: int = 0) -> None:
        # 描画・保存の途中で例外が出ても取得ガードを残さない。
        # 残るとそのスレが永久に「更新中」で弾かれ続ける。
        # 再取得へ回る経路だけガードを持ち越す
        keep_guard = False
        try:
            keep_guard, result = self._on_dat_body(
                thread, payload, follow_latest=follow_latest,
                prev_count=prev_count,
                _incomplete_retries=_incomplete_retries)
            return result
        finally:
            if not keep_guard and (thread.board_url,
                                   thread.dat_name) \
                    in self._refreshing_threads:
                self._finish_thread_refresh(thread)

    def _on_dat_body(self, thread: Thread, payload,
                     follow_latest: bool = False,
                     prev_count: int | None = None,
                     _incomplete_retries: int = 0):
        """戻り値は (再取得でガードを持ち越すか, 従来の戻り値)。"""
        if self._log_deleted_during_fetch(thread):
            # 取得開始後にログを削除した。ここで保存・既読・
            # 履歴へ書くと削除が無効化されるので、表示も含め
            # 取得結果を捨てる（手動で開き直せば取り直せる）
            self._finish_thread_refresh(thread)
            if self._is_current_thread(thread):
                self.statusBar().showMessage(
                    "ログ削除済みのため取得結果を保存していません"
                    "（開き直すと取り直します）")
            consume = getattr(
                self, "_consume_pending_res_jump", None)
            if consume is not None:
                consume(thread, reason=(
                    "ログ削除済みのため指定レスへ"
                    "ジャンプできませんでした"))
            return False, None
        old, result = payload
        self._note_server_date(result.date)
        fail_note = ""
        if result.status == 304 and not old and thread.last_modified:
            # ローカルに何も無いのに304（ログ削除後など）→ 条件なしで取り直す
            thread.last_modified = None
            run_async(self, lambda: fetch(thread.dat_url),
                      lambda r: self.on_dat(
                          thread, (b"", r),
                          follow_latest=follow_latest,
                          prev_count=prev_count),
                      on_error=lambda m: self._thread_refresh_failed(thread, m))
            return True, None
        if result.status == 304:
            raw = old
        elif result.status in (200, 206):
            # 200はRangeを無視した全量なので結合しない
            # （旧末尾と先頭1バイトが偶然一致すると壊れた
            # 結合を保存してしまう）。206だけ差分として結合する
            raw = merge_diff(old, result.body) \
                if old and result.status == 206 else result.body
            if raw is None:  # あぼーん等で dat が作り直された → 全取得し直す
                thread.log_broken = True  # タブ色「ログ破損」
                thread.last_modified = None
                run_async(self, lambda: fetch(thread.dat_url),
                          lambda r: self.on_dat(
                          thread, (b"", r),
                          follow_latest=follow_latest,
                          prev_count=prev_count),
                      on_error=lambda m: self._thread_refresh_failed(thread, m))
                return True, None
            if result.last_modified:
                thread.last_modified = result.last_modified
        elif result.status == 416:
            # あぼーんでローカルDAT＞リモートDAT（仕様メモ）→ 全取得し直す
            thread.log_broken = True  # タブ色「ログ破損」
            thread.last_modified = None
            run_async(self, lambda: fetch(thread.dat_url),
                      lambda r: self.on_dat(
                          thread, (b"", r),
                          follow_latest=follow_latest,
                          prev_count=prev_count),
                      on_error=lambda m: self._thread_refresh_failed(thread, m))
            return True, None
        elif result.status in (302, 403, 404, 410) and not old:
            # DAT落ち → 過去ログ倉庫（kako）を探す（仕様メモ）
            self.statusBar().showMessage("DAT落ちのため過去ログを探しています…")
            run_async(self, lambda: self._fetch_kako(thread),
                      lambda r: self.on_kako(
                          thread, r, follow_latest=follow_latest,
                          prev_count=prev_count),
                      on_error=lambda m: self._thread_refresh_failed(
                          thread, m))
            return True, None
        elif result.status in (302, 403, 404, 410):
            # DAT落ちだがローカルログがある → それを表示し、状態を明示する
            fail_note = "DAT落ち（ローカルログを表示中）"
            thread.dat_dropped = True
            raw = old
        elif not old:
            # 取得失敗で表示できるものが無い → 真っ白にせず理由をスレ欄に出す
            thread.res_list = []
            thread.res_count = 0
            thread.log_broken = True
            thread.notice = \
                f"スレッドを取得できませんでした（{_fail_reason(result)}）"
            self._finish_thread_refresh(thread)
            self.render_thread_tab(thread)
            self._sync_duplicate_thread_tabs(thread)
            self.statusBar().showMessage(thread.notice)
            consume = getattr(
                self, "_consume_pending_res_jump", None)
            if consume is not None:
                consume(thread, reason=thread.notice)
            return False, self._stop_auto_reload_if_terminal(thread)
        else:
            fail_note = (f"dat の取得に失敗（{_fail_reason(result)}）"
                         "— ローカルログを表示中")
            raw = old
        # 末尾が書き込み途中の不完全行（ヘッダだけ等）なら、
        # そのまま表示・保存・既読化しない。完全な部分の続き
        # から IMS なしで取り直し、完成した本文を待つ。数回
        # 取り直しても不完全なら、完全な部分だけを表示して
        # 理由を出し、Last-Modified を残さない（次回チェックで
        # 304 に固定されず差分を取り直せるように）
        complete_raw, incomplete_tail = \
            split_incomplete_dat_tail(raw)
        if incomplete_tail and result.status in (200, 206) \
                and _incomplete_retries < 2:
            thread.last_modified = None
            def retry_job():
                # 書き込み完了を少し待ってから取り直す
                import time as _time
                _time.sleep(0.5)
                return fetch(
                    thread.dat_url,
                    range_from=len(complete_raw)
                    if complete_raw else None)

            run_async(
                self,
                retry_job,
                lambda r: self.on_dat(
                    thread, (complete_raw, r),
                    follow_latest=follow_latest,
                    prev_count=prev_count,
                    _incomplete_retries=_incomplete_retries + 1),
                on_error=lambda m: self._thread_refresh_failed(
                    thread, m))
            return True, None
        if incomplete_tail:
            raw = complete_raw
            thread.last_modified = None
            note = ("最終レスの本文を取得できなかったため、"
                    "そのレスは表示していません"
                    "（新着チェックで取り直せます）")
            fail_note = f"{fail_note}／{note}" if fail_note else note
        thread.res_list = parse_dat(raw)
        if not thread.res_list:
            # 空／datでない応答を保存してログを汚さない
            thread.res_count = 0
            thread.log_broken = True
            thread.notice = fail_note or "レスが見つかりませんでした"
            self._finish_thread_refresh(thread)
            self.render_thread_tab(thread)
            self._sync_duplicate_thread_tabs(thread)
            self.statusBar().showMessage(thread.notice)
            consume = getattr(
                self, "_consume_pending_res_jump", None)
            if consume is not None:
                consume(thread, reason=thread.notice)
            return False, self._stop_auto_reload_if_terminal(thread)
        thread.notice = ""
        if not fail_note:
            thread.dat_dropped = False
            thread.log_broken = False
        if raw:
            title = (thread.res_list[0].title
                     if thread.res_list and thread.res_list[0].title
                     else thread.title)
            self._save_dat_and_record(
                thread, raw, title, len(thread.res_list),
                thread.last_modified)
        if thread.res_list and thread.res_list[0].title:
            thread.title = thread.res_list[0].title
        thread.res_count = len(thread.res_list)
        if not fail_note and result.status in (200, 206, 304):
            # 取得失敗でローカル表示中・不完全末尾の場合は
            # 「最新を確認した」材料にしない
            import time as _time
            thread.fetched_at = _time.time()
        # 投稿直後の再取得なら自分のレス番をここで特定して
        # 描画（MYPOST/REPLY）に間に合わせる
        self._resolve_pending_my_posts(
            thread,
            fresh=result.status in (200, 206) and not fail_note)
        # 既読管理: 前回既読+1 以降を新着として描き、既読を更新
        prev_read = self.read_state.read_count(thread.board_url,
                                               thread.dat_name)
        new_from = prev_read + 1 if 0 < prev_read < thread.res_count else None
        # follow_latest の再描画では新着の有無によらず最新へ。
        # 新着なしでも再描画が起きる経路（416→全取得、再読込）
        # で上端レス基準の復元になると、末尾にいたのに1ページ分
        # 戻って見える。304はここへ来ないので位置は動かない
        self.render_thread_tab(
            thread, new_from=new_from,
            scroll_to_latest=bool(follow_latest))
        # 取得し直した＝読み直し始めたので、未読／ログ削除で
        # 止めていた位置記録を再開する
        self._allow_position_recording(thread)
        self.read_state.mark_read(thread.board_url, thread.dat_name,
                                  thread.res_count)
        try:
            self.read_state.save(self.config_dir / "readstate.json")
        except OSError as e:
            # 保存失敗で後続（重複タブ同期・一覧同期・履歴）を
            # 止めない。メモリ上の既読は保持される
            fail_note = (f"{fail_note}／" if fail_note else "") + \
                f"既読を保存できませんでした: {e}"
        # 既読が進んだ分、お気に入りの新着マークを消す
        note = getattr(self, "_fav_patrol_note_read_changed", None)
        if note is not None:
            note(thread)
        # 取得中に作られた重複タブ（起動時復元含む）を
        # 真っ白のまま残さない
        self._sync_duplicate_thread_tabs(thread)
        # 一覧の取得・新着と上位表示を再読み込みなしで最新にする
        self._sync_thread_list_row(thread)
        self.recent_read.add(thread.board_url, thread.dat_name, thread.title)
        self.recent_read.save(self.config_dir / "RecentlyRead.dat")
        self._refresh_history_menu()
        self._play_sound("new" if new_from else "no")
        unread_note = (f"（新着 {thread.res_count - prev_read}）"
                       if new_from else "")
        self._finish_thread_refresh(thread)
        # 非表示タブの取得完了（起動時復元・全タブチェック）で
        # 表示中スレのタイトル・ステータスを上書きしない
        if self._is_current_thread(thread):
            self.setWindowTitle(f"{thread.title} — OpenJane-Py")
            restore_note = self._restore_note_for(thread)
            message = fail_note or \
                f"{thread.res_count} レス{unread_note}"
            if restore_note:
                message = f"{message}／{restore_note}"
            self.statusBar().showMessage(message)
        else:
            self._restore_note_for(thread)
        # レス番付きURLクリックの保留ジャンプを描画後に解く
        consume = getattr(self, "_consume_pending_res_jump", None)
        if consume is not None:
            consume(thread)
        # 終端（1000レス到達・DAT落ち）まで読み込んだら
        # オートリロードを切る（表示中スレのみ）
        return False, self._stop_auto_reload_if_terminal(thread)

    def _fetch_kako(self, thread: Thread):
        """DAT落ちスレの過去ログを探す（archive.fetch_archive_dat）。

        5ch・bbspink は oyster の dat を先に試し、5ch は旧
        kako 倉庫を試さず最後に kako.5ch.io の閲覧ページ
        HTMLを dat 化する。
        """
        from .archive import fetch_archive_dat
        proxy = getattr(getattr(self, "settings", None),
                        "proxy_url", "") or ""
        return fetch_archive_dat(thread, fetch, proxy=proxy)

    def on_kako(self, thread: Thread, raw: bytes | None,
                follow_latest: bool = False,
                prev_count: int | None = None) -> None:
        self._finish_thread_refresh(thread)
        if self._log_deleted_during_fetch(thread):
            # on_dat と同じく、削除済みログを過去ログ取得の
            # 完了で復活させない
            if self._is_current_thread(thread):
                self.statusBar().showMessage(
                    "ログ削除済みのため取得結果を保存していません"
                    "（開き直すと取り直します）")
            consume = getattr(
                self, "_consume_pending_res_jump", None)
            if consume is not None:
                consume(thread, reason=(
                    "ログ削除済みのため指定レスへ"
                    "ジャンプできませんでした"))
            return
        thread.res_list = parse_dat(raw) if raw else []
        thread.dat_dropped = True  # 過去ログは書き込み不可
        if not thread.res_list:
            # 真っ白のままだと描画不良と誤解するので、理由を保持して出す
            # （datでない応答を保存してログを汚すことも避ける）
            thread.res_count = 0
            thread.notice = ("DAT落ちスレッド — "
                             "過去ログ倉庫にも見つかりませんでした")
            self.render_thread_tab(thread)
            self._sync_duplicate_thread_tabs(thread)
            self.statusBar().showMessage(
                "過去ログも見つかりませんでした（DAT落ち・倉庫なし）")
            consume = getattr(
                self, "_consume_pending_res_jump", None)
            if consume is not None:
                consume(thread, reason=thread.notice)
            return self._stop_auto_reload_if_terminal(thread)
        thread.notice = ""
        thread.log_broken = False
        title = (thread.res_list[0].title
                 if thread.res_list and thread.res_list[0].title
                 else thread.title)
        self._save_dat_and_record(
            thread, raw, title, len(thread.res_list), None)
        if thread.res_list and thread.res_list[0].title:
            thread.title = thread.res_list[0].title
        thread.res_count = len(thread.res_list)
        import time as _time
        thread.fetched_at = _time.time()
        self._resolve_pending_my_posts(thread)
        # on_dat と同じく、follow_latest なら件数が増えていなくても
        # 最新へ（過去ログ再取得で上端レス基準に戻らないように）
        self.render_thread_tab(
            thread, scroll_to_latest=bool(follow_latest))
        # 過去ログで読んだ分も既読に数える（通常取得と同じ扱い。
        # でないと次回一覧で未取得／新着ありの判定が古いままになる）
        # 取得し直した＝読み直し始めたので、未読／ログ削除で
        # 止めていた位置記録を再開する
        self._allow_position_recording(thread)
        self.read_state.mark_read(thread.board_url, thread.dat_name,
                                  thread.res_count)
        try:
            self.read_state.save(self.config_dir / "readstate.json")
        except OSError as e:
            # 保存失敗で後続（重複タブ同期・一覧同期・履歴）を
            # 止めない。メモリ上の既読は保持される
            self.statusBar().showMessage(
                f"既読を保存できませんでした: {e}")
        # 既読が進んだ分、お気に入りの新着マークを消す
        note = getattr(self, "_fav_patrol_note_read_changed", None)
        if note is not None:
            note(thread)
        self._sync_duplicate_thread_tabs(thread)
        self._sync_thread_list_row(thread)
        self.refresh_tab_colors()
        if self._is_current_thread(thread):
            restore_note = self._restore_note_for(thread)
            message = f"過去ログから取得: {thread.res_count} レス"
            if restore_note:
                message = f"{message}／{restore_note}"
            self.statusBar().showMessage(message)
        else:
            self._restore_note_for(thread)
        consume = getattr(self, "_consume_pending_res_jump", None)
        if consume is not None:
            consume(thread)
        # 過去ログはこれ以上増えないのでオートリロードを切る
        return self._stop_auto_reload_if_terminal(thread)

    def _rerender_same_thread_tabs(self, thread: Thread) -> None:
        """同じスレ（板URL+キー）のタブを全部描き直す。

        折りたたみ・返信ツリーの状態はスレ単位で共有されるのに
        クリック元タブだけ描き直すと、重複タブ側が古い▼▶の
        まま残り、そちらを押すと表示と逆向きに切り替わる。
        render はタブを前面化するので、表示中タブとアクティブ
        グループは戻す（_rerender_all_tabs と同じ作法）。
        """
        groups = [g for g in (getattr(self, "thread_tabs", None),
                              getattr(self, "thread_tabs_b", None))
                  if g is not None]
        current = [(g, g.currentWidget()) for g in groups]
        active = getattr(self, "active_group", None)
        from .perfcache import split_render_targets
        pairs = []
        for tab_thread, view in list(
                getattr(self, "tabs", {}).values()):
            if (tab_thread.board_url, tab_thread.dat_name) != \
                    (thread.board_url, thread.dat_name):
                continue
            if not tab_thread.res_list:
                continue
            pairs.append((tab_thread, view, view.isVisible()))
        # 非表示の重複タブは表示時に描く（折りたたみ状態は
        # スレ単位で共有されるので、表示時の描画で追随する）
        now, later = split_render_targets(pairs, thread)
        for _tab_thread, view in later:
            view._font_rerender_pending = True
        # _rerender_all_tabs と同じく、1タブの例外で残りと
        # 復元を止めず、失敗タブは保留印で表示時に描き直す
        errors: list[Exception] = []

        def render_one(tab_thread, view):
            try:
                self.render_thread_tab(tab_thread)
            except Exception as e:  # noqa: BLE001
                if view is not None:
                    view._font_rerender_pending = True
                errors.append(e)

        try:
            for tab_thread, view in now:
                if tab_thread is not thread:
                    render_one(tab_thread, view)
        finally:
            for group, widget in current:
                if widget is not None:
                    group.setCurrentWidget(widget)
            if active is not None:
                self.active_group = active
        # クリック元は最後に（表示中タブなら抽出注記等の
        # ステータス表示がそのタブのものになるように）
        source_view = next(
            (view for tab_thread, view in now
             if tab_thread is thread), None)
        render_one(thread, source_view)
        if errors:
            raise errors[0]

    # --- 返信ツリー（全タブ共通／別タブ） ---
    # 既定は全タブ共通状態 self._ref_tree。設定
    # ref_tree_in_new_tab オン時はビューごとの状態
    # view._ref_tree_state = (board_url, dat_name, number) を
    # 重複タブ側だけに持ち、元タブは書き換えない。
    def _ref_tree_in_new_tab(self) -> bool:
        return getattr(getattr(self, "settings", None),
                       "ref_tree_in_new_tab", False) is True

    @staticmethod
    def _view_ref_tree_state(view):
        state = getattr(view, "_ref_tree_state", None)
        if isinstance(state, tuple) and len(state) == 3 \
                and isinstance(state[0], str) \
                and isinstance(state[1], str) \
                and isinstance(state[2], int) \
                and not isinstance(state[2], bool) \
                and state[2] >= 1:
            return state
        return None

    def _ref_tree_source_view(self, thread, view=None):
        """操作元タブのビュー（ポップアップ等はスレの同一性で引く）。"""
        tabs = list(getattr(self, "tabs", {}).values())
        if view is not None and any(v is view for _t, v in tabs):
            return view
        context = getattr(self, "_gesture_context", None) or {}
        gesture_view = context.get("view")
        if gesture_view is not None and any(
                v is gesture_view for _t, v in tabs):
            return gesture_view
        if thread is not None:
            for tab_thread, tab_view in tabs:
                if tab_thread is thread:
                    return tab_view
        group = getattr(self, "active_group", None)
        current = group.currentWidget() if group is not None \
            else None
        if current is not None and thread is not None and any(
                v is current and (t.board_url, t.dat_name) ==
                (thread.board_url, thread.dat_name)
                for t, v in tabs):
            return current
        return None

    def _ref_tree_for_view(self, thread, view=None):
        """このビューで効いている返信ツリー (board, dat, number)。"""
        if thread is None:
            return None
        source = self._ref_tree_source_view(thread, view) \
            if view is not None else view
        state = self._view_ref_tree_state(source)
        if state is not None and state[:2] == \
                (thread.board_url, thread.dat_name):
            return state
        ref_tree = getattr(self, "_ref_tree", None)
        if ref_tree is not None and ref_tree[:2] == \
                (thread.board_url, thread.dat_name):
            return ref_tree
        return None

    def _ref_tree_tab_thread(self, view, fallback=None):
        for tab_thread, tab_view in list(
                getattr(self, "tabs", {}).values()):
            if tab_view is view:
                return tab_thread
        return fallback

    def _sync_ref_tree_title(self, thread, view) -> None:
        sync_title = getattr(self, "_sync_thread_tab_title", None)
        if sync_title is not None and thread is not None \
                and view is not None:
            sync_title(thread, view)

    def _any_ref_tree(self) -> bool:
        if getattr(self, "_ref_tree", None) is not None:
            return True
        return any(self._view_ref_tree_state(view) is not None
                   for _t, view in list(
                       getattr(self, "tabs", {}).values()))

    def clear_ref_tree_on_reload(self, thread=None) -> bool:
        """明示的なリロードで返信ツリーを解除する（既定動作）。

        全タブ共通分と別タブ分の両方を、そのスレ分だけ消す。
        オートリロードとスレを開く通常経路では呼ばない。
        解除したら True。
        """
        cleared = False
        ref_tree = getattr(self, "_ref_tree", None)
        if ref_tree is not None and (thread is None or
                ref_tree[:2] == (thread.board_url,
                                 thread.dat_name)):
            self._ref_tree = None
            cleared = True
        for tab_thread, view in list(
                getattr(self, "tabs", {}).values()):
            state = self._view_ref_tree_state(view)
            if state is None:
                continue
            if thread is not None and state[:2] != \
                    (thread.board_url, thread.dat_name):
                continue
            view._ref_tree_state = None
            self._sync_ref_tree_title(tab_thread, view)
            cleared = True
        if cleared and thread is not None and thread.res_list:
            self._rerender_same_thread_tabs(thread)
        return cleared

    def toggle_ref_tree(self, number: int, thread=None,
                        view=None) -> None:
        """レス番号右クリック: そのレス起点の返信ツリー表示を切替。

        同じレスをもう一度右クリックすると全表示に戻る。
        thread は右クリック元ビューのスレ（分離・分割・重複タブ
        対策。無指定なら表示中スレ）。設定
        ref_tree_in_new_tab オン時は元タブを変えず新しいタブで
        開き、そのタブでの再操作は同じタブ内で切り替える。
        """
        if thread is None:
            thread = self.current_thread
        if thread is None:
            self.statusBar().showMessage(
                "返信ツリーを表示するスレッドがありません")
            return
        key = (thread.board_url, thread.dat_name, number)
        source_view = self._ref_tree_source_view(thread, view)
        view_state = self._view_ref_tree_state(source_view)
        if view_state is not None and view_state[:2] == key[:2]:
            # 別タブ返信ツリータブでの再操作（設定をオフに戻した
            # 後に残った分も含む）はそのタブだけで切り替える
            tab_thread = self._ref_tree_tab_thread(
                source_view, fallback=thread)
            if view_state == key:
                source_view._ref_tree_state = None
                self._sync_ref_tree_title(tab_thread, source_view)
                self.render_thread_tab(tab_thread)
                self.statusBar().showMessage(
                    "返信ツリー表示を解除しました")
            else:
                source_view._ref_tree_state = key
                self._sync_ref_tree_title(tab_thread, source_view)
                self.render_thread_tab(tab_thread)
            return
        if getattr(self, "_ref_tree", None) == key:
            self._ref_tree = None
            self._rerender_same_thread_tabs(thread)
            self.statusBar().showMessage("返信ツリー表示を解除しました")
            return
        if self._ref_tree_in_new_tab():
            # 全タブ共通の返信ツリーが残っていたら先に解除する
            # （設定を途中でオンにした場合。元タブ含め全表示へ
            # 戻してから別タブで開く）
            ref_tree = getattr(self, "_ref_tree", None)
            if ref_tree is not None and ref_tree[:2] == key[:2]:
                self._ref_tree = None
                self._rerender_same_thread_tabs(thread)
            target_view = self.open_thread_new_tab(thread)
            target_thread = self._ref_tree_tab_thread(
                target_view, fallback=thread)
            target_view._ref_tree_state = key
            self._sync_ref_tree_title(target_thread, target_view)
            self.render_thread_tab(target_thread)
            self.statusBar().showMessage(
                f">>{number} の返信ツリーを新しいタブで開きました"
                "（リロードで解除）")
            return
        self._ref_tree = key
        self._rerender_same_thread_tabs(thread)

    def _tree_collapse_context(self, thread: Thread, view=None):
        """このスレの現在の表示文脈と実効表示モードを返す。

        戻り値 (context, view_mode)。context は折りたたみ状態の
        キーで、ツリー表示でないときは None。絞り込みの優先順位は
        render_thread_tab と同じ（返信ツリー＞抽出＞人気レス）で、
        効いていない絞り込みは文脈に入れない。文脈が変われば
        折りたたみは別扱いになるので、通常表示で畳んだ枝が抽出・
        返信ツリーの一致レスを隠すことはない。
        """
        from .tree import PLAIN_CONTEXT
        media = bool(getattr(self, "media_only", False))
        link = bool(getattr(self, "link_only", False))
        # 別タブ抽出タブはビューごとの状態、他は全タブ共通
        state_for = getattr(self, "_extract_state_for_view", None)
        if state_for is not None:
            extract_mode, _extract_q = state_for(view)
        else:
            extract_mode = getattr(self, "find_extract_mode", "none")
            _extract_q = ""
        ref_tree = self._ref_tree_for_view(thread, view)
        if ref_tree is not None:
            # 返信ツリーと検索抽出はANDで併用されるので、抽出の
            # 語・モード・オプションも文脈に入れる。入れないと
            # 語を変えたとき前の一致集合で畳んだ枝が新しい
            # 一致レスを隠したままになる
            extract_part = None
            if extract_mode in ("extract", "extract_tree"):
                extract_query = getattr(
                    self, "_extract_query", None)
                query = _extract_q or (
                    extract_query(view)
                    if callable(extract_query) else "")
                options = self.find_options() \
                    if callable(getattr(
                        self, "find_options", None)) else None
                extract_part = (
                    extract_mode, query,
                    options.mode if options is not None
                    else "normal",
                    options.multiword if options is not None
                    else "and",
                    options.width_insensitive
                    if options is not None else False)
            return ("ref", ref_tree[2], media, link,
                    extract_part), "tree"
        # 折りたたみ文脈には選択段階の実効閾値を入れる
        # （段階を変えたら前の文脈の折りたたみを引き継がない）
        popular = self.settings.popular_extract_threshold() \
            if getattr(self, "popular_only", False) else None
        if extract_mode in ("extract", "extract_tree"):
            # 抽出の材料は実行済みの語だけ。バーの未実行の語を
            # 文脈に入れると、再描画のたびに折りたたみ文脈が
            # 変わって畳んだ枝が勝手に開く／一致レスが隠れる
            extract_query = getattr(self, "_extract_query", None)
            query = _extract_q or (
                extract_query(view)
                if callable(extract_query) else "")
            # 検索方法を変えると同じ検索語でも一致集合が変わる。
            # 文脈に入れないと、前の一致集合で畳んだ枝が新しい
            # 一致レスを隠したままになる
            from .tree import extract_collapse_context
            options = self.find_options() \
                if callable(getattr(self, "find_options", None)) \
                else None
            context = extract_collapse_context(
                extract_mode, query, popular,
                options.mode if options is not None else "normal",
                options.multiword if options is not None else "and",
                options.width_insensitive
                if options is not None else False,
                media=media, link=link)
            view_mode = "tree" if extract_mode == "extract_tree" \
                else self.settings.res_view_mode
        elif popular is not None or media or link:
            context = ("popular", popular, media, link)
            view_mode = self.settings.res_view_mode
        else:
            context = PLAIN_CONTEXT
            view_mode = self.settings.res_view_mode
        if view_mode != "tree":
            return None, view_mode
        return context, view_mode

    def _collapsed_numbers(self, thread: Thread, view=None):
        """描画に渡す折りたたみ集合と実効表示モード。

        古い文脈（前回の抽出クエリ・返信ツリー起点等）はここで
        捨てる。通常表示の状態はスレごとに残るので、タブ切替・
        再読込・新着取得を挟んでも消えない。
        """
        from .tree import collapsed_for, prune_collapsed
        store = getattr(self, "_tree_collapsed", None)
        if not isinstance(store, dict):
            store = {}
            self._tree_collapsed = store
        context, view_mode = self._tree_collapse_context(
            thread, view=view)
        # 開いている別タブ抽出タブの折りたたみ文脈は、元タブ
        # （通常表示）の描画で捨てない
        keep = []
        for tab_thread, tab_view in list(
                getattr(self, "tabs", {}).values()):
            if (tab_thread.board_url, tab_thread.dat_name) != \
                    (thread.board_url, thread.dat_name):
                continue
            state_for = getattr(
                self, "_view_extract_state", None)
            if (state_for is not None
                    and state_for(tab_view) is not None) \
                    or self._view_ref_tree_state(
                        tab_view) is not None:
                keep.append(self._tree_collapse_context(
                    tab_thread, view=tab_view)[0])
        prune_collapsed(store, thread.board_url, thread.dat_name,
                        context, keep_contexts=keep)
        if context is None:
            return None, view_mode
        return collapsed_for(store, thread.board_url,
                             thread.dat_name, context), view_mode

    def toggle_tree_collapse(self, number: int, thread=None,
                             view=None) -> None:
        """ツリー表示の折りたたみ（▼/▶）を切り替える。

        thread はクリック元ビューのスレ。状態はスレ×文脈ごとに
        保持する（別スレで畳んでも前のスレの状態は消えない）。
        """
        if thread is None:
            thread = self.current_thread
        if thread is None:
            return
        context, _view_mode = self._tree_collapse_context(
            thread, view=view)
        if context is None:
            return
        from .tree import toggle_collapsed
        store = getattr(self, "_tree_collapsed", None)
        if not isinstance(store, dict):
            store = {}
            self._tree_collapsed = store
        toggle_collapsed(store, thread.board_url, thread.dat_name,
                         context, number)
        self._rerender_same_thread_tabs(thread)

    def reveal_collapsed_res(self, thread: Thread,
                             number: int, view=None) -> None:
        """ジャンプ先が折りたたみに隠れていたら祖先だけ展開する。

        >>N アンカーや数字キーで飛んでも、隠れたレスには
        scrollToAnchor が効かず無反応に見えるため。抽出・NGで
        表示対象外のレスはここでは復活させない。
        """
        context, _view_mode = self._tree_collapse_context(
            thread, view=view)
        if context is None:
            return
        from .tree import ancestors_of, collapsed_for
        store = getattr(self, "_tree_collapsed", None)
        if not isinstance(store, dict):
            return
        numbers = collapsed_for(store, thread.board_url,
                                thread.dat_name, context)
        # 描画と同じ絞り込み後集合の親関係で辿る。NGだけで
        # なく人気・検索・メディア抽出で親が欠けても返信先が
        # 次のアンカーへ繰り上がるため、抽出前の全レスで辿ると
        # 折りたたみ中の実際の親が展開されず無反応になる。
        # 絞り込み後集合は描画時にビューへ控えた表示レス番号
        visible = self.ng_filter.apply(
            thread.res_list,
            exempt_numbers=self._res_mark_numbers(thread)[2]) \
            if getattr(self, "ng_filter", None) is not None \
            else thread.res_list
        if view is None:
            view = next((v for t, v in
                         getattr(self, "tabs", {}).values()
                         if t is thread), None)
        shown = getattr(view, "_visible_res_numbers", None)
        if shown:
            visible = [r for r in visible if r.number in shown]
        hidden_by = [n for n in ancestors_of(visible, number)
                     if n in numbers]
        if not hidden_by:
            return
        for n in hidden_by:
            numbers.discard(n)
        if not numbers:
            store.pop((thread.board_url, thread.dat_name, context),
                      None)
        self._rerender_same_thread_tabs(thread)

    def render_current_thread(self) -> None:
        if self.current_thread is not None:
            self.render_thread_tab(self.current_thread)

    def _set_board_skin(self, board: Board, skin: str) -> None:
        self.board_customize.set_skin(board.url, skin)
        self.board_customize.save(self.config_dir / "brdcustomize.ini")
        self.statusBar().showMessage(
            f"板別スキン: {skin or '既定'}（開いているタブにも反映）")
        # その板のタブが現在タブとは限らない。表示中＋現在だけ
        # 即時描画し、非表示タブは表示時に新しいスキンで描く
        self._rerender_all_tabs()

    def _body_html_suffix(self, embed_images) -> tuple:
        """本文HTMLキャッシュキーの設定側材料（描画1回分）。

        ReplaceStr規則のtuple構築と画像補正版の確認を
        レスごとに繰り返さないよう、描画ループでは
        これを1回だけ作って渡す。
        """
        return (embed_images,
                self.settings.link_color,
                self.settings.anchor_link_color,
                self.ensure_image_replacer().version,
                tuple((rule.before, rule.after, rule.regex)
                      for rule in getattr(
                          getattr(self, "replacer", None),
                          "rules", []) or []))

    def _body_html_cached(self, body: str,
                          embed_images: bool | None = None,
                          _suffix=None) -> str:
        """本文HTML（ReplaceStr適用後）をキャッシュして返す。

        リロード・表示モード切替・設定反映のたびに1000レス分を
        作り直していた。本文と表示設定が同じなら結果も同じ
        なので、本文文字列をキーに使い回す（上限付き）。
        ポップアップは embed_images=False で呼ぶ（サムネイルを
        埋め込まずリンクだけ残すが、ReplaceStr は本表示と揃える）。
        """
        if embed_images is None:
            embed_images = self.settings.embed_images
        cache = getattr(self, "_body_html_cache", None)
        from .fastmode import profile_from_settings
        capacity = profile_from_settings(
            self.settings).body_html_cache
        if cache is None:
            from .perfcache import BoundedCache
            cache = self._body_html_cache = BoundedCache(capacity)
        elif cache.limit != capacity:
            cache.resize(capacity)
        if _suffix is None:
            _suffix = self._body_html_suffix(embed_images)
        key = (body, _suffix)
        hit = cache.get(key)
        if hit is not None:
            return hit
        replaced = self.replacer.apply(body)  # ReplaceStr.txt
        html = body_to_html(
            replaced, embed_images=embed_images,
            link_color=self.settings.link_color,
            anchor_link_color=self.settings.anchor_link_color,
            image_classifier=self.image_classifier)
        cache.put(key, html)
        return html

    def render_thread_tab(self, thread: Thread,
                          new_from: int | None = None,
                          scroll_to_latest: bool = False,
                          preserve_selection: bool = False) -> None:
        # 更新・抽出/ツリー切替・設定/スキン再適用で描き直す
        # スレのポップアップは古い内容になるので閉じる
        # （別スレのポップアップはそのまま）
        close_for = getattr(self, "_close_popups_for_thread", None)
        if close_for is not None:
            close_for(thread)
        self._step_log(f"render start res={len(thread.res_list)}")
        # open_tab がこのタブを前面化するので、描画前から表示中
        # だったかを先に取る（全タブ再描画で別タブの抽出注記が
        # ステータスバーに残らないように）
        was_current = getattr(self, "active_group", None) is not None \
            and thread is self.current_thread
        # open_tab の前面化でタブ切替が走っても、旧文書へ
        # ハイライトを当て直さない（描画後に当て直す）
        self._suppress_find_refresh = True
        try:
            view = self.open_tab(thread, activate=False)
        finally:
            self._suppress_find_refresh = False
        view._font_rerender_pending = False
        if getattr(view, "_lazy_pending", False):
            # 遅延タブへの明示描画は、空文書を描かず読み込みへ
            # 寄せる（読み込み完了時に描画される）
            self._ensure_lazy_tab_loaded(view)
            return
        # テーマ切替等の見た目だけの再描画では選択を保つ。
        # 控えた選択文字列と再描画後が一致するときだけ戻す
        # （内容が変わった文書へ古い位置を当てない）
        saved_selection = getattr(
            view, "_preserve_selection", None)
        view._preserve_selection = None
        if preserve_selection and saved_selection is None:
            cursor = view.textCursor()
            if cursor.hasSelection():
                saved_selection = (
                    cursor.selectionStart(),
                    cursor.selectionEnd(),
                    cursor.selectedText())
        # 取得で分かったタイトルをタブ／分離窓へ反映する
        # （タイトル無しで開いたタブが「スレッド」のまま残らない）
        sync_title = getattr(self, "_sync_thread_tab_title", None)
        if sync_title is not None:
            sync_title(thread, view)
        if not thread.res_list and thread.notice:
            view._visible_res_numbers = set()
            # 理由表示では抽出注記も消す（残すと抽出OFF後の
            # タブ切替で古い件数が復活する）
            view._filter_note = ""
            view.skin = self.skin
            view.set_skin_dirs([self.skin.folder, self.skin_dir])
            from .colors import (thread_font_style_block,
                                 thread_view_background,
                                 thread_view_font)
            _bg, _fg = self.skin.base_colors()
            view.set_skin_colors(
                thread_view_background(self.settings.area_styles)
                or _bg, _fg)
            _family, _size = thread_view_font(
                self.settings.area_styles, self.settings.font_size)
            view.set_thread_font(_family, _size)
            # 理由表示を挟んでも見ていた位置を失わない
            # （取得し直してレスが戻ったときに引き継ぐ）
            scroll_anchor = view.capture_scroll_anchor()
            # 理由表示へ差し替えたら旧ハイライトは残さない
            view.setExtraSelections([])
            # GIFサムネイル再生も旧文書の分を捨てる。残すと
            # 旧文書の画像位置で表示判定が続き、理由表示の
            # 裏で見えていないGIFを回し続ける（全体の設定は
            # 変えないので begin_view ではなく discard_view）
            _gif_player = self._gif_thumbnail_player()
            if _gif_player is not None:
                _gif_player.discard_view(view)
            # 理由表示へ差し替えたら旧文書のサムネイル溜め込み
            # と可視範囲取得も捨てる。残すと旧世代の未モザイク
            # 画像が文書リソースとして残り、NG追加・モザイク
            # 設定変更後の再取得でもしばらく見えてしまう
            view._thumbnail_context = None
            view.on_viewport_changed = lambda: None
            self._next_thumbnail_generation(view)
            view.setHtml(inject_style_block(
                "<html><body><div style='padding:16px'>"
                f"<h3>{_html.escape(thread.notice)}</h3>"
                f"<p>{_html.escape(thread.title)}</p>"
                "</div></body></html>",
                thread_font_style_block(_family, _size)))
            view.restore_scroll_anchor(
                scroll_anchor, defer_if_no_anchor=True)
            return
        # 自分／返信／重要レス判定。重要レスはNGあぼーん対象外
        my_posts, replies, marked = self._res_mark_numbers(thread)
        visible = self.ng_filter.apply(
            thread.res_list, exempt_numbers=marked)
        # 被アンカー数は人気レス抽出と色分けで同じ数え方を共有する
        from .tree import anchor_counts
        counts = anchor_counts(thread.res_list)
        # レス番号右クリックの返信ツリー（人気レス・検索抽出より優先。
        # NGで隠れたレスはツリーでも復活しない）
        ref_tree = self._ref_tree_for_view(thread, view)
        ref_root = None
        if ref_tree is not None:
            if ref_tree[2] not in {r.number for r in visible}:
                # 起点が透明あぼーん等で消えたら返信ツリーを
                # 解除する。残すと真っ白のまま右クリックで
                # 解除もできなくなる。別タブ分はそのタブだけ、
                # 全タブ共通分は共通分だけを消す
                if self._view_ref_tree_state(view) == ref_tree:
                    view._ref_tree_state = None
                    self._sync_ref_tree_title(thread, view)
                elif getattr(self, "_ref_tree", None) == ref_tree:
                    self._ref_tree = None
            else:
                ref_root = ref_tree[2]
                from .findquery import extract_numbers
                keep = extract_numbers(
                    visible, {ref_root}, tree=True)
                visible = [r for r in visible if r.number in keep]
        popular_applied = ref_root is None and bool(
            getattr(self, "popular_only", False))
        popular_threshold = None
        if popular_applied:
            # 選択段階の閾値（被アンカー色分けと同じ段階）。
            # 重要レス（marked）はNG除外のままだが、人気抽出の
            # 条件自体は免除しない（抽出は表示の絞り込み）
            popular_threshold = \
                self.settings.popular_extract_threshold()
            visible = [r for r in visible
                       if counts.get(r.number, 0)
                       >= popular_threshold]
        # 画像・動画レス抽出。人気レス・返信ツリー・検索抽出と
        # AND で併用でき、NGで隠れたレスは復活しない。判定は
        # ReplaceStr 適用後の本文（表示と同じ材料）で行う。
        # 生本文で判定すると、伏せた画像URLのレスが抽出に残り、
        # ttp:// 補完で表示される画像が抽出から漏れる
        media_only = bool(getattr(self, "media_only", False))
        if media_only:
            replacer = getattr(self, "replacer", None)
            visible = [
                r for r in visible
                if has_image_or_video(
                    replacer.apply(r.body) if replacer is not None
                    else r.body,
                    classifier=self.image_classifier)]
        # リンクレス抽出。人気・画像動画・返信ツリー・検索抽出と
        # AND で併用でき、NGで隠れたレスは復活しない。判定は
        # ReplaceStr 適用後の本文（表示と同じ材料）で行うので、
        # 伏せたURLのレスは残らず、補完でリンク化したURLは拾う。
        # アンカー >>N だけのレスは has_link が対象外にする
        link_only = bool(getattr(self, "link_only", False))
        if link_only:
            replacer = getattr(self, "replacer", None)
            visible = [
                r for r in visible
                if has_link(
                    replacer.apply(r.body) if replacer is not None
                    else r.body)]
        # 検索抽出（抽出／抽出＋ツリー）。NG・人気レス抽出と併用でき、
        # NGで隠れたレスは抽出でも復活しない。別タブ抽出タブは
        # ビューごとの状態で描き、元タブは通常表示のまま
        state_for = getattr(self, "_extract_state_for_view", None)
        if state_for is not None:
            extract_mode, extract_q = state_for(view)
        else:
            extract_mode = getattr(self, "find_extract_mode", "none")
            extract_q = ""
        in_extract_tab = getattr(
            self, "_view_extract_state", None) is not None \
            and self._view_extract_state(view) is not None
        # 折りたたみはスレ×文脈ごと（通常表示の状態が抽出・返信
        # ツリーの一致レスを隠さない）。実効モードもここで決める
        collapsed_numbers, view_mode = self._collapsed_numbers(
            thread, view=view)

        def displayed_count() -> int:
            # 折りたたみで隠れた分を「表示」に数えない
            if view_mode == "tree" and collapsed_numbers:
                from .tree import tree_rows
                return len(tree_rows(visible, collapsed_numbers))
            return len(visible)

        extract_note = ""
        if ref_root is not None:
            extract_note = (
                f">>{ref_root} の返信ツリー: "
                f"表示{displayed_count()}レス"
                "（リロードまたはレス番号右クリックで解除）")
        elif extract_mode in ("extract", "extract_tree"):
            from .findquery import extract_numbers
            # 検索バーの現在値ではなく実行済みの語で抽出する。
            # インクリメンタルOFFで語を書き換えただけの状態で
            # 新着・設定反映の再描画が走っても、未実行の語で
            # 勝手に抽出し直さない（Enter/抽出ボタンで実行）
            extract_query = getattr(self, "_extract_query", None)
            matcher = self._find_matcher(
                extract_q or (extract_query(view)
                              if callable(extract_query) else ""))
            if matcher.error:
                extract_note = matcher.error
            elif not matcher.usable:
                extract_note = "抽出する検索語がありません"
            else:
                # 本文は ReplaceStr 適用後で判定する（メディア
                # 判定・表示と揃える。生本文だと伏せた語が
                # 一致・件数に漏れ、補完後の語が一致しない）
                replacer = getattr(self, "replacer", None)

                def _search_text(r) -> str:
                    body = replacer.apply(r.body) \
                        if replacer is not None else r.body
                    return (f"{r.name} {r.mail} {r.date_id} "
                            f"{body_to_text(body)}")

                matched = {r.number for r in visible
                           if matcher.matches(_search_text(r))}
                keep = extract_numbers(
                    visible, matched,
                    tree=extract_mode == "extract_tree")
                visible = [r for r in visible if r.number in keep]
                label = "抽出＋返信ツリー" \
                    if extract_mode == "extract_tree" else "抽出"
                if in_extract_tab:
                    label = f"別タブ{label}"
                extract_note = (
                    f"{label}「{matcher.query}」: 一致{len(matched)}レス"
                    f"／表示{displayed_count()}レス"
                    + ("（一致なし。抽出ボタンをもう一度押すと"
                       "全表示に戻ります）" if not matched else ""))
        if media_only:
            # 件数・0件理由は全条件（人気・返信ツリー・検索
            # 抽出・折りたたみ）を適用した最終表示基準にする。
            # 途中の数だと併用時に実表示と食い違い、交わりが
            # 0件のときに「画像レスが無い」と誤って帰属する
            combined = ref_root is not None or popular_applied \
                or link_only \
                or extract_mode in ("extract", "extract_tree")
            shown = displayed_count()
            if shown:
                media_note = (
                    f"画像・動画レス抽出: 表示{shown}レス"
                    + ("（他条件とのAND）" if combined else ""))
            elif combined:
                media_note = (
                    "画像・動画レス抽出: 現在の条件に合う"
                    "画像・動画レスはありません（他条件とのAND）")
            else:
                media_note = (
                    "画像・動画レス抽出: 画像・動画を含む"
                    "レスはありません")
            extract_note = (f"{extract_note}／{media_note}"
                            if extract_note else media_note)
        if link_only:
            # 件数・0件理由は全条件適用後の最終表示基準
            # （メディア注記と同じ考え方）
            combined = ref_root is not None or popular_applied \
                or media_only \
                or extract_mode in ("extract", "extract_tree")
            shown = displayed_count()
            if shown:
                link_note = (
                    f"リンクレス抽出: 表示{shown}レス"
                    + ("（他条件とのAND）" if combined else ""))
            elif combined:
                link_note = (
                    "リンクレス抽出: 現在の条件に合う"
                    "リンクを含むレスはありません（他条件とのAND）")
            else:
                link_note = (
                    "リンクレス抽出: リンクを含む"
                    "レスはありません")
            extract_note = (f"{extract_note}／{link_note}"
                            if extract_note else link_note)
        if popular_applied:
            # 件数・0件理由は全条件適用後の最終表示基準
            # （メディア・リンク注記と同じ考え方）。返信ツリー
            # 中は popular_applied が False なので出ない
            from .popular import popular_note
            combined = media_only or link_only \
                or extract_mode in ("extract", "extract_tree")
            note = popular_note(
                getattr(self.settings, "popular_stage", 2),
                popular_threshold, displayed_count(),
                combined=combined)
            extract_note = (f"{extract_note}／{note}"
                            if extract_note else note)
        # タブ切替で前タブの件数がステータスバーに残らないよう、
        # このビューの注記を覚えて切替時に出し直す
        view._filter_note = extract_note
        # ジャンプ先が抽出・NG等で表示対象外なら理由を出せるよう
        # このビューの表示レス番号を覚える
        view._visible_res_numbers = {r.number for r in visible}
        body_html = {}
        _suffix = self._body_html_suffix(
            self.settings.embed_images)
        for r in visible:
            body_html[r.number] = self._body_html_cached(
                r.body, _suffix=_suffix)
        view_thread = Thread(board_url=thread.board_url,
                             dat_name=thread.dat_name, title=thread.title,
                             res_list=visible)
        # 板別スキン（brdcustomize.ini の skin=）。
        # CustomSkin.ini のセクション名（大文字小文字違い可）か、
        # スキンフォルダの兄弟フォルダ（Res.html あり）。
        skin = self.skin
        custom = self.board_customize.for_board(thread.board_url)
        if custom.skin:
            from .skin import load_custom_skins
            custom_skins = load_custom_skins(
                self.skin_dir, theme=self.settings.theme)
            section = next(
                (name for name in custom_skins
                 if name.lower() == custom.skin.lower()), None)
            if section is not None:
                skin = custom_skins[section]
            else:
                sibling = find_child_dir(
                    self.skin_dir.parent, custom.skin)
                if sibling is not None and has_res_html(sibling):
                    candidate = Skin(sibling,
                                     theme=self.settings.theme)
                    if candidate.is_valid:
                        skin = candidate
        # ポップアップ（PopupRes）とスキン内ローカル画像で
        # このスレに効いているスキンを使えるよう保持する
        view.skin = skin
        view.set_skin_dirs([skin.folder, self.skin.folder,
                            self.skin_dir])
        # 背景色・基本文字色は文書だけでなくビューにも当てる
        # （テーマ QSS にビューポートを塗り戻されないように）
        from .colors import thread_view_background
        view_bg = thread_view_background(self.settings.area_styles)
        skin_bg, skin_fg = skin.base_colors()
        view.set_skin_colors(view_bg or skin_bg, skin_fg)
        prev_read = self.read_state.read_count(thread.board_url,
                                               thread.dat_name)
        # 手動しおりがあれば既読位置の自動しおりより優先。
        # 解除すると自動しおりに戻る（readstate.effective_bookmark）。
        # ただし「ここまで読んだ」区切りの表示設定がオフ
        # （既定）なら自動・手動とも出さない。しおり自体は
        # 保存されたまま残り、オンに戻すと表示される
        _bookmark_of = getattr(self.read_state, "bookmark", None)
        manual_bookmark = _bookmark_of(
            thread.board_url, thread.dat_name) \
            if _bookmark_of is not None else None
        bookmark_at = effective_bookmark(
            manual_bookmark, prev_read, thread.res_count) \
            if getattr(self.settings, "show_read_bookmark",
                       False) is True else None
        from .colors import date_id_font as _date_id_font
        _date_family, _date_size = _date_id_font(
            self.settings.area_styles)
        html = skin.render_thread(
            view_thread, body_html, new_from=new_from,
            bookmark_at=bookmark_at,
            view_mode=view_mode,
            total_count=max(thread.res_count, len(thread.res_list)),
            id_color_rules=self._id_color_rules(),
            id_counts=count_ids(thread.res_list),
            id_ordinals=self._id_ordinals(thread),
            anchor_counts=counts,
            my_post_numbers=my_posts, reply_numbers=replies,
            marked_numbers=marked,
            anchor_color_rules=self._anchor_color_rules(),
            link_color=self.settings.link_color,
            id_base_color=self.settings.id_base_color,
            background_override=view_bg or "",
            collapsed_numbers=collapsed_numbers,
            date_font_family=_date_family,
            date_font_size=_date_size)
        if extract_note and not visible:
            html = html.replace(
                "</body></html>",
                f'<div class="extract-note">'
                f'{_html.escape(extract_note)}</div>'
                "</body></html>", 1)
        if view_bg:
            # 背景色は設定で上書き（文字色はスキンのまま）。
            # スキンの body スタイルより後に効くよう最後に差し込む
            html = inject_style_block(
                html, f"<style>body{{background-color:{view_bg}}}"
                      "</style>")
        # フォント（種類・サイズ）は設定がスキンより優先される
        # （Jane 仕様: 大きさは表示設定）。従来は font_size!=15 の
        # ときだけ body{font-size} を入れていたが、Qt のリッチ
        # テキストでは body 指定だけでは dt/dd/div の中身に効かず、
        # 既定15pxでもアプリフォント13pxのまま描かれていた。
        # 本文要素へ直接指定する注入CSSと文書既定フォントの
        # 両方で当てる。色・フォント設定のスレビュー行で
        # 種類/サイズを指定していればそちらが実効値になる
        from .colors import (strip_skin_font_attrs,
                             thread_font_style_block,
                             thread_view_font)
        family, size = thread_view_font(
            self.settings.area_styles, self.settings.font_size)
        # スキンの <font face=/size=> は注入CSS（dd 等への指定）
        # より内側で効くため、Res にだけ face があるスキンでは
        # 設定フォントが通常レスに効かず新着レスだけ効く、と
        # 食い違っていた。種類は設定指定時、サイズは常時
        # （表示設定/Ctrl+ホイールが実効値）設定を優先させる
        html = strip_skin_font_attrs(
            html, strip_family=bool(family), strip_size=True)
        html = inject_style_block(
            html, thread_font_style_block(family, size))
        view.set_thread_font(family, size)
        # 見ていた位置はピクセル値でなくレス番号基準で保持する。
        # setHtml 直後はレイアウト未確定で、ピクセル値を戻すと
        # 最大値に切り詰められて数十レス戻ってしまうため。
        # 新着が無い再描画でも位置は動かない
        scroll_anchor = view.capture_scroll_anchor()
        view.setHtml(html)
        # 優先順位: 最新レス追従（新着チェック・再読み込みの
        # follow_latest）＞ 前回閲覧位置（新規タブの初回描画）
        # ＞ 現在位置の保持。抽出・返信ツリー・人気レス表示中は
        # 前回位置を当てず、全表示に戻った描画まで保留する。
        # 明示ジャンプ（検索・アンカー）は描画後に来て上書きする
        filtered = ref_root is not None or extract_mode in (
            "extract", "extract_tree") or bool(
                getattr(self, "popular_only", False)) or media_only \
            or link_only
        # 抽出表示中のスクロール位置を元スレの閲覧位置として
        # 記録しないための印（記録側が見る）
        view._render_filtered = filtered
        if scroll_to_latest and not view.isVisible():
            # 非表示タブへの最新追従（全タブ新着チェック・
            # 右クリック更新）で、まだ見ていないタブの復元位置／
            # 見ていた位置を末尾で潰さない。表示中タブの追従は
            # 従来通り。非表示側は位置保持として描く
            scroll_to_latest = False
        if scroll_to_latest:
            self._cancel_view_position_restore(view)
            # 最新レスへ移動して固定する（画像読み込み完了や
            # レイアウト確定で文書が伸びても末尾に張り付く）
            view.scroll_to_latest(defer_if_no_anchor=not visible)
        else:
            restore_anchor, restore_note = \
                self._take_view_position_restore(
                    view, thread, filtered=filtered)
            if restore_anchor is not None:
                view.restore_scroll_anchor(
                    restore_anchor, defer_if_no_anchor=not visible)
                if restore_note and was_current:
                    self.statusBar().showMessage(restore_note)
            else:
                # 抽出0件・人気レス0件など表示レスが無いときは位置を
                # 当てず保留し、全表示に戻したときに引き継ぐ
                view.restore_scroll_anchor(
                    scroll_anchor, defer_if_no_anchor=not visible)
        # 実行済み検索だけを当て直す。検索バーに残っているだけの
        # 語を読み込み時に勝手に検索したり、setHtml 後も残る旧
        # ハイライトが無関係な文字列を光らせたりしない
        refresh = getattr(self, "_refresh_find_highlight", None)
        if refresh is not None:
            refresh(view, thread)
        else:
            view.setExtraSelections([])
        if saved_selection is not None:
            start, end, text = saved_selection
            plain = view.toPlainText()
            # QTextCursor の位置は段落区切りを1文字と数える。
            # toPlainText の改行も1文字なのでそのまま比べられる
            if 0 <= start < end <= len(plain) and \
                    plain[start:end].replace(
                        "\n", "\u2029") == text:
                from PySide6.QtGui import QTextCursor
                bar = view.verticalScrollBar()
                scroll_value = bar.value()
                cursor = view.textCursor()
                cursor.setPosition(start)
                cursor.setPosition(
                    end, QTextCursor.MoveMode.KeepAnchor)
                view.setTextCursor(cursor)
                # カーソル可視化でスクロールが跳ばないよう戻す
                bar.setValue(scroll_value)
        if extract_note and was_current:
            self.statusBar().showMessage(extract_note)
            self._filter_note_shown = True
        if self.settings.embed_images:
            # 表示中レス分だけ（NG・抽出・折りたたみで隠れた分は
            # 取らない。隠れた分が取得上限を先に消費すると、
            # 後方の表示中レスのサムネイルが欠ける）
            thumb_res = visible
            if view_mode == "tree" and collapsed_numbers:
                from .tree import tree_rows
                thumb_res = [row["res"] for row in
                             tree_rows(visible, collapsed_numbers)]
            self._load_inline_thumbnails(
                view, thread, visible_res=thumb_res)
        else:
            # サムネイル埋め込みを切ったらGIF再生も止める
            # （_load_inline_thumbnails が呼ばれないため明示）
            _gif_player = self._gif_thumbnail_player()
            if _gif_player is not None:
                _gif_player.begin_view(view, None, False)
            # 可視範囲取得の候補も捨て、待ち行列の旧世代分を
            # 開始させない（スクロールで復活しない）
            view._thumbnail_context = None
            view.on_viewport_changed = lambda: None
            self._next_thumbnail_generation(view)
