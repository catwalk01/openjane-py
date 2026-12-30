"""固定キー・マウスジェスチャ・ドラッグ&ドロップ（MainWindowミックスイン）。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from .dialogs import GestureDialog
from .model import Board, Thread


class InputOpsMixin:
    # --- 固定キー・マウスジェスチャ ---
    def eventFilter(self, obj, event) -> bool:
        from PySide6.QtCore import QEvent
        # スレ一覧／viewport のリサイズで自動幅のタイトル列を
        # 残り幅へ追随（縦スクロールバーの出現でも viewport
        # 幅は変わる。固定幅のときは _fit_title_column 側で
        # 触らない）
        _table = getattr(self, "thread_table", None)
        if event.type() == QEvent.Type.Resize and _table is not None \
                and (obj is _table or obj is _table.viewport()):
            fit = getattr(self, "_fit_title_column", None)
            if fit is not None:
                fit()
        # タブのダブルクリック更新: ×ボタン上や中・右ボタンでは
        # 更新しない（×は閉じる操作、右はメニュー）。
        # tabBarDoubleClicked は位置・ボタンを渡さないので、
        # 先に届くここで判定してフラグに残す
        if event.type() in (QEvent.Type.MouseButtonPress,
                            QEvent.Type.MouseButtonDblClick):
            bars = [tabs.tabBar() for tabs in
                    (getattr(self, "board_tabs", None),
                     getattr(self, "thread_tabs", None),
                     getattr(self, "thread_tabs_b", None))
                    if tabs is not None]
            if obj in bars:
                from PySide6.QtWidgets import QTabBar
                pos = event.position().toPoint()
                index = obj.tabAt(pos)
                on_close = False
                if index >= 0:
                    for side in (QTabBar.ButtonPosition.LeftSide,
                                 QTabBar.ButtonPosition.RightSide):
                        button = obj.tabButton(index, side)
                        if button is not None and \
                                button.geometry().contains(pos):
                            on_close = True
                if event.type() == QEvent.Type.MouseButtonPress:
                    # スレタブだけドラッグ候補にする（×の上・
                    # 右/中ボタン・板タブでは開始しない）
                    thread_bars = {
                        tabs.tabBar(): tabs for tabs in
                        (getattr(self, "thread_tabs", None),
                         getattr(self, "thread_tabs_b", None))
                        if tabs is not None}
                    if obj in thread_bars and index >= 0 \
                            and not on_close \
                            and event.button() == \
                            Qt.MouseButton.LeftButton \
                            and getattr(self.settings,
                                        "split_tab_drag", True):
                        self._tab_drag_candidate = (
                            thread_bars[obj].widget(index),
                            event.globalPosition().toPoint(), obj)
                    if on_close and event.button() == \
                            Qt.MouseButton.LeftButton:
                        # ×を押した直後のダブルクリックは、閉じた
                        # タブの隣を更新しないよう時刻を覚える
                        import time as _time
                        self._tab_close_press_at = _time.monotonic()
                else:
                    import time as _time
                    recent_close = _time.monotonic() - getattr(
                        self, "_tab_close_press_at", -10) < 0.6
                    self._tab_dblclick_suppress = (
                        event.button() != Qt.MouseButton.LeftButton
                        or on_close or recent_close)
        # 中クリック候補は押下を消費するためマウスグラブが
        # 付かず、バー外で離すと解放がバーへ届かない。別の
        # 面で解放を見たら候補を捨てる（残すと、後で別の場所
        # で押してバー上で離しただけで閉じる／開いてしまう）
        if event.type() == QEvent.Type.MouseButtonRelease \
                and event.button() == Qt.MouseButton.MiddleButton \
                and obj not in [surface for bar, tabs, _kind
                                in self._tab_wheel_surfaces()
                                for surface in (bar, tabs)]:
            # 空き領域はタブバーではなく容器（QTabWidget）が
            # 受けるので、容器上で離した分も候補を残す
            self._tab_middle_candidate = None
        # タブバー上のホイール切替・中クリックで閉じる
        # （設定→操作→タブとペイン。多段タブは tabbar 側のコールバック
        # 経由で同じ処理へ入る）
        if self._tab_wheel_mouse_event(obj, event):
            return True
        # スレタブのドラッグ&ドロップ（反対側へ移動・並べ替え・
        # 未分割時に端へドロップして分割）。板タブは対象外
        if event.type() in (QEvent.Type.DragEnter,
                            QEvent.Type.DragMove,
                            QEvent.Type.Drop):
            handled = self._tab_drag_event(obj, event)
            if handled is not None:
                return handled
        if event.type() == QEvent.Type.MouseMove:
            candidate = getattr(self, "_tab_drag_candidate", None)
            if candidate is not None:
                if not event.buttons() & Qt.MouseButton.LeftButton:
                    self._tab_drag_candidate = None
                elif (event.globalPosition().toPoint()
                      - candidate[1]).manhattanLength() \
                        >= QApplication.startDragDistance():
                    view, _pos, bar = candidate
                    self._tab_drag_candidate = None
                    self.start_tab_drag(view, bar)
                    return True
        if event.type() == QEvent.Type.MouseButtonRelease:
            self._tab_drag_candidate = None
        _find_line_edits = tuple(
            edit.lineEdit() for edit in (
                getattr(self, "find_edit", None),
                getattr(self, "vertical_find_edit", None))
            if edit is not None)
        if obj in _find_line_edits \
                and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                # 縦欄では toggle_find_bar が縦側の解除・
                # フォーカス戻しとして働く
                self.toggle_find_bar()
                return True
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                    and event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                vertical = getattr(
                    self, "vertical_find_edit", None)
                if vertical is not None \
                        and obj is vertical.lineEdit():
                    self._find_from_vertical(False)
                else:
                    self.find_in_thread(False)
                return True
        if obj is self.statusBar() \
                and event.type() == QEvent.Type.MouseButtonRelease:
            mods = event.modifiers()
            ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            from .memopanel import status_bar_action
            button = ("left" if event.button()
                      == Qt.MouseButton.LeftButton
                      else "right" if event.button()
                      == Qt.MouseButton.RightButton else "")
            action = status_bar_action(
                self._memo_panel_enabled(), button,
                ctrl=ctrl, shift=shift)
            if action == "toggle":
                # メモ欄オン時は素のクリックで開閉
                # （Jane Styleメモ欄風。書き込みはメモ欄の
                # 「この下書きで書き込む」やスレメニューから）
                self.toggle_memo_panel()
            elif action in ("reply", "thread"):
                self.open_drafts(action)
            elif action == "write":
                self.open_write_dialog(False)
            return True
        # スレ一覧のシングルクリックで開く。左ボタン・修飾キーなしで
        # 押して、ほぼ動かさず同じ行で離したときだけ。見出しは
        # viewport 外なのでソートクリックでは開かず、右クリックと
        # Shift/Ctrl の複数選択、ドラッグでの範囲選択でも開かない。
        # 選択自体は Qt に任せるのでイベントは消費しない
        thread_viewport = getattr(self, "thread_table", None)
        if thread_viewport is not None and \
                obj is thread_viewport.viewport() and event.type() in (
                    QEvent.Type.MouseButtonPress,
                    QEvent.Type.MouseButtonRelease):
            plain_left = event.button() == Qt.MouseButton.LeftButton \
                and not event.modifiers() & (
                    Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.MetaModifier)
            if event.type() == QEvent.Type.MouseButtonPress:
                item = self.thread_table.itemAt(
                    event.position().toPoint()) if plain_left else None
                self._list_click = (
                    (event.position().toPoint(), item.row())
                    if item is not None else None)
            elif event.type() == QEvent.Type.MouseButtonRelease:
                pressed = getattr(self, "_list_click", None)
                self._list_click = None
                if plain_left and pressed is not None:
                    pos, row = pressed
                    item = self.thread_table.itemAt(
                        event.position().toPoint())
                    moved = (event.position().toPoint() - pos) \
                        .manhattanLength()
                    if item is not None and item.row() == row and \
                            moved <= QApplication.startDragDistance():
                        self.on_thread_chosen(item)
        # 右ボタンドラッグのジェスチャ（板一覧・お気に入り・
        # スレッド一覧・タブバーの表示部だけ。ステータスバーや
        # 検索欄の右ドラッグまで拾わない）。お気に入りや
        # タブバー上で描いても無反応にならないよう面を揃える
        gesture_context = self._gesture_surface_context(
            obj, event.position().toPoint()
            if hasattr(event, "position") else None)
        if gesture_context is not None:
            if event.type() == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.RightButton:
                self._gesture_points = [event.position().toPoint()]
                self._gesture_surface = gesture_context
                return False
            if event.type() == QEvent.Type.MouseMove and \
                    getattr(self, "_gesture_points", None):
                if event.buttons() & Qt.MouseButton.RightButton:
                    self._gesture_points.append(
                        event.position().toPoint())
                else:
                    # 右ボタンを離したあとの移動で軌跡を伸ばさない
                    self._gesture_points = []
                    self._gesture_surface = None
                return False
            if event.type() == QEvent.Type.MouseButtonRelease and \
                    event.button() == Qt.MouseButton.RightButton and \
                    getattr(self, "_gesture_points", None):
                from .keyconf import gesture_sequence
                points = [(p.x(), p.y()) for p in self._gesture_points]
                context = getattr(self, "_gesture_surface", None) \
                    or gesture_context
                self._gesture_points = []
                self._gesture_surface = None
                seq = gesture_sequence(points)
                if seq:
                    self._gesture_done = True
                    # ContextMenuイベントが来ない場合に次の右クリックを
                    # 飲み込まないよう、少し待って解除する
                    QTimer.singleShot(
                        200,
                        lambda: setattr(self, "_gesture_done", False))
                    # 未割り当てでも右クリックメニューを出さず理由を表示
                    # （スレ表示欄のジェスチャと挙動をそろえる）。
                    # 描いた場所も渡す（ログ削除の対象判定を
                    # フォーカス任せにしない）
                    self.on_gesture(seq, **context)
                    return True
                return False
        # ホイールスクロール倍率（スレ一覧・板一覧／お気に入り）。
        # 1.0倍や Ctrl/Shift 付き・横ホイールは既定処理へ任せる
        if event.type() == QEvent.Type.Wheel:
            widget = None
            horizontal = False
            for candidate in (getattr(self, "thread_table", None),
                              getattr(self, "board_tree", None),
                              getattr(self, "fav_tree", None)):
                if candidate is not None and obj in (
                        candidate, candidate.viewport(),
                        candidate.verticalScrollBar(),
                        candidate.horizontalScrollBar()):
                    widget = candidate
                    horizontal = obj is \
                        candidate.horizontalScrollBar()
                    break
            if widget is not None and horizontal:
                from .scrollspeed import \
                    apply_wheel_scroll_horizontal
                if apply_wheel_scroll_horizontal(
                        widget, event,
                        getattr(self.settings,
                                "wheel_scroll_multiplier", 1.0)):
                    return True
            elif widget is not None:
                from .scrollspeed import apply_wheel_scroll
                handled, remainder = apply_wheel_scroll(
                    widget, event,
                    getattr(self.settings,
                            "wheel_scroll_multiplier", 1.0),
                    getattr(widget, "_wheel_scroll_remainder", 0.0))
                widget._wheel_scroll_remainder = remainder
                if handled:
                    return True
        if event.type() == QEvent.Type.ContextMenu and \
                getattr(self, "_gesture_done", False):
            self._gesture_done = False
            return True
        if event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(obj, event)
        key = event.key()
        # Ctrl+Enter（URLジャンプ）・Ctrl+↓（次のレス）等の
        # 修飾キー付きは固定キーで奪わない
        plain = not event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier)
        # 板一覧／お気に入りの検索窓: Escでクリア、
        # ↓・Enterで一覧の先頭の一致へ移る（開きはしない）
        for which in ("board", "fav"):
            if obj is getattr(self, f"{which}_search_edit", None):
                if key == Qt.Key.Key_Escape and plain:
                    self._clear_left_search(which)
                    return True
                if plain and key in (Qt.Key.Key_Down,
                                     Qt.Key.Key_Return,
                                     Qt.Key.Key_Enter):
                    tree = getattr(self, f"{which}_tree")
                    for i in range(tree.topLevelItemCount()):
                        top = tree.topLevelItem(i)
                        target = None
                        if which == "fav":
                            if not top.isHidden():
                                target = top
                        elif not top.isHidden():
                            for j in range(top.childCount()):
                                if not top.child(j).isHidden():
                                    target = top.child(j)
                                    break
                        if target is not None:
                            # 折りたたみカテゴリ配下の見えない板を
                            # 現在項目にしない（開いてから移る）。
                            # 選択も付けて、見た目と Delete／Enter
                            # の対象を一致させる
                            parent = target.parent()
                            if parent is not None:
                                parent.setExpanded(True)
                            tree.clearSelection()
                            target.setSelected(True)
                            tree.setCurrentItem(target)
                            tree.scrollToItem(target)
                            tree.setFocus()
                            break
                    else:
                        self.statusBar().showMessage(
                            "検索に一致する項目がありません")
                    return True
                break
        if obj is self.board_tree:
            if plain and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                item = self.board_tree.currentItem()
                if item is not None and not \
                        self._item_effectively_hidden(item):
                    if item.childCount() and \
                            item.data(0, 0x0100) is None:
                        # カテゴリ行の Enter は開閉（無言の無反応に
                        # しない）
                        item.setExpanded(not item.isExpanded())
                    else:
                        self.on_board_chosen(item, 0)
                return True
            if plain and key == Qt.Key.Key_Escape:
                edit = getattr(self, "board_search_edit", None)
                if edit is not None and edit.text():
                    self._clear_left_search("board")
                else:
                    self.board_tree.clearSelection()
                return True
        if obj is getattr(self, "fav_tree", None):
            if plain and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                item = self.fav_tree.currentItem()
                if item is not None and not \
                        self._item_effectively_hidden(item):
                    self.on_board_chosen(item, 0)
                return True
            if plain and key == Qt.Key.Key_Delete \
                    and not event.modifiers() & \
                    Qt.KeyboardModifier.ShiftModifier:
                # 右クリックメニューと同じ削除経路
                # （確認あり・保存失敗時は戻す）
                self.delete_selected_favorites()
                return True
            if plain and key == Qt.Key.Key_Escape:
                edit = getattr(self, "fav_search_edit", None)
                if edit is not None and edit.text():
                    self._clear_left_search("fav")
                else:
                    self.fav_tree.clearSelection()
                return True
        if obj is self.thread_table:
            return self._thread_table_key(event)
        return super().eventFilter(obj, event)

    def _thread_table_key(self, event) -> bool:
        """スレッド一覧の固定キー: Enter/Delete/Esc/A/M/O/N/H/L/T/S"""
        row = self.thread_table.currentRow()
        thread = self._table_thread(row) if row >= 0 else None
        key = event.key()
        text = event.text().upper()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_O,
                   Qt.Key.Key_N, Qt.Key.Key_H):
            if thread is not None and thread.board_url:
                self.show_pane_right_side("review")
                self.load_thread(thread)
            return True
        if key == Qt.Key.Key_Delete:
            if event.modifiers() & (
                    Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier):
                return False
            # ジェスチャ／右クリックと同じ経路にする
            # （複数選択なら選択分全部・確認1回・既定いいえ。
            # 現在行が無くても選択分を対象にし、対象なしは
            # 理由表示。datだけ消すと idx・既読・閲覧位置が
            # 残り、開き直したときに消したはずの位置へ飛ぶ）
            self._delete_selected_logs()
            return True
        if key == Qt.Key.Key_Escape:
            self.thread_table.clearSelection()
            return True
        if text == "S":
            # 一覧全体の操作なので、スレ未選択（起動直後など）でも効く
            # 見出しクリックと同じく、押すたび昇順／降順を切り替える
            self._remember_thread_selection()
            header = self.thread_table.horizontalHeader()
            order = Qt.SortOrder.AscendingOrder
            if header.sortIndicatorSection() == 1 and \
                    header.sortIndicatorOrder() == \
                    Qt.SortOrder.AscendingOrder:
                order = Qt.SortOrder.DescendingOrder
            header.setSortIndicator(1, order)
            self.thread_table.sortItems(1, order)
            # 過去ログは現行の下・日付順へ戻す（ソートに混ぜない）
            self._apply_unread_first()
            # 表示順が変わるので行の偶奇色を当て直す
            self._refresh_thread_row_colors()
            return True
        if thread is None:
            return False
        if text == "A":
            self._add_favorite_safely(
                lambda: self.favorites.add_thread(
                    thread.title, thread.board_url, thread.dat_name),
                thread.title)
            return True
        if text == "M":
            item = self.thread_table.item(row, 1)
            item.setText("● " + item.text().removeprefix("● "))
            return True
        if text in ("L", "T"):
            clipboard = QApplication.clipboard()
            clipboard.setText(
                thread.thread_url if text == "L"
                else f"{thread.title}\n{thread.thread_url}")
            self.statusBar().showMessage("コピーしました")
            return True
        return False

    def _tab_drag_event(self, obj, event):
        """タブドラッグの DragEnter/DragMove/Drop 判定。

        対象外なら None（通常処理へ）、対象なら True/False。
        カスタムMIME以外は一切触らない（URLドロップ等は従来通り。
        スレ表示部では親のメインウィンドウへ伝播させる）。
        """
        from PySide6.QtCore import QEvent
        from .splitdrag import TAB_DRAG_MIME, edge_split_orientation, \
            insert_index_from_rects
        mime = event.mimeData()
        is_tab_drag = mime is not None and mime.hasFormat(TAB_DRAG_MIME)
        # ドロップ先のグループ／種別を決める
        group = None
        kind = None
        for tabs, bar, multi in (
                (getattr(self, "thread_tabs", None),
                 getattr(getattr(self, "thread_tabs", None),
                         "tabBar", lambda: None)(),
                 getattr(self, "thread_multi_bar", None)),
                (getattr(self, "thread_tabs_b", None),
                 getattr(getattr(self, "thread_tabs_b", None),
                         "tabBar", lambda: None)(),
                 getattr(self, "thread_multi_bar_b", None))):
            if tabs is None:
                continue
            if obj is bar:
                group, kind = tabs, "tabbar"
            elif obj is multi:
                group, kind = tabs, "multi"
            elif obj is tabs:
                group, kind = tabs, "body"
        view_group = None
        if group is None and obj is not getattr(
                self, "thread_splitter", None):
            # スレ表示部（ビュー本体）へのドロップ
            view_group = self._group_of(obj) \
                if hasattr(self, "_group_of") else None
            if view_group is not None:
                group, kind = view_group, "body"
            elif not is_tab_drag:
                return None
            else:
                return None
        if not is_tab_drag:
            if kind == "body" and view_group is not None:
                # URL/テキストのドロップはメインウィンドウへ
                event.ignore()
                return True
            return None
        dragging = getattr(self, "_dragging_tab_view", None)
        if dragging is None or self._group_of(dragging) is None:
            return None
        pos = event.position().toPoint()
        edge = None
        index = None
        if getattr(self, "thread_tabs_b", None) is None and \
                kind in ("body", None) and getattr(
                    self.settings, "split_drop_to_split", True):
            # 未分割: 右端/下端へのドロップで分割する
            target = obj
            edge = edge_split_orientation(
                pos.x(), pos.y(), target.width(), target.height())
        if edge is None:
            if group is None:
                return None
            if kind == "tabbar":
                rects = []
                for i in range(group.count()):
                    rect = obj.tabRect(i)
                    rects.append((rect.x(), rect.width()))
                index = insert_index_from_rects(rects, pos.x())
            elif kind == "multi":
                index = group.count()
                for i, button in enumerate(
                        getattr(obj, "buttons", [])):
                    if button.geometry().contains(pos):
                        index = i + (1 if pos.x() >=
                                     button.geometry().center().x()
                                     else 0)
                        break
            else:
                # 本体へのドロップは反対側のときだけ末尾へ。
                # 同じ側の本体では並べ替えにならないので受けない
                if group is self._group_of(dragging):
                    return None
                index = group.count()
        if event.type() in (QEvent.Type.DragEnter,
                            QEvent.Type.DragMove):
            event.acceptProposedAction()
            return True
        # Drop
        event.acceptProposedAction()
        self.handle_tab_drop(group, index, edge_orientation=edge)
        return True

    # --- タブバー上のホイール操作 -------------------------------
    def tab_wheel_provider(self) -> tuple[bool, bool, bool]:
        """画像／動画ビューアへ渡すタブホイール設定（即反映）。"""
        from .tabwheel import tab_wheel_settings
        return tab_wheel_settings(getattr(self, "settings", None))

    def _tab_wheel_surfaces(self):
        """通常タブバーの (バー, タブ群, 種別) 一覧。"""
        surfaces = []
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is not None:
            surfaces.append((board_tabs.tabBar(), board_tabs, "board"))
        for group in (getattr(self, "thread_tabs", None),
                      getattr(self, "thread_tabs_b", None)):
            if group is not None:
                surfaces.append((group.tabBar(), group, "thread"))
        left_tabs = getattr(self, "left_tabs", None)
        if left_tabs is not None:
            surfaces.append((left_tabs.tabBar(), left_tabs, "left"))
        return surfaces

    def _handle_tab_wheel(self, tabs, kind: str,
                          angle_y: float, pixel_y: float) -> bool:
        """タブバー上のホイールでタブを切り替える。

        処理したら True（端数だけのイベントも親へ流さない）。
        設定オフ・タブ群なしでは False で既定処理へ任せる。
        多段タブバー・画像／動画ビューアからも同じ入口を使う。
        """
        from .tabwheel import tab_wheel_settings, wheel_tab_steps
        enabled, reverse, _middle = tab_wheel_settings(
            getattr(self, "settings", None))
        if not enabled or tabs is None:
            return False
        # 端数はタブ群自身に持たせる（分割グループが消えて
        # id が再利用されても古い端数が混ざらない）
        steps, remainder = wheel_tab_steps(
            angle_y, pixel_y,
            getattr(tabs, "_tab_wheel_remainder", 0.0),
            reverse=reverse)
        tabs._tab_wheel_remainder = remainder
        if not steps:
            return True
        count = tabs.count()
        if count <= 1:
            label = {"board": "板タブ", "left": "左ペインタブ"}.get(
                kind, "スレッドタブ")
            self.statusBar().showMessage(
                f"{label}は{count}つだけです" if count
                else f"開いている{label}はありません")
            return True
        from .tabwheel import cycled_tab_index
        index = cycled_tab_index(tabs.currentIndex(), count, steps)
        if kind == "thread":
            # 2ペインで一覧側表示中でも、切り替えたスレが見える
            # ようレビュー側へ寄せる（cycle_tab と同じ）
            show = getattr(self, "show_pane_right_side", None)
            if show is not None:
                show("review")
        tabs.setCurrentIndex(index)
        return True

    def _handle_tab_middle_close(self, tabs, kind: str,
                                 index: int) -> bool:
        """中クリックでタブを閉じる。設定オンなら試行して True。

        ロック中は close_tab / close_board_tab 側が理由を出して
        閉じない。設定オフでは False（呼び出し側が Qt 既定の
        中クリック閉じを抑えるかどうか決める）。
        """
        from .tabwheel import tab_wheel_settings
        _enabled, _reverse, middle_close = tab_wheel_settings(
            getattr(self, "settings", None))
        if not middle_close or tabs is None \
                or kind not in ("board", "thread") \
                or not 0 <= index < tabs.count():
            # 左ペイン（板一覧／お気に入り）は閉じる対象ではない
            # （close_tab に渡すとペイン自体が消えてしまう）
            return False
        if kind == "board":
            self.close_board_tab(index)
        else:
            self.close_tab(index, tabs)
        return True

    def _handle_tab_middle_restore(self, tabs, kind: str) -> bool:
        """タブバー空き領域の中クリックで閉じたタブを開く。

        スレは RecentlyClosed、板は RecentlyClosedBoards の
        先頭を消費するので、連続クリックで履歴を1件ずつ
        古い順にさかのぼれる。履歴が尽きたら復元側が理由を
        出す。左ペインは対象外。設定オフでも理由を出して
        消費する。
        """
        if kind not in ("thread", "board") or tabs is None:
            return False
        from .tabwheel import tab_middle_click_restore_closed
        if not tab_middle_click_restore_closed(
                getattr(self, "settings", None)):
            self.statusBar().showMessage(
                "空き領域の中クリックで閉じたタブを開く設定が"
                "オフです（設定→操作→タブとペイン）")
            return True
        if kind == "board":
            self.restore_closed_board_tab()
            return True
        # 押した側のグループへ開く（分割の反対側へ勝手に
        # 開かない）。空グループでは _activate_group が
        # 反対側へ寄せてしまうので直接指定する
        previous = getattr(self, "active_group", None)
        if tabs.count():
            activate = getattr(self, "_activate_group", None)
            if activate is not None:
                activate(tabs)
            else:
                self.active_group = tabs
        else:
            self.active_group = tabs
        show = getattr(self, "show_pane_right_side", None)
        if show is not None:
            show("review")
        self.restore_closed_tab()
        if not tabs.count() \
                and getattr(self, "active_group", None) is tabs \
                and previous is not None and previous is not tabs \
                and previous.count():
            # 履歴なし・開けなかった等で空のままなら、操作
            # 対象を空グループに残さない（反対側にタブが
            # 見えているのに current_thread が None になり、
            # 以後の操作が「タブがありません」になる）
            self.active_group = previous
        return True

    def _tab_wheel_mouse_event(self, obj, event) -> bool:
        """通常タブバー上のホイール／中クリックを処理する。

        タブの右側の空き領域はタブバー（タブの幅しかない）
        ではなく容器 QTabWidget が受ける。容器も同じ面として
        扱わないと、空き領域の中クリック復元・ホイール切替が
        どちらも無反応になる（実Qtで確認）。
        """
        from PySide6.QtCore import QEvent
        surface = next(
            ((bar, tabs, kind) for bar, tabs, kind
             in self._tab_wheel_surfaces()
             if obj is bar or obj is tabs), None)
        if surface is None:
            return False
        bar, tabs, kind = surface
        on_container = obj is tabs
        if on_container and event.type() in (
                QEvent.Type.Wheel, QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
                QEvent.Type.MouseButtonDblClick):
            # 容器の下側（ページ領域）までタブバー扱いに
            # しない。タブバーの帯の中だけが対象。タブ0件で
            # バーの高さが0のときは帯の分だけ上部を見る
            # （板タブ容器は帯の高さで固定してある）
            pos = event.position().toPoint()
            strip_bottom = bar.y() + bar.height()
            if bar.height() <= 0:
                strip_bottom = min(obj.height(), 40)
            if not 0 <= pos.y() < strip_bottom:
                if event.type() == QEvent.Type.MouseButtonRelease \
                        and event.button() == \
                        Qt.MouseButton.MiddleButton:
                    # 帯の中で押して下で離したら開かない／
                    # 閉じない。候補も残さない
                    self._tab_middle_candidate = None
                    return True
                return False
        if event.type() == QEvent.Type.MouseMove:
            # 中ボタンを押していない移動が届いたら、バー外で
            # 解放済みの古い候補を捨てる（解放自体が別の面へ
            # 行って見えなかった場合の保険）
            buttons = getattr(event, "buttons", None)
            if callable(buttons) and not buttons() & \
                    Qt.MouseButton.MiddleButton:
                self._tab_middle_candidate = None
            return False
        if event.type() == QEvent.Type.Wheel:
            if event.modifiers() & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.MetaModifier
                    | Qt.KeyboardModifier.AltModifier):
                return False
            angle = event.angleDelta()
            pixel = event.pixelDelta()
            if abs(angle.x()) > abs(angle.y()) \
                    or abs(pixel.x()) > abs(pixel.y()):
                # 横ホイールはタブバーの横スクロールに任せる
                return False
            return self._handle_tab_wheel(
                tabs, kind, angle.y(), pixel.y())
        # eventFilter には Resize/Paint 等あらゆる型が届く。
        # button() はマウスボタン系イベントにしか無いので、
        # 型で絞る前に呼ぶと起動直後の Resize で落ちる
        if event.type() not in (QEvent.Type.MouseButtonPress,
                                QEvent.Type.MouseButtonRelease,
                                QEvent.Type.MouseButtonDblClick):
            return False
        if event.button() != Qt.MouseButton.MiddleButton:
            return False
        pos = event.position().toPoint()
        # 容器で受けた分はタブの外（空き領域）。バー上で
        # 受けた分だけタブ位置を引く
        index = -1 if on_container else obj.tabAt(pos)
        if event.type() in (QEvent.Type.MouseButtonPress,
                            QEvent.Type.MouseButtonDblClick):
            # ダブルクリックの2回目押下は Press でなく
            # DblClick で届く。空き領域で速く連打して履歴を
            # どんどん戻れるよう、どちらも押下として扱う
            if index < 0:
                if kind not in ("thread", "board"):
                    return False
                self._tab_middle_candidate = \
                    (tabs, kind, None, "restore")
                return True
            if event.type() == QEvent.Type.MouseButtonDblClick:
                # タブ上の2回目押下で二重に閉じない
                return True
            # 押したタブの実体を控える（離すまでにタブが
            # 閉じる／ずれたら別のタブを閉じない）。設定オフでも
            # 消費して Qt 既定の中クリック閉じを止める
            identity = None
            if kind == "board":
                boards = getattr(self, "open_boards", [])
                identity = boards[index].url \
                    if 0 <= index < len(boards) else None
            else:
                identity = tabs.widget(index)
            self._tab_middle_candidate = \
                (tabs, kind, identity, "close")
            return True
        if event.type() == QEvent.Type.MouseButtonRelease:
            # 左押下のドラッグ候補が残っていても、中クリックの
            # 解放でドラッグ開始判定へ進ませない
            self._tab_drag_candidate = None
            candidate = getattr(
                self, "_tab_middle_candidate", None)
            self._tab_middle_candidate = None
            if candidate is not None and candidate[0] is tabs \
                    and len(candidate) > 3 \
                    and candidate[3] == "restore":
                # 空き領域で押してタブ上／バーの外で離したら
                # 開かない（tabAt は外でも -1 になるため、
                # バー内かどうかも見る）
                rect = obj.rect() if hasattr(obj, "rect") else None
                if index >= 0 or (rect is not None
                                  and not rect.contains(pos)):
                    return True
                return self._handle_tab_middle_restore(tabs, kind)
            if index < 0:
                # タブ上で押して空き領域で離しても閉じないし、
                # 閉じたタブも開かない
                return candidate is not None
            if candidate is None or candidate[0] is not tabs:
                # 押下がタブ外でも、離しただけで Qt 既定の
                # 中クリック閉じが働かないよう消費する
                return True
            _tabs, _kind, identity = candidate[:3]
            if kind == "board":
                boards = getattr(self, "open_boards", [])
                current = boards[index].url \
                    if 0 <= index < len(boards) else None
            else:
                current = tabs.widget(index)
            if identity is not None and current is not identity \
                    and current != identity:
                return True
            self._handle_tab_middle_close(tabs, kind, index)
            return True
        return False

    def _gesture_surface_context(self, obj, pos):
        """ジェスチャを受け付ける面なら on_gesture 用文脈を返す。

        対象外の面は None。タブバーは押下位置のタブ（空き
        領域なら現在タブ）を対象にし、板タブ／板一覧は
        source="board"、お気に入りは source="fav"。
        """
        for attr, source in (("board_tree", "board"),
                             ("fav_tree", "fav")):
            widget = getattr(self, attr, None)
            if widget is not None and obj is widget.viewport():
                return {"source": source}
        table = getattr(self, "thread_table", None)
        if table is not None and obj is table.viewport():
            # 描き始めの行を対象に束縛する（選択中の別スレを
            # 消さない。空白部は対象なしとして理由表示側へ）
            item = table.itemAt(pos) if pos is not None else None
            thread = self._table_thread(item.row()) \
                if item is not None else None
            return {"source": "list", "list_thread": thread,
                    "list_blank": item is None}
        # スレタブバー（分割の両側）
        for group in (getattr(self, "thread_tabs", None),
                      getattr(self, "thread_tabs_b", None)):
            if group is None or obj is not group.tabBar():
                continue
            index = obj.tabAt(pos) if pos is not None else -1
            if index < 0:
                index = group.currentIndex()
            view = group.widget(index) if index >= 0 else None
            thread = None
            if view is not None:
                finder = getattr(self, "_thread_for_view", None)
                thread = finder(view) if finder is not None else None
                if thread is None:
                    thread = next(
                        (t for t, v in getattr(
                            self, "tabs", {}).values() if v is view),
                        None)
            return {"view": view, "thread": thread,
                    "source": "thread"}
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is not None and obj is board_tabs.tabBar():
            return {"source": "board"}
        # 多段タブバーの空き領域（ボタン上は tabbar 側で処理）
        for attr, source in (("board_multi_bar", "board"),
                             ("thread_multi_bar", "thread"),
                             ("thread_multi_bar_b", "thread")):
            bar = getattr(self, attr, None)
            if bar is not None and obj is bar:
                if source == "board":
                    return {"source": "board"}
                group = getattr(bar, "tabs", None)
                view = group.currentWidget() \
                    if group is not None else None
                thread = None
                if view is not None:
                    thread = next(
                        (t for t, v in getattr(
                            self, "tabs", {}).values() if v is view),
                        None)
                return {"view": view, "thread": thread,
                        "source": "thread"}
        return None

    def _on_tab_bar_gesture(self, group, seq: str,
                            index: int) -> None:
        """多段タブボタン上のジェスチャ（押したタブが対象）。"""
        view = group.widget(index) if group is not None else None
        thread = None
        if view is not None:
            thread = next(
                (t for t, v in getattr(
                    self, "tabs", {}).values() if v is view), None)
        self.on_gesture(seq, view=view, thread=thread,
                        source="thread")

    def on_gesture(self, seq: str, view=None, thread=None,
                   source: str | None = None, **extra) -> None:
        action = self.gestures.get(seq)
        if action:
            # 実行中だけジェスチャ元を控える（対象解決用）。
            # 入れ子で呼ばれても元の文脈へ戻す。一覧面の
            # list_thread/list_blank 等、面固有の文脈も
            # 落とさず渡す（受け口が無いと TypeError で
            # 一覧上のジェスチャ全体が無反応になる）
            previous = getattr(self, "_gesture_context", None)
            self._gesture_context = {
                "view": view, "thread": thread, "source": source,
                **extra}
            try:
                self.run_action(action)
            finally:
                self._gesture_context = previous
        else:
            self.statusBar().showMessage(f"ジェスチャ {seq} は未割り当て")

    def on_res_key(self, payload: str, thread=None, view=None) -> None:
        """レス表示欄の固定キー（JSから ojkey: で通知）。

        thread/view はクリック元ビューに束縛されたもの。分離
        ウィンドウ・分割ビューの非アクティブ側・重複タブでは
        current_thread が別スレを指すため、そちらを優先する。
        """
        if thread is None:
            thread = self.current_thread
        if payload.startswith("jump:"):
            number = int(payload[5:])
            if thread is not None:
                # 折りたたみに隠れたジャンプ先は祖先を展開してから
                self.reveal_collapsed_res(thread, number, view=view)
            self.jump_to_res(number, view=view)
        elif payload.startswith("popup:"):
            self.show_res_popup(int(payload[6:]), thread=thread)
        elif payload.startswith("refs:"):
            if thread is not None:
                self.show_refs_popup(thread,
                                     int(payload[5:]), announce=True)
        elif payload.startswith("reftree:"):
            self.toggle_ref_tree(int(payload[8:]), thread=thread,
                                     view=view)
        elif payload.startswith("treetoggle:"):
            self.toggle_tree_collapse(int(payload[11:]),
                                      thread=thread, view=view)

    def edit_gestures(self) -> None:
        dialog = GestureDialog(self, self.gestures)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            from .keyconf import save_gestures
            try:
                save_gestures(self.config_dir / "mouse.dat",
                              dialog.gestures)
            except OSError as e:
                # 保存できないのにメモリだけ差し替えると、
                # 再起動で戻る割り当てが効いているように見える
                self.statusBar().showMessage(
                    f"マウスジェスチャを保存できませんでした: {e}")
                return
            self.gestures = dialog.gestures
            self.statusBar().showMessage("マウスジェスチャを保存しました")

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls() or event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        mime = event.mimeData()
        text = ""
        if mime.hasUrls() and mime.urls():
            text = mime.urls()[0].toString()
        elif mime.hasText():
            text = mime.text().strip()
        if not text:
            return
        event.acceptProposedAction()
        self.handle_dropped_text(text)

    def handle_dropped_text(self, text: str) -> None:
        """ドロップされたURL/テキストを開く。

        アドレスバーと同じ判別（urlinput）を使う。http の外部板・
        外部板スレURLも板／スレとして開き、スレURLを板と
        誤認しない。
        """
        import re as _re
        if not _re.search(r"https?://\S+", text or ""):
            # テキストはログ検索へ
            self.open_search_dialog(text)
            return
        from .urlinput import parse_url_input
        target = parse_url_input(text)
        if target.kind == "thread":
            if target.has_res_spec:
                self.open_res_url_target(target, text.strip())
            else:
                self.show_pane_right_side("review")
                self.load_thread(Thread(
                    board_url=target.board_url,
                    dat_name=target.dat_name, title=""))
        elif target.kind == "board":
            self.show_pane_right_side("list")
            self.load_board(Board(name=target.board_key,
                                  url=target.board_url))
        elif target.kind == "itest":
            self.open_itest_target(target)
        elif target.kind == "external":
            # 画像・ImageViewURLReplace.dat 対象はビューア等へ
            if not self.open_link_url(target.url, background_thread=False):
                self.open_external(target.url)
        else:
            self.statusBar().showMessage(
                f"ドロップされたURLを開けません: {target.reason}")
