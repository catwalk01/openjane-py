"""書き込み・下書き（MainWindowミックスイン）。"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QMessageBox

from .dialogs import WriteDialog
from .model import Board, Thread
from .session import append_kakikomi


class WriteOpsMixin:
    # --- 書き込み ---
    def open_drafts(self, kind: str) -> None:
        from .dialogs import DraftDialog
        close = getattr(self, "close_popups", None)
        if close is not None:
            close()
        DraftDialog(self, self, kind).exec()

    def open_draft(self, draft) -> None:
        # 下書きに保存された板が正。開いている板へ流用すると
        # 別の板・別のスレに誤投稿しかねない
        if draft.board_url:
            board = self.board_registry.get(draft.board_url) or Board(
                name=draft.board_name, url=draft.board_url)
        else:
            board = self.current_board
        if board is None:
            QMessageBox.information(self, "下書き", "先に板を開いてください")
            return
        thread = None
        if draft.kind == "reply":
            if draft.dat_name:
                thread = next(
                    (t for t, _v in self.tabs.values()
                     if t.board_url == board.url
                     and t.dat_name == draft.dat_name), None)
                if thread is None:
                    thread = Thread(board_url=board.url,
                                    dat_name=draft.dat_name,
                                    title=draft.thread_title)
            else:
                thread = self.current_thread
                if thread is not None and draft.board_url and \
                        thread.board_url != draft.board_url:
                    thread = None
            if thread is None:
                QMessageBox.information(
                    self, "下書き", "先にスレッドを開いてください")
                return
        dialog = WriteDialog(self, self.poster, board, thread,
                             time_value=self.server_now(), window=self,
                             draft=draft)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.draft_store.remove(draft)
            if draft.kind == "thread":
                self.load_board(board)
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
            draft.be_on = dialog.be_check.isChecked()
            draft.board_fixed = dialog.board_fixed_check.isChecked()
            draft.global_fixed = \
                dialog.global_fixed_check.isChecked()
            draft.message = dialog.message_edit.toPlainText()
            if not (draft.subject.strip() or draft.message.strip()
                    or draft.name or draft.mail):
                # 全部消して閉じたら下書き自体を捨てる
                self.draft_store.remove(draft)
                self.statusBar().showMessage("下書きを削除しました")
            else:
                self.draft_store.update(draft)
                self.statusBar().showMessage("下書きに保存しました")

    def open_write_dialog(self, new_thread: bool, thread=None,
                          board=None) -> None:
        """書き込み画面を開く。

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
        dialog = WriteDialog(self, self.poster, board,
                             None if new_thread else thread,
                             time_value=self.server_now(), window=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if new_thread:
                self.load_board(board)
            else:
                # 投稿先スレだけ取り直す（現在の別スレを更新しない）
                self.load_thread(
                    thread,
                    follow_latest=self.settings
                    .follow_latest_on_update)
        elif dialog.message_edit.toPlainText().strip() or \
                dialog.subject_edit.text().strip():
            # 閉じても消えないよう下書きへ自動保存
            from .drafts import Draft
            from .write_identity import normalize_mail, normalize_name
            thread = None if new_thread else thread
            self.draft_store.add(Draft(
                kind="thread" if new_thread else "reply",
                subject=dialog.subject_edit.text(),
                name=normalize_name(dialog.name_edit.currentText()),
                mail=normalize_mail(dialog.mail_edit.currentText()),
                name_set=True, mail_set=True,
                be_on=dialog.be_check.isChecked(),
                board_fixed=dialog.board_fixed_check.isChecked(),
                global_fixed=dialog.global_fixed_check.isChecked(),
                message=dialog.message_edit.toPlainText(),
                board_url=board.url, board_name=board.name,
                dat_name=thread.dat_name if thread else "",
                thread_title=thread.title if thread else ""))
            self.statusBar().showMessage("下書きに保存しました")

    def on_post_success(self, board: Board, thread: Thread | None,
                        name: str, mail: str, message: str,
                        subject: str = "") -> None:
        """書き込み成功時の履歴記録（kakikomi.txt / RecentlyWrote 等）。"""
        from .write_identity import normalize_mail, normalize_name
        name = normalize_name(name)
        mail = normalize_mail(mail)
        self.name_history.add(name)
        self.name_history.save(self.log_dir / "name.dat")
        # 旧履歴の「Sage」等の表記ゆれは sage へ寄せて重複させない
        if mail == "sage":
            self.mail_history.items = [
                item for item in self.mail_history.items
                if normalize_mail(item) != "sage"]
        self.mail_history.add(mail)
        self.mail_history.save(self.log_dir / "mail.dat")
        title = subject or (thread.title if thread else "")
        dat_name = thread.dat_name if thread else ""
        if self.settings.record_kakikomi:
            append_kakikomi(self.log_dir / "kakikomi.txt", board.url,
                            dat_name, title, name, mail, message)
        if thread is not None:
            self.recent_wrote.add(board.url, dat_name, title)
            self.recent_wrote.save(self.log_dir / "RecentlyWrote.dat")
            self._refresh_history_menu()
        self.write_wait.note_posted(board.url)
