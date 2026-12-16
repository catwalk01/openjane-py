"""書き込みダイアログ。"""

from __future__ import annotations


from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .aa import load_aa_list
from .asyncutil import run_async
from .config import Settings
from .model import Board, Thread
from .post import Poster, PostResult, PostStatus



class WriteDialog(QDialog):
    """書き込み画面（旧 UWriteForm 相当）。

    確認画面フロー、名前・メール履歴（name.dat/mail.dat）、
    AA入力支援（AAList.txt）、Samba待ちカウントダウン（WriteWait.ini）対応。
    """

    def __init__(self, parent, poster: Poster, board: Board,
                 thread: Thread | None, time_value: int | None = None,
                 window=None, draft=None):
        super().__init__(parent)
        self.poster = poster
        self.board = board
        self.thread = thread
        self.window = window
        # 書き込み time はサーバ時刻基準（未来からの書き込み禁止対策）
        self.time_value = time_value
        self.confirm_fields: dict[str, str] | None = None
        self.setWindowTitle(
            "新規スレッド作成" if thread is None
            else f"書き込み — {thread.title}")
        self.resize(560, 460)

        settings = window.settings if window else Settings()
        custom = window.board_customize.for_board(board.url) \
            if window else None
        form = QFormLayout()
        self.subject_edit = QLineEdit(self)
        if thread is None:
            form.addRow("タイトル", self.subject_edit)
        else:
            self.subject_edit.hide()
        self.name_edit = QComboBox(self)
        self.name_edit.setEditable(True)
        if window:
            self.name_edit.addItems(window.name_history.items)
        self.name_edit.setCurrentText(
            (custom.name if custom and custom.name else "")
            or settings.default_name)
        form.addRow("名前", self.name_edit)
        self.mail_edit = QComboBox(self)
        self.mail_edit.setEditable(True)
        if window:
            self.mail_edit.addItems(window.mail_history.items)
        self.mail_edit.setCurrentText(
            (custom.mail if custom and custom.mail else "")
            or settings.default_mail)
        self.sage_check = QCheckBox("sage", self)
        self.sage_check.toggled.connect(
            lambda on: self.mail_edit.setCurrentText("sage" if on else ""))
        mail_row = QWidget(self)
        mail_layout = QHBoxLayout(mail_row)
        mail_layout.setContentsMargins(0, 0, 0, 0)
        mail_layout.addWidget(self.mail_edit)
        mail_layout.addWidget(self.sage_check)
        form.addRow("メール", mail_row)
        # BE（チェックで有効/無効、実行ファイルと同じフォルダのBEIDList.txtで複数アカウント切替）
        from .be import BEAccount, find_be_list, load_be_list
        self.be_accounts = []
        be_path = find_be_list(window.log_dir if window else None)
        if be_path is not None:
            self.be_accounts = load_be_list(be_path)
        if settings.be_mail and all(
                a.mail != settings.be_mail for a in self.be_accounts):
            self.be_accounts.insert(
                0, BEAccount(settings.be_mail, settings.be_password))
        self.be_check = QCheckBox("BE", self)
        be_on = bool(self.be_accounts)
        # 経過時間でBE自動チェックアウト。最終使用時刻は設定に保存するので
        # 再起動後も効く。ここで時刻を消すと次に開いたとき復活するので消さない。
        self._be_touched = False
        self._be_confirmed_label: str | None = None
        self._posted_with_be = False
        if be_on and self._be_checkout_due(settings):
            be_on = False
            from .be import clear_be_cookies
            clear_be_cookies(self.poster.jar)
            self.poster.save_cookies()
        self.be_check.setChecked(be_on)
        self.be_combo = QComboBox(self)
        self.be_combo.addItems([a.label for a in self.be_accounts])
        self.be_combo.setEnabled(self.be_check.isChecked())
        self.be_check.toggled.connect(self.be_combo.setEnabled)
        # 自分で触ったBE指定は自動チェックアウトで勝手に外さない
        self.be_check.toggled.connect(
            lambda _on: setattr(self, "_be_touched", True))
        self.be_combo.currentIndexChanged.connect(
            lambda _i: setattr(self, "_be_touched", True))
        be_row = QWidget(self)
        be_layout = QHBoxLayout(be_row)
        be_layout.setContentsMargins(0, 0, 0, 0)
        be_layout.addWidget(self.be_check)
        be_layout.addWidget(self.be_combo, 1)
        form.addRow("BE", be_row)
        self.message_edit = QPlainTextEdit(self)
        if draft is not None:
            self.subject_edit.setText(draft.subject)
            if draft.name:
                self.name_edit.setCurrentText(draft.name)
            if draft.mail:
                self.mail_edit.setCurrentText(draft.mail)
            self.message_edit.setPlainText(draft.message)
        form.addRow("本文", self.message_edit)
        # 既定フォーカスは名前欄でなく本文欄（すぐ書き始められる）
        self.message_edit.setFocus()
        # 色・フォント設定（書き込み欄）
        from .colors import apply_style_to_widget, area_style
        apply_style_to_widget(
            self.message_edit,
            area_style(settings.area_styles, "write"),
            "QPlainTextEdit")

        self.status_label = QLineEdit(self)
        self.status_label.setReadOnly(True)
        self.aa_button = QPushButton("AA", self)
        self.aa_button.clicked.connect(self.pick_aa)
        self.post_button = QPushButton("書き込む", self)
        self.post_button.clicked.connect(self.do_post)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel, self)
        buttons.rejected.connect(self.reject)
        buttons.addButton(self.aa_button,
                          QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.post_button,
                          QDialogButtonBox.ButtonRole.AcceptRole)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addWidget(buttons)

        # Samba待ちカウントダウン
        self._countdown = QTimer(self)
        self._countdown.timeout.connect(self._tick_countdown)
        self._countdown.start(1000)
        self._tick_countdown()
        # Ctrl+Space でAAリスト（keyconf.ini の aa_list）
        from PySide6.QtGui import QKeySequence, QShortcut
        aa_key = "Ctrl+Space"
        if window is not None:
            aa_key = window.keyconf.keys.get("aa_list") or aa_key
        QShortcut(QKeySequence(aa_key), self, activated=self.pick_aa)

    def _tick_countdown(self) -> None:
        if self.window is None or self.confirm_fields is not None:
            return
        remaining = self.window.write_wait.remaining(
            self.board.url, self.window.settings.write_wait_adjust)
        if remaining > 0:
            self.post_button.setEnabled(False)
            self.post_button.setText(f"書き込む（あと{remaining}秒）")
        else:
            self.post_button.setEnabled(True)
            self.post_button.setText("書き込む")

    def pick_aa(self) -> None:
        if self.window is None:
            return
        entries = load_aa_list(self.window.log_dir / "AAList.txt")
        if not entries:
            QMessageBox.information(
                self, "AA入力支援",
                "AAList.txt がありません（ログフォルダに置いてください）")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("AA選択")
        dialog.resize(420, 480)
        list_widget = QListWidget(dialog)
        for entry in entries:
            list_widget.addItem(entry.title)
        layout = QVBoxLayout(dialog)
        layout.addWidget(list_widget)

        def choose(item):
            entry = entries[list_widget.row(item)]
            self.message_edit.insertPlainText(entry.body)
            dialog.accept()

        list_widget.itemDoubleClicked.connect(choose)
        dialog.exec()

    def _be_checkout_due(self, settings) -> bool:
        import time as _time
        from .be import be_checkout_due
        last = settings.be_last_used or (
            getattr(self.window, "be_last_used", 0) if self.window else 0)
        return be_checkout_due(last, settings.be_checkout_minutes,
                               _time.time())

    def _note_be_used(self) -> None:
        """BEで実際に書けた（確認画面まで進んだ）時刻を保存する。"""
        import time as _time
        now = _time.time()
        if self.window is not None:
            self.window.be_last_used = now
            self.window.settings.be_last_used = now
            self.window.settings.save(
                self.window.log_dir / "config.json")

    def do_post(self) -> None:
        name = self.name_edit.currentText()
        mail = self.mail_edit.currentText()
        message = self.message_edit.toPlainText()
        if not message.strip():
            self.status_label.setText("本文が空です")
            return
        self.post_button.setEnabled(False)
        self.status_label.setText("送信中…")
        be_account = None
        if self.be_check.isChecked() and self.be_accounts:
            be_account = self.be_accounts[self.be_combo.currentIndex()]
            settings = self.window.settings if self.window else None
            # 書き込み欄を開いたまま時間が経った場合もチェックアウトする。
            # 自分で触った指定は外さず、勝手にBEなしで書かずに一度止める。
            if settings is not None and not self._be_touched \
                    and self._be_checkout_due(settings):
                self.be_check.setChecked(False)
                from .be import clear_be_cookies
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                self.post_button.setEnabled(True)
                self.status_label.setText(
                    "経過時間でBEを自動チェックアウトしました。"
                    "BEなしで書くならもう一度押してください")
                return
            # 確認画面のあとでアカウントを変えたらもう一度確認する
            if settings is not None and settings.be_confirm \
                    and self._be_confirmed_label != be_account.label:
                from PySide6.QtWidgets import QMessageBox
                answer = QMessageBox.question(
                    self, "BE確認",
                    f"BE（{be_account.label}）付きで書き込みますか？")
                if answer != QMessageBox.StandardButton.Yes:
                    self.post_button.setEnabled(True)
                    self.status_label.setText("キャンセルしました")
                    return
                self._be_confirmed_label = be_account.label
        self._posted_with_be = be_account is not None
        if self.confirm_fields is not None:
            job = lambda: self.poster.confirm(
                self.board.url, self.confirm_fields, name=name, mail=mail,
                message=message,
                dat_name=self.thread.dat_name if self.thread else None,
                subject=self.subject_edit.text() if self.thread is None
                else None)
        elif self.thread is None:
            job = lambda: self.poster.post_new_thread(
                self.board.url, subject=self.subject_edit.text(), name=name,
                mail=mail, message=message, time_value=self.time_value)
        else:
            job = lambda: self.poster.post_reply(
                self.board.url, self.thread.dat_name, name=name, mail=mail,
                message=message, time_value=self.time_value)
        from .be import be_login, clear_be_cookies
        inner_job = job
        if be_account is not None:
            def job(be_account=be_account, inner_job=inner_job):
                # 別アカウントのCookieが残ったまま失敗すると
                # 前のアカウントで書き込まれるので先に消す
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                if not be_login(self.poster.opener, be_account,
                                jar=self.poster.jar):
                    return PostResult(
                        PostStatus.ERROR,
                        "BEログインに失敗しました（書き込みはしていません）")
                self.poster.save_cookies()
                return inner_job()
        else:
            def job(inner_job=inner_job):
                # チェックを外したら前回のBE Cookieも消してから書く
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                return inner_job()
        run_async(self, job, self.on_posted)

    def on_posted(self, result: PostResult) -> None:
        self.post_button.setEnabled(True)
        if self._posted_with_be and result.status in (
                PostStatus.SUCCESS, PostStatus.CONFIRM):
            self._note_be_used()
        if result.status is PostStatus.SUCCESS:
            if self.window is not None:
                self.window.on_post_success(
                    self.board, self.thread,
                    self.name_edit.currentText(),
                    self.mail_edit.currentText(),
                    self.message_edit.toPlainText(),
                    subject=self.subject_edit.text()
                    if self.thread is None else "")
            self.accept()
        elif result.status is PostStatus.CONFIRM:
            self.confirm_fields = result.confirm_fields
            self.post_button.setText("全責任を負うことを承諾して書き込む")
            self.status_label.setText(
                "書き込み確認画面です。同意文を読んでから押してください")
            if result.confirm_text:
                from PySide6.QtWidgets import QTextBrowser as _TB
                view = _TB(self)
                view.setPlainText(result.confirm_text)
                view.setMaximumHeight(160)
                self.layout().insertWidget(1, view)
        else:
            # Samba規制なら待ち時間を学習して WriteWait.ini に追記
            if self.window is not None:
                learned = self.window.write_wait.learn_from_error(
                    self.board.url, result.message)
                if learned is not None:
                    self.window.write_wait.save(
                        self.window.log_dir / "WriteWait.ini")
                    self.window.write_wait.note_posted(self.board.url)
            self.status_label.setText(f"エラー: {result.message}")
            self._tick_countdown()
