"""タブ色の状態判定と反映（MainWindowミックスイン）。

スレタブ（thread_tabs/thread_tabs_b/多段ボタン）と板タブに、
状態（読み込み中・新着あり等）に応じた色を付ける。
文字色(Style型)は setTabTextColor、マーク(View型)は色付き●の
アイコン（多段ボタンもアイコン）で表す。タブロックの🔒は
多段ボタンのテキスト側に残るので競合しない。

状態の材料:
- 読み込み中: _refreshing_threads / _loading_boards
- ログ破損: Thread.log_broken（取得失敗・空dat。notice文言でも代替判定）
- 書き込み不可: Thread.dat_dropped（DAT落ち・過去ログ）か1000レス到達
- 未取得あり: subject等の既知レス数が取得済みレス数より多い／未取得
- 新着あり: 取得済みで既読より多い（subject更新で既知数が増えた場合含む）
- 重要レスあり: 未読レスの中に被アンカー数が人気レス閾値以上のもの
  （新着の部分集合なので新着より優先する）
- オートリロード中: オートリロードONで表示中のスレ（板は現在の板）
- 板タブの新着あり: refresh のたびに再計算する。材料は板ごとの
  subject スナップショット（_board_thread_counts、_show_subject が
  保持）＋開いているスレタブの未読。現在板はスナップショットが
  無くても board_threads がその板のものならそれで再計算する。
  スナップショットも一覧も無い板は、開いているタブの未読で
  点けることはできても、消す材料が無いので点灯は残す
"""

from __future__ import annotations

from .list_order import has_fetched_unread
from .tabcolors import (TAB_STATE_LABELS, board_tab_state,
                        default_text_color, resolve_tab_color,
                        sanitize_tab_colors, thread_tab_state)

# 1000レス到達で書き込み不可（5chのスレ上限）
_RES_LIMIT = 1000


