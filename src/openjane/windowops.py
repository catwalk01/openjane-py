"""分割・分離・窓配置（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QMessageBox, QTabWidget,
                               QVBoxLayout, QWidget)

from .dialogs import DetachedThreadWindow
from .pane_layout import (PANE_LAYOUTS, PANE_RIGHT_SIDES,
                          dock_title_bar_visible,
                          effective_pane_visibility,
                          manual_pane_state, other_right_side,
                          sanitize_pane_layout, sanitize_pane_sizes,
                          sanitize_right_side, toggle_two_three)


class _HoverStrip(QWidget):
    """スレ一覧ヘッダー上の細い線。ホバーで板タブ帯を出す。"""

    on_enter = None

    def enterEvent(self, event):  # noqa: N802 - Qtの命名
        if self.on_enter is not None:
            self.on_enter()
        super().enterEvent(event)


class WindowOpsMixin:

    def _close_popups_for_layout(self) -> None:
        """配置・分割・分離の切替前に重ねポップアップを閉じる。

        ホバー元ビューが隠れたり別窓へ移ったりしても最前面
        ポップアップだけ旧位置に残るのを防ぐ。
        """
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()

    def _park_viewer_dock_widget(self, keep=None) -> None:
        """ビューアドックの現在の子を退避する（付け替え前）。

        画像ビューアと動画プレイヤーは同じドックを共有する。
        setWidget で置き換えた旧子が削除されたり親なしの
        トップレベル窓になったりする Qt の挙動に頼らず、
        明示的に隠してメイン窓の子へ退避する。動画なら
        先に一時停止し、裏で鳴り続けないようにする。
        dock.widget() が古い参照（実体は別窓にある）を返す
        場合は触らない。
        """
        dock = getattr(self, "viewer_dock", None)
        if dock is None:
            return
        old = dock.widget()
        if old is None or old is keep or old.parent() is not dock:
            return
        pause_all = getattr(old, "pause_all", None)
        if pause_all is not None:
            pause_all()
        old.hide()
        old.setParent(self)

    def _ensure_viewer_dock_content(self) -> None:
        """ドックの中身が実在しないとき理由表示へ戻す。

        動画を別ウィンドウへ分離した後など、dock.widget() が
        別窓にある実体の古い参照を返す状態でドックを表示
        すると空白の枠だけが残る。その場合は初期の
        プレースホルダ（理由表示）を付け直す。
        """
        dock = getattr(self, "viewer_dock", None)
        placeholder = getattr(self, "viewer_placeholder", None)
        if dock is None or placeholder is None:
            return
        current = dock.widget()
        if current is not None and current.parent() is dock:
            return
        self._park_viewer_dock_widget(keep=placeholder)
        dock.setWidget(placeholder)
        # 退避時に hide() 済みでもドック表示で見えるように
        placeholder.show()

    # --- 画像／動画ビューア切り替え ---
    def _media_viewer_has_pages(self, kind: str) -> bool:
        widget = getattr(self, "_image_viewer" if kind == "image"
                         else "_video_player", None)
        return bool(widget is not None
                    and getattr(widget, "pages", None))

    def _current_media_viewer_kind(self):
        """今前面にある方。無ければ最後に開いた方。"""
        image = getattr(self, "_image_viewer", None)
        video = getattr(self, "_video_player", None)
        image_dialog = getattr(self, "_image_dialog", None)
        video_dialog = getattr(self, "_video_dialog", None)
        dock = getattr(self, "viewer_dock", None)
        visible_kinds = []
        if dock is not None and dock.isVisible():
            if image is not None and image.parent() is dock:
                visible_kinds.append("image")
            if video is not None and video.parent() is dock:
                visible_kinds.append("video")
        if video_dialog is not None and video_dialog.isVisible() \
                and video is not None \
                and video.parent() is video_dialog:
            visible_kinds.append("video")
        if image_dialog is not None and image_dialog.isVisible() \
                and image is not None \
                and image.parent() is image_dialog:
            visible_kinds.append("image")
        last = getattr(self, "_last_media_viewer_kind", None)
        if len(set(visible_kinds)) > 1:
            # 両方出ているときは表示順の優先で固定せず、
            # 最後に前面へ出した方を現在側にする
            # （切り替えが一方へ固定されないように）
            if last in visible_kinds:
                return last
            return visible_kinds[0]
        if visible_kinds:
            return visible_kinds[0]
        return last if last in ("image", "video") else None

    def _note_media_viewer_opened(self, kind: str) -> None:
        if kind in ("image", "video"):
            self._last_media_viewer_kind = kind

    def _wire_media_viewer_switch(self, widget) -> None:
        """ビューア内の切り替えボタンへ本体の切り替えを渡す。

        ボタンは行き先を明示して show_media_viewer を呼ぶ
        （表示メニューのトグルと違い、両方の窓が出ていても
        押した側と反対へ確実に移る）。タブ増減では両方の
        ボタンの有効状態をそろえる。
        """
        setter = getattr(widget, "set_switch_viewer_handler", None)
        if setter is not None:
            setter(self.show_media_viewer,
                   lambda kind: self._media_viewer_has_pages(kind),
                   on_pages_changed=
                   self._refresh_media_viewer_switch_buttons)

    def _refresh_media_viewer_switch_buttons(self) -> None:
        for attr in ("_image_viewer", "_video_player"):
            widget = getattr(self, attr, None)
            refresh = getattr(widget, "refresh_switch_button", None)
            if refresh is not None:
                refresh()

    def show_media_viewer(self, kind: str) -> bool:
        """開いている画像／動画ビューアを前面へ出す。

        同じドックを共有している場合は中身を付け替え、
        別ウィンドウの場合はその窓を前面へ出す。タブは
        どちらも保持し、動画は切り替え前に再生中だった
        場合だけ戻ったときに続きを再生する。
        """
        if kind not in ("image", "video"):
            return False
        if not self._media_viewer_has_pages(kind):
            # ボタンの有効状態が古いまま押された場合もここで
            # 理由を出して状態を合わせ直す
            self._refresh_media_viewer_switch_buttons()
            label = "画像ビューア" if kind == "image" \
                else "動画ビューア"
            self.statusBar().showMessage(
                f"{label}は開いていません"
                f"（{'画像' if kind == 'image' else '動画'}を"
                "開いてから切り替えてください）")
            return False
        video = getattr(self, "_video_player", None)
        if kind == "image" and video is not None:
            playing = getattr(video, "current_is_playing", None)
            dock = getattr(self, "viewer_dock", None)
            # 実際にドックから退避・一時停止される場合だけ
            # 再開フラグを立てる。別窓で再生が続く場合に
            # 残すと、後で手動停止した動画が勝手に再生する
            if playing is not None and playing() and \
                    dock is not None and \
                    video.parent() is dock:
                self._video_resume_on_switch = True
            else:
                self._video_resume_on_switch = False
        shown = self._show_existing_image_viewer() \
            if kind == "image" else \
            self._show_existing_video_viewer()
        if not shown:
            self._video_resume_on_switch = False
        if shown:
            self._note_media_viewer_opened(kind)
            label = "画像ビューア" if kind == "image" \
                else "動画ビューア"
            self.statusBar().showMessage(f"{label}を表示しました")
        self._refresh_media_viewer_switch_buttons()
        return bool(shown)

    def show_image_viewer_action(self) -> None:
        self.show_media_viewer("image")

    def show_video_viewer_action(self) -> None:
        self.show_media_viewer("video")

    def switch_media_viewer_action(self) -> None:
        from .viewerswitch import other_viewer_kind
        current = self._current_media_viewer_kind()
        if current is None:
            # どちらも開いていない／前面判定できない場合は
            # 開いている方を出す。無ければ理由表示に寄せる
            for kind in ("image", "video"):
                if self._media_viewer_has_pages(kind):
                    self.show_media_viewer(kind)
                    return
            self.statusBar().showMessage(
                "画像／動画ビューアは開いていません"
                "（画像か動画を開いてから切り替えてください）")
            return
        self.show_media_viewer(other_viewer_kind(current))

    def toggle_viewer(self) -> None:
        # 別ウィンドウだけ出ている場合はそれを隠す。ドックと
        # 別窓が両方出ている場合は従来通りドックを切り替える
        image_dialog = getattr(self, "_image_dialog", None)
        video_dialog = getattr(self, "_video_dialog", None)
        image = getattr(self, "_image_viewer", None)
        video = getattr(self, "_video_player", None)
        if not self.viewer_dock.isVisible():
            if video_dialog is not None \
                    and video_dialog.isVisible() and video is not None \
                    and video.parent() is video_dialog:
                if hasattr(video, "pause_all"):
                    video.pause_all()
                video_dialog.hide()
                return
            if image_dialog is not None \
                    and image_dialog.isVisible() and image is not None \
                    and image.parent() is image_dialog:
                image_dialog.hide()
                return
            from .viewerswitch import choose_viewer_kind
            kind = choose_viewer_kind(
                getattr(self.settings, "viewer_default_kind", "last"),
                getattr(self, "_last_media_viewer_kind", None),
                self._media_viewer_has_pages("image"),
                self._media_viewer_has_pages("video"))
            if kind is not None:
                self.show_media_viewer(kind)
                return
            self._ensure_viewer_dock_content()
        self.viewer_dock.setVisible(not self.viewer_dock.isVisible())

    # --- メイン窓の位置・大きさ・最大化 ---
    def _restore_main_window_geometry(self) -> None:
        """保存したメイン窓の位置・大きさ・最大化を当てる。

        window_state.txt（saveState）はドック・ツールバー配置
        だけで窓自体の大きさを含まないため、config の値を
        正として復元する。モニタ構成が変わっていても画面外へ
        出ないよう、利用可能領域へ寄せてから当てる。
        """
        from .windowlayout import clamp_main_window_geometry
        screens = []
        for screen in QApplication.screens():
            geo = screen.availableGeometry()
            screens.append([geo.x(), geo.y(),
                            geo.width(), geo.height()])
        geometry = clamp_main_window_geometry(
            getattr(self.settings, "main_window_geometry", []),
            screens)
        if geometry:
            self.setGeometry(*geometry)
        if getattr(self.settings, "main_window_maximized", False) \
                is True:
            self.setWindowState(
                self.windowState()
                | Qt.WindowState.WindowMaximized)

    def _capture_main_window_geometry(self) -> None:
        """終了時にメイン窓の位置・大きさ・最大化を設定へ取り込む。

        最大化・最小化・全画面中は通常時の矩形（normalGeometry）
        を覚える。最大化のまま終了したら次回も最大化で開き、
        最大化を解くと終了時の通常サイズへ戻る。
        """
        state = self.windowState()
        self.settings.main_window_maximized = bool(
            state & Qt.WindowState.WindowMaximized)
        rect = self.normalGeometry() \
            if state & (Qt.WindowState.WindowMaximized
                        | Qt.WindowState.WindowMinimized
                        | Qt.WindowState.WindowFullScreen) \
            else self.geometry()
        if rect.width() > 0 and rect.height() > 0:
            self.settings.main_window_geometry = [
                rect.x(), rect.y(), rect.width(), rect.height()]

    # --- ペイン配置プリセット（Jane式 2⇔3ペイン切替・右側切替） ---
    def set_pane_layout(self, layout: str) -> None:
        """表示メニュー等から配置を切り替えて設定へ保存する。"""
        layout = sanitize_pane_layout(layout)
        self._close_popups_for_layout()
        # 切替前に現在の配置でドラッグした幅を取り込む
        self._capture_pane_sizes()
        self.settings.pane_layout = layout
        self.settings.pane_right_side = sanitize_right_side(
            self.settings.pane_right_side)
        # プリセットを明示的に選んだら、手動表示／非表示の
        # 上書き（板一覧だけ隠す等）は消してプリセット通りにする
        self.settings.pane_board_visible = None
        self.settings.pane_list_visible = None
        note = self._apply_pane_layout()
        self._sync_pane_layout_menu()
        self.settings.save(self.config_dir / "config.json")
        label = PANE_LAYOUTS[layout]
        if layout == "two_pane":
            label += f"（右側: {PANE_RIGHT_SIDES[self.settings.pane_right_side]}）"
        self.statusBar().showMessage(f"ペイン配置: {label}{note}")

    def toggle_pane_2_3(self) -> None:
        """Jane の「2⇔3ペイン切替」。"""
        self.set_pane_layout(toggle_two_three(self.settings.pane_layout))

    def switch_pane_right_side(self) -> None:
        """Jane の「右側切替」。2ペイン以外では2ペインへ移って切り替える。"""
        self.settings.pane_right_side = other_right_side(
            self.settings.pane_right_side)
        self.set_pane_layout("two_pane")

    def init_thread_list_dock_title(self) -> None:
        """起動時にタイトルバー表示を当て、分離・結合へ追随させる。

        非表示は分離中だけ解除し（移動・結合・閉じる手段を
        残す）、結合し直したら設定通り隠れる。
        """
        dock = getattr(self, "list_dock", None)
        if dock is not None:
            dock.topLevelChanged.connect(
                lambda _floating:
                self.apply_thread_list_dock_title_visibility())
        self.apply_thread_list_dock_title_visibility()
        self.apply_board_tabs_auto_hide()

    def apply_thread_list_dock_title_visibility(self) -> None:
        """スレ一覧ドックのタイトルバー表示を設定へ寄せる。

        隠すときは高さ0の空ウィジェットをタイトルバーに
        差し替える（最大化・分離・閉じるボタンの帯が消え、
        その分スレ一覧が広がる）。分離中だけは移動・結合・
        閉じる手段を失わないよう既定タイトルバーを出し、
        結合し直したら設定通り隠れる（topLevelChanged で
        ここへ戻ってくる）。板一覧ドックは対象外。
        """
        dock = getattr(self, "list_dock", None)
        if dock is None:
            return
        visible = dock_title_bar_visible(
            getattr(self.settings,
                    "thread_list_dock_title_visible", True),
            dock.isFloating())
        if visible:
            if dock.titleBarWidget() is not None:
                dock.setTitleBarWidget(None)
        else:
            empty = getattr(
                self, "_list_dock_empty_titlebar", None)
            if empty is None:
                empty = QWidget(dock)
                empty.setFixedHeight(0)
                self._list_dock_empty_titlebar = empty
            if dock.titleBarWidget() is not empty:
                dock.setTitleBarWidget(empty)
        action = getattr(
            self, "thread_list_dock_title_action", None)
        if action is not None:
            action.setChecked(
                getattr(self.settings,
                        "thread_list_dock_title_visible", True)
                is not False)

    def set_thread_list_dock_title_visible(
            self, visible: bool, *, save: bool = True) -> bool:
        """タイトルバー表示を設定・反映・保存する。保存成否を返す。"""
        self.settings.thread_list_dock_title_visible = bool(visible)
        self.apply_thread_list_dock_title_visibility()
        if not save:
            return True
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                "スレ一覧ドックのタイトルバー表示を"
                f"保存できませんでした（再起動で戻ります）: {e}")
            return False
        return True

    def toggle_thread_list_dock_title(self) -> None:
        """表示メニュー／キー／ジェスチャでタイトルバーを開閉する。

        隠すとドックのドラッグ移動・×閉じもできなくなるので、
        戻し方をステータスバーに出す（表示→ペイン配置の
        同じ項目、設定→操作→タブとペインでも戻せる）。
        """
        visible = getattr(
            self.settings, "thread_list_dock_title_visible", True) \
            is False
        if not self.set_thread_list_dock_title_visible(visible):
            return
        if visible:
            self.statusBar().showMessage(
                "スレ一覧ドックのタイトルバーを表示しました")
        else:
            self.statusBar().showMessage(
                "スレ一覧ドックのタイトルバーを隠しました"
                "（戻すのは表示→ペイン配置→"
                "「スレ一覧ドックのタイトルバーの表示・非表示」）")

    # --- 板タブ帯の自動非表示（ヘッダー上の線にホバーで表示） ---
    def _ensure_board_tabs_hover_strip(self):
        """板タブ帯とスレ一覧ヘッダーの間に細い線領域を作る。"""
        strip = getattr(self, "_board_tabs_hover_strip", None)
        if strip is not None:
            return strip
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is None or board_tabs.parentWidget() is None:
            return None
        parent = board_tabs.parentWidget()
        layout = parent.layout()
        if layout is None:
            return None
        strip = _HoverStrip(parent)
        strip.setFixedHeight(6)
        strip.setToolTip(
            "ここにマウスを寄せると板タブが出ます")
        strip.setStyleSheet("background: palette(mid);")
        strip.on_enter = self._on_board_tabs_hover_enter
        layout.insertWidget(
            layout.indexOf(board_tabs) + 1, strip)
        self._board_tabs_hover_strip = strip
        return strip

    def apply_board_tabs_auto_hide(self) -> None:
        """板タブ帯の自動非表示設定を表示へ寄せる。

        オン: 板タブ帯を隠し、ヘッダー上の線だけ残す。
        オフ: 線を消して板タブ帯を常に出す（多段設定通り）。
        """
        auto_hide = getattr(
            self.settings, "board_tabs_auto_hide", False) is True
        if not auto_hide:
            self._board_tabs_hover_shown = False
            self._board_tabs_hover_leave_since = None
            timer = getattr(self, "_board_tabs_hover_timer", None)
            if timer is not None:
                timer.stop()
        strip = self._ensure_board_tabs_hover_strip()
        if strip is not None:
            strip.setVisible(auto_hide)
        apply_multi = getattr(self, "apply_multi_row_tabs", None)
        if apply_multi is not None:
            apply_multi()
        action = getattr(
            self, "board_tabs_auto_hide_action", None)
        if action is not None:
            action.setChecked(auto_hide)

    def _on_board_tabs_hover_enter(self) -> None:
        if getattr(self.settings, "board_tabs_auto_hide",
                   False) is not True:
            return
        self._board_tabs_hover_shown = True
        self._board_tabs_hover_leave_since = None
        apply_multi = getattr(self, "apply_multi_row_tabs", None)
        if apply_multi is not None:
            apply_multi()
        timer = getattr(self, "_board_tabs_hover_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setInterval(120)
            # timeout は QTimer の実在シグナル
            timer.timeout.connect(self._board_tabs_hover_tick)
            self._board_tabs_hover_timer = timer
        timer.start()

    def _board_tabs_hover_tick(self) -> None:
        """板タブ帯・線から離れたら少し待って隠す。

        右クリックメニュー表示中・ドラッグ中（ボタン押下中）は
        隠さない。フォーカスが板タブ側に残ったら一覧へ移す。
        """
        import time

        from PySide6.QtGui import QCursor
        if getattr(self.settings, "board_tabs_auto_hide",
                   False) is not True or not getattr(
                       self, "_board_tabs_hover_shown", False):
            timer = getattr(self, "_board_tabs_hover_timer", None)
            if timer is not None:
                timer.stop()
            return
        if QApplication.activePopupWidget() is not None or \
                QApplication.mouseButtons() != \
                Qt.MouseButton.NoButton:
            self._board_tabs_hover_leave_since = None
            return
        pos = QCursor.pos()
        inside = False
        for widget in (
                getattr(self, "_board_tabs_hover_strip", None),
                getattr(self, "board_tabs", None),
                getattr(self, "board_multi_bar", None)):
            if widget is None or not widget.isVisible():
                continue
            rect = widget.rect()
            rect.moveTopLeft(widget.mapToGlobal(rect.topLeft()))
            if rect.contains(pos):
                inside = True
                break
        if inside:
            self._board_tabs_hover_leave_since = None
            return
        now = time.monotonic()
        since = getattr(
            self, "_board_tabs_hover_leave_since", None)
        if since is None:
            self._board_tabs_hover_leave_since = now
            return
        if now - since < 0.45:
            return
        self._board_tabs_hover_shown = False
        self._board_tabs_hover_leave_since = None
        timer = getattr(self, "_board_tabs_hover_timer", None)
        if timer is not None:
            timer.stop()
        focus = QApplication.focusWidget()
        board_tabs = getattr(self, "board_tabs", None)
        if focus is not None and board_tabs is not None and \
                (focus is board_tabs
                 or board_tabs.isAncestorOf(focus)):
            table = getattr(self, "thread_table", None)
            if table is not None:
                table.setFocus()
        apply_multi = getattr(self, "apply_multi_row_tabs", None)
        if apply_multi is not None:
            apply_multi()

    def toggle_board_tabs_auto_hide(self) -> None:
        """表示メニュー／キー／ジェスチャで自動非表示を切り替える。"""
        auto_hide = getattr(
            self.settings, "board_tabs_auto_hide", False) is not True
        self.settings.board_tabs_auto_hide = auto_hide
        self.apply_board_tabs_auto_hide()
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                "板タブ帯の自動非表示を保存できませんでした"
                f"（再起動で戻ります）: {e}")
            return
        if auto_hide:
            self.statusBar().showMessage(
                "板タブ帯を自動で隠します"
                "（スレ一覧ヘッダー上の線にマウスを寄せると出ます）")
        else:
            self.statusBar().showMessage(
                "板タブ帯を常に出します")

    def show_pane_right_side(self, side: str) -> None:
        """2ペイン時に右側を寄せる（板を選んだら一覧、スレを開いたら
        スレビュー）。他の配置では何もしない。"""
        if sanitize_pane_layout(self.settings.pane_layout) != "two_pane":
            return
        side = sanitize_right_side(side)
        if self.settings.pane_right_side == side:
            return
        self._close_popups_for_layout()
        self.settings.pane_right_side = side
        self._apply_pane_layout()
        self.settings.save(self.config_dir / "config.json")

    def ensure_thread_list_visible(self) -> None:
        """明示的に一覧を開いたらスレ一覧ペインを必ず出す。

        show_pane_right_side は2ペインの右側切替専用で、
        手動で一覧ペインを隠した上書きや「スレビューのみ」
        配置では何もしない。そのままログ一覧・過去ログ一覧
        等を開くと、詰めた一覧が見えず「機能していない」
        ように見え、その後スレ一覧へ戻っても出てこない。
        Ctrl+F で検索欄を出すときと同じく、明示操作では
        ドック自体を表示して前面へ出す（表示状態の保存は
        ドック表示同期側に任せる）。
        """
        self.show_pane_right_side("list")
        dock = getattr(self, "list_dock", None)
        if dock is not None and not dock.isVisible():
            dock.show()
            dock.raise_()

    def _capture_pane_sizes(self) -> None:
        """現在の配置でドラッグ調整されたペイン幅/高さを設定へ取り込む。

        適用済み配置（_applied_pane_layout）が基準。切替直後でまだ
        旧配置の並びのままの幅を新配置の幅として誤って拾わない。
        分離中・非表示のドックは対象外。
        """
        applied = getattr(self, "_applied_pane_layout", None)
        board = getattr(self, "board_dock", None)
        listing = getattr(self, "list_dock", None)
        if applied is None or board is None or listing is None:
            return
        if applied == "columns3":
            if not board.isFloating() and board.isVisible() \
                    and board.width() > 50:
                widths = sanitize_pane_sizes(
                    self.settings.pane_columns3_widths)
                widths[0] = board.width()
                self.settings.pane_columns3_widths = widths
            if not listing.isFloating() and listing.isVisible() \
                    and listing.width() > 50:
                widths = sanitize_pane_sizes(
                    self.settings.pane_columns3_widths)
                widths[1] = listing.width()
                self.settings.pane_columns3_widths = widths
        elif applied in ("normal", "two_pane"):
            if not board.isFloating() and board.isVisible() \
                    and board.width() > 50:
                sizes = sanitize_pane_sizes(self.settings.pane_normal_sizes)
                sizes[0] = board.width()
                self.settings.pane_normal_sizes = sizes
            if not listing.isFloating() and listing.isVisible() \
                    and listing.height() > 50:
                sizes = sanitize_pane_sizes(self.settings.pane_normal_sizes)
                sizes[1] = listing.height()
                self.settings.pane_normal_sizes = sizes

    def _restore_pane_sizes(self, layout: str) -> None:
        """保存されたペイン幅/高さを当てる（配置が変わっていたら何もしない）。"""
        if sanitize_pane_layout(self.settings.pane_layout) != layout:
            return
        board, listing = self.board_dock, self.list_dock
        if layout == "columns3":
            widths = sanitize_pane_sizes(
                self.settings.pane_columns3_widths)
            docks, sizes = [], []
            for dock, width in zip((board, listing), widths):
                if not dock.isFloating() and dock.isVisible():
                    docks.append(dock)
                    sizes.append(width)
            if docks:
                self.resizeDocks(docks, sizes, Qt.Orientation.Horizontal)
        elif layout in ("normal", "two_pane"):
            sizes = sanitize_pane_sizes(self.settings.pane_normal_sizes)
            if not board.isFloating() and board.isVisible():
                self.resizeDocks([board], [sizes[0]],
                                 Qt.Orientation.Horizontal)
            if not listing.isFloating() and listing.isVisible():
                self.resizeDocks([listing], [sizes[1]],
                                 Qt.Orientation.Vertical)

    def _apply_pane_layout(self) -> str:
        """現在の設定の配置をドックへ反映する。注意書きを返す。

        開いているタブ・選択には触らない（ドックの移動と表示切替だけ）。
        分離中（別ウィンドウ）のドックは勝手に引き戻さない。
        ビューアドックも対象外。
        """
        # 再適用（分離から戻す等）でもドラッグした幅を失わない
        self._capture_pane_sizes()
        # 配置を当て直したら左端ホバーの一時表示ではなくなる
        self._board_hover_auto_opened = False
        self._board_hover_trigger_since = None
        self._board_hover_leave_since = None
        layout = sanitize_pane_layout(self.settings.pane_layout)
        # 手動で隠した板一覧等は上書きとして保存されているので、
        # 起動時・再適用時もプリセットへ上乗せして戻さない
        visible = effective_pane_visibility(
            layout, self.settings.pane_right_side,
            getattr(self.settings, "pane_board_visible", None),
            getattr(self.settings, "pane_list_visible", None))
        board, listing = self.board_dock, self.list_dock
        skipped = [d.windowTitle() for d in (board, listing)
                   if d.isFloating()]
        # 表示切替が手動操作と誤認されないよう、適用中は同期を止める
        self._applying_pane_layout = True
        try:
            # 並び: 縦3列だけ板一覧の右にスレ一覧を割り込ませ、
            # それ以外は板一覧=左、スレ一覧=上（右上）の通常の並びに戻す。
            # 片方だけ分離中でも、残りのドックは配置の並びへ寄せる
            if not board.isFloating() and not listing.isFloating():
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, board)
                if layout == "columns3":
                    self.splitDockWidget(board, listing,
                                         Qt.Orientation.Horizontal)
                else:
                    self.addDockWidget(
                        Qt.DockWidgetArea.TopDockWidgetArea, listing)
            elif not board.isFloating():
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, board)
            elif not listing.isFloating():
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea
                    if layout == "columns3"
                    else Qt.DockWidgetArea.TopDockWidgetArea, listing)
            self.setCorner(Qt.Corner.TopLeftCorner,
                           Qt.DockWidgetArea.LeftDockWidgetArea)
            for dock, key in ((board, "board"), (listing, "list")):
                if dock.isFloating():
                    continue  # 分離中は表示もそのまま
                dock.setVisible(visible[key])
                if visible[key]:
                    dock.raise_()
            # スレビューは中央ウィジェット。隠すときは高さも潰して
            # スレ一覧が右側いっぱいに広がるようにする
            review = getattr(self, "review_pane", None)
            if review is not None:
                if visible["review"]:
                    review.setMaximumHeight(16777215)  # QWIDGETSIZE_MAX
                    review.show()
                else:
                    review.hide()
                    review.setMaximumHeight(0)
        finally:
            self._applying_pane_layout = False
        if visible["review"]:
            # スレビュー再表示ではタブ切替が起きないので、
            # Ctrl+ホイールで保留中のフォント再描画を当てる
            # （分離側でサイズを変えた間に隠れていた表示中タブ等）
            for group in (getattr(self, "thread_tabs", None),
                          getattr(self, "thread_tabs_b", None)):
                if group is None:
                    continue
                view = group.currentWidget()
                thread = next(
                    (t for t, v in getattr(
                        self, "tabs", {}).values() if v is view),
                    None)
                ensure = getattr(
                    self, "_ensure_lazy_tab_loaded", None)
                if ensure is not None:
                    ensure(view)
                self._render_font_pending(thread, view)
        self._rescue_pane_focus(visible)
        self._applied_pane_layout = layout
        # ピン留め（固定表示）中は配置で隠れても出し直す。
        # 起動直後（ホバー初期化前）は初期化側が控えてから当てる
        if getattr(self, "_board_hover_timer", None) is not None:
            apply_pin = getattr(
                self, "apply_board_pin_after_layout", None)
            if apply_pin is not None:
                apply_pin(from_layout=True)
        # ドックの再配置で幅が既定へ戻るため、保存した幅を当て直す。
        # 起動直後などレイアウト確定前は resizeDocks が効かないことが
        # あるので、イベントループへ回してからも当てる
        self._restore_pane_sizes(layout)
        QTimer.singleShot(0, lambda: self._restore_pane_sizes(layout))
        if skipped:
            return (f"（分離中の{'・'.join(skipped)}はそのまま）")
        return ""

    def _sync_pane_layout_menu(self) -> None:
        actions = getattr(self, "pane_layout_actions", None)
        if not actions:
            return
        layout = sanitize_pane_layout(self.settings.pane_layout)
        for name, action in actions.items():
            action.setChecked(name == layout)

    def _rescue_pane_focus(self, visible: dict) -> None:
        """隠れたペインにフォーカスが残ったら見えている側へ移す。

        ダイアログやアドレスバー等、見えている場所のフォーカスは奪わない。
        """
        focus = QApplication.focusWidget()
        if focus is not None and focus.isVisible():
            return
        target = None
        group = getattr(self, "active_group", None)
        view = group.currentWidget() if group is not None else None
        if visible.get("review") and not visible.get("list") \
                and view is not None:
            target = view
        elif visible.get("list") and not visible.get("review"):
            target = getattr(self, "thread_table", None)
        elif visible.get("board") and not visible.get("list") \
                and not visible.get("review"):
            target = getattr(self, "board_tree", None)
        elif focus is not None:
            # 全部表示なのにフォーカス先が隠れている場合の逃げ道
            target = view or getattr(self, "thread_table", None)
        if target is not None:
            target.setFocus()

    def _on_pane_dock_visibility(self, _visible: bool) -> None:
        """表示メニューやドックの×で手動表示/非表示されたときの同期。

        結果がプリセットに一致すれば配置として保存し、一致しなければ
        プリセットから外れた分を上書きとして保存する。どちらも
        再起動後に戻らない。配置適用中・ホバーの一時表示・
        分離中・起動直後・終了中は対象外。
        """
        if getattr(self, "_applying_pane_layout", False):
            return
        if getattr(self, "_board_hover_applying", False):
            # 左端ホバーの一時表示・ピン留めは配置自体を変えない
            return
        if getattr(self, "_app_closing", False):
            return  # 終了時のドック閉じ通知で保存し直さない
        if not self.isVisible() or self.isMinimized():
            return  # 起動前・最小化等で全部隠れて見える状態は対象外
        board, listing = self.board_dock, self.list_dock
        if board.isFloating() or listing.isFloating():
            return
        review = getattr(self, "review_pane", None)
        pinned = getattr(self.settings, "board_list_pinned", False) \
            is True
        layout, side, board_override, listing_override = \
            manual_pane_state(
                board.isVisible(), listing.isVisible(),
                review.isVisible() if review is not None else True,
                self.settings.pane_layout,
                self.settings.pane_right_side,
                board_pinned=pinned)
        if layout == self.settings.pane_layout and \
                side == self.settings.pane_right_side and \
                board_override == getattr(
                    self.settings, "pane_board_visible", None) and \
                listing_override == getattr(
                    self.settings, "pane_list_visible", None):
            return
        self.settings.pane_layout = layout
        self.settings.pane_right_side = side
        self.settings.pane_board_visible = board_override
        self.settings.pane_list_visible = listing_override
        self._sync_pane_layout_menu()
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                "ペインの表示状態を保存できませんでした"
                f"（再起動で戻ります）: {e}")
            return
        if board_override is None and listing_override is None:
            label = PANE_LAYOUTS[layout]
            if layout == "two_pane":
                label += f"（右側: {PANE_RIGHT_SIDES[side]}）"
            self.statusBar().showMessage(f"ペイン配置: {label}")
        else:
            self.statusBar().showMessage(
                "ペインの表示状態を保存しました"
                "（再起動後も保たれます）")

    def toggle_detach_pane(self, dock) -> None:
        """板一覧/スレ一覧ペインの分離⇔結合。

        配置で隠れているペインを分離したら見えるようにし、結合したら
        配置プリセットの表示へ戻す（勝手に全部出てこない）。
        """
        self._capture_pane_sizes()
        if dock is getattr(self, "board_dock", None):
            self._board_hover_auto_opened = False
            self._board_hover_trigger_since = None
            self._board_hover_leave_since = None
        self._applying_pane_layout = True
        try:
            dock.setFloating(not dock.isFloating())
            if dock.isFloating():
                dock.show()
                dock.raise_()
        finally:
            self._applying_pane_layout = False
        if not dock.isFloating():
            self._apply_pane_layout()

    # --- 分割ビュー・ウィンドウ分離（マルチモニタ対応） ---
    def _activate_group(self, group: QTabWidget) -> None:
        # 片側の最後のタブを閉じる/分離すると、そのグループの
        # currentChanged(-1) で空側が操作対象になってしまう。
        # 反対側にタブが残っているならそちらを操作対象にする
        # （見えているタブがあるのに「タブがありません」と
        # 言われないように。空側自体は _collapse_empty_split
        # が畳む）
        if group.count() == 0:
            other = self.thread_tabs_b \
                if group is self.thread_tabs else self.thread_tabs
            if other is not None and other.count():
                group = other
        self.active_group = group
        self.on_thread_tab_changed(group.currentIndex())
        # アクティブ/非アクティブでタブ色が変わる
        self.refresh_tab_colors()

    def _group_of(self, view) -> QTabWidget | None:
        if view is None or isinstance(view, bool):
            return None
        for group in (self.thread_tabs, self.thread_tabs_b):
            if group is not None and group.indexOf(view) >= 0:
                return group
        return None

    def _split_target_view(self, view=None):
        """分割/移動の対象タブを決める。

        明示指定＞ジェスチャ元＞操作対象グループの現在タブ＞
        残りのグループの現在タブ。操作対象が空側を指したままの
        状態でも、見えているタブを対象にできるようにする。
        """
        if view is not None and not isinstance(view, bool):
            return view
        context = getattr(self, "_gesture_context", None) or {}
        view = context.get("view")
        if view is not None:
            return view
        for group in (getattr(self, "active_group", None),
                      self.thread_tabs, self.thread_tabs_b):
            if group is not None and group.currentWidget() is not None:
                return group.currentWidget()
        return None

    def _schedule_split_collapse(self) -> None:
        """片側が空になった分割を次のイベントループで畳む。

        一括クローズ（重複タブ整理等）の途中で畳むと、残りの
        対象タブのグループ/インデックスがずれて閉じ損ねるため、
        同期処理が終わってから判定する。その間に空側へタブが
        戻っていれば畳まない。
        """
        if getattr(self, "thread_tabs_b", None) is None:
            return
        if getattr(self, "_split_collapse_scheduled", False):
            return
        self._split_collapse_scheduled = True
        QTimer.singleShot(0, self._collapse_empty_split)

    def _collapse_empty_split(self) -> None:
        """分割の片側が空なら分割を解除して全幅に戻す。

        タブを閉じる/分離する/復元で片側が空になったとき用。
        ペイン配置（2ペインの右側）は動かさず、理由表示も
        一括操作の要約を上書きしないよう出さない。
        """
        self._split_collapse_scheduled = False
        group_b = getattr(self, "thread_tabs_b", None)
        if group_b is None:
            return
        if self.thread_tabs.count() and group_b.count():
            return
        self.unsplit_view(_collapse=True)

    def _capture_split_ratio(self) -> None:
        """現在の分割比率を設定へ覚える（設定オンのときだけ）。

        分割解除・向き切替の前に呼ぶ。次に分割したとき同じ
        比率で開く。セッション側の比率保存とは別に、同一
        セッション内の分割し直しでも効かせるためのもの。
        """
        settings = getattr(self, "settings", None)
        if settings is None or not getattr(
                settings, "split_remember_ratio", True):
            return
        splitter = getattr(self, "thread_splitter", None)
        if splitter is None or getattr(
                self, "thread_tabs_b", None) is None:
            return
        sizes = splitter.sizes()
        total = sum(sizes)
        if len(sizes) == 2 and total > 0 and min(sizes) >= 40:
            from .splitdrag import sanitize_split_ratio
            settings.split_ratio = sanitize_split_ratio(
                sizes[0] / total)

    def _apply_split_ratio(self) -> None:
        """設定の比率（覚えた比率／既定の割合）で境界を置く。"""
        from .splitdrag import effective_split_ratio
        sizes = self.thread_splitter.sizes()
        total = sum(sizes) or 800
        ratio = effective_split_ratio(self.settings)
        first = int(total * ratio)
        self.thread_splitter.setSizes([first, total - first])

    def _balance_splitter(self) -> None:
        """分割の片側が潰れていたら半々へ戻す。

        境界を端までドラッグした状態で左右⇔上下を切り替えると、
        向きだけ変わって片側が見えないまま「効かない」ように
        見えるため、極端に小さい側があるときだけ均す。
        """
        sizes = self.thread_splitter.sizes()
        total = sum(sizes)
        if len(sizes) == 2 and total > 0 and min(sizes) < 80:
            self.thread_splitter.setSizes(
                [total // 2, total - total // 2])

    def split_view(self, orientation,
                   move_current: bool = True, view=None,
                   move_view: bool = False) -> None:
        """スレッド表示を左右／上下に分割し、現在のタブを反対側へ。

        move_current=False は起動時のセッション復元用（分割側の
        タブは復元側が移すので、現在タブを勝手に移さない）。
        view 指定時はそのタブ（右クリックしたタブ）を反対側へ移す。
        ジェスチャ元が分離窓ならメイン側を勝手に分割しない。
        """
        if move_current:
            view = self._split_target_view(view)
            if view is not None and self._group_of(view) is None:
                self.statusBar().showMessage(
                    "分離ウィンドウでは分割できません"
                    "（タブに戻してから実行してください）")
                return
            # 旧状態等で片側が空の分割が残っていたら先に畳んで
            # から通常の分割として扱う（空側を残したまま
            # 向きだけ変えない）
            if self.thread_tabs_b is not None and (
                    not self.thread_tabs.count()
                    or not self.thread_tabs_b.count()):
                self._collapse_empty_split()
            # 空側だけの分割を作らない。タブが0〜1枚では
            # 片側が真っ白なまま残って「効かない/壊れた」
            # ように見えるため、ペインを動かす前に理由を出す
            if self.thread_tabs_b is None \
                    and self.thread_tabs.count() < 2:
                self.statusBar().showMessage(
                    "分割するにはスレッドタブが2つ以上必要です"
                    f"（現在{self.thread_tabs.count()}つ）")
                return
            # 既に分割中で、対象がその側の唯一のタブなら
            # 反対側へ移すとこちら側が空になる。向きだけ
            # 変えて理由表示を上書きしないよう先に止める
            if move_view and view is not None \
                    and self.thread_tabs_b is not None:
                src = self._group_of(view)
                if src is not None and src.count() < 2:
                    self.statusBar().showMessage(
                        "このタブを反対側へ移すとこちら側が"
                        "空になるため移動できません"
                        "（分割を解除してください）")
                    return
            # 2ペインでスレ一覧側を表示中だと、分割しても
            # スレビューが隠れたままで効かないように見える
            self.show_pane_right_side("review")
        self._close_popups_for_layout()
        label = ("左右" if orientation == Qt.Orientation.Horizontal
                 else "上下")
        if self.thread_tabs_b is not None:
            self._capture_split_ratio()
            self.thread_splitter.setOrientation(orientation)
            self._balance_splitter()
            if move_current and move_view and view is not None:
                # 右クリックしたタブを反対側へ移す
                # （既に分割中でも対象タブが動く）
                self.move_tab_other(view=view)
                self._balance_splitter()
            if move_current:
                self.statusBar().showMessage(
                    f"スレッドを{label}に分割表示しています")
                self._schedule_session_save()
            return
        group_b = QTabWidget(self)
        group_b.setTabsClosable(True)
        group_b.setDocumentMode(True)
        group_b.tabCloseRequested.connect(
            lambda i: self.close_tab(i, group_b))
        group_b.currentChanged.connect(
            lambda _i: self._activate_group(group_b))
        group_b.tabBarClicked.connect(
            lambda i: self.on_thread_tab_clicked(group_b, i))
        group_b.tabBarDoubleClicked.connect(
            lambda i: self._on_thread_tab_double_clicked(group_b, i))
        group_b.tabBar().installEventFilter(self)
        # タブのドラッグ&ドロップ受け付け（本体・多段バー含む）
        group_b.setAcceptDrops(True)
        group_b.installEventFilter(self)
        # 2つ目のグループでもタブ右クリック（ロック等）を使えるように
        group_b.tabBar().setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        group_b.tabBar().customContextMenuRequested.connect(
            lambda pos: self._thread_tab_menu(group_b, pos))
        self.thread_tabs_b = group_b
        # 多段タブ用バーをグループの上に置く（1つ目のグループと同じ形）
        from .tabbar import MultiRowTabBar
        self.thread_multi_bar_b = MultiRowTabBar(group_b, self)
        self.thread_multi_bar_b.setAcceptDrops(True)
        self.thread_multi_bar_b.installEventFilter(self)
        self.thread_multi_bar_b.on_tab_drag = lambda index: \
            self.start_tab_drag(
                group_b.widget(index), self.thread_multi_bar_b)
        container = QWidget(self)
        container_layout = QVBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)
        container_layout.addWidget(self.thread_multi_bar_b)
        container_layout.addWidget(group_b, 1)
        self.apply_font_sizes()
        self.thread_splitter.setOrientation(orientation)
        self.thread_splitter.addWidget(container)
        self.apply_multi_row_tabs()
        self.apply_tab_size()
        if move_current:
            self.move_tab_other(view=view)
        self._apply_split_ratio()
        if move_current:
            self.statusBar().showMessage(
                f"スレッドを{label}に分割表示しました")
        # 新しいグループのタブバー／多段ボタンへ色・フォント設定
        # （スレタイトル）を当て、apply_font_sizes で基準サイズへ
        # 戻った既存バーの領域フォントも当て直す
        self.apply_area_styles()

    def unsplit_view(self, _checked: bool = False, *,
                     _collapse: bool = False) -> None:
        """分割を解除してタブを重ねて表示する。

        _collapse=True は片側が空になったときの内部処理用
        （ペイン配置を動かさず、理由表示も出さない）。
        _checked は QAction.triggered(bool) から直接接続された
        ときに渡る checked 値で、無視する。以前はキーワード
        専用引数だけだったため、表示メニュー・タブ右クリック・
        キー/ジェスチャ（run_action→trigger）経由の解除が
        TypeError で無言に失敗していた（2026-12-18 実機報告）。
        """
        if self.thread_tabs_b is None:
            if not _collapse:
                self.statusBar().showMessage(
                    "分割されていません"
                    "（既にタブを重ねて表示しています）")
            return
        # ジェスチャ元が分離窓ならメイン側の分割を勝手に
        # 解除しない（分割・移動と同じ扱い）。描いた側が
        # 分割内なら、そのタブを選択したまま解除する
        gesture_view = None
        if not _collapse:
            context = getattr(self, "_gesture_context", None) or {}
            gesture_view = context.get("view")
            if gesture_view is not None \
                    and self._group_of(gesture_view) is None:
                self.statusBar().showMessage(
                    "分離ウィンドウでは分割を解除できません"
                    "（タブに戻してから実行してください）")
                return
            self.show_pane_right_side("review")
        self._close_popups_for_layout()
        self._capture_split_ratio()
        if getattr(self.settings, "split_remember_ratio", True):
            try:
                self.settings.save(self.config_dir / "config.json")
            except OSError:
                pass  # 比率が保存できなくても解除自体は続ける
        group_b = self.thread_tabs_b
        # 解除後に見えているべきタブを先に決める。単に B 側を
        # A へ追加するだけだと A の旧選択が残り、B 側で
        # 読んでいたスレから別スレへ跳んでしまう
        current = gesture_view
        if current is None or self._group_of(current) is None:
            active = getattr(self, "active_group", None)
            current = active.currentWidget() \
                if active is not None else None
        if current is None:
            current = group_b.currentWidget() \
                or self.thread_tabs.currentWidget()
        focus = QApplication.focusWidget()
        # B 側コンテナごと消える場所にフォーカスがあったときだけ
        # 選択タブへ戻す（アドレスバー等のフォーカスは奪わない）
        focus_in_split = focus is not None and (
            focus is current or group_b.isAncestorOf(focus))
        # ジェスチャ元が A 側の現在タブで、操作対象だけ B 側
        # だった場合、解除後も A の選択は変わらないため
        # currentChanged が出ず、アドレスバー・ステータス情報・
        # 検索ハイライトが B 側のスレのまま残る。後で明示同期する
        sync_current = current is not None \
            and self.thread_tabs.currentWidget() is current \
            and getattr(self, "active_group", None) \
            is not self.thread_tabs
        # 解除途中の removeTab/addTab/setCurrentWidget で
        # currentChanged が出ても未読取得を始めない（解除は
        # タブ選択ではない。解除前に予約済みの分はトークンが
        # 進まないのでそのまま生きる）
        self._suppress_unread_tab_fetch = True
        try:
            self._unsplit_move_tabs(group_b, current, focus_in_split,
                                    sync_current)
        finally:
            self._suppress_unread_tab_fetch = False
        if not _collapse:
            self.statusBar().showMessage(
                "分割を解除してタブを重ねて表示しました")
        self._schedule_session_save()

    def _unsplit_move_tabs(self, group_b, current, focus_in_split,
                           sync_current) -> None:
        while group_b.count():
            view = group_b.widget(0)
            title = group_b.tabText(0)
            group_b.removeTab(0)
            idx = self.thread_tabs.addTab(view, title)
            self.thread_tabs.setTabToolTip(idx, title)
        container = self.thread_splitter.widget(1)
        if container is not None:
            container.setParent(None)
            container.deleteLater()
        self.thread_tabs_b = None
        self.thread_multi_bar_b = None
        self.active_group = self.thread_tabs
        if current is not None \
                and self.thread_tabs.indexOf(current) >= 0:
            self.thread_tabs.setCurrentWidget(current)
            if focus_in_split:
                current.setFocus()
        # addTab し直したタブは文字色・●マークを引き継がないので
        # 即当て直す（定期タイマー任せだと最大1秒無色になる）
        self.refresh_tab_colors()
        if sync_current and current is not None:
            self.on_thread_tab_changed(
                self.thread_tabs.indexOf(current))

    def move_tab_other(self, view=None) -> bool:
        # QAction.triggered(bool) から直接接続されると bool が
        # view に入る（表示メニュー/ジェスチャ/キー経由で
        # 壊れていた）。bool は指定なしとして扱う
        if isinstance(view, bool):
            view = None
        if self.thread_tabs_b is None:
            # 未分割なら左右分割として効かせる（タブ数不足等の
            # 理由表示は split_view 側）。対象タブは引き継ぐ
            self.split_view(Qt.Orientation.Horizontal, view=view)
            return self.thread_tabs_b is not None
        # ジェスチャ元タブがあればそれを移す（分割の
        # 非アクティブ側で描いてもアクティブ側の別タブが
        # 移動しない。分離窓では理由表示）
        view = self._split_target_view(view)
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return False
        src_group = self._group_of(view)
        if src_group is None:
            self.statusBar().showMessage(
                "分離ウィンドウのタブは反対側へ移動できません"
                "（タブに戻してから実行してください）")
            return False
        if src_group.count() < 2:
            # 移すとこちら側が空のまま残る。分割を保ちたい
            # 意図と衝突するので、理由を出して止める
            self.statusBar().showMessage(
                "このタブを反対側へ移すとこちら側が"
                "空になるため移動できません"
                "（分割を解除してください）")
            return False
        self._close_popups_for_layout()
        index = src_group.indexOf(view)
        dst_group = self.thread_tabs_b \
            if src_group is self.thread_tabs else self.thread_tabs
        title = src_group.tabText(index)
        focus = QApplication.focusWidget()
        focus_in_view = focus is not None and (
            focus is view or view.isAncestorOf(focus))
        src_group.removeTab(index)
        idx = dst_group.addTab(view, title)
        dst_group.setTabToolTip(idx, title)
        dst_group.setCurrentWidget(view)
        self.active_group = dst_group
        if focus_in_view:
            view.setFocus()
        # active_group 確定後に当て直す（オートリロード中の判定は
        # current_thread 経由で active_group を見るため。addTab
        # し直したタブの文字色・●マークもここで付く）
        self.refresh_tab_colors()
        self._schedule_session_save()
        return True

    def move_tab_to_group(self, view, dst_group,
                          index: int | None = None) -> bool:
        """タブを指定グループの指定位置へ移す（ドラッグ&ドロップ用）。

        同じグループ内なら並べ替え。反対側へ移して元の側が
        空になったら分割を畳む（全部移したら重ねて表示に戻る
        のが自然なため。メニューの「反対側へ移動」は従来通り
        空側を作らない）。
        """
        src_group = self._group_of(view)
        # 移動先はスレタブの2グループだけ（板タブ等へ
        # スレ表示を挿し込まない）
        if src_group is None or dst_group is None \
                or dst_group not in (
                    self.thread_tabs,
                    getattr(self, "thread_tabs_b", None)):
            return False
        src_index = src_group.indexOf(view)
        if isinstance(index, bool) \
                or not isinstance(index, int):
            index = dst_group.count()
        index = max(0, min(index, dst_group.count()))
        if src_group is dst_group:
            # 挿入位置は「そのタブの前」を指す。自分より後ろへの
            # 移動では取り除いた分だけ1つ戻す
            target = index - 1 if index > src_index else index
            if target == src_index:
                # 同じ位置へのドロップでも対象タブを前面化する
                # （多段ボタンは押下で選択が変わらないため、
                # ここで何もしないと読んでいたタブと食い違う）
                dst_group.setCurrentWidget(view)
                self.active_group = dst_group
                self.refresh_tab_colors()
                self._schedule_session_save()
                return True
            dst_group.tabBar().moveTab(src_index, target)
            dst_group.setCurrentWidget(view)
            self.active_group = dst_group
            self.refresh_tab_colors()
            self._schedule_session_save()
            return True
        self._close_popups_for_layout()
        title = src_group.tabText(src_index)
        focus = QApplication.focusWidget()
        focus_in_view = focus is not None and (
            focus is view or view.isAncestorOf(focus))
        src_group.removeTab(src_index)
        idx = dst_group.insertTab(index, view, title)
        dst_group.setTabToolTip(idx, title)
        dst_group.setCurrentWidget(view)
        self.active_group = dst_group
        if focus_in_view:
            view.setFocus()
        self.refresh_tab_colors()
        if src_group.count() == 0:
            # 片側が空になったら畳んで全幅に戻す
            self._collapse_empty_split()
            self.statusBar().showMessage(
                "タブを移動しました（分割を解除しました）")
        else:
            self.statusBar().showMessage("タブを反対側へ移動しました")
        self._schedule_session_save()
        return True

    def start_tab_drag(self, view, source) -> bool:
        """スレタブのドラッグを開始する（タブバー／多段ボタンから）。

        実体（ビュー）は self._dragging_tab_view に保持し、MIME
        には目印だけ入れる。ドロップ判定は inputops の
        eventFilter（DragEnter/Drop）側で行う。
        開始できたら True（多段ボタン側がマウス移動を消費する
        かどうかの判定に使う）。
        """
        if view is None or self._group_of(view) is None:
            return False
        if not getattr(self.settings, "split_tab_drag", True):
            return False
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QDrag
        from .splitdrag import TAB_DRAG_MIME
        # 押下中にキー操作で分割解除されると、ドラッグ元
        # （B側タブバー/多段バー）が削除済みの場合がある。
        # 現在生きているバー以外はメインウィンドウを元にする
        valid_sources = {
            tabs.tabBar() for tabs in (
                self.thread_tabs,
                getattr(self, "thread_tabs_b", None))
            if tabs is not None}
        valid_sources.update(
            bar for bar in (
                getattr(self, "thread_multi_bar", None),
                getattr(self, "thread_multi_bar_b", None))
            if bar is not None)
        if source not in valid_sources:
            source = self
        self._close_popups_for_layout()
        mime = QMimeData()
        mime.setData(TAB_DRAG_MIME, b"1")
        drag = QDrag(source)
        drag.setMimeData(mime)
        self._dragging_tab_view = view
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self._dragging_tab_view = None
        return True

    def handle_tab_drop(self, dst_group, index=None,
                        edge_orientation=None) -> bool:
        """ドラッグ中タブのドロップを受ける。

        edge_orientation 指定時（未分割で右端／下端へドロップ）
        はその向きに分割してドラッグしたタブを反対側へ移す。
        それ以外は dst_group の index 位置へ移す／並べ替える。
        """
        view = getattr(self, "_dragging_tab_view", None)
        if view is None or self._group_of(view) is None:
            return False
        if edge_orientation is not None:
            if self.thread_tabs_b is not None:
                return False
            if not getattr(self.settings,
                           "split_drop_to_split", True):
                self.statusBar().showMessage(
                    "端へのドロップで分割する設定がオフです"
                    "（設定→操作→タブとペイン）")
                return False
            orientation = Qt.Orientation.Horizontal \
                if edge_orientation == "horizontal" \
                else Qt.Orientation.Vertical
            self.split_view(orientation, view=view, move_view=True)
            return self.thread_tabs_b is not None
        if dst_group is None:
            return False
        return self.move_tab_to_group(view, dst_group, index)

    def reattach_all(self) -> None:
        """分離したドックとスレッドウィンドウをすべて戻す。"""
        self._applying_pane_layout = True
        try:
            # ビューアはペイン配置の対象外なので、結合し直す
            # 前の表示状態を保つ（閉じていたビューアを
            # 「すべて戻す」で勝手に開かない）
            viewer_was_visible = self.viewer_dock.isVisible()
            for dock in (self.board_dock, self.list_dock,
                         self.viewer_dock):
                dock.setFloating(False)
            if viewer_was_visible:
                # 動画が別窓にある等で中身が無いまま
                # 空白のドックを表示しない
                self._ensure_viewer_dock_content()
                self.viewer_dock.show()
            vertical = getattr(self, "vertical_bars_dock", None)
            if vertical is not None:
                # ×閉じ扱い（設定オフ＋横バー表示）を通さず、
                # 初期化として直接隠す。横バーは後段で出す。
                # 結合し直す移動（topLevelChanged 含む）で
                # 設定の左右を上書きしないよう先に印を立てる
                self._applying_vertical_bars = True
                try:
                    vertical.setFloating(False)
                    vertical.hide()
                    # 左へ戻す移動で、設定の左右（右配置）を
                    # 左へ上書きしない。後段の apply で設定の
                    # 側へ出し直す
                    self.addDockWidget(
                        Qt.DockWidgetArea.LeftDockWidgetArea,
                        vertical)
                    vertical.hide()
                finally:
                    self._applying_vertical_bars = False
        finally:
            self._applying_pane_layout = False
        # 戻した板一覧・スレ一覧は現在のペイン配置の並び・表示へ寄せる
        # （スレビューのみ等の配置で勝手に全部出てこないように）
        self._apply_pane_layout()
        # 縦バーは設定オンなら戻した側へ出し直す（隠したまま
        # 設定・チェックだけオンで横バーも無い状態にしない）。
        # 幅は開閉状態に応じた標準幅へ寄せ直す
        if getattr(self.settings, "vertical_bars_enabled", False) \
                is True:
            self._vertical_width_applied = False
            apply_vertical = getattr(
                self, "apply_vertical_bars", None)
            if apply_vertical is not None:
                apply_vertical()
        for window in list(self.detached_windows):
            window.close()  # closeEvent でタブに戻る

    def detach_tab(self) -> None:
        """対象タブを別ウィンドウで開く（閉じるとタブに戻る）。

        ジェスチャ元タブがあればそれを分離する（分割の
        非アクティブ側で描いてもアクティブ側の別タブが
        分離されない。分離窓では理由表示）。
        """
        context = getattr(self, "_gesture_context", None) or {}
        gesture_view = context.get("view")
        if gesture_view is not None:
            group = self._group_of(gesture_view)
            if group is None:
                self.statusBar().showMessage(
                    "既に別ウィンドウで開いています")
                return
            index = group.indexOf(gesture_view)
        else:
            group = self.active_group
            index = group.currentIndex()
        if index < 0:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        self._close_popups_for_layout()
        view = group.widget(index)
        title = group.tabText(index)
        thread = next((t for t, v in self.tabs.values()
                       if v is view), None)
        group.removeTab(index)
        window = DetachedThreadWindow(self, view, title)
        window.show()
        self.detached_windows.append(window)
        ensure = getattr(self, "_ensure_lazy_tab_loaded", None)
        if ensure is not None:
            ensure(view)
        # 保留中のフォント再描画があれば分離先で当てる
        self._render_font_pending(thread, view)
        # 分割の片側が空になったら畳んで全幅に戻す
        self._schedule_split_collapse()
        self._schedule_session_save()
        # 分離先で表示し続けるタブも未読取得の対象にする
        # （元グループの隣タブ選択で予約が消えるため）
        if thread is not None:
            maybe_fetch = getattr(
                self, "_maybe_fetch_unread_on_tab_select", None)
            if maybe_fetch is not None:
                maybe_fetch(thread)

    def reattach_view(self, view, title: str) -> None:
        self._close_popups_for_layout()
        idx = self.active_group.addTab(view, title)
        self.active_group.setTabToolTip(idx, title)
        self.active_group.setCurrentWidget(view)
        # addTab し直したタブへ文字色・●マークを即当てる
        self.refresh_tab_colors()
        self._schedule_session_save()

    def arrange_windows(self, mode: str) -> None:
        """別ウィンドウのスレッドを重ねて/並べて/最大化表示。"""
        windows = [w for w in self.detached_windows if w.isVisible()]
        if not windows:
            # タブ表示中は別ウィンドウが無いので、重ねて＝分割解除、
            # 左右／上下に並べて＝分割ビューとして効かせる。
            # 以前は理由表示だけで何も起きず、窓メニューの
            # 「重ねて／並べて」が効かないように見えていた
            if mode == "cascade":
                self.unsplit_view()
            elif mode == "tile_h":
                self.split_view(Qt.Orientation.Horizontal)
            elif mode == "tile_v":
                self.split_view(Qt.Orientation.Vertical)
            else:
                self.statusBar().showMessage(
                    "別ウィンドウのスレッドがありません"
                    "（タブを別ウィンドウで開いてください）")
            return
        screen = QApplication.primaryScreen().availableGeometry()
        if mode == "cascade":
            for i, w in enumerate(windows):
                w.showNormal()
                w.setGeometry(screen.x() + i * 32, screen.y() + i * 32,
                              900, 700)
        elif mode in ("tile_h", "tile_v"):
            n = len(windows)
            for i, w in enumerate(windows):
                w.showNormal()
                if mode == "tile_h":
                    width = screen.width() // n
                    w.setGeometry(screen.x() + i * width, screen.y(),
                                  width, screen.height())
                else:
                    height = screen.height() // n
                    w.setGeometry(screen.x(), screen.y() + i * height,
                                  screen.width(), height)
        elif mode == "maximize":
            for w in windows:
                w.showMaximized()
        elif mode == "restore":
            for w in windows:
                w.showNormal()
        # 別ウィンドウがあるときはそちらが対象で、分割表示は
        # そのまま。タブ表示中の「重ねて＝分割解除」と混同して
        # 効いていないように見えないよう明示する
        if mode in ("cascade", "tile_h", "tile_v") \
                and getattr(self, "thread_tabs_b", None) is not None:
            label = {"cascade": "重ねて",
                     "tile_h": "左右に並べて",
                     "tile_v": "上下に並べて"}[mode]
            self.statusBar().showMessage(
                f"別ウィンドウを{label}表示しました"
                "（分割表示はそのままです。"
                "解除は表示メニューの「分割を解除」から）")


    # --- 配置の初期化（縦バーは verticalbars.py） ---
    _TOOLBAR_AREA_BY_NAME = {
        "top": Qt.ToolBarArea.TopToolBarArea,
        "bottom": Qt.ToolBarArea.BottomToolBarArea,
    }

    def _toolbar_area_name(self, toolbar) -> str | None:
        """ツールバーが今いる領域名。分離中・未配置は None。"""
        if toolbar is None or toolbar.isFloating():
            return None
        area = self.toolBarArea(toolbar)
        for name, value in self._TOOLBAR_AREA_BY_NAME.items():
            if area == value:
                return name
        return None

    def reset_window_layout_action(self) -> None:
        """ウィンドウ・ペイン配置を初期設定に戻す（確認付き）。

        ドック・分離窓・分割・ツールバー類・メイン窓の位置と
        大きさを既定へ戻す。開いているタブ・設定値そのもの
        （テーマやフォント等）は変えない。
        """
        answer = QMessageBox.question(
            self, "配置を初期設定に戻す",
            "ウィンドウ・ペイン・ツールバーの配置を"
            "初期設定に戻しますか？\n"
            "分離したウィンドウはタブに戻り、分割は解除され、"
            "ビューア／メモ欄は閉じます。"
            "開いているタブはそのままです。",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._close_popups_for_layout()
        # 先に分割解除・分離戻し（この過程で旧比率等が設定へ
        # 取り込まれるため、設定の初期化はその後に行う）
        if getattr(self, "thread_tabs_b", None) is not None:
            self.unsplit_view()
        for window in list(getattr(self, "detached_windows", [])):
            window.close()  # closeEvent でタブに戻る
        for dialog in (getattr(self, "_image_dialog", None),
                       getattr(self, "_video_dialog", None),
                       getattr(self, "_memo_window", None)):
            if dialog is not None and dialog.isVisible():
                dialog.close()
        from .windowlayout import (DEFAULT_WINDOW_SIZE,
                                   reset_layout_settings)
        reset_layout_settings(self.settings)
        # ビューア窓は同じ実体を使い回すので、旧位置・全画面・
        # 最大化・最前面のまま次回開かないよう既定へ戻しておく。
        # 移動直後の位置保存タイマーが残っていると、初期化の
        # 後で旧位置を設定へ書き戻すので止める
        for dialog in (getattr(self, "_image_dialog", None),
                       getattr(self, "_video_dialog", None),
                       getattr(self, "_memo_window", None)):
            if dialog is None:
                continue
            timer = getattr(dialog, "_geometry_timer", None)
            if timer is not None:
                timer.stop()
            dialog._saved_geometry_values = None
            dialog._shown_geometry_values = None
            if hasattr(dialog, "_normal_geometry"):
                dialog._normal_geometry = None
            if hasattr(dialog, "_was_maximized"):
                dialog._was_maximized = False
            top_check = getattr(
                dialog, "always_on_top_check", None)
            if top_check is not None and top_check.isChecked():
                top_check.blockSignals(True)
                top_check.setChecked(False)
                top_check.blockSignals(False)
            if dialog.windowFlags() & \
                    Qt.WindowType.WindowStaysOnTopHint:
                dialog.set_always_on_top(False)
            dialog.setWindowState(Qt.WindowState.WindowNoState)
            # メモ切り離し窓だけ既定が小さい
            default_w, default_h = (640, 480) \
                if dialog.objectName() == "memo_window" \
                else (900, 700)
            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                width = min(default_w, geo.width())
                height = min(default_h, geo.height())
                dialog.setGeometry(
                    geo.x() + (geo.width() - width) // 2,
                    geo.y() + (geo.height() - height) // 2,
                    width, height)
            else:
                dialog.resize(default_w, default_h)
        # ドックを結合して既定の場所へ
        self._applying_pane_layout = True
        try:
            for dock in (self.board_dock, self.list_dock,
                         self.viewer_dock):
                dock.setFloating(False)
            self.addDockWidget(
                Qt.DockWidgetArea.RightDockWidgetArea,
                self.viewer_dock)
            self._ensure_viewer_dock_content()
            self.viewer_dock.hide()
            memo = getattr(self, "memo_dock", None)
            if memo is not None:
                memo.setFloating(False)
                self.addDockWidget(
                    Qt.DockWidgetArea.BottomDockWidgetArea, memo)
                # 閉じる際の高さ・一覧幅の取り込みで旧サイズが
                # 書き戻らないよう、既定へ寄せてから隠す
                editor = getattr(self, "memo_editor", None)
                if editor is not None:
                    editor._pending_list_width = 260
                    editor.splitter.setSizes([260, 1000])
                self._memo_panel_baseline_height = memo.height()
                self._memo_panel_hiding = True
                try:
                    memo.hide()
                finally:
                    self._memo_panel_hiding = False
            find_bar = getattr(self, "find_bar", None)
            if find_bar is not None:
                find_bar.hide()
            self._sync_memo_panel_action()
        finally:
            self._applying_pane_layout = False
        # ペイン配置（通常3ペイン・既定サイズ）を当て直す
        self._applied_pane_layout = None
        self._apply_pane_layout()
        self._sync_pane_layout_menu()
        # タイトルバー非表示・板タブ自動非表示も既定へ戻す
        self.apply_thread_list_dock_title_visibility()
        self.apply_board_tabs_auto_hide()
        # ツールバー類を上へ（メニュー→ツール→アドレスの順）。
        # 付け直し途中の非表示通知を個別希望へ書き戻さない
        # （初期化では全バー表示が正）
        self._applying_horizontal_bars = True
        try:
            for toolbar in (self.menubar_toolbar,
                            self.main_toolbar,
                            self.address_toolbar):
                toolbar.setFloating(False)
                self.removeToolBar(toolbar)
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea,
                            self.menubar_toolbar)
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea,
                            self.main_toolbar)
            self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
            self.addToolBar(Qt.ToolBarArea.TopToolBarArea,
                            self.address_toolbar)
            for toolbar in (self.menubar_toolbar,
                            self.main_toolbar,
                            self.address_toolbar):
                toolbar.show()
            # スレ一覧検索バーも一覧ペインの上へ戻す
            list_pane = getattr(self, "list_pane", None)
            list_bar = getattr(self, "list_search_bar", None)
            if list_pane is not None and list_bar is not None:
                list_bar.setFloating(False)
                list_pane.removeToolBar(list_bar)
                list_pane.addToolBar(
                    Qt.ToolBarArea.TopToolBarArea, list_bar)
                list_bar.show()
        finally:
            self._applying_horizontal_bars = False
        # 縦バー自体も隠し、アドレス／検索欄の開閉と幅を
        # 既定へ戻す（設定だけ戻して表示が残らないように）
        reset_vertical = getattr(
            self, "reset_vertical_bars", None)
        if reset_vertical is not None:
            reset_vertical()
        else:
            sync_vertical = getattr(
                self, "_sync_vertical_bars_action", None)
            if sync_vertical is not None:
                sync_vertical()
        reset_hover = getattr(self, "reset_board_hover", None)
        if reset_hover is not None:
            reset_hover()
        # メイン窓: 最前面解除・通常表示・既定サイズで画面中央へ
        set_top = getattr(self, "set_always_on_top", None)
        if set_top is not None:
            set_top(self, False)
        action = getattr(self, "always_on_top_action", None)
        if action is not None:
            action.setChecked(False)
        self.showNormal()
        width, height = DEFAULT_WINDOW_SIZE
        screen = QApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            width = min(width, geo.width())
            height = min(height, geo.height())
            self.setGeometry(
                geo.x() + (geo.width() - width) // 2,
                geo.y() + (geo.height() - height) // 2,
                width, height)
        else:
            self.resize(width, height)
        self.raise_()
        self.activateWindow()
        # 保存値も既定へ（再起動・終了時の取り込みで戻らない）
        errors = []
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            errors.append(f"設定を保存できませんでした: {e}")
        try:
            state = self.saveState().toBase64().data().decode()
            (self.config_dir / "window_state.txt").write_text(
                state, encoding="ascii")
            if list_pane is not None:
                list_state = list_pane.saveState() \
                    .toBase64().data().decode()
                (self.config_dir / "window_state_list.txt") \
                    .write_text(list_state, encoding="ascii")
        except OSError as e:
            errors.append(f"配置状態を保存できませんでした: {e}")
        # 分割解除・分離戻しをセッションへ即時保存する。
        # 遅延保存のままだと直後の異常終了で旧い分割・分離が
        # 次回起動で復活する
        save_session = getattr(self, "_save_session_state", None)
        if save_session is not None:
            if not save_session(force=True):
                errors.append("セッションを保存できませんでした")
        else:
            self._schedule_session_save()
        message = "ウィンドウ・ペイン配置を初期設定に戻しました"
        if errors:
            message += "（" + "／".join(errors) + "）"
        self.statusBar().showMessage(message)
