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
from .dialogutil import (guard_wheel_focus,
                         make_dialog_resizable,
                         resize_dialog_clamped)
from .asyncutil import run_async
from .config import Settings
from .model import Board, Thread
from .befield import BEWheelComboBox  # noqa: F401  (下書きと共通)
from .post import Poster, PostResult, PostStatus



class WriteDialog(QDialog):
    """書き込み画面（旧 UWriteForm 相当）。

    確認画面フロー、名前・メール履歴（name.dat/mail.dat）、
    AA入力支援（AAList.txt）、Samba待ちカウントダウン（WriteWait.ini）対応。
    """

    def __init__(self, parent, poster: Poster, board: Board,
                 thread: Thread | None, time_value: int | None = None,
                 window=None, draft=None,
                 initial_message: str = "",
                 anchor_number: int | None = None):
        super().__init__(parent)
        self.poster = poster
        self.board = board
        self.thread = thread
        self.window = window
        # 書き込み time はサーバ時刻基準（未来からの書き込み禁止対策）
        self.time_value = time_value
        self.confirm_fields: dict[str, str] | None = None
        self.confirm_url: str = ""
        self.setWindowTitle(
            "新規スレッド作成" if thread is None
            else f"書き込み — {thread.title}")
        make_dialog_resizable(self, minimum=(420, 360))
        resize_dialog_clamped(self, [560, 460], minimum=(420, 360))

        settings = window.settings if window else Settings()
        custom = window.board_customize.for_board(board.url) \
            if window else None
        form = QFormLayout()
        # 宛先URLを常時表示する（確認画面で立ち上がった場合も、
        # 外部板宛てのはずが5ch宛てになっていないか分かるように）
        from PySide6.QtWidgets import QLabel
        target_text = f"{board.name}（{board.url}）" \
            if board.name else board.url
        if thread is not None:
            target_text += f" / {thread.title or thread.dat_name}"
        self.target_label = QLabel(target_text, self)
        self.target_label.setWordWrap(True)
        form.addRow("宛先", self.target_label)
        self.subject_edit = QLineEdit(self)
        if thread is None:
            form.addRow("タイトル", self.subject_edit)
        else:
            self.subject_edit.hide()
        # 名前・メール: 履歴リスト（name.dat/mail.dat）から選べ、
        # 板別固定＞全体固定＞前回使った値の順で自動入力する
        from .write_identity import (history_items, is_sage,
                                     is_sage_typing_prefix,
                                     normalize_mail, normalize_name,
                                     resolve_identity)
        self._is_sage = is_sage
        self._is_sage_typing_prefix = is_sage_typing_prefix
        self._normalize_name = normalize_name
        self._normalize_mail = normalize_mail
        self._posting = False
        self._posted_snapshot: dict | None = None
        # 下書きから直接投稿するときの完了通知（成功/失敗, 理由）。
        # 確認画面が要る場合だけこのダイアログを表示する
        self._direct_callback = None
        self._direct_notified = False
        board_name = normalize_name(custom.name) if custom else ""
        board_mail = normalize_mail(custom.mail) if custom else ""
        board_set = bool(custom.identity_set) if custom else False
        global_name = normalize_name(settings.default_name)
        global_mail = normalize_mail(settings.default_mail)
        global_set = bool(getattr(settings, "global_fixed_set", False))
        name_history = window.name_history.items if window else []
        mail_history = window.mail_history.items if window else []
        # 下書きの指定（空の指定含む）を最優先で解決する。
        # 後から下書きで上書きすると固定チェックの初期状態と
        # 表示値が食い違い、投稿で固定を上書きしてしまうため、
        # 最初から下書き込みで初期値を決める
        initial_name, initial_mail = resolve_identity(
            draft_name=draft.name if draft is not None else "",
            draft_mail=draft.mail if draft is not None else "",
            draft_name_set=bool(getattr(draft, "name_set", False))
            if draft is not None else False,
            draft_mail_set=bool(getattr(draft, "mail_set", False))
            if draft is not None else False,
            # 下書き欄で空欄だった名前・メールは空欄のまま開く
            # （残っている前回値・固定・履歴で埋めない。
            # 直接投稿もこの画面を通るので同じになる）
            draft_present=draft is not None,
            board_name=board_name, board_mail=board_mail,
            board_set=board_set,
            global_name=global_name, global_mail=global_mail,
            global_set=global_set,
            last_name=settings.last_name, last_mail=settings.last_mail,
            last_set=bool(getattr(settings, "last_identity_set",
                                  False)),
            name_history=name_history, mail_history=mail_history)
        self.name_edit = QComboBox(self)
        self.name_edit.setEditable(True)
        self.name_edit.setInsertPolicy(
            QComboBox.InsertPolicy.NoInsert)
        self.name_edit.addItems(history_items(
            name_history, initial_name, board_name, global_name,
            settings.last_name))
        self.name_edit.setCurrentText(initial_name)
        form.addRow("名前", self.name_edit)
        self.mail_edit = QComboBox(self)
        self.mail_edit.setEditable(True)
        self.mail_edit.setInsertPolicy(
            QComboBox.InsertPolicy.NoInsert)
        # sage は常時リストに入れて選べるようにする
        self.mail_edit.addItems(history_items(
            mail_history, "sage", initial_mail, board_mail,
            global_mail, settings.last_mail, sage_canonical=True))
        self.mail_edit.setCurrentText(initial_mail)
        self.sage_check = QCheckBox("sage", self)
        # sageチェックとメール欄を双方向に同期する。
        # チェックを外したら sage 前のメール欄へ戻す
        # 下書きで sage が指定されていたら、解除時は下書き画面と
        # 同じく空へ戻す（固定・前回値のメールへ勝手に戻さない）
        self._mail_before_sage = "" if is_sage(initial_mail) \
            else initial_mail
        self._syncing_sage = False
        self.sage_check.setChecked(is_sage(initial_mail))
        self.sage_check.toggled.connect(self._on_sage_toggled)
        self.mail_edit.currentTextChanged.connect(
            self._on_mail_text_changed)
        mail_row = QWidget(self)
        mail_layout = QHBoxLayout(mail_row)
        mail_layout.setContentsMargins(0, 0, 0, 0)
        mail_layout.addWidget(self.mail_edit)
        mail_layout.addWidget(self.sage_check)
        form.addRow("メール", mail_row)
        # 固定ハンドル: 書き込み成功時に保存する
        self.board_fixed_check = QCheckBox(
            "この名前・メールをこの板で固定", self)
        # 板別固定が名前だけ等で初期表示（下書き込み）と一致しない
        # 場合はチェック済みにしない（下書きの名前・メールで
        # 投稿しても固定を上書き・消去しないため）。空のまま
        # 固定されている場合も、表示が空ならチェック済みにする
        self._board_fixed_initial = bool(
            board_set or board_name or board_mail) and \
            (board_name, board_mail) == (initial_name, initial_mail)
        # 下書きに保存された固定チェックの意図があればそちら
        # （外して閉じた下書きが開き直しで再び付かないように）
        draft_board_fixed = getattr(draft, "board_fixed", None) \
            if draft is not None else None
        self.board_fixed_check.setChecked(
            self._board_fixed_initial if draft_board_fixed is None
            else bool(draft_board_fixed))
        self.global_fixed_check = QCheckBox(
            "この名前・メールを全体で固定", self)
        self._global_fixed_initial = bool(
            global_set or global_name or global_mail) and \
            (global_name, global_mail) == \
            (initial_name, initial_mail)
        draft_global_fixed = getattr(draft, "global_fixed", None) \
            if draft is not None else None
        self.global_fixed_check.setChecked(
            self._global_fixed_initial if draft_global_fixed is None
            else bool(draft_global_fixed))
        fixed_row = QWidget(self)
        fixed_layout = QHBoxLayout(fixed_row)
        fixed_layout.setContentsMargins(0, 0, 0, 0)
        fixed_layout.addWidget(self.board_fixed_check)
        fixed_layout.addWidget(self.global_fixed_check)
        form.addRow("固定", fixed_row)
        # BE（チェックで有効/無効、configフォルダのBEIDList.txtで複数アカウント切替）
        # アカウント一覧は下書き／メモ欄と共通の読み込みを使う
        # （画面ごとに順序がずれると選んだ先が食い違うため）
        from .befield import load_be_accounts
        self.be_accounts = load_be_accounts(window, settings)
        self.be_check = QCheckBox("BE", self)
        # BEは5ch.ioの板だけに効く。外部板の下書き直接投稿で
        # BEログイン失敗に巻き込まれて投稿が止まらないようにする
        from .be import be_applies_to_board
        self._be_applies = be_applies_to_board(board.url)
        be_on = bool(self.be_accounts) and self._be_applies
        # 下書きでBEを外して閉じた意図を復元する（付けて
        # 閉じた場合も。ただし下の自動チェックアウトが優先）
        draft_be_on = getattr(draft, "be_on", None) \
            if draft is not None else None
        if draft_be_on is not None:
            be_on = bool(draft_be_on) and be_on
        # 経過時間でBE自動チェックアウト。最終使用時刻は設定に保存するので
        # 再起動後も効く。ここで時刻を消すと次に開いたとき復活するので消さない。
        self._be_touched = bool(
            getattr(draft, "be_affirmed", False)) \
            if draft is not None else False
        # 確認済みアカウントはメアド+パスワードで覚える
        # （同じメアドでパスワード違いの行へ切り替えたら
        # 再確認する。表示ラベルだけでは区別できない）
        self._be_confirmed_key: tuple | None = None
        self._posted_with_be = False
        # 誤爆防止確認を済ませた投稿先（BE確認キャンセル後の
        # 再試行や確認画面の再投稿で二重に聞かない）
        self._post_guard_approved: tuple | None = None
        # BE付きのはずが初期状態で落ちた理由。直接投稿では
        # 画面が見えないので、BEなしで無言投稿せず一度止める
        self._be_drop_reason = ""
        if draft_be_on and self._be_applies \
                and not self.be_accounts:
            self._be_drop_reason = (
                "下書きはBE付きですがBEアカウントがありません"
                "（BEIDList.txt または設定のBEメールを確認して"
                "ください。書き込みはしていません）")
        # 下書き／メモ欄でBEを付け直した意図があれば、自動
        # チェックアウトで落とさない（画面で触った場合と同じ）
        draft_be_affirmed = bool(
            getattr(draft, "be_affirmed", False)) \
            if draft is not None else False
        if be_on and not draft_be_affirmed \
                and self._be_checkout_due(settings):
            be_on = False
            self._be_drop_reason = (
                "経過時間でBEを自動チェックアウトしました。"
                "BE付きで書くなら下書き／メモ欄か書き込み画面で"
                "BEを付け直してください。BEなしで書くなら"
                "下書き／メモ欄でBEを外してからもう一度押して"
                "ください（書き込みはしていません）")
            from .be import clear_be_cookies
            clear_be_cookies(self.poster.jar)
            self.poster.save_cookies()
        self.be_check.setChecked(be_on)
        if not self._be_applies:
            self.be_check.setEnabled(False)
            self.be_check.setToolTip(
                "BEは5ch.ioの板にだけ使えます"
                f"（この板: {board.url}）")
        elif not self.be_accounts:
            # アカウントが無いのに付けられると、無言でBEなし
            # 投稿になるのでチェック自体を無効にする
            self.be_check.setEnabled(False)
            self.be_check.setToolTip(
                "BEアカウントがありません（BEIDList.txt または"
                "設定のBEメール）")
        self.be_combo = BEWheelComboBox(self)
        # 表示はメアドだけ（パスワードは出さない）
        self.be_combo.addItems([a.label for a in self.be_accounts])
        if not self.be_accounts:
            # 空欄のまま理由が分からない状態にしない
            self.be_combo.setPlaceholderText("BEアカウントなし")
        # 下書きで選んだアカウントがあればそれ、無ければ前回
        # 選択から始める（初期選択で _be_touched を立てない
        # よう接続前に選ぶ）。選んだ先が見つからない場合は
        # 別アカウントへ寄せず未選択にして理由を出す
        from .befield import be_selection_index
        _be_index, self._be_missing = be_selection_index(
            self.be_accounts, draft, settings)
        self.be_combo.setCurrentIndex(_be_index)
        if self._be_missing and draft_be_on and self._be_applies:
            self.be_check.setChecked(False)
            self._be_drop_reason = (
                "下書きで選んだBEアカウントが見つかりません"
                "（BEIDList.txt または設定のBEメールを確認して"
                "ください。書き込みはしていません）")
        # チェックが外れていてもアカウントは選べる（ホイール
        # 切替も含む）。使うかどうかはチェック側で決まる。
        # アカウントが無い／外部板では欄自体を無効にして理由を出す
        self.be_combo.setEnabled(
            bool(self.be_accounts) and self._be_applies)
        if not self._be_applies:
            self.be_combo.setToolTip(
                "BEは5ch.ioの板にだけ使えます"
                f"（この板: {board.url}）")
        elif not self.be_accounts:
            self.be_combo.setToolTip(
                "BEアカウントがありません（configフォルダの"
                "BEIDList.txt に メアド:パスワード を1行ずつ、"
                "または設定のBEメール）")
        elif self._be_missing:
            self.be_combo.setPlaceholderText(
                "選んだBEアカウントがありません")
            self.be_combo.setToolTip(
                "下書きで選んだBEアカウントが見つかりません"
                "（別アカウントを選ぶか、BEを外してください）")
        elif len(self.be_accounts) > 1:
            self.be_combo.setToolTip(
                "ホイールでBEアカウントを切り替えられます"
                "（BEIDList.txt の順、下向きで次・上向きで前）")
        else:
            self.be_combo.setToolTip("BEアカウントは1件だけです")
        # 自分で触ったBE指定は自動チェックアウトで勝手に外さない
        self.be_check.toggled.connect(self._on_be_toggled)
        self.be_combo.currentIndexChanged.connect(
            self._on_be_index_changed)
        be_row = QWidget(self)
        be_layout = QHBoxLayout(be_row)
        be_layout.setContentsMargins(0, 0, 0, 0)
        be_layout.addWidget(self.be_check)
        be_layout.addWidget(self.be_combo, 1)
        form.addRow("BE", be_row)
        self.message_edit = QPlainTextEdit(self)
        if draft is not None:
            # 名前・メール（sageチェック含む）は初期値の解決で
            # 反映済み。ここで上書きすると固定チェックとずれる
            self.subject_edit.setText(draft.subject)
            self.message_edit.setPlainText(draft.message)
            if anchor_number is not None:
                # >>N へレスで開いた場合はアンカー行の直後へ
                # カーソルを置く。先頭のままだと打ち始めた文字が
                # >>N の前へ入り、アンカー行が壊れてしまう
                from .anchorreply import (find_anchor_line_end,
                                          python_to_utf16_index)
                pos = find_anchor_line_end(
                    draft.message, anchor_number)
                if pos is None:
                    pos = len(draft.message)
                cursor = self.message_edit.textCursor()
                # QTextCursor は UTF-16 単位（絵文字でずれる）
                cursor.setPosition(python_to_utf16_index(
                    draft.message, pos))
                self.message_edit.setTextCursor(cursor)
        elif initial_message:
            # >>N へレス等、本文の初期値。カーソルは末尾へ
            # 置いてすぐ続きを書けるようにする
            self.message_edit.setPlainText(initial_message)
            from PySide6.QtGui import QTextCursor
            cursor = self.message_edit.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.End)
            self.message_edit.setTextCursor(cursor)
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
        # 名前・メール・タイトル欄のEnterでAA／書き込む／
        # キャンセルが既定ボタンとして押されないようにする
        # （誤投稿防止。本文欄のEnterは改行のまま）
        for button in (self.aa_button, self.post_button,
                       buttons.button(
                           QDialogButtonBox.StandardButton.Cancel)):
            if button is not None:
                button.setAutoDefault(False)
                button.setDefault(False)
        guard_wheel_focus(self)

        layout = QVBoxLayout(self)
        # 本文欄を含むフォームだけ伸縮させ、書き込むボタンは
        # 下部に固定する
        layout.addLayout(form, 1)
        # 簡易校正（警告のみ。投稿はブロックしない）
        from .proofread_ui import ProofreadPanel
        self.proofread_panel = ProofreadPanel(
            self, self.message_edit,
            lambda: window.settings if window else settings,
            on_disable=(lambda: window.set_proofread_enabled(
                False)) if hasattr(
                    window, "set_proofread_enabled") else None)
        layout.addWidget(self.proofread_panel)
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
        # Shift+Enter で書き込み実行（keyconf.ini の post_submit。
        # 本文欄の Enter は改行のまま、IME変換中は発火しない）
        from .postshortcut import PostShortcut, resolve_post_key
        self._post_shortcut = PostShortcut(
            self, self.do_post, key=resolve_post_key(window),
            ime_widgets=(self.subject_edit, self.message_edit,
                         self.name_edit.lineEdit(),
                         self.mail_edit.lineEdit()))
        self.post_button.setToolTip("Shift+Enter でも書き込めます")

    def _on_sage_toggled(self, on: bool) -> None:
        if self._syncing_sage:
            return
        self._syncing_sage = True
        try:
            if on:
                if not self._is_sage(self.mail_edit.currentText()):
                    self._mail_before_sage = \
                        self.mail_edit.currentText()
                self.mail_edit.setCurrentText("sage")
            else:
                self.mail_edit.setCurrentText(self._mail_before_sage)
        finally:
            self._syncing_sage = False

    def _on_mail_text_changed(self, text: str) -> None:
        if self._syncing_sage:
            return
        # sage 手入力の途中（s/sa/sag）で上書きすると、チェックを
        # 外したときに元のメールでなく sag へ戻ってしまう
        if not self._is_sage(text) \
                and not self._is_sage_typing_prefix(text):
            self._mail_before_sage = text
        self._syncing_sage = True
        try:
            self.sage_check.setChecked(self._is_sage(text))
        finally:
            self._syncing_sage = False

    def _save_fixed_identity(self, snapshot: dict | None = None) -> None:
        """書き込み成功時に固定ハンドル指定を保存する。

        チェックを外した場合は固定を解除する（板別スキンは残す）。
        保存するのは送信時に確定した値（snapshot）。送信中に
        画面を編集しても、実際に書いた名前・メールとずれない。
        """
        if self.window is None:
            return
        snapshot = snapshot or {}
        name = self._normalize_name(snapshot.get(
            "name", self.name_edit.currentText()))
        mail = self._normalize_mail(snapshot.get(
            "mail", self.mail_edit.currentText()))
        board_checked = snapshot.get(
            "board_fixed", self.board_fixed_check.isChecked())
        global_checked = snapshot.get(
            "global_fixed", self.global_fixed_check.isChecked())
        settings = self.window.settings
        changed = False
        if global_checked:
            if (settings.default_name, settings.default_mail,
                    bool(getattr(settings, "global_fixed_set",
                                 False))) != (name, mail, True):
                settings.default_name = name
                settings.default_mail = mail
                settings.global_fixed_set = True
                changed = True
        elif self._global_fixed_initial and (
                settings.default_name or settings.default_mail
                or getattr(settings, "global_fixed_set", False)):
            settings.default_name = ""
            settings.default_mail = ""
            settings.global_fixed_set = False
            changed = True
        # 前回使った値は常時記憶して次回自動入力する。
        # 空（名無し）で書いた場合も指定済みにして履歴へ落とさない
        if (settings.last_name, settings.last_mail,
                bool(getattr(settings, "last_identity_set",
                             False))) != (name, mail, True):
            settings.last_name = name
            settings.last_mail = mail
            settings.last_identity_set = True
            changed = True
        if changed:
            settings.save(self.window.config_dir / "config.json")
        custom = self.window.board_customize.for_board(self.board.url)
        if board_checked:
            if (custom.name, custom.mail,
                    bool(custom.identity_set)) != (name, mail, True):
                self.window.board_customize.set_identity(
                    self.board.url, name, mail, identity_set=True)
                self.window.board_customize.save(
                    self.window.config_dir / "brdcustomize.ini")
        elif self._board_fixed_initial and (
                custom.name or custom.mail or custom.identity_set):
            self.window.board_customize.set_identity(
                self.board.url, "", "")
            self.window.board_customize.save(
                self.window.config_dir / "brdcustomize.ini")

    def _tick_countdown(self) -> None:
        if self.window is None or self.confirm_fields is not None \
                or getattr(self, "_posting", False):
            # 送信中にカウントダウンでボタンを戻すと二重投稿できる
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
        entries = load_aa_list(self.window.config_dir / "AAList.txt")
        if not entries:
            QMessageBox.information(
                self, "AA入力支援",
                "AAList.txt がありません（configフォルダに置いてください）")
            return
        dialog = QDialog(self)
        make_dialog_resizable(dialog, minimum=(320, 300))
        dialog.setWindowTitle("AA選択")
        resize_dialog_clamped(dialog, [420, 480], minimum=(320, 300))
        list_widget = QListWidget(dialog)
        for entry in entries:
            list_widget.addItem(entry.title)
        layout = QVBoxLayout(dialog)
        layout.addWidget(list_widget, 1)
        close_button = QPushButton("閉じる", dialog)
        # 一覧でEnterを押しただけで閉じない（選択はダブルクリック）
        close_button.setAutoDefault(False)
        close_button.setDefault(False)
        close_button.clicked.connect(dialog.reject)
        layout.addWidget(close_button)

        def choose(item):
            entry = entries[list_widget.row(item)]
            self.message_edit.insertPlainText(entry.body)
            dialog.accept()

        list_widget.itemDoubleClicked.connect(choose)
        dialog.exec()

    def _set_be_controls_posting(self, posting: bool) -> None:
        """送信中はBE欄を触れないようにする。

        ホイール／ドロップダウンで送信中に切り替えると、
        実際にログインしたアカウントと「最後に選んだ」
        記憶が食い違うため。結果が出たら元の有効状態へ戻す。
        """
        usable = bool(self.be_accounts) and self._be_applies
        self.be_check.setEnabled(usable and not posting)
        self.be_combo.setEnabled(usable and not posting)

    def _on_be_toggled(self, on: bool) -> None:
        self._be_touched = True
        if on:
            # 自分で付け直したので脱落理由は解消
            self._be_drop_reason = ""

    def _on_be_index_changed(self, index: int) -> None:
        """BEアカウント切替（ホイール／ドロップダウン共通）。

        自分で触った指定として自動チェックアウト対象から外し、
        選んだメアドを覚えて次回・再起動後も同じアカウント
        から始める。Cookie は投稿時に消してからログイン
        し直す既存経路で切り替わるので、ここでは触らない。
        """
        self._be_touched = True
        if 0 <= index < len(self.be_accounts):
            self._be_missing = False
            self._remember_be_selection(index)

    def _remember_be_selection(self, index: int) -> None:
        from .befield import remember_be_selection
        remember_be_selection(
            self.window, self.be_accounts, index,
            on_error=self.status_label.setText)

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
            # 実際に書いたアカウントも覚える（切替時の保存が
            # 失敗していた場合の取り直し）
            index = self.be_combo.currentIndex()
            if 0 <= index < len(self.be_accounts):
                from .bewheel import occurrence_of
                self.window.settings.be_last_mail = \
                    self.be_accounts[index].mail
                self.window.settings.be_last_occurrence = \
                    occurrence_of(
                        [a.mail for a in self.be_accounts], index)
            self.window.settings.save(
                self.window.config_dir / "config.json")

    def post_direct(self, on_done) -> None:
        """下書きから画面を出さずに投稿する。

        成功・失敗は on_done(ok, 理由) で1回だけ通知する。
        確認画面（同意文）が返ってきた場合だけダイアログを
        表示し、そこで承諾して書き込む／キャンセルを選べる。
        BE確認・チェックアウト・sage・固定ハンドル等は通常の
        do_post 経路そのままなので挙動は書き込み画面と同一。
        """
        if getattr(self, "_posting", False):
            on_done(False, "送信中です")
            return
        self._direct_callback = on_done
        self._direct_notified = False
        try:
            self.do_post()
        except Exception as exc:  # noqa: BLE001
            # 同期的に落ちても完了通知を1回返し、下書き側が
            # 「送信中」のまま固まらないようにする。送信開始後に
            # 落ちた場合も同じ（開始済みを理由に通知を落とすと
            # 下書き側が送信中のまま残る）
            self._posting = False
            try:
                self.post_button.setEnabled(True)
                self._set_be_controls_posting(False)
            except Exception:  # noqa: BLE001
                # 部品側の後始末で落ちても完了通知は落とさない
                pass
            finally:
                self._notify_direct(
                    False, f"エラー: {exc}"
                    "（下書きは保持しています）")
            return
        if not self._posting and not self._direct_notified:
            # 空本文・Samba待ち・BEチェックアウト／確認キャンセル等で
            # 送信に入らなかった場合は理由をそのまま返す
            self._notify_direct(
                False, self.status_label.text() or "書き込めませんでした")

    def _notify_direct(self, ok: bool, message: str) -> None:
        callback = self._direct_callback
        if callback is None or self._direct_notified:
            return
        self._direct_notified = True
        callback(ok, message)

    def reject(self) -> None:
        if getattr(self, "_posting", False):
            # 送信中に閉じると、結果を知らないまま開き直して
            # 二重投稿できてしまう。結果が出るまで閉じない
            self.status_label.setText(
                "送信中です（結果が出るまで閉じられません）")
            return
        super().reject()
        if self._direct_callback is not None:
            self._notify_direct(
                False, "キャンセルしました（下書きは保持しています）")

    def closeEvent(self, event) -> None:
        if getattr(self, "_posting", False):
            self.status_label.setText(
                "送信中です（結果が出るまで閉じられません）")
            event.ignore()
            return
        super().closeEvent(event)

    def do_post(self) -> None:
        if getattr(self, "_posting", False):
            return
        # 「 Sage 」等は投稿・保存の前に sage へ揃える
        name = self._normalize_name(self.name_edit.currentText())
        mail = self._normalize_mail(self.mail_edit.currentText())
        if self.name_edit.currentText() != name:
            self.name_edit.setCurrentText(name)
        if self.mail_edit.currentText() != mail:
            self.mail_edit.setCurrentText(mail)
        message = self.message_edit.toPlainText()
        subject = self.subject_edit.text()
        if not message.strip():
            self.status_label.setText("本文が空です")
            return
        if self.thread is None and not subject.strip():
            # スレ立て下書きの直接投稿でもタイトル空のまま
            # サーバエラーにせず理由を返す
            self.status_label.setText("タイトルが空です")
            return
        if getattr(self, "_be_drop_reason", "") \
                and not self.be_check.isChecked():
            # 直接投稿・メモ欄でもBEなし投稿にせず理由を返す。
            # 画面で見て再試行した場合はそのまま進む
            self.status_label.setText(self._be_drop_reason)
            self._be_drop_reason = ""
            return
        # UPLIFT（旧●）はメールとパスワードがそろったときだけ
        # ログインする。片方だけならUPLIFTなしで黙って書かず止める
        _settings = self.window.settings if self.window else None
        from .uplift import uplift_applies_to_board
        if _settings is not None \
                and uplift_applies_to_board(self.board.url) \
                and bool((_settings.account_id or "").strip()) \
                != bool(_settings.account_password):
            self.status_label.setText(
                "UPLIFTのメールとパスワードを両方入力してください"
                "（設定→書く→アカウント。書き込みはしていません）")
            return
        # Samba待ち中はボタンが無効でも Shift+Enter／直接投稿で
        # 迂回できないようにする（確認画面の再投稿は除く）
        if self.window is not None and self.confirm_fields is None:
            remaining = self.window.write_wait.remaining(
                self.board.url, self.window.settings.write_wait_adjust)
            if remaining > 0:
                self.status_label.setText(
                    f"Samba待ち中です（あと{remaining}秒）")
                self._tick_countdown()
                return
        # 誤爆防止: 投稿先が表示中のスレ（スレ立ては板）と
        # 違う場合は確認する。書き込み画面・下書き直接投稿・
        # Shift+Enter・ジェスチャは全部この do_post を通る。
        # BE確認より先に聞き、確認画面の再投稿では聞き直さない
        if self.window is not None and self.confirm_fields is None:
            from .postguard import thread_key
            guard_key = thread_key(
                self.board.url,
                self.thread.dat_name if self.thread else "")
            if self._post_guard_approved != guard_key:
                confirm = getattr(
                    self.window, "confirm_post_target", None)
                if confirm is not None and not confirm(
                        self.board, self.thread):
                    self.status_label.setText(
                        "書き込み先の確認で中止しました"
                        "（下書きは保持しています）")
                    return
                self._post_guard_approved = guard_key
        self.post_button.setEnabled(False)
        self.status_label.setText("送信中…")
        be_account = None
        if self.be_check.isChecked() and (
                not self.be_accounts
                or not (0 <= self.be_combo.currentIndex()
                        < len(self.be_accounts))):
            # 未選択（選んだアカウントが見つからない等）のまま
            # 付け直しても、末尾アカウント等で無言投稿しない
            self.post_button.setEnabled(True)
            self.status_label.setText(
                "BEアカウントが選ばれていません"
                "（アカウントを選ぶか、BEを外してください。"
                "書き込みはしていません）")
            return
        if self.be_check.isChecked() and self.be_accounts:
            be_account = self.be_accounts[self.be_combo.currentIndex()]
            if not be_account.mail.strip() \
                    or not be_account.password:
                # 認証情報のセッション保持化等でパスワードが
                # 空のまま選ばれていると、ログイン試行しても
                # 失敗する。BEなしで書かず理由を出して止める
                self.post_button.setEnabled(True)
                self.status_label.setText(
                    "BEパスワードが空です（設定→書く→アカウント で"
                    "入力するか BEIDList.txt を確認してください。"
                    "書き込みはしていません）")
                return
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
                    and self._be_confirmed_key != (
                        be_account.mail, be_account.password):
                from PySide6.QtWidgets import QMessageBox
                # 直接投稿中はこの画面が非表示なので、確認は
                # メインウィンドウ側に出す（隠れた親だと
                # 画面外・背面に出て気づけないことがある）
                answer = QMessageBox.question(
                    self if self.isVisible()
                    else (self.window or self), "BE確認",
                    f"BE（{be_account.label}）付きで書き込みますか？")
                if answer != QMessageBox.StandardButton.Yes:
                    self.post_button.setEnabled(True)
                    self.status_label.setText("キャンセルしました")
                    return
                self._be_confirmed_key = (
                    be_account.mail, be_account.password)
        self._posted_with_be = be_account is not None
        # 成功時の固定・前回値・履歴保存は、送信中に画面を
        # 編集しても実際に書いた内容と一致させる
        self._posted_snapshot = {
            "name": name, "mail": mail, "message": message,
            "subject": subject if self.thread is None else "",
            "board_fixed": self.board_fixed_check.isChecked(),
            "global_fixed": self.global_fixed_check.isChecked()}
        self._posting = True
        self._set_be_controls_posting(True)
        if self.confirm_fields is not None:
            job = lambda: self.poster.confirm(
                self.board.url, self.confirm_fields, name=name, mail=mail,
                message=message,
                dat_name=self.thread.dat_name if self.thread else None,
                subject=subject if self.thread is None else None,
                confirm_url=self.confirm_url)
        elif self.thread is None:
            job = lambda: self.poster.post_new_thread(
                self.board.url, subject=subject, name=name,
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
        elif getattr(self, "_be_applies", True):
            def job(inner_job=inner_job):
                # チェックを外したら前回のBE Cookieも消してから書く
                clear_be_cookies(self.poster.jar)
                self.poster.save_cookies()
                return inner_job()
        else:
            # 外部板への投稿で5chのBEセッションまで消さない
            job = inner_job
        # UPLIFTログイン（メール／パスワード設定時のみ、5ch板だけ）。
        # 失敗したらUPLIFTなしで書かず理由を返す。手動sidだけの
        # 場合は Poster がCookie／本文で付けるのでここでは触らない
        _uplift_mail = (_settings.account_id or "").strip() \
            if _settings is not None else ""
        _uplift_pass = _settings.account_password \
            if _settings is not None else ""
        if _uplift_mail and _uplift_pass \
                and uplift_applies_to_board(self.board.url):
            _inner = job
            def job(_inner=_inner, _mail=_uplift_mail,
                    _pass=_uplift_pass):
                from .uplift import clear_uplift_cookies, uplift_login
                clear_uplift_cookies(self.poster.jar)
                sid = uplift_login(self.poster.opener, _mail, _pass,
                                   jar=self.poster.jar)
                if not sid:
                    self.poster.save_cookies()
                    return PostResult(
                        PostStatus.ERROR,
                        "UPLIFTログインに失敗しました"
                        "（書き込みはしていません）")
                # 取得したsidはセッション中保持（保存ポリシーは
                # 認証情報の保存設定に従う。ここでは自動保存しない）
                self.poster.session_id = sid
                if _settings is not None:
                    _settings.session_id = sid
                self.poster.save_cookies()
                return _inner()
        def on_error(message: str) -> None:
            # 例外で終わっても送信中状態を残さず再試行できるように
            self._posting = False
            self.post_button.setEnabled(True)
            self._set_be_controls_posting(False)
            self.status_label.setText(f"エラー: {message}")
            # カウントダウン表示で落ちても完了通知を落とさない
            # （落とすと下書き欄が「送信中…」のまま固まる）
            try:
                self._tick_countdown()
            except Exception:  # noqa: BLE001
                pass
            finally:
                if self._direct_callback is not None \
                        and not self.isVisible():
                    self._notify_direct(
                        False, f"エラー: {message}"
                        "（下書きは保持しています）")

        _final_job = job
        def job(_final_job=_final_job):
            # 直接投稿と書き込み画面が同時に走っても、ログイン〜
            # 投稿の途中で相手がBE/UPLIFT Cookieを消さないよう
            # Poster単位で直列化する
            lock = getattr(self.poster, "post_lock", None)
            if lock is None:
                return _final_job()
            with lock:
                return _final_job()
        run_async(self, job, self.on_posted, on_error=on_error)

    def on_posted(self, result: PostResult) -> None:
        self._posting = False
        self.post_button.setEnabled(True)
        self._set_be_controls_posting(False)
        if self._posted_with_be and result.status in (
                PostStatus.SUCCESS, PostStatus.CONFIRM):
            try:
                self._note_be_used()
            except Exception:  # noqa: BLE001 - 保存失敗で止めない
                pass
        if result.status is PostStatus.SUCCESS:
            snapshot = self._posted_snapshot or {}
            # 投稿自体は成功している。固定・履歴等の保存で
            # 例外が出ても画面を残すと無言で再投稿可能状態に
            # 戻って二重投稿できるので、警告して必ず閉じる
            try:
                self._save_fixed_identity(snapshot)
                if self.window is not None:
                    self.window.on_post_success(
                        self.board, self.thread,
                        snapshot.get("name",
                                     self.name_edit.currentText()),
                        snapshot.get("mail",
                                     self.mail_edit.currentText()),
                        snapshot.get("message",
                                     self.message_edit.toPlainText()),
                        subject=snapshot.get("subject", ""),
                        res_number=result.res_number)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(
                    self if self.isVisible()
                    else (self.window or self), "書き込み",
                    "書き込みは成功しましたが、固定ハンドル・"
                    f"履歴などの保存に失敗しました: {exc}")
            try:
                self.accept()
            finally:
                # 閉じる処理で落ちても成功通知は落とさない
                # （下書きが送信中のまま残り再投稿しかねない）
                self._notify_direct(True, "書き込みました")
        elif result.status is PostStatus.CONFIRM:
            self.confirm_fields = result.confirm_fields
            self.confirm_url = result.confirm_url
            self.post_button.setText("全責任を負うことを承諾して書き込む")
            self.status_label.setText(
                "書き込み確認画面です。同意文を読んでから押してください")
            if result.confirm_text:
                from PySide6.QtWidgets import QTextBrowser as _TB
                view = _TB(self)
                view.setPlainText(result.confirm_text)
                view.setMaximumHeight(160)
                self.layout().insertWidget(1, view)
            if self._direct_callback is not None \
                    and not self.isVisible():
                # 直接投稿でも同意文は必ず見せる。ここで承諾して
                # 書き込むか、閉じて下書き保持のまま中止できる。
                # exec 自体が落ちても完了通知は落とさない
                try:
                    self.exec()
                finally:
                    if not self._direct_notified:
                        self._notify_direct(
                            False,
                            "確認画面でキャンセルしました"
                            "（下書きは保持しています）")
        else:
            auth_note = ""
            try:
                # Samba規制なら待ち時間を学習して
                # WriteWait.ini に追記。保存失敗（読取専用等）で
                # 落ちても、認証ビューワー起動と下書き側への
                # 完了通知を巻き込まない
                if self.window is not None:
                    try:
                        learned = self.window.write_wait \
                            .learn_from_error(
                                self.board.url, result.message)
                        if learned is not None:
                            self.window.write_wait.save(
                                self.window.config_dir
                                / "WriteWait.ini")
                            self.window.write_wait.note_posted(
                                self.board.url)
                    except Exception:  # noqa: BLE001
                        pass
                self.status_label.setText(
                    f"エラー: {result.message}")
                try:
                    self._tick_countdown()
                except Exception:  # noqa: BLE001
                    pass
                # 外部板で認証を要求されたら、ちょっと見
                # ビューワーを自動で立ち上げる。書き込み画面が
                # 表示中（モーダル）ならその子、直接投稿で
                # 非表示ならメインウィンドウの子にする
                # （非表示の親の子だとWindowsで前面に出ない
                # ことがある。推定）。起動で例外が出ても
                # 完了通知を落とさない（落とすと下書き欄が
                # 「送信中…」のまま固まる）
                if self.window is not None:
                    maybe = getattr(
                        self.window,
                        "maybe_show_auth_viewer_for_error", None)
                    if maybe is not None:
                        try:
                            opened = maybe(
                                self.board, result.message,
                                parent=self if self.isVisible()
                                else self.window)
                        except Exception as exc:  # noqa: BLE001
                            opened = False
                            auth_note = (
                                f"認証ビューワーを開けませんでした"
                                f"（{type(exc).__name__}: {exc}）。")
                        if opened:
                            auth_note = (
                                "認証ビューワーを開きました。"
                                "認証を済ませてからもう一度"
                                "書き込んでください。")
                        elif not auth_note:
                            # 起動失敗の理由はステータスバーだけ
                            # だとコピーできない。下書き側の
                            # 結果文面にも載せる
                            auth_note = getattr(
                                self.window,
                                "_auth_viewer_last_error", "") or ""
                        if auth_note and "開けませんでした" \
                                in auth_note:
                            auth_note += (
                                "ツール→「外部板認証（ちょっと見"
                                "ビューワー）」か外部ブラウザで"
                                "認証してください。")
                if auth_note:
                    self.status_label.setText(
                        f"エラー: {result.message} {auth_note}")
            finally:
                if self._direct_callback is not None \
                        and not self.isVisible():
                    self._notify_direct(
                    False, f"エラー: {result.message}"
                        + (f" {auth_note}" if auth_note else "")
                        + "（下書きは保持しています）")