class TabColorOpsMixin:
    # --- 状態判定 ---
    def _thread_tab_state(self, thread, active: bool) -> str:
        key = (thread.board_url, thread.dat_name)
        loading = key in getattr(self, "_refreshing_threads", set())
        notice = getattr(thread, "notice", "") or ""
        log_broken = bool(getattr(thread, "log_broken", False)) or (
            not thread.res_list and bool(notice)
            and "DAT落ち" not in notice)
        total = max(thread.res_count or 0, len(thread.res_list))
        write_ng = bool(getattr(thread, "dat_dropped", False)) \
            or "DAT落ち" in notice or total >= _RES_LIMIT
        read = self.read_state.read_count(
            thread.board_url, thread.dat_name)
        fetched = len(thread.res_list)
        unread = total - read if read > 0 and fetched else 0
        unfetched = total > fetched or (
            not fetched and not notice and read == 0)
        important = False
        if unread > 0:
            important = self._has_important_unread(thread, read)
        auto = bool(getattr(self.settings, "auto_reload", False)) \
            and thread is getattr(self, "current_thread", None)
        return thread_tab_state(
            loading=loading, log_broken=log_broken, write_ng=write_ng,
            unfetched=unfetched, unread=unread, important=important,
            auto_reload=auto)

    def _has_important_unread(self, thread, read: int) -> bool:
        """未読レスに被アンカー数が人気レス閾値以上のものがあるか。

        anchor_counts は全レス走査になるので、レス数が変わるまで
        スレごとにキャッシュする（タブ色は定期的に再判定するため）。
        """
        cache = getattr(self, "_important_cache", None)
        if cache is None:
            cache = self._important_cache = {}
        key = (thread.board_url, thread.dat_name)
        stamp = (len(thread.res_list), read,
                 self.settings.popular_threshold)
        hit = cache.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        from .tree import anchor_counts
        counts = anchor_counts(thread.res_list)
        threshold = self.settings.popular_threshold
        result = any(count >= threshold
                     for number, count in counts.items()
                     if number > read)
        cache[key] = (stamp, result)
        return result

    def _sync_board_unread(self) -> None:
        """板タブ「新着あり」を現在の材料で再計算する。

        以前は _show_subject のときだけ _board_unread を更新して
        いたため、スレを読んで既読化しても板タブが点いたまま
        残り、逆に開いているスレに新着が来ても板タブが
        点かなかった。refresh（定期タイマー含む）のたびに、
        板ごとの subject スナップショットと開いているスレタブの
        未読から当て直す。既読は read_state の現在値で見るので、
        読み終われば消える。

        スナップショットが無い板は現在板の board_threads
        （その板のものと確認できた場合だけ）で代用する。
        どちらも無い板は消す材料が無いので、開いているタブの
        未読で点けるだけにして、既存の点灯は残す。
        """
        unread_map = getattr(self, "_board_unread", None)
        if not isinstance(unread_map, dict):
            unread_map = self._board_unread = {}
        read_state = getattr(self, "read_state", None)
        if read_state is None:
            return
        # 開いているスレタブ（分割・分離ウィンドウ含む。tabs に
        # 残っているもの）の未読がある板
        open_unread: set[str] = set()
        for thread, _view in list(getattr(self, "tabs", {}).values()):
            board_url = getattr(thread, "board_url", "")
            if not board_url:
                continue
            total = max(thread.res_count or 0,
                        len(thread.res_list or []))
            if has_fetched_unread(
                    read_state.read_count(board_url, thread.dat_name),
                    total):
                open_unread.add(board_url)
        snapshots = getattr(self, "_board_thread_counts", None) or {}
        for board_url, counts in snapshots.items():
            unread_map[board_url] = board_url in open_unread or any(
                has_fetched_unread(
                    read_state.read_count(board_url, dat_name), count)
                for dat_name, count in counts)
        # 現在板でスナップショットが無い場合は board_threads で
        # 再計算する（別板の一覧が残っている間は使わない）
        current = getattr(self, "current_board", None)
        if current is not None and current.url not in snapshots:
            entries = [t for t in
                       getattr(self, "board_threads", None) or []
                       if getattr(t, "board_url", "") == current.url]
            if entries:
                unread_map[current.url] = \
                    current.url in open_unread or any(
                        has_fetched_unread(
                            read_state.read_count(current.url,
                                                  t.dat_name),
                            t.res_count or 0)
                        for t in entries)
        # 材料の無い板でも、開いているタブの未読では点ける
        for board_url in open_unread:
            unread_map[board_url] = True

    def _board_tab_state(self, board) -> str:
        loading = board.url in getattr(self, "_loading_boards", set())
        has_unread = bool(getattr(self, "_board_unread", {})
                          .get(board.url))
        auto = bool(getattr(self.settings, "auto_reload", False)) \
            and self.current_board is not None \
            and board.url == self.current_board.url
        return board_tab_state(loading=loading, has_unread=has_unread,
                               auto_reload=auto)

    # --- 見た目の解決 ---
    def _tab_appearance(self, state: str, active: bool):
        """(文字色, マーク色 or None, 状態ラベル) を返す。

        文字色(Style型): 文字色=状態色、マークなし。
        マーク(View型): 文字色=テーマ既定、マーク色=状態色
        （デフォルト状態ではマークを付けない）。
        """
        colors = sanitize_tab_colors(
            getattr(self.settings, "tab_colors", {}))
        theme = getattr(self.settings, "theme", "light")
        state_color = resolve_tab_color(colors, theme, active, state)
        label = TAB_STATE_LABELS.get(state, state)
        if colors["display"] == "mark":
            mark = state_color if state != "default" else None
            return default_text_color(theme, active), mark, label
        return state_color, None, label

    def _thread_tab_appearance(self, group, index: int):
        """多段タブボタン用コールバック（index -> 見た目）。"""
        if group is None or not 0 <= index < group.count():
            return None
        view = group.widget(index)
        thread = next((t for t, v in self.tabs.values() if v is view),
                      None)
        if thread is None:
            return None
        active = index == group.currentIndex()
        return self._tab_appearance(
            self._thread_tab_state(thread, active), active)

    def _board_tab_appearance(self, index: int):
        if not 0 <= index < len(self.open_boards):
            return None
        board = self.open_boards[index]
        active = index == self.board_tabs.currentIndex()
        return self._tab_appearance(
            self._board_tab_state(board), active)

    # --- 反映 ---
    @staticmethod
    def _mark_icon(color: str):
        """色付き●のアイコン（キャッシュ付き）。"""
        cache = TabColorOpsMixin._mark_icon_cache
        icon = cache.get(color)
        if icon is None:
            from PySide6.QtCore import Qt
            from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
            pixmap = QPixmap(12, 12)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(1, 1, 10, 10)
            painter.end()
            icon = QIcon(pixmap)
            cache[color] = icon
        return icon

    _mark_icon_cache: dict = {}

    def _apply_native_tab(self, tabs, index: int, appearance) -> None:
        if appearance is None:
            return
        text_color, mark_color, _label = appearance
        from PySide6.QtGui import QColor, QIcon
        bar = tabs.tabBar()
        bar.setTabTextColor(index, QColor(text_color))
        bar.setTabIcon(index, self._mark_icon(mark_color)
                       if mark_color else QIcon())

    def refresh_tab_colors(self) -> None:
        """全タブ（スレ・板・左タブ・多段ボタン）へ状態色を当てる。

        起動直後などウィジェットが無い間は何もしない。
        状態は材料が変わるたびに再判定する（定期タイマー＋
        設定保存・テーマ切替・タブ切替・取得開始/終了で呼ぶ）。
        """
        if getattr(self, "thread_tabs", None) is None:
            return
        # 板タブの新着は古い dict を使い回さず、材料から当て直す
        self._sync_board_unread()
        # スレタブ（分割ビューの2グループとも）
        for group in (self.thread_tabs,
                      getattr(self, "thread_tabs_b", None)):
            if group is None:
                continue
            for index in range(group.count()):
                self._apply_native_tab(
                    group, index,
                    self._thread_tab_appearance(group, index))
        # 板タブ
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is not None:
            for index in range(board_tabs.count()):
                self._apply_native_tab(
                    board_tabs, index, self._board_tab_appearance(index))
        # 左タブ（板一覧/お気に入り）は状態なし。テーマ既定色だけ当てる
        # （theme.py の QTabBar::tab color を外した分）
        left_tabs = getattr(self, "left_tabs", None)
        if left_tabs is not None:
            theme = getattr(self.settings, "theme", "light")
            for index in range(left_tabs.count()):
                self._apply_native_tab(left_tabs, index, (
                    default_text_color(
                        theme, index == left_tabs.currentIndex()),
                    None, "デフォルト"))
        # 多段タブボタン（表示中は署名照合で、非表示中は表示時に反映）
        for bar in (getattr(self, "board_multi_bar", None),
                    getattr(self, "thread_multi_bar", None),
                    getattr(self, "thread_multi_bar_b", None)):
            if bar is not None:
                bar.refresh()
