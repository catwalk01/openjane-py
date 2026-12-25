"""板一覧の左端ホバー自動開閉とピン留め（MainWindowミックスイン）。

閉じている板一覧をメイン窓の左端ホバーで一時的に開き、
離れたら閉じる。縦バーが左端にあるときは、開く帯も
縦バーの左端に置く（右隣のコンテンツ側では開かない）。
ピン留め（固定表示）中は自動で閉じない。

一時表示の表示切替はペイン配置プリセットへ同期しない
（スレビューのみ配置でも配置自体は変えずに板一覧だけ
一時的に出す）。判定は boardhover の純粋ロジック。
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication


class BoardHoverMixin:
    # --- 初期化・設定 ---
    def init_board_hover(self) -> None:
        """タイマーと表示切替の監視を始め、ピン留めを当てる。

        ペイン配置と縦バーの適用後に呼ぶ（配置を正として
        隠れている板一覧へ、固定表示だけを上乗せする）。
        """
        if getattr(self, "_board_hover_timer", None) is not None:
            return
        self._board_hover_auto_opened = False
        self._board_hover_trigger_since = None
        self._board_hover_leave_since = None
        self._board_hover_applying = False
        self._board_hover_previous_tab_dock = None
        board = getattr(self, "board_dock", None)
        # 起動時にピン留め済みなら、配置で隠れていたかどうかを
        # 解除時に戻す先として控える
        self._board_pin_restore_hidden = bool(
            self._board_pinned()
            and board is not None
            and not board.isVisible())
        if board is not None:
            # visibilityChanged は QDockWidget の実在シグナル
            board.visibilityChanged.connect(
                self._on_board_dock_visibility_hover)
        timer = QTimer(self)
        from .boardhover import POLL_INTERVAL_MS
        timer.setInterval(POLL_INTERVAL_MS)
        # timeout は QTimer の実在シグナル
        timer.timeout.connect(self._poll_board_hover)
        self._board_hover_timer = timer
        timer.start()
        self._sync_board_hover_actions()
        self.apply_board_pin_after_layout(from_layout=True)

    def _board_edge_hover_enabled(self) -> bool:
        from .boardhover import sanitize_edge_hover
        return sanitize_edge_hover(
            getattr(self.settings, "board_list_edge_hover", True))

    def _board_pinned(self) -> bool:
        from .boardhover import sanitize_board_pinned
        return sanitize_board_pinned(
            getattr(self.settings, "board_list_pinned", False))

    def _sync_board_hover_actions(self) -> None:
        action = getattr(self, "board_edge_hover_action", None)
        if action is not None:
            checked = self._board_edge_hover_enabled()
            if action.isChecked() != checked:
                action.setChecked(checked)
        action = getattr(self, "board_pin_action", None)
        if action is not None:
            checked = self._board_pinned()
            if action.isChecked() != checked:
                action.setChecked(checked)

    def _save_board_hover_settings(self) -> bool:
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"板一覧の自動開閉設定を保存できませんでした: {e}"
                "（再起動で戻ります）")
            return False
        return True

    def _board_hover_trigger_label(self) -> str:
        # 実際の判定帯と同じ基準（左で見えている縦バーか）で言う
        if self._left_vertical_rect() is not None:
            return "縦バーの左端"
        return "ウィンドウの左端"

    def toggle_board_edge_hover_action(self) -> None:
        enabled = not self._board_edge_hover_enabled()
        self.settings.board_list_edge_hover = enabled
        self._sync_board_hover_actions()
        saved = self._save_board_hover_settings()
        if not enabled:
            # 一時表示中なら、フォーカス・メニュー・ドラッグで
            # 塞がっていない限りすぐ閉じる。塞がっている場合は
            # ポーリングが解けた後に閉じる（取り残さない）
            self._close_auto_board_if_safe()
        if saved:
            self.statusBar().showMessage(
                f"板一覧の左端ホバー自動開閉を"
                f"{'オンにしました' if enabled else 'オフにしました'}"
                + (f"（閉じているとき{self._board_hover_trigger_label()}"
                   "へマウスを寄せると開き、離れると閉じます）"
                   if enabled else ""))

    def toggle_board_pin_action(self) -> None:
        self._set_board_pinned(
            not self._board_pinned(), save=True, announce=True)

    def apply_board_hover_settings(
            self, previous_pinned: bool | None = None) -> None:
        """設定画面の保存結果を表示へ当てる。"""
        self._sync_board_hover_actions()
        pinned = self._board_pinned()
        if previous_pinned is not None \
                and bool(previous_pinned) != pinned:
            self._set_board_pinned(pinned, save=False, announce=False)
        elif pinned:
            self.apply_board_pin_after_layout()
        if not self._board_edge_hover_enabled():
            self._close_auto_board_if_safe()

    def reset_board_hover(self) -> None:
        """配置初期化用。一時表示の印を落として設定へ同期する。"""
        self._board_hover_auto_opened = False
        self._board_hover_trigger_since = None
        self._board_hover_leave_since = None
        self._board_hover_previous_tab_dock = None
        self._board_pin_restore_hidden = False
        self._sync_board_hover_actions()

    # --- ピン留め（固定表示） ---
    def _set_board_pinned(self, pinned: bool, save: bool,
                          announce: bool) -> None:
        board = getattr(self, "board_dock", None)
        was_pinned = self._board_pinned()
        self.settings.board_list_pinned = bool(pinned)
        if pinned and not was_pinned:
            # 解除時に戻す先: 隠れていた／一時表示だったなら
            # 解除で隠す。配置で見えていたなら解除後も見せる
            self._board_pin_restore_hidden = bool(
                board is not None
                and (not board.isVisible()
                     or getattr(self, "_board_hover_auto_opened",
                                False)))
        self._board_hover_auto_opened = False
        self._board_hover_trigger_since = None
        self._board_hover_leave_since = None
        if pinned:
            if board is not None:
                self._show_board_dock()
        elif was_pinned:
            self._unpin_board_dock()
        self._sync_board_hover_actions()
        saved = self._save_board_hover_settings() if save else True
        if announce and saved:
            self.statusBar().showMessage(
                "板一覧を固定表示（ピン留め）しました"
                "（左端ホバーでは閉じません）"
                if pinned else
                "板一覧の固定表示（ピン留め）を解除しました")

    def _unpin_board_dock(self) -> None:
        board = getattr(self, "board_dock", None)
        if board is None or board.isFloating():
            # 分離中の板一覧は解除しても勝手に隠さない
            self._board_pin_restore_hidden = False
            return
        if not getattr(self, "_board_pin_restore_hidden", False):
            return
        self._board_pin_restore_hidden = False
        if not board.isVisible():
            return
        if self._board_hover_blocked_close() \
                or self._cursor_in_board_keep_zone():
            # 使っている最中なら一時表示へ移し、離れたら閉じる
            self._board_hover_auto_opened = True
            self._board_hover_leave_since = None
            return
        self._hide_board_dock()

    def apply_board_pin_after_layout(
            self, from_layout: bool = False) -> None:
        """配置適用の後、ピン留め中なら板一覧を出し直す。

        スレビューのみ等の配置でも固定表示が勝つ。配置自体
        （pane_layout）と手動非表示の上書きは変えないので、
        ピン留めを解除すれば元の表示（非表示含む）へ戻る。
        """
        if not self._board_pinned():
            return
        board = getattr(self, "board_dock", None)
        if board is None or board.isFloating():
            return
        if from_layout:
            # 配置・上書きで隠れていた分だけ、解除時に隠し直す。
            # 配置切替で見える配置へ移ったら解除後も見せる
            self._board_pin_restore_hidden = not board.isVisible()
        self._board_hover_auto_opened = False
        if not board.isVisible():
            self._show_board_dock()

    # --- 表示切替（配置プリセットへ同期させない） ---
    def _show_board_dock(self) -> None:
        board = getattr(self, "board_dock", None)
        if board is None:
            return
        if not board.isVisible():
            # タブ化して裏に回っている場合は、戻す先のタブを
            # 控えてから前面へ出す（閉じるときタブ自体を
            # 消さないため）
            previous = None
            for dock in self.tabifiedDockWidgets(board):
                if dock.isVisible():
                    previous = dock
                    break
            self._board_hover_previous_tab_dock = previous
        self._board_hover_applying = True
        try:
            board.show()
            board.raise_()
        finally:
            self._board_hover_applying = False

    def _hide_board_dock(self) -> None:
        board = getattr(self, "board_dock", None)
        if board is None or not board.isVisible():
            return
        previous = getattr(
            self, "_board_hover_previous_tab_dock", None)
        self._board_hover_previous_tab_dock = None
        self._board_hover_applying = True
        try:
            if previous is not None \
                    and previous in self.tabifiedDockWidgets(board):
                # タブ化している場合は板一覧タブを消さず、
                # 元のタブを前面へ戻す
                previous.raise_()
            else:
                board.hide()
        finally:
            self._board_hover_applying = False

    def _on_board_dock_visibility_hover(self, visible: bool) -> None:
        """手動表示／非表示を一時表示・ピン留めへ同期する。

        ホバー・ピン・配置適用による切替は対象外。手動で
        出したら自動では閉じず、手動で閉じたらピン留めも
        解除する（閉じたのに固定表示の設定だけ残らない）。
        """
        if getattr(self, "_board_hover_applying", False):
            return
        if getattr(self, "_applying_pane_layout", False):
            return
        if getattr(self, "_app_closing", False):
            return
        if not self.isVisible() or self.isMinimized():
            return
        self._board_hover_auto_opened = False
        self._board_hover_trigger_since = None
        self._board_hover_leave_since = None
        self._board_hover_previous_tab_dock = None
        if visible:
            self._board_pin_restore_hidden = False
            return
        if self._board_pinned():
            self.settings.board_list_pinned = False
            self._board_pin_restore_hidden = False
            self._sync_board_hover_actions()
            if self._save_board_hover_settings():
                self.statusBar().showMessage(
                    "板一覧を閉じたため、固定表示（ピン留め）を"
                    "解除しました")

    # --- カーソル判定 ---
    def _widget_rect_in_window(self, widget):
        """ドック等の矩形をメイン窓座標 (x, y, w, h) で返す。"""
        if widget is None or not widget.isVisible() \
                or (hasattr(widget, "isFloating")
                    and widget.isFloating()):
            return None
        top_left = widget.mapTo(self, QPoint(0, 0))
        return (top_left.x(), top_left.y(),
                widget.width(), widget.height())

    def _left_vertical_rect(self):
        """左で見えている縦バーの矩形。無ければ None。"""
        vertical = getattr(self, "vertical_bars_dock", None)
        if vertical is None or vertical.isFloating() \
                or self.dockWidgetArea(vertical) \
                != Qt.DockWidgetArea.LeftDockWidgetArea:
            return None
        return self._widget_rect_in_window(vertical)

    def _cursor_in_board_keep_zone(self) -> bool:
        from .boardhover import cursor_in_keep_zone
        board = getattr(self, "board_dock", None)
        rect = self._widget_rect_in_window(board)
        if rect is None:
            return False
        pos = self.mapFromGlobal(QCursor.pos())
        if cursor_in_keep_zone(pos.x(), pos.y(), rect):
            return True
        # 開く帯（縦バーの左端）から板一覧へ移る途中で縦バーを
        # 横切っても閉じない。縦バーの右側へ抜けたら通常どおり
        # 離れた扱いになる
        return cursor_in_keep_zone(
            pos.x(), pos.y(), self._left_vertical_rect(), margin=0)

    def _board_hover_focus_inside(self) -> bool:
        board = getattr(self, "board_dock", None)
        focus = QApplication.focusWidget()
        return bool(board is not None and focus is not None
                    and (focus is board
                         or board.isAncestorOf(focus)))

    def _board_hover_blocked_close(self) -> bool:
        return bool(
            self._board_hover_focus_inside()
            or QApplication.activePopupWidget() is not None
            or QApplication.activeModalWidget() is not None
            or QApplication.mouseButtons()
            != Qt.MouseButton.NoButton
            or not self.isActiveWindow()
            or not self.isVisible()
            or self.isMinimized())

    def _close_auto_board_if_safe(self) -> None:
        if not getattr(self, "_board_hover_auto_opened", False):
            return
        if self._board_hover_blocked_close() \
                or self._cursor_in_board_keep_zone():
            return
        self._board_hover_auto_opened = False
        self._board_hover_leave_since = None
        self._hide_board_dock()

    def _poll_board_hover(self) -> None:
        from .boardhover import (cursor_in_keep_zone,
                                 cursor_in_trigger, decide_hover,
                                 trigger_zone)
        board = getattr(self, "board_dock", None)
        if board is None:
            return
        enabled = self._board_edge_hover_enabled()
        auto_opened = bool(
            getattr(self, "_board_hover_auto_opened", False))
        if not enabled and not auto_opened:
            return
        pinned = self._board_pinned()
        if pinned or (board.isVisible() and not auto_opened):
            # 固定表示・配置／手動で開いた板一覧は自動で閉じない
            return
        eligible = (not board.isFloating()
                    and self.dockWidgetArea(board)
                    == Qt.DockWidgetArea.LeftDockWidgetArea)
        global_pos = QCursor.pos()
        pos = self.mapFromGlobal(global_pos)
        # 縦バーが左端にあるときは開く帯もその左端に置く。
        # 右隣（コンテンツ側）や窓の左端では開かない
        vertical_rect = self._left_vertical_rect()
        zone = trigger_zone(
            vertical_rect[0]
            if vertical_rect is not None else None)
        # 開く帯の上下範囲はドック領域に限る（上部のメニュー／
        # ツールバー左端を狙ったときに開かない）
        if vertical_rect is not None:
            y_top = vertical_rect[1]
            y_bottom = vertical_rect[1] + vertical_rect[3]
        else:
            central = self.centralWidget()
            central_rect = self._widget_rect_in_window(central) \
                if central is not None else None
            # スレ一覧ドックが上にある配置ではその上端から
            listing_rect = self._widget_rect_in_window(
                getattr(self, "list_dock", None))
            tops = [rect[1] for rect in (central_rect, listing_rect)
                    if rect is not None]
            y_top = min(tops) if tops else 0
            y_bottom = self.height()
        in_trigger = cursor_in_trigger(
            pos.x(), pos.y() - y_top, max(0, y_bottom - y_top),
            zone)
        board_rect = self._widget_rect_in_window(board)
        in_keep = cursor_in_keep_zone(
            pos.x(), pos.y(), board_rect) or cursor_in_keep_zone(
                pos.x(), pos.y(), vertical_rect, margin=0)
        # 別の窓（分離スレ・ビューア等）が左端を覆っている
        # ときは、その窓の操作で板一覧を開かない
        other_window = False
        for widget in QApplication.topLevelWidgets():
            if widget is self or not widget.isVisible():
                continue
            if widget.frameGeometry().contains(global_pos):
                other_window = True
                break
        dragging = QApplication.mouseButtons() \
            != Qt.MouseButton.NoButton
        popup_or_modal = (
            QApplication.activePopupWidget() is not None
            or QApplication.activeModalWidget() is not None)
        inactive = (not self.isActiveWindow()
                    or not self.isVisible()
                    or self.isMinimized())
        decision = decide_hover(
            now=time.monotonic(),
            enabled=enabled,
            pinned=pinned,
            auto_opened=auto_opened,
            board_visible=board.isVisible(),
            eligible=eligible,
            in_trigger=in_trigger,
            in_keep=in_keep,
            blocked_open=bool(
                dragging or popup_or_modal or inactive
                or other_window),
            blocked_close=bool(
                dragging or popup_or_modal or inactive
                or self._board_hover_focus_inside()),
            trigger_since=getattr(
                self, "_board_hover_trigger_since", None),
            leave_since=getattr(
                self, "_board_hover_leave_since", None))
        self._board_hover_auto_opened = decision.auto_opened
        self._board_hover_trigger_since = decision.trigger_since
        self._board_hover_leave_since = decision.leave_since
        if decision.action == "show":
            self._show_board_dock()
        elif decision.action == "hide":
            self._hide_board_dock()
