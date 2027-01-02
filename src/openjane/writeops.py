"""書き込み・下書き・メモ欄（MainWindowミックスイン）。"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QDockWidget, QMessageBox

from .dialogs import WriteDialog
from .model import Board, Thread
from .session import append_kakikomi


class WriteOpsMixin:
    # --- メモ欄（下書きパネル） ---
    def _memo_panel_enabled(self) -> bool:
        return getattr(self.settings, "memo_panel_enabled",
                       False) is True


    # --- 書き込み画面（非モーダル） ---
    # モーダル（exec）だと開いている間スレビューを更新できない
    # ので、show で開いてメイン窓を操作できるようにする。
    # 宛先は開いた時点で dialog.board/thread に固定され、
    # 投稿時の誤爆防止確認も従来通り効く。閉じた後の後始末
    # （投稿先の更新・下書き保存）は finished で受ける。
    def _open_write_dialog_list(self) -> list:
        dialogs = getattr(self, "_open_write_dialogs", None)
        if dialogs is None:
            dialogs = []
            self._open_write_dialogs = dialogs
        return dialogs

    def _find_open_write_dialog(self, key=None, draft=None,
                                dest=None):
        for dialog in list(self._open_write_dialog_list()):
            if draft is not None and getattr(
                    dialog, "_oj_draft", None) is draft:
                return dialog
            if key is not None and getattr(
                    dialog, "_oj_write_key", None) == key:
                return dialog
            if dest is not None and getattr(
                    dialog, "_oj_dest", None) == dest:
                return dialog
        return None

    def _raise_write_dialog(self, dialog, anchor_number=None,
                            initial_message: str = "") -> None:
        # 既に開いている同じ宛先の画面を前面に出す（二重に
        # 開くと編集内容が割れて、閉じた順で上書きし合う）。
        # アンカー指定で来た場合は既存本文へ足す
        if anchor_number is not None:
            from .anchorreply import prepend_anchor
            text, inserted = prepend_anchor(
                dialog.message_edit.toPlainText(), anchor_number)
            if inserted:
                dialog.message_edit.setPlainText(text)
        elif initial_message and initial_message.strip() not in \
                dialog.message_edit.toPlainText():
            current = dialog.message_edit.toPlainText()
            dialog.message_edit.setPlainText(
                initial_message + current.lstrip("\r\n")
                if current.strip() else initial_message)
        dialog.show()
        if dialog.isMinimized():
            dialog.setWindowState(
                dialog.windowState()
                & ~Qt.WindowState.WindowMinimized)
        dialog.raise_()
        dialog.activateWindow()
        dialog.message_edit.setFocus()

    def _show_write_dialog(self, dialog, key, on_finished,
                           draft=None):
        dialog._oj_write_key = key
        dialog._oj_draft = draft
        from .postguard import thread_key
        dialog._oj_dest = thread_key(
            dialog.board.url,
            dialog.thread.dat_name if dialog.thread else "")
        dialogs = self._open_write_dialog_list()
        dialogs.append(dialog)

        def finished(result) -> None:
            if dialog in dialogs:
                dialogs.remove(dialog)
            try:
                on_finished(result)
            finally:
                dialog.deleteLater()

        dialog.finished.connect(finished)
        dialog.setModal(False)
        self._raise_write_dialog(dialog)
        # メモ欄で同じ下書きを同時編集・削除できないよう止める
        self._sync_memo_write_lock()
        return dialog

    def close_write_dialogs_for_exit(self) -> bool:
        """終了時に開いている書き込み画面を閉じる。

        閉じると下書き保存等の後始末が走る。送信中の画面が
        ある場合は終了を止めてその画面を前面に出す（結果を
        知らないまま終了して二重投稿の入口にしない）。
        """
        dialogs = list(self._open_write_dialog_list())
        for dialog in dialogs:
            if getattr(dialog, "_posting", False):
                self._raise_write_dialog(dialog)
                self.statusBar().showMessage(
                    "書き込み送信中です"
                    "（結果が出てから終了してください）")
                return False
        for dialog in dialogs:
            dialog.reject()
        return not self._open_write_dialog_list()

    def write_posting_in_progress(self) -> bool:
        """送信中の書き込みがあるか（あれば画面を前面に出す）。

        プロファイル切替のように、送信結果を知らないまま
        旧プロセスを残す／終了する経路の前段で使う。
        """
        for dialog in list(self._open_write_dialog_list()):
            if getattr(dialog, "_posting", False):
                self._raise_write_dialog(dialog)
                return True
        return getattr(self, "_direct_posting_draft", None) \
            is not None

    def refresh_open_write_dialogs(self) -> None:
        """開いている書き込み画面へ設定（BE一覧・キー）を反映。

        非モーダルで開きっぱなしの画面が、設定で変えた
        旧BEアカウント・旧投稿キーで投稿しないようにする。
        送信中の画面は実際に書いている内容とずれるので
        触らない（次に開く画面から反映される）。
        """
        for dialog in list(self._open_write_dialog_list()):
            if getattr(dialog, "_posting", False):
                continue
            for name in ("refresh_be_accounts",
                         "refresh_shortcuts"):
                refresh = getattr(dialog, name, None)
                if refresh is not None:
                    refresh()

    def _sync_memo_write_lock(self) -> None:
        editor = getattr(self, "memo_editor", None)
        sync = getattr(editor, "_sync_write_dialog_lock", None)
        if sync is not None:
            sync()

    def _reload_after_post(self, board, thread) -> None:
        """投稿成功後の再読み込み（開いている分だけ・裏で）。

        非モーダルで開いている間に宛先タブを閉じた／ログを
        削除した／板タブを閉じた場合、成功時に無条件で
        load_thread／load_board するとタブが復活して表示を
        奪い、削除済みログまで取り直してしまう。開いている
        スレだけ activate=False で取り直し、板は現在表示中の
        板のときだけ一覧を更新する。
        """
        if thread is not None:
            from .logdeleteconfirm import thread_key_in
            if thread_key_in(
                    getattr(self, "_log_deleted_keys", set()),
                    thread.board_url, thread.dat_name):
                return  # 削除済みログを投稿成功で復活させない
            open_thread = any(
                getattr(tab_thread, "board_url", "")
                == thread.board_url
                and getattr(tab_thread, "dat_name", "")
                == thread.dat_name
                for tab_thread, _view in list(
                    getattr(self, "tabs", {}).values()))
            if open_thread:
                self.load_thread(
                    thread, activate=False,
                    follow_latest=self.settings
                    .follow_latest_on_update,
                    clear_popular=True)
            return
        current = getattr(self, "current_board", None)
        if board is not None and current is not None \
                and current.url == board.url:
            self.load_board(board)

    # --- 簡易校正のオン／オフ ---
    def proofread_enabled(self) -> bool:
        return getattr(self.settings, "proofread_enabled",
                       True) is not False

    def _sync_proofread_action(self) -> None:
        action = getattr(self, "proofread_action", None)
        if action is not None:
            action.setChecked(self.proofread_enabled())

    def refresh_proofread_panels(self) -> None:
        """開いている校正欄（メモ欄・下書き・書き込み画面）へ
        現在の設定を即反映する。設定保存やメニュー切替の直後に
        呼ぶ（本文を打ち直すまで古い表示が残らないように）。"""
        from .proofread_ui import ProofreadPanel
        # findChildren は型1つだけ（タプルは TypeError）
        for panel in self.findChildren(ProofreadPanel):
            panel.refresh()

    def set_proofread_enabled(self, enabled: bool) -> None:
        self.settings.proofread_enabled = bool(enabled)
        save_error = None
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            # 保存できなくても今回の表示には反映する。ただし
            # 理由は最後の完了表示に含める（先に出すと直後の
            # オン／オフ表示に上書きされて、保存できていない
            # ことに気づけないまま再起動で戻ってしまう）
            save_error = e
        self._sync_proofread_action()
        self.refresh_proofread_panels()
        if enabled:
            message = "簡易校正をオンにしました"
        else:
            message = (
                "簡易校正をオフにしました"
                "（戻すときは設定→書く→校正か"
                "スレメニューの「簡易校正」から）")
        if save_error is not None:
            message += (
                f"（ただし設定を保存できませんでした: "
                f"{save_error}。再起動すると戻ります）")
        self.statusBar().showMessage(message)

    def toggle_proofread(self) -> None:
        self.set_proofread_enabled(not self.proofread_enabled())

    def _update_status_bar_tooltip(self) -> None:
        if self._memo_panel_enabled():
            self.statusBar().setToolTip(
                "クリックでメモ欄（下書き）の開閉 / "
                "Shift+クリックでレス下書き / "
                "Ctrl+右クリックでスレ立て下書き")
        else:
            self.statusBar().setToolTip(
                "クリックで書き込み / Shift+クリックでレス下書き / "
                "Ctrl+右クリックでスレ立て下書き")

    def _ensure_memo_panel(self):
        """メモ欄ドックを作る（初回だけ。起動時は開かない）。"""
        dock = getattr(self, "memo_dock", None)
        if dock is not None:
            return dock
        from .draft_editor import DraftEditorWidget
        from .memopanel import MEMO_KIND_LABELS, sanitize_memo_kind
        kind = sanitize_memo_kind(
            getattr(self.settings, "memo_panel_kind", "reply"))
        dock = QDockWidget(
            f"メモ欄（{MEMO_KIND_LABELS[kind]}）", self)
        dock.setObjectName("memo_dock")
        # ステータスバー直上に横幅いっぱいでせり上がる。
        # 分離して別窓にするとメモ欄らしくなくなるので浮動は不可
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable)
        dock.setAllowedAreas(Qt.DockWidgetArea.BottomDockWidgetArea)
        editor = DraftEditorWidget(
            dock, self, kind,
            on_post=self._post_from_memo_panel,
            on_direct_post=self.post_draft_direct,
            on_close=self.hide_memo_panel,
            show_kind_switch=True, close_on_escape=True,
            list_width=getattr(
                self.settings, "memo_panel_list_width", 260),
            on_list_width_changed=self._on_memo_list_width_changed,
            on_detach_memo=self.detach_memo_window)
        dock.setWidget(editor)
        dock.setMinimumHeight(140)
        self.memo_dock = dock
        self.memo_editor = editor
        self._memo_panel_baseline_height = None
        self.setCorner(Qt.Corner.BottomLeftCorner,
                       Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(Qt.Corner.BottomRightCorner,
                       Qt.DockWidgetArea.BottomDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea,
                           dock)
        dock.hide()
        # ×で閉じたときも高さ記憶とメニューのチェックを同期する
        # （visibilityChanged は QDockWidget の実在シグナル）
        dock.visibilityChanged.connect(self._on_memo_visibility)
        return dock

    def _sync_memo_panel_action(self) -> None:
        action = getattr(self, "memo_panel_action", None)
        if action is None:
            return
        dock = getattr(self, "memo_dock", None)
        action.setChecked(bool(dock is not None and dock.isVisible()))

    def _capture_memo_panel_state(self) -> None:
        """メモ欄の高さ・一覧幅・種類を設定へ取り込む。

        表示直後の高さ（baseline）のまま閉じた場合は保存値を
        上書きしない。小さい窓で高さがクランプされて開いた
        だけで、覚えた高さが小さい値へ浸食されるのを防ぐ。
        """
        dock = getattr(self, "memo_dock", None)
        editor = getattr(self, "memo_editor", None)
        if dock is None or editor is None:
            return
        from .memopanel import (sanitize_memo_kind,
                                sanitize_memo_list_width,
                                sanitize_memo_panel_height)
        self.settings.memo_panel_kind = sanitize_memo_kind(
            editor.kind)
        self.settings.memo_panel_list_width = \
            sanitize_memo_list_width(editor.list_width())
        # ×で閉じた直後は非表示でも高さは残っているので拾う。
        # baseline と同じなら保存値を上書きしない（浸食防止）
        if not dock.isFloating() and dock.height() > 50:
            baseline = getattr(
                self, "_memo_panel_baseline_height", None)
            if baseline is None or dock.height() != baseline:
                self.settings.memo_panel_height = \
                    sanitize_memo_panel_height(dock.height())

    def _save_memo_panel_state(self) -> None:
        self._capture_memo_panel_state()
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"メモ欄の大きさを保存できませんでした: {e}")

    def show_memo_panel(self, kind: str | None = None) -> None:
        """メモ欄を開く（種類指定があればその下書きへ寄せる）。"""
        if not self._memo_panel_enabled():
            self.statusBar().showMessage(
                "メモ欄はオフです"
                "（設定→書く→書き込みでオンにできます）")
            # 表示メニューのチェックだけ付いたままにしない
            self._sync_memo_panel_action()
            return
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        from .memopanel import (MEMO_KIND_LABELS, sanitize_memo_kind,
                                sanitize_memo_panel_height)
        requested = sanitize_memo_kind(
            kind if kind is not None
            else getattr(self.settings, "memo_panel_kind", "reply"))
        memo_window = getattr(self, "_memo_window", None)
        if requested == "memo" and memo_window is not None \
                and memo_window.isVisible():
            # 切り離し中は同じメモをパネルでも開かない
            # （古い本文で自動保存して上書きしないため）
            memo_window.refresh()
            memo_window.raise_()
            memo_window.activateWindow()
            memo_window.focus_current()
            self._sync_memo_panel_action()
            return
        dock = self._ensure_memo_panel()
        kind = sanitize_memo_kind(
            kind if kind is not None
            else getattr(self.settings, "memo_panel_kind", "reply"))
        editor = getattr(self, "memo_editor", None)
        if editor is not None and getattr(
                editor, "_direct_posting", False) \
                and kind != editor.kind:
            # 送信中は種類を切り替えられない（editor.set_kind が
            # 弾く）。先に設定・タイトルだけ変えると表示と
            # 食い違ったまま残るので、現在の種類で開き直すだけ
            kind = editor.kind
            self.statusBar().showMessage(
                "送信中です（終わるまで下書きの種類は"
                "切り替えられません）")
        self.settings.memo_panel_kind = kind
        dock.setWindowTitle(f"メモ欄（{MEMO_KIND_LABELS[kind]}）")
        height = sanitize_memo_panel_height(
            getattr(self.settings, "memo_panel_height", 260))
        dock.show()
        dock.raise_()
        # レイアウト確定前は resizeDocks が効かないことがあるため
        # イベントループへ回してからも当て、表示直後の高さを
        # baseline として覚える（未変更で閉じたときの浸食防止）
        def _apply_height() -> None:
            if dock.isVisible() and not dock.isFloating():
                self.resizeDocks([dock], [height],
                                 Qt.Orientation.Vertical)
                self._memo_panel_baseline_height = dock.height()
        _apply_height()
        QTimer.singleShot(0, _apply_height)
        self.memo_editor.set_kind(kind, focus=True)
        self._sync_memo_panel_action()

    def hide_memo_panel(self) -> None:
        dock = getattr(self, "memo_dock", None)
        if dock is None or not dock.isVisible():
            self._sync_memo_panel_action()
            return
        # 閉じても内容は自動保存済みの下書きとして残る
        self._save_memo_panel_state()
        self._memo_panel_hiding = True
        try:
            dock.hide()
        finally:
            self._memo_panel_hiding = False
        self._sync_memo_panel_action()
        # フォーカスが隠れたメモ欄に残らないようスレ表示へ戻す
        group = getattr(self, "active_group", None)
        view = group.currentWidget() if group is not None else None
        if view is not None:
            view.setFocus()
        elif getattr(self, "thread_table", None) is not None:
            self.thread_table.setFocus()

    def toggle_memo_panel(self) -> None:
        dock = getattr(self, "memo_dock", None)
        if dock is not None and dock.isVisible():
            self.hide_memo_panel()
            return
        memo_window = getattr(self, "_memo_window", None)
        if memo_window is not None and memo_window.isVisible() \
                and getattr(self.settings, "memo_panel_kind",
                            "reply") == "memo":
            # メモを切り離し中なら、開閉操作でパネルへ戻す
            self.reattach_memo_window()
            return
        self.show_memo_panel()

    def _on_memo_visibility(self, visible: bool) -> None:
        # ドックの×等、hide_memo_panel を通らない閉じ方でも
        # 高さを覚えてメニューのチェックを合わせる
        if not visible and not getattr(
                self, "_memo_panel_hiding", False) \
                and getattr(self, "memo_dock", None) is not None:
            self._save_memo_panel_state()
        self._sync_memo_panel_action()

    def _on_memo_kind_changed(self, kind: str) -> None:
        from .memopanel import MEMO_KIND_LABELS, sanitize_memo_kind
        kind = sanitize_memo_kind(kind)
        self.settings.memo_panel_kind = kind
        dock = getattr(self, "memo_dock", None)
        if dock is not None:
            dock.setWindowTitle(
                f"メモ欄（{MEMO_KIND_LABELS[kind]}）")
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"メモ欄の種類を保存できませんでした: {e}")

    def _on_memo_list_width_changed(self, width: int) -> None:
        from .memopanel import sanitize_memo_list_width
        # ドラッグ中は設定へ取り込むだけ（保存は閉じるとき。
        # 動かすたびに config の世代バックアップを回さない）
        self.settings.memo_panel_list_width = \
            sanitize_memo_list_width(width)

    def _post_from_memo_panel(self, draft) -> None:
        # 書き込み画面を開く。投稿で下書きが消えた／編集されて
        # 戻った場合に古い下書きを掴み続けないよう合わせ直す。
        # パネル自体は開いたまま（次のメモをすぐ書ける）
        if self.open_draft(draft) is not None:
            # 非モーダルで開いた書き込み画面へフォーカスを残す
            # （パネルへ戻すと開いた直後に打ち始められない）。
            # 閉じた後のパネル同期は open_draft 側で行う
            return
        editor = getattr(self, "memo_editor", None)
        dock = getattr(self, "memo_dock", None)
        if editor is not None and dock is not None \
                and dock.isVisible():
            editor.refresh_from_store()
            editor.focus_message()


    # --- メモ欄の切り離しウィンドウ（簡易タブ型メモ帳） ---
    def _ensure_memo_window(self):
        window = getattr(self, "_memo_window", None)
        if window is not None:
            return window
        from .memowindow import MemoWindow
        window = MemoWindow(
            self, self,
            on_reattach=self.reattach_memo_window,
            on_closed=self._on_memo_window_closed,
            on_changed=self._on_memo_window_changed)
        from PySide6.QtGui import QGuiApplication
        from .image_viewer import clamp_geometry
        screens = [(scr.availableGeometry().x(),
                    scr.availableGeometry().y(),
                    scr.availableGeometry().width(),
                    scr.availableGeometry().height())
                   for scr in QGuiApplication.screens()]
        geometry = clamp_geometry(
            getattr(self.settings, "memo_window_geometry", []),
            screens)
        if geometry is not None:
            window.setGeometry(*geometry)
        window._saved_geometry_values = list(
            getattr(self.settings, "memo_window_geometry", [])
            or [])
        window._shown_geometry_values = \
            list(geometry) if geometry is not None else None
        if getattr(self.settings,
                   "memo_window_always_on_top", False):
            window.set_always_on_top(True)

        def save_geometry(values):
            self.settings.memo_window_geometry = values
            try:
                self.settings.save(self.config_dir / "config.json")
            except OSError as e:
                self.statusBar().showMessage(
                    "メモ欄ウィンドウの位置・サイズを"
                    f"保存できませんでした: {e}")

        def save_top(on):
            self.settings.memo_window_always_on_top = bool(on)
            try:
                self.settings.save(self.config_dir / "config.json")
            except OSError as e:
                self.statusBar().showMessage(
                    "メモ欄ウィンドウの最前面設定を"
                    f"保存できませんでした: {e}")

        window._on_geometry_changed = save_geometry
        window._on_always_on_top_changed = save_top
        self._memo_window = window
        return window

    def detach_memo_window(self, select=None) -> None:
        """メモ（宛先なし）だけを別ウィンドウへ切り離して開く。"""
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        window = self._ensure_memo_window()
        window.reattach_button.setText(
            "パネルに戻す" if self._memo_panel_enabled()
            else "下書きに戻す")
        if select is not None and getattr(select, "kind", "") != "memo":
            select = None
        window.refresh(select=select)
        window.apply_memo_style()
        window.show()
        if window.isMinimized():
            window.setWindowState(
                window.windowState()
                & ~Qt.WindowState.WindowMinimized)
        window.raise_()
        window.activateWindow()
        # パネルでメモ表示中なら二重編集を避けてパネルを閉じる。
        # レス／スレ立て下書き表示中はそのまま残す
        dock = getattr(self, "memo_dock", None)
        editor = getattr(self, "memo_editor", None)
        if dock is not None and dock.isVisible() and editor is not None \
                and editor.kind == "memo":
            self.hide_memo_panel()
            window.raise_()
            window.activateWindow()
        window.focus_current()
        self._sync_memo_panel_action()

    def toggle_memo_window(self) -> None:
        window = getattr(self, "_memo_window", None)
        if window is not None and window.isVisible():
            self.reattach_memo_window()
        else:
            self.detach_memo_window()

    def reattach_memo_window(self) -> None:
        """切り離し窓を閉じてメモ欄パネル（オフ時はダイアログ）へ戻す。"""
        window = getattr(self, "_memo_window", None)
        if window is not None and window.isVisible():
            window.close()  # 位置・サイズは closeEvent で覚える
        if self._memo_panel_enabled():
            self.show_memo_panel("memo")
        else:
            self.open_drafts("memo")

    def _on_memo_window_closed(self) -> None:
        # パネル側が古いメモ本文を掴んだままにならないよう合わせる
        editor = getattr(self, "memo_editor", None)
        dock = getattr(self, "memo_dock", None)
        if editor is not None and dock is not None \
                and dock.isVisible() and editor.kind == "memo":
            editor.refresh_from_store()
        self._sync_memo_panel_action()

    def _on_memo_window_changed(self) -> None:
        editor = getattr(self, "memo_editor", None)
        dock = getattr(self, "memo_dock", None)
        if editor is not None and dock is not None \
                and dock.isVisible() and editor.kind == "memo":
            editor.refresh_from_store()

    def apply_memo_panel_setting(self, was_enabled: bool) -> None:
        """設定保存後にメモ欄のオン/オフを即反映する。"""
        self._update_status_bar_tooltip()
        enabled = self._memo_panel_enabled()
        dock = getattr(self, "memo_dock", None)
        if not enabled and dock is not None and dock.isVisible():
            self.hide_memo_panel()
        elif enabled and not was_enabled:
            # オンにした直後は開いて見せる（効いたかすぐ分かる）
            self.show_memo_panel()
        editor = getattr(self, "memo_editor", None)
        if editor is not None:
            editor.apply_memo_style()
        memo_window = getattr(self, "_memo_window", None)
        if memo_window is not None:
            memo_window.apply_memo_style()
            memo_window.reattach_button.setText(
                "パネルに戻す" if enabled else "下書きに戻す")
        self._sync_memo_panel_action()

    # --- 書き込み ---
    def open_drafts(self, kind: str) -> None:
        from .memopanel import sanitize_memo_kind
        kind = sanitize_memo_kind(kind)
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        memo_window = getattr(self, "_memo_window", None)
        if kind == "memo" and memo_window is not None \
                and memo_window.isVisible():
            self.detach_memo_window()
            return
        if self._memo_panel_enabled():
            # メモ欄オン時はダイアログでなく下部パネルで開く
            self.show_memo_panel(kind)
            return
        from .dialogs import DraftDialog
        DraftDialog(self, self, kind).exec()

    def _resolve_draft_target(self, draft):
        """下書きの投稿先（板, スレ）を決める。無ければ理由付きで None。

        下書きに保存された板・スレが正。宛先が保存されていない
        下書きを表示中スレ／現在の板へ勝手に寄せると誤投稿
        しかねないため、宛先未指定は理由付きで止める
        （板だけ保存されスレ未指定の場合は、宛先表示どおり
        表示中スレがその板のときだけ投稿できる）。
        """
        board_url = (draft.board_url or "").strip()
        dat_name = (draft.dat_name or "").strip()
        if dat_name.endswith(".dat"):
            dat_name = dat_name[:-4]
        if board_url.startswith("local://"):
            # ログ検索結果（local://）宛の下書きは投稿先が無い。
            # 直接投稿だけでなく書き込み画面経由でも止める
            return None, None, ("このスレには書き込めません"
                                "（元の板から開き直してください）")
        if board_url:
            # 宛先欄にスレURL・index.html付き・スキーム無しが
            # 保存されていても板URLへ寄せる（そのまま使うと
            # 板キーや投稿cgiのパスを取り違えて別所へ送る）
            from .urlinput import parse_url_input
            parsed = parse_url_input(board_url)
            if parsed.kind == "thread":
                if dat_name and dat_name != parsed.dat_name:
                    return None, None, (
                        "下書きの宛先が食い違っているため"
                        "投稿しません"
                        f"（宛先URLのスレ: {parsed.dat_name} / "
                        f"保存されたdat: {dat_name}）")
                dat_name = dat_name or parsed.dat_name
                board_url = parsed.board_url
            elif parsed.kind == "board":
                board_url = parsed.board_url
            elif parsed.kind == "itest":
                return None, None, (
                    "下書きの宛先が itest／kako のURLで実サーバー"
                    "が分からないため投稿しません"
                    "（元の板から開き直してください）")
            elif "://" not in board_url:
                board_url = f"https://{board_url}"
            from .postguard import normalize_board_url
            board = self.board_registry.get(board_url)
            if board is None:
                # http/https・末尾スラッシュ違いの登録でも拾う
                # （拾えないと別表記の板として重複タブが増える）
                target = normalize_board_url(board_url)
                board = next(
                    (b for b in self.board_registry.values()
                     if normalize_board_url(b.url) == target), None)
            if board is None:
                board = Board(name=draft.board_name,
                              url=board_url)
        elif draft.kind == "reply" and dat_name:
            # 板URLが無いのにdatだけある下書きを、現在の板と
            # 組み合わせない（同じdat番号の別板スレへ誤投稿
            # しかねない）。表示中スレとdatが一致する場合だけ
            # そのスレの板を宛先にする
            current = getattr(self, "current_thread", None)
            if current is not None and current.board_url \
                    and not current.board_url.startswith(
                        "local://") \
                    and current.dat_name == dat_name:
                board = Board(name=draft.board_name,
                              url=current.board_url)
            else:
                return None, None, (
                    "下書きの宛先URLが未指定のため投稿しません"
                    f"（dat: {dat_name}。宛先のスレを"
                    "開いてから新規下書きを作り直してください）")
        else:
            # 宛先情報の無い旧形式・未確定の下書きを、表示中
            # スレ／現在の板（5chの板が残っていることもある）へ
            # 無言ですり替えない。宛先表示も「未指定」のはず
            current = getattr(self, "current_thread", None)
            showing = ""
            if current is not None and current.board_url:
                showing = f"表示中: {current.board_url}。"
            elif getattr(self, "current_board", None) is not None:
                showing = (f"現在の板: "
                           f"{self.current_board.url}。")
            return None, None, (
                "下書きの宛先が未指定のため投稿しません"
                f"（{showing}宛先の板・スレを開いてから"
                "新規下書きを作り直してください）")
        if board is None:
            return None, None, "先に板を開いてください"
        thread = None
        if draft.kind == "reply":
            if dat_name:
                from .postguard import thread_key
                target_key = thread_key(board.url, dat_name)
                thread = next(
                    (t for t, _v in self.tabs.values()
                     if thread_key(t.board_url, t.dat_name)
                     == target_key), None)
                if thread is None:
                    thread = Thread(board_url=board.url,
                                    dat_name=dat_name,
                                    title=draft.thread_title)
            else:
                thread = self.current_thread
                if thread is not None:
                    from .postguard import normalize_board_url
                    # ログ検索結果（local://）や、宛先の板と
                    # 違う板の表示中スレを流用しない（板だけ
                    # 現在の板・datだけ表示中スレ、という
                    # 混ざった宛先への誤投稿を防ぐ）
                    if not thread.board_url or \
                            thread.board_url.startswith("local://") \
                            or normalize_board_url(
                                thread.board_url) \
                            != normalize_board_url(board.url):
                        # 壊れた宛先（外部板を見ながら作ったのに
                        # 5chの板だけ保存された等）を勝手に直さず、
                        # 両方のURLを出して止める
                        return None, None, (
                            "下書きの宛先と表示中のスレが違うため"
                            "投稿しません"
                            f"（下書きの宛先: {board.url} / "
                            f"表示中: {thread.board_url}。"
                            "宛先表示を確認して、新規下書きを"
                            "作り直してください）")
            if thread is None:
                return None, None, "先にスレッドを開いてください"
        return board, thread, ""

    def _visible_threads_for_post_guard(self) -> list:
        """現在表示中のスレ一覧（誤爆防止の判定用）。

        分割の両側で表示中のタブと、分離ウィンドウで表示中の
        スレを含む。重複タブは同一スレとして1件に寄せる。
        非表示タブ（裏のタブ）は「開いて見ているスレ」では
        ないので含めない。2ペインでスレ一覧側を出していて
        スレビュー自体が隠れている場合や、分離窓が最小化
        されている場合も、現在タブというだけで表示中扱いに
        しない（確認が素通りして誤爆防止にならないため）。
        """
        from .postguard import thread_key
        views = []
        for group in (getattr(self, "thread_tabs", None),
                      getattr(self, "thread_tabs_b", None)):
            if group is not None and group.count():
                view = group.currentWidget()
                if view is not None and view.isVisible():
                    views.append(view)
        for window in list(
                getattr(self, "detached_windows", None) or []):
            view = getattr(window, "view", None)
            if view is not None and window.isVisible() \
                    and not window.isMinimized() \
                    and view.isVisible():
                views.append(view)
        threads = []
        seen = set()
        finder = getattr(self, "_thread_for_view", None)
        for view in views:
            thread = finder(view) if finder is not None else None
            if thread is None:
                thread = next(
                    (t for t, v in self.tabs.values() if v is view),
                    None)
            if thread is None:
                continue
            key = thread_key(thread.board_url, thread.dat_name)
            if key in seen:
                continue
            seen.add(key)
            threads.append(thread)
        return threads

    def confirm_post_target(self, board, thread) -> bool:
        """投稿先が表示中と違う場合の誤爆防止確認。

        同じスレ（スレ立ては同じ板）なら確認なしで True。
        確認ダイアログの既定は中止側（Enter連打で投稿しない）。
        設定オフでも True。書き込みダイアログの do_post から
        BE確認より前に呼ばれ、全投稿経路で共通に効く。
        """
        from .postguard import (needs_post_target_confirm,
                                post_target_confirm_message)
        enabled = getattr(
            self.settings, "post_target_confirm", True) is not False
        visible = self._visible_threads_for_post_guard()
        current_board = getattr(self, "current_board", None)
        if not needs_post_target_confirm(
                enabled, board.url,
                thread.dat_name if thread is not None else None,
                visible,
                current_board.url if current_board else None):
            return True

        def board_name_of(url):
            from .postguard import normalize_board_url
            registry = getattr(self, "board_registry", None) or {}
            found = registry.get(url)
            if found is None:
                # http/https・末尾スラッシュ違いの登録でも拾う
                target = normalize_board_url(url)
                found = next(
                    (b for b in registry.values()
                     if normalize_board_url(b.url) == target), None)
            return found.name if found is not None else ""

        message = post_target_confirm_message(
            board.name, board.url,
            thread.title if thread is not None else None,
            thread.dat_name if thread is not None else None,
            visible,
            current_board.name if current_board else None,
            current_board.url if current_board else None,
            board_name_of=board_name_of)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("書き込み先の確認（誤爆防止）")
        box.setText(message)
        post_button = box.addButton(
            "このスレに書き込む" if thread is not None
            else "この板にスレを立てる",
            QMessageBox.ButtonRole.AcceptRole)
        cancel_button = box.addButton(
            "中止する", QMessageBox.ButtonRole.RejectRole)
        # 既定・Esc は中止側（Shift+Enter連打で誤爆しない）
        box.setDefaultButton(cancel_button)
        box.setEscapeButton(cancel_button)
        box.exec()
        clicked = box.clickedButton()
        # ラッパー同一性だけに頼らない（ログ削除確認と同じ理由）
        return clicked is post_button or (
            clicked is not None
            and box.buttonRole(clicked)
            == QMessageBox.ButtonRole.AcceptRole)

    def post_draft_direct(self, draft, on_done) -> None:
        """下書きから書き込み画面を立ち上げずにそのまま投稿する。

        投稿先は下書き保存先。BE確認・チェックアウト、sage、
        固定ハンドル、名前/メール履歴、確認画面（同意文）は
        WriteDialog の既存経路をそのまま使う（画面は確認画面が
        要るときだけ出る）。成功で下書き削除、失敗は保持。
        """
        if getattr(self, "_direct_posting_draft", None) is not None:
            on_done(False, "送信中です")
            return
        open_dialog = self._find_open_write_dialog(draft=draft)
        if open_dialog is not None:
            # 書き込み画面で編集中の下書きを直接投稿すると、
            # 画面側の古い本文と二重投稿／上書きになる
            self._raise_write_dialog(open_dialog)
            on_done(False, "この下書きは書き込み画面で開いています"
                    "（そちらで書き込んでください）")
            return
        if getattr(draft, "kind", "") == "memo":
            on_done(False, "メモ欄は投稿しません"
                    "（レス／スレ立て下書きへ切り替えてください）")
            return
        board, thread, reason = self._resolve_draft_target(draft)
        if board is None:
            on_done(False, reason)
            return
        if draft.kind == "reply" and thread is not None and (
                not thread.board_url
                or thread.board_url.startswith("local://")):
            on_done(False, "このスレには書き込めません"
                    "（元の板から開き直してください）")
            return
        from .postguard import thread_key as _dest_key
        same_dest = self._find_open_write_dialog(dest=_dest_key(
            board.url, thread.dat_name if thread else ""))
        if same_dest is not None:
            # 別下書きでも、同じ宛先の書き込み画面が開いて
            # いる間に直接投稿すると二重投稿の入口になる
            self._raise_write_dialog(same_dest)
            on_done(False, "同じ宛先の書き込み画面が開いています"
                    "（そちらで書き込むか、閉じてから"
                    "直接投稿してください）")
            return
        self._direct_posting_draft = draft
        epoch = getattr(self, "_log_clean_epoch", 0)
        dialog_holder = {}

        done_once = []

        def done(ok: bool, message: str) -> None:
            if done_once:
                return
            done_once.append(True)
            self._direct_posting_draft = None
            try:
                if ok:
                    try:
                        self.draft_store.remove(draft)
                    except OSError as exc:
                        # 投稿は成功しているのに下書き削除の
                        # 保存に失敗すると、再起動で下書きが
                        # 復活して再投稿しかねないので警告する
                        message = (
                            f"{message}（ただし下書きの削除を"
                            f"保存できませんでした: {exc}。"
                            "再起動で下書きが残っていたら"
                            "消してください）")
                    try:
                        # 送信中にdatログ一括削除していたら、
                        # 完了の再取得で消したログを戻さない
                        # （投稿履歴・下書き削除は通常通り）
                        if epoch != getattr(
                                self, "_log_clean_epoch", 0):
                            pass
                        else:
                            self._reload_after_post(
                                board,
                                None if draft.kind == "thread"
                                else thread)
                    except Exception:  # noqa: BLE001
                        pass
                self.statusBar().showMessage(message)
            finally:
                if not ok:
                    # 確認画面でBE指定を変えてキャンセルした
                    # 場合は、その意図を下書きへ残す（触って
                    # いない直接投稿の脱落では意図を消さない）
                    dialog = dialog_holder.get("dialog")
                    if dialog is not None and getattr(
                            dialog, "_be_touched", False):
                        try:
                            from .befield import \
                                copy_be_selection_to_draft
                            copy_be_selection_to_draft(draft, dialog)
                            self.draft_store.update(draft)
                        except Exception:  # noqa: BLE001
                            # BE指定の書き戻し失敗で完了通知を
                            # 落とさない（送信中固まり防止）
                            pass
                # 後始末（下書き削除・再取得）で例外が出ても
                # 編集側が「送信中」のまま固まらないようにする
                on_done(ok, message)

        try:
            dialog = WriteDialog(
                self, self.poster, board, thread,
                time_value=self.server_now(), window=self,
                draft=draft)
            dialog_holder["dialog"] = dialog
            dialog.post_direct(done)
        except Exception as exc:  # noqa: BLE001
            # 画面構築・送信開始で落ちても送信中フラグを残さない
            # （残ると以後の直接投稿が全部「送信中です」になる）
            if getattr(self, "_direct_posting_draft", None) is draft:
                self._direct_posting_draft = None
                on_done(False, f"エラー: {exc}"
                        "（下書きは保持しています）")

    def post_submit_action(self) -> None:
        """ジェスチャ／キー割り当て用の書き込み実行。

        メモ欄が開いているときだけその下書きを直接投稿する。
        書き込みダイアログ内は Shift+Enter が直接効くので、
        ここでは対象が無い理由を出す（無言の無反応にしない）。
        """
        dock = getattr(self, "memo_dock", None)
        editor = getattr(self, "memo_editor", None)
        if dock is not None and dock.isVisible() and editor is not None:
            editor._direct_post()
        else:
            self.statusBar().showMessage(
                "書き込み実行は書き込み欄・下書き／メモ欄の中で"
                "Shift+Enterを押してください")

    def open_draft(self, draft,
                   anchor_number: int | None = None):
        """下書きを書き込み画面（非モーダル）で開く。

        開いた画面（既に開いていればそれ）を返し、開けな
        ければ None。開いている間もスレビューを更新できる。
        """
        if getattr(draft, "kind", "") == "memo":
            QMessageBox.information(
                self, "メモ欄",
                "メモ欄は投稿しません"
                "（レス／スレ立て下書きへ切り替えてください）")
            return None
        if getattr(self, "_direct_posting_draft", None) is draft:
            # 直接投稿の送信中に別画面（メモ欄を隠して開いた
            # 下書きダイアログ等）から同じ下書きを開いて
            # 投稿すると二重投稿になる
            QMessageBox.information(
                self, "下書き",
                "この下書きは送信中です"
                "（結果が出るまで開けません）")
            return None
        existing = self._find_open_write_dialog(draft=draft)
        if existing is not None:
            self._raise_write_dialog(
                existing, anchor_number=anchor_number)
            return existing
        board, thread, reason = self._resolve_draft_target(draft)
        if board is None:
            QMessageBox.information(self, "下書き", reason)
            return None
        from .postguard import thread_key as _thread_key
        same_dest = self._find_open_write_dialog(dest=_thread_key(
            board.url, thread.dat_name if thread else ""))
        if same_dest is not None:
            # 同じ宛先の書き込み画面が既にある。下書き用に
            # もう1枚開くと二重投稿／上書きの入口になるので、
            # 既存画面を前面に出して理由を出す
            self._raise_write_dialog(
                same_dest, anchor_number=anchor_number)
            self.statusBar().showMessage(
                "同じ宛先の書き込み画面が開いています"
                "（閉じてから下書きを開いてください）")
            return same_dest
        dialog = WriteDialog(self, self.poster, board, thread,
                             time_value=self.server_now(), window=self,
                             draft=draft,
                             anchor_number=anchor_number)

        def on_finished(result) -> None:
            try:
                if result == QDialog.DialogCode.Accepted:
                    try:
                        self.draft_store.remove(draft)
                    except OSError as exc:
                        QMessageBox.warning(
                            self, "下書き",
                            "書き込みは成功しましたが、下書きの削除を"
                            f"保存できませんでした: {exc}"
                            "（再起動で下書きが残っていたら"
                            "消してください）")
                    self._reload_after_post(
                        board,
                        None if draft.kind == "thread" else thread)
                else:
                    # 投稿せず閉じても編集が消えないよう下書きへ書き戻す。
                    # 本文を全部消した場合や名前・メール・sageだけを
                    # 変えた場合も書き戻す（しないと旧下書きが復活する）。
                    # 画面で見えていた名前・メール（空含む）を指定済みに
                    # して、開き直したときに固定・前回値へ戻らないようにする
                    from .write_identity import normalize_mail, normalize_name
                    draft.subject = dialog.subject_edit.text()
                    draft.name = normalize_name(dialog.name_edit.currentText())
                    draft.mail = normalize_mail(dialog.mail_edit.currentText())
                    draft.name_set = True
                    draft.mail_set = True
                    from .befield import copy_be_selection_to_draft
                    copy_be_selection_to_draft(draft, dialog)
                    draft.board_fixed = dialog.board_fixed_check.isChecked()
                    draft.global_fixed = \
                        dialog.global_fixed_check.isChecked()
                    draft.message = dialog.message_edit.toPlainText()
                    try:
                        if not (draft.subject.strip()
                                or draft.message.strip()
                                or draft.name or draft.mail):
                            # 全部消して閉じたら下書き自体を捨てる
                            self.draft_store.remove(draft)
                            self.statusBar().showMessage(
                                "下書きを削除しました")
                        elif draft not in self.draft_store.drafts:
                            # 開いている間に下書きが消えていた
                            # （削除はメモ欄側で止めるが、復元等
                            # の別経路もある）。update は一覧に
                            # 無い下書きを戻さないので、保存した
                            # つもりで本文を失わないよう戻す
                            self.draft_store.add(draft)
                            self.statusBar().showMessage(
                                "下書きが消えていたため"
                                "下書きに戻しました")
                        else:
                            self.draft_store.update(draft)
                            self.statusBar().showMessage(
                                "下書きに保存しました")
                    except OSError as exc:
                        self.statusBar().showMessage(
                            f"下書きを保存できませんでした: {exc}")
            finally:
                # メモ欄パネルが古い下書きを掴んだままにならない
                editor = getattr(self, "memo_editor", None)
                dock = getattr(self, "memo_dock", None)
                if editor is not None and dock is not None \
                        and dock.isVisible():
                    editor.refresh_from_store()

        from .postguard import thread_key
        key = ("draft", thread_key(
            board.url, thread.dat_name if thread else ""))
        return self._show_write_dialog(
            dialog, key, on_finished, draft=draft)

    def reply_to_res(self, thread, number: int) -> None:
        """>>N へのレスを、アンカー入りで開く。

        レス番号（本文中の >>N アンカー含む）右クリック用。
        宛先は右クリックしたスレで確定する。メモ欄オン時は
        パネルで開き、同じスレ宛ての既存下書きがあれば
        上書きせずアンカーを足す。オフ時は書き込み画面で、
        既存下書きがあればその下書きへ足して開く。
        """
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        try:
            number = int(number)
        except (TypeError, ValueError):
            number = 0
        from .anchorreply import reply_blocked_reason
        blocked = reply_blocked_reason(thread, number)
        if blocked:
            # メニュー側でも理由付きで無効化するが、表示後に
            # DAT落ちが判明した等で古いメニューから来ても止める
            suffix = ("（ログ検索結果など。"
                      "元の板から開き直してください）"
                      if blocked == "このスレには書き込めません"
                      and thread is not None else "")
            self.statusBar().showMessage(blocked + suffix)
            return
        if self._memo_panel_enabled():
            self.show_memo_panel("reply")
            editor = getattr(self, "memo_editor", None)
            if editor is not None:
                editor.open_reply_anchor(thread, number)
            return
        from .anchorreply import (anchor_line, find_reply_draft,
                                  prepend_anchor)
        draft = find_reply_draft(
            self.draft_store.of_kind("reply"),
            thread.board_url, thread.dat_name)
        if draft is None:
            self.open_write_dialog(
                False, thread=thread,
                initial_message=anchor_line(number) + "\n")
            return
        if getattr(self, "_direct_posting_draft", None) is draft:
            # 送信中の下書きへ足すと、成功時の削除で
            # アンカーごと消えてしまう
            self.statusBar().showMessage(
                "この下書きは送信中です"
                "（結果が出るまでアンカーを追加できません）")
            return
        new_text, inserted = prepend_anchor(draft.message, number)
        if inserted:
            draft.message = new_text
            try:
                self.draft_store.update(draft)
            except OSError as exc:
                # ステータスバーだけだと直後のモーダル画面に
                # 隠れて見えない。閉じるときに再保存を試みる
                # ことも含めて知らせる
                QMessageBox.warning(
                    self, "下書き",
                    f"下書きを保存できませんでした: {exc}"
                    "（本文は画面に保持しています。"
                    "閉じるときに再保存を試みます）")
        self.open_draft(draft, anchor_number=number)

    def open_write_dialog(self, new_thread: bool, thread=None,
                          board=None,
                          initial_message: str = ""):
        """書き込み画面（非モーダル）を開く。

        開いている間もスレビューを更新できる。宛先は開いた
        時点で固定され、表示中スレを変えても投稿先は変わら
        ない（投稿時の誤爆防止確認も従来通り）。

        thread/board は右クリック元・ジェスチャ元の対象。
        無指定ならジェスチャ文脈、それも無ければ現在のスレ／板。
        分離・分割の反対側で描いたジェスチャや右クリックが、
        メイン側で表示中の別スレ宛の返信画面を開かないようにする
        （誤投稿防止）。
        """
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        context = getattr(self, "_gesture_context", None) or {}
        if thread is None:
            thread = context.get("thread")
        if not new_thread and thread is None:
            thread = self.current_thread
        if not new_thread:
            if thread is None:
                QMessageBox.information(
                    self, "書き込み", "先にスレッドを開いてください")
                return
            if not thread.board_url \
                    or thread.board_url.startswith("local://"):
                QMessageBox.information(
                    self, "書き込み",
                    "このスレには書き込めません"
                    "（ログ検索結果など。元の板から開き直してください）")
                return
            from .anchorreply import reply_blocked_reason
            blocked = reply_blocked_reason(thread)
            if blocked:
                # DAT落ち・1000レス到達は書いても投稿できない。
                # >>N へレス側と判定を揃え、理由を出して止める
                QMessageBox.information(
                    self, "書き込み", blocked)
                return
        # 書き込み先はスレの板URLから決める（お気に入り等から
        # 開いた場合も正確に）。新規スレはジェスチャ元スレの板を
        # 優先し、一覧側で開いている別板へ立てない
        if board is None:
            board = self.current_board
            source = thread if thread is not None else context.get(
                "thread")
            if source is not None and source.board_url \
                    and not source.board_url.startswith("local://"):
                board = self.board_registry.get(
                    source.board_url, board)
                if board is None or board.url != source.board_url:
                    board = Board(name="", url=source.board_url)
        if board is None:
            QMessageBox.information(self, "書き込み", "先に板を開いてください")
            return
        from .pastlog import is_past_board
        if is_past_board(board):
            # 過去ログタブからスレ立てしても宛先は実板
            board = self._real_board_for_past(board) or board
        from .postguard import thread_key
        dest = thread_key(
            board.url,
            "" if new_thread else thread.dat_name)
        existing = self._find_open_write_dialog(dest=dest)
        if existing is not None:
            # 同じ宛先は二重に開かず既存画面を前面に出す
            # （アンカー等の初期本文は既存本文へ足す）
            self._raise_write_dialog(
                existing, initial_message=initial_message)
            return existing
        dialog = WriteDialog(self, self.poster, board,
                             None if new_thread else thread,
                             time_value=self.server_now(), window=self,
                             initial_message=initial_message)

        def on_finished(result) -> None:
            if result == QDialog.DialogCode.Accepted:
                # 投稿先が開いている場合だけ裏で取り直す
                # （閉じたタブ・削除したログを復活させない）
                self._reload_after_post(
                    board, None if new_thread else thread)
            elif dialog.message_edit.toPlainText().strip() or \
                    dialog.subject_edit.text().strip():
                # 閉じても消えないよう下書きへ自動保存
                from .drafts import Draft
                from .write_identity import normalize_mail, normalize_name
                dest_thread = None if new_thread else thread
                try:
                    draft = Draft(
                        kind="thread" if new_thread else "reply",
                        subject=dialog.subject_edit.text(),
                        name=normalize_name(
                            dialog.name_edit.currentText()),
                        mail=normalize_mail(
                            dialog.mail_edit.currentText()),
                        name_set=True, mail_set=True,
                        be_on=dialog.be_check.isChecked(),
                        board_fixed=dialog.board_fixed_check.isChecked(),
                        global_fixed=dialog.global_fixed_check.isChecked(),
                        message=dialog.message_edit.toPlainText(),
                        board_url=board.url, board_name=board.name,
                        dat_name=dest_thread.dat_name
                        if dest_thread else "",
                        thread_title=dest_thread.title
                        if dest_thread else "")
                    from .befield import copy_be_selection_to_draft
                    copy_be_selection_to_draft(draft, dialog)
                    self.draft_store.add(draft)
                except OSError as exc:
                    # 例外で落とすと保存できたか分からない。下書きは
                    # メモリ上に残るので、次の保存で書けることも伝える
                    self.statusBar().showMessage(
                        f"下書きを保存できませんでした: {exc}"
                        "（下書き一覧には残しています）")
                else:
                    self.statusBar().showMessage("下書きに保存しました")

        return self._show_write_dialog(
            dialog, ("write", dest), on_finished)

    def on_post_success(self, board: Board, thread: Thread | None,
                        name: str, mail: str, message: str,
                        subject: str = "",
                        res_number: int | None = None) -> None:
        """書き込み成功時の履歴記録（kakikomi.txt / RecentlyWrote 等）。

        自分のレス番（MYPOST判定用）は X-Resnum があれば即保存し、
        無ければ再取得後の本文一致で特定できるよう保留する
        （直接投稿・下書き投稿もこの経路を通る）。新スレは
        dat がまだ分からないので、タイトル＋1レス目本文で解く。
        """
        from .write_identity import normalize_mail, normalize_name
        name = normalize_name(name)
        mail = normalize_mail(mail)
        self.name_history.add(name)
        self.name_history.save(self.config_dir / "name.dat")
        # 旧履歴の「Sage」等の表記ゆれは sage へ寄せて重複させない
        if mail == "sage":
            self.mail_history.items = [
                item for item in self.mail_history.items
                if normalize_mail(item) != "sage"]
        self.mail_history.add(mail)
        self.mail_history.save(self.config_dir / "mail.dat")
        title = subject or (thread.title if thread else "")
        dat_name = thread.dat_name if thread else ""
        if self.settings.record_kakikomi:
            append_kakikomi(self.config_dir / "kakikomi.txt", board.url,
                            dat_name, title, name, mail, message)
        if thread is not None:
            self.recent_wrote.add(board.url, dat_name, title)
            self.recent_wrote.save(self.config_dir / "RecentlyWrote.dat")
            self._refresh_history_menu()
        self.write_wait.note_posted(board.url)
        # 自分のレス記録。宛先は投稿先（board/thread）で確定
        # しているので、表示中スレと違っても誤爆しない
        if thread is not None and res_number is not None:
            if self.read_state.set_my_post(
                    board.url, thread.dat_name, res_number):
                self.read_state.save(
                    self.config_dir / "readstate.json")
        else:
            pending = getattr(self, "_pending_my_posts", None)
            if pending is None:
                pending = self._pending_my_posts = []
            # 再取得されずに溜まり続けないよう上限を付ける
            del pending[:-19]
            pending.append({
                "board_url": board.url,
                "dat_name": thread.dat_name if thread else "",
                "subject": subject,
                "name": name, "message": message,
                "after_number": (
                    max((r.number for r in thread.res_list),
                        default=0) if thread else 0)})
