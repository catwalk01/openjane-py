"""下書き編集ウィジェット — ダイアログ版とメモ欄パネルで共通。

自動保存・名前/メール履歴・sage 同期・BEチェック／
アカウント選択・投稿先（保存された板・スレ）の表示を持つ。
メモ欄の純粋ロジックは memopanel.py。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .dialogutil import guard_wheel_focus
from .memopanel import (DEFAULT_MEMO_LIST_WIDTH, MEMO_KINDS,
                        MEMO_KIND_LABELS, sanitize_memo_kind,
                        sanitize_memo_list_width)


class DraftEditorWidget(QWidget):
    """下書きリスト＋編集。入力のたび自動保存する。

    ダイアログ版（DraftDialog）とメモ欄パネルで共通に使う。
    on_post(draft): 「この下書きで書き込む／スレ立て」押下時。
    on_close(): 「閉じる」押下時（ダイアログは accept、パネルは隠す）。
    """

    def __init__(self, parent, window, kind: str, *,
                 on_post=None, on_close=None, on_direct_post=None,
                 show_kind_switch: bool = False,
                 close_on_escape: bool = False,
                 list_width: int = DEFAULT_MEMO_LIST_WIDTH,
                 on_list_width_changed=None,
                 on_detach_memo=None):
        super().__init__(parent)
        self.window = window
        self.kind = sanitize_memo_kind(kind)
        self.store = window.draft_store
        self._on_post = on_post
        self._on_direct_post = on_direct_post
        self._direct_posting = False
        # 直近の自動保存がファイルへ書けたか（アンカー追加の
        # 完了表示で保存失敗を上書きして隠さないため）
        self._last_autosave_ok = True
        self._on_close = on_close
        self._close_on_escape = close_on_escape
        self._on_list_width_changed = on_list_width_changed
        self._on_detach_memo = on_detach_memo
        self._current = None

        # 種類切替（メモ欄だけ。ダイアログは開いた種類で固定）
        self.kind_combo = QComboBox(self)
        for memo_kind in MEMO_KINDS:
            self.kind_combo.addItem(
                MEMO_KIND_LABELS[memo_kind], memo_kind)
        self.kind_combo.setCurrentIndex(
            MEMO_KINDS.index(self.kind))
        self.kind_combo.setVisible(show_kind_switch)
        self.kind_combo.currentIndexChanged.connect(
            self._on_kind_combo_changed)
        # 投稿先がどこか常に見せる（開いている別スレへ誤投稿
        # しないよう、下書きに保存された板・スレが正であること）
        self.target_label = QLabel("", self)
        self.target_label.setWordWrap(True)

        self.list_widget = QListWidget(self)
        self.list_widget.currentRowChanged.connect(self._on_select)
        self.subject_edit = QLineEdit(self)
        self.subject_edit.setPlaceholderText("スレッドタイトル")
        self.subject_edit.setVisible(self.kind == "thread")
        # 名前・メールは履歴リストから選べる（書き込み画面と同じ）
        from .write_identity import (history_items, is_sage,
                                     is_sage_typing_prefix)
        self._is_sage = is_sage
        self._is_sage_typing_prefix = is_sage_typing_prefix
        self._history_items = history_items
        self.name_edit = QComboBox(self)
        self.name_edit.setEditable(True)
        self.name_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.name_edit.lineEdit().setPlaceholderText("名前")
        self.mail_edit = QComboBox(self)
        self.mail_edit.setEditable(True)
        self.mail_edit.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.mail_edit.lineEdit().setPlaceholderText("メール")
        self._refresh_identity_history()
        self.name_edit.setCurrentText("")
        self.mail_edit.setCurrentText("")
        self.sage_check = QCheckBox("sage", self)
        self._mail_before_sage = ""
        self._syncing_sage = False
        self.sage_check.toggled.connect(self._on_sage_toggled)
        self.mail_edit.currentTextChanged.connect(
            self._on_mail_text_changed)
        # BE（書き込み画面と同じチェック＋アカウント欄。
        # ホイール切替も同じ部品）。アカウント一覧は表示の
        # たびに読み直す（設定・BEIDList.txt の変更を拾う）
        from .befield import BEWheelComboBox
        self.be_accounts = []
        self._be_usable = False
        self._be_missing = False
        self._syncing_be = False
        self._be_intent_pending = False
        self.be_check = QCheckBox("BE", self)
        self.be_combo = BEWheelComboBox(self)
        self.be_check.toggled.connect(self._on_be_toggled)
        self.be_combo.currentIndexChanged.connect(
            self._on_be_index_changed)
        self.message_edit = QPlainTextEdit(self)
        self.message_edit.setPlaceholderText("本文（自動保存）")
        self.subject_edit.textChanged.connect(
            lambda _t: self._autosave())
        # 名前・メール欄に見えている値（空欄含む）が指定。
        # 本文だけの下書きでも、空欄を書き込み画面で
        # 固定・前回値・履歴から埋め直さない
        self.name_edit.currentTextChanged.connect(
            lambda _t: self._autosave(identity="name"))
        self.mail_edit.currentTextChanged.connect(
            lambda _t: self._autosave(identity="mail"))
        self.message_edit.textChanged.connect(self._autosave)
        self.new_button = QPushButton("新規下書き", self)
        self.new_button.clicked.connect(self._new)
        self.del_button = QPushButton("削除", self)
        self.del_button.clicked.connect(self._delete)
        # そのまま書き込む（書き込み欄を立ち上げない直接投稿。
        # Shift+Enter でも同じ）。宛先は下書き保存先の板・スレ
        self.direct_post_button = QPushButton(
            self._direct_post_label(), self)
        self.direct_post_button.setToolTip(
            "書き込み画面を開かずにそのまま書き込みます"
            "（Shift+Enter）。確認画面が要る場合だけ表示します")
        self.direct_post_button.clicked.connect(self._direct_post)
        self.post_button = QPushButton(self._post_label(), self)
        self.post_button.setToolTip(
            "書き込み画面を開いてから書き込みます")
        self.post_button.clicked.connect(self._post)
        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        # 書き込み結果・エラーはステータスバー表示だけだと
        # コピーできない。選択可能にし、コピーボタンも置く
        self.status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.copy_status_button = QPushButton(
            "結果をコピー", self)
        self.copy_status_button.setToolTip(
            "書き込み結果・エラーの文面をコピーします")
        self.copy_status_button.setEnabled(False)
        self.copy_status_button.clicked.connect(
            lambda _c=False: self._copy_status())
        self.close_button = QPushButton("閉じる", self)
        self.close_button.clicked.connect(self._close)
        # 名前・メール・タイトル欄でEnterを押しても、先頭の
        # 「新規下書き」等が既定ボタンとして押されないように
        for button in (self.new_button, self.del_button,
                       self.direct_post_button, self.post_button,
                       self.close_button,
                       self.copy_status_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        # 一覧と編集欄はスプリッタで幅を調整できる
        left_widget = QWidget(self)
        left = QVBoxLayout(left_widget)
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.list_widget, 1)
        left.addWidget(self.new_button)
        left.addWidget(self.del_button)
        right_widget = QWidget(self)
        right = QVBoxLayout(right_widget)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        right.addWidget(self.target_label)
        right.addWidget(self.subject_edit)
        right.addWidget(self.name_edit)
        mail_row = QHBoxLayout()
        mail_row.addWidget(self.mail_edit, 1)
        mail_row.addWidget(self.sage_check)
        right.addLayout(mail_row)
        be_row = QHBoxLayout()
        be_row.addWidget(self.be_check)
        be_row.addWidget(self.be_combo, 1)
        right.addLayout(be_row)
        right.addWidget(self.message_edit, 1)
        # 簡易校正（警告のみ。投稿はブロックしない）
        from .proofread_ui import ProofreadPanel
        self.proofread_panel = ProofreadPanel(
            right_widget, self.message_edit,
            lambda: getattr(self.window, "settings", None),
            on_disable=(lambda: self.window.set_proofread_enabled(
                False)) if hasattr(
                    self.window, "set_proofread_enabled") else None)
        right.addWidget(self.proofread_panel)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.copy_status_button)
        right.addLayout(status_row)
        # 投稿・閉じるボタンは右下に固定（本文だけ伸縮する）。
        # メモ欄は高さが限られるので横並びにして本文を稼ぐ
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.direct_post_button)
        button_row.addWidget(self.post_button)
        button_row.addWidget(self.close_button)
        right.addLayout(button_row)
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(left_widget)
        self.splitter.addWidget(right_widget)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self._pending_list_width = sanitize_memo_list_width(
            list_width)
        self.splitter.setSizes(
            [self._pending_list_width, 1000])
        if on_list_width_changed is not None:
            # splitterMoved は QSplitter の実在シグナル
            self.splitter.splitterMoved.connect(
                lambda _pos, _index:
                on_list_width_changed(self.list_width()))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(4)
        if show_kind_switch:
            top_row = QHBoxLayout()
            top_row.addWidget(self.kind_combo)
            top_row.addStretch(1)
            # メモ（宛先なし）だけ別ウィンドウへ切り離せる。
            # レス／スレ立て下書きとBE欄はパネル側に残る
            self.detach_memo_button = QPushButton(
                "メモをウィンドウに切り離す", self)
            self.detach_memo_button.setToolTip(
                "メモ欄を別ウィンドウのタブ型メモ帳で開きます")
            self.detach_memo_button.setAutoDefault(False)
            self.detach_memo_button.setDefault(False)
            self.detach_memo_button.clicked.connect(
                lambda _checked=False: self._detach_memo())
            top_row.addWidget(self.detach_memo_button)
            layout.addLayout(top_row)
        layout.addWidget(self.splitter, 1)
        self.apply_memo_style()
        guard_wheel_focus(self)
        if close_on_escape:
            # フォーカスは本文等の子にあるので、子含みで効く
            # ショートカットにする（editor 自体の keyPressEvent
            # では子で消費されて届かない）
            from PySide6.QtGui import QKeySequence, QShortcut
            shortcut = QShortcut(QKeySequence("Escape"), self)
            shortcut.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut)
            # activated は QShortcut の実在シグナル
            shortcut.activated.connect(self._close)
            self._escape_shortcut = shortcut
        # Shift+Enter でそのまま書き込む（keyconf.ini の
        # post_submit。本文欄の Enter は改行、IME変換中は無効）
        from .postshortcut import PostShortcut, resolve_post_key
        self._post_shortcut = PostShortcut(
            self, self._direct_post,
            key=resolve_post_key(window),
            ime_widgets=(self.subject_edit, self.message_edit,
                         self.name_edit.lineEdit(),
                         self.mail_edit.lineEdit()))
        self._apply_kind_visibility()
        self._refresh(select=0)

    def _detach_memo(self) -> None:
        if getattr(self, "_direct_posting", False):
            self._set_status(
                "送信中です（終わるまで切り離せません）")
            return
        # 入力は自動保存済みだが、切り離し先で古い本文を
        # 開かないよう現在分を確定してから渡す
        self._autosave()
        if self._on_detach_memo is not None:
            self._on_detach_memo(
                self._current if self.kind == "memo" else None)

    def _apply_kind_visibility(self) -> None:
        """種類ごとの欄の出し分け。

        メモ欄は宛先なし・投稿しない自由メモなので、名前・
        メール・sage・BE・投稿ボタンは出さない。本文と校正、
        一覧・新規・削除・閉じるだけにする。
        """
        memo = self.kind == "memo"
        self.subject_edit.setVisible(self.kind == "thread")
        for widget in (self.name_edit, self.mail_edit,
                       self.sage_check, self.be_check,
                       self.be_combo):
            widget.setVisible(not memo)
        self.direct_post_button.setVisible(not memo)
        self.post_button.setVisible(not memo)
        self.message_edit.setPlaceholderText(
            "メモ（自動保存）" if memo else "本文（自動保存）")

    # --- 見た目・状態 ---
    def _post_label(self) -> str:
        return ("書き込み画面でスレ立て" if self.kind == "thread"
                else "書き込み画面で開く")

    def _direct_post_label(self) -> str:
        return ("そのままスレ立て" if self.kind == "thread"
                else "そのまま書き込む")

    def list_width(self) -> int:
        sizes = self.splitter.sizes()
        return sanitize_memo_list_width(sizes[0] if sizes else 0)

    def apply_memo_style(self) -> None:
        """色・フォント設定（メモ欄・下書き）を当てる。

        設定保存のたびに呼べるよう、現在の設定から当て直す。
        """
        settings = getattr(self.window, "settings", None)
        if settings is None:
            return
        from .colors import apply_style_to_widget, area_style
        memo = area_style(settings.area_styles, "memo")
        apply_style_to_widget(self.message_edit, memo,
                              "QPlainTextEdit")
        apply_style_to_widget(
            self.list_widget, memo, "QListWidget",
            ("QListWidget::item",),
            theme=getattr(settings, "theme", "light"))
        # 設定保存でBEアカウントが増減したら欄へ反映する
        # （メモ欄を開いたまま設定を変えた場合。送信中は
        # 実際に書くアカウントとずれるので触らない）
        if getattr(self, "be_combo", None) is not None \
                and not getattr(self, "_direct_posting", False):
            self._refresh_be_accounts()
        # 設定保存で校正のオン/オフ・ルールが変わったら当て直す
        panel = getattr(self, "proofread_panel", None)
        if panel is not None:
            panel.refresh()

    def _refresh_identity_history(self) -> None:
        """名前・メール履歴の候補を最新へ差し替える。

        メモ欄は開きっぱなし／開き直しで使い続けるため、
        投稿で増えた履歴が候補に出ないままにならないようにする。
        入力中の値は変えず、自動保存も走らせない。
        """
        settings = getattr(self.window, "settings", None)
        for edit, items in (
                (self.name_edit, self._history_items(
                    getattr(getattr(self.window, "name_history",
                                    None), "items", []),
                    getattr(settings, "default_name", ""),
                    getattr(settings, "last_name", ""))),
                (self.mail_edit, self._history_items(
                    getattr(getattr(self.window, "mail_history",
                                    None), "items", []),
                    "sage", getattr(settings, "default_mail", ""),
                    getattr(settings, "last_mail", ""),
                    sage_canonical=True))):
            current = edit.currentText()
            edit.blockSignals(True)
            edit.clear()
            edit.addItems(items)
            edit.setCurrentText(current)
            edit.blockSignals(False)

    def _update_target_label(self) -> None:
        if self.kind == "memo":
            self.target_label.setText(
                "メモ欄（宛先なし・投稿しません）")
            return
        draft = self._current
        if draft is None:
            self.target_label.setText(
                "宛先: 入力を始めた時点で開いている"
                + ("板" if self.kind == "thread" else "板・スレ")
                + "で確定します")
            return
        # 板名だけでなくURLも出す（外部板宛てのはずが5ch宛てに
        # なっていても投稿前に気づけるように）
        self.target_label.setText(draft.target_label)

    # --- 種類切替・再表示 ---
    def set_kind(self, kind: str, *, focus: bool = False) -> None:
        """表示する下書きの種類を切り替える（メモ欄用）。"""
        if getattr(self, "_direct_posting", False):
            self._set_status(
                "送信中です（終わるまで切り替えられません）")
            return
        kind = sanitize_memo_kind(kind)
        if kind != self.kind:
            # 入力は自動保存済みだが、念のため現在分を確定してから
            self._autosave()
            self.kind = kind
            self._apply_kind_visibility()
            self.post_button.setText(self._post_label())
            self.direct_post_button.setText(
                self._direct_post_label())
            self.kind_combo.blockSignals(True)
            self.kind_combo.setCurrentIndex(MEMO_KINDS.index(kind))
            self.kind_combo.blockSignals(False)
            self._refresh(select=0)
        else:
            self.refresh_from_store()
        if focus:
            self.message_edit.setFocus()

    def _on_kind_combo_changed(self, _index: int) -> None:
        kind = self.kind_combo.currentData()
        if isinstance(kind, str):
            self.set_kind(kind)
            notify = getattr(self.window, "_on_memo_kind_changed",
                             None)
            if notify is not None:
                notify(self.kind)

    def refresh_from_store(self) -> None:
        """ストアの現在内容へ合わせ直す（開き直し・投稿後）。

        投稿で下書きが消えた／書き込み画面で編集された場合に、
        古い下書きを掴んだまま自動保存で復活させない。
        """
        self._refresh_identity_history()
        self._refresh_be_accounts(load=False)
        current = self._current
        drafts = self._drafts()
        if current is not None and current in drafts:
            self._refresh(select=drafts.index(current))
        else:
            self._current = None
            self._refresh(select=0)
        self.apply_memo_style()

    def _open_write_dialog_for(self, draft=None):
        """この下書き（省略時は表示中）を開いている書き込み画面。"""
        draft = self._current if draft is None else draft
        if draft is None:
            return None
        find = getattr(self.window, "_find_open_write_dialog", None)
        return find(draft=draft) if find is not None else None

    def _sync_write_dialog_lock(self) -> None:
        """書き込み画面で開いている下書きはメモ欄側で編集させない。

        非モーダル化で両方同時に触れると、閉じた順で本文が
        上書きし合い、削除・アンカー追加も画面側の古い本文で
        消える。編集中の下書きだけ欄を止め、理由を出す
        （一覧の切替と「書き込み画面で開く」は使える）。
        直接投稿中はそちらの無効化を優先する。
        """
        if getattr(self, "_direct_posting", False):
            return
        locked = self._open_write_dialog_for() is not None
        for widget in (self.subject_edit, self.name_edit,
                       self.mail_edit, self.sage_check,
                       self.message_edit, self.del_button,
                       self.direct_post_button,
                       self.proofread_panel):
            widget.setEnabled(not locked)
        if locked:
            self.be_check.setEnabled(False)
            self.be_combo.setEnabled(False)
            self._set_status(
                "この下書きは書き込み画面で開いています"
                "（編集・削除・直接投稿はそちらを閉じてから）")
        else:
            self._sync_be_controls()
            if self.status_label.text().startswith(
                    "この下書きは書き込み画面で開いています"):
                self._set_status("")

    def focus_message(self) -> None:
        self.message_edit.setFocus()

    def _anchor_status(self, base: str,
                       save_error: OSError | None = None) -> None:
        """アンカー追加の結果を表示する（保存失敗を隠さない）。

        自動保存・追加保存に失敗した直後に「追加しました」
        だけ出すと、再起動でアンカーが消えることに気づけない。
        失敗理由が既に出ていればそれも残す。
        """
        existing = self.status_label.text()
        if save_error is not None:
            existing = f"下書きを保存できませんでした: {save_error}"
        elif getattr(self, "_last_autosave_ok", True):
            # 直近の自動保存が成功しているなら、残っている
            # 失敗表示は古いものなので引き継がない
            existing = ""
        if existing.startswith("下書きを保存できませんでした"):
            self._set_status(
                f"{base}。ただし{existing}"
                "（次の入力で再保存を試みます）")
        else:
            self._set_status(base)

    def open_reply_anchor(self, thread, number: int) -> bool:
        """>>N へのレス下書きを開き、アンカーを入れる。

        宛先は右クリックしたスレで確定する（分割・分離で
        表示中と違うスレを右クリックしても、そのスレ宛てに
        なる）。同じスレ宛ての既存下書きがあれば上書きせず
        アンカーを足し、無ければ新規下書きを作る。別宛先の
        下書きへは混ぜない。
        """
        if getattr(self, "_direct_posting", False):
            self._anchor_status(
                "送信中です（終わるまでアンカーを追加できません）")
            return False
        from .anchorreply import (anchor_line, draft_matches_thread,
                                  find_reply_draft, insert_anchor_at,
                                  prepend_anchor, python_to_utf16_index,
                                  text_replacement,
                                  utf16_to_python_index)
        if self.kind != "reply":
            self.set_kind("reply")
        # 同じ宛先の書き込み画面が開いていれば、アンカーは
        # 下書きでなく画面側の本文へ足す（下書きへ足すと
        # 画面を閉じた時点で古い本文に上書きされて消える）
        find = getattr(self.window, "_find_open_write_dialog", None)
        if find is not None:
            from .postguard import thread_key
            open_dialog = find(dest=thread_key(
                thread.board_url, thread.dat_name))
            if open_dialog is not None:
                raise_dialog = getattr(
                    self.window, "_raise_write_dialog", None)
                if raise_dialog is not None:
                    raise_dialog(open_dialog,
                                 anchor_number=number)
                self._anchor_status(
                    "同じ宛先の書き込み画面が開いています"
                    "（アンカーはそちらへ入れました）")
                return True
        # 編集中の下書き自体が宛先一致ならそちらへ入れる。
        # 同じ宛先の新しい下書きが別にあると、編集中の文脈を
        # 離れてそちらへ切り替わってしまうため
        draft = self._current
        if draft is None or not draft_matches_thread(
                draft, thread.board_url, thread.dat_name):
            draft = find_reply_draft(
                self.store.of_kind("reply"),
                thread.board_url, thread.dat_name)
        if draft is None:
            from .drafts import Draft
            draft = Draft(
                kind="reply",
                message=anchor_line(number) + "\n",
                board_url=thread.board_url,
                board_name=self._board_name_for(thread.board_url),
                dat_name=thread.dat_name,
                thread_title=thread.title)
            save_error = None
            try:
                self.store.add(draft)
            except OSError as exc:
                save_error = exc
            drafts = self._drafts()
            self._refresh(
                select=drafts.index(draft) if draft in drafts else 0)
            self._move_cursor_after_anchor(number)
            self._anchor_status(
                f"{anchor_line(number)} へのレス下書きです"
                "（宛先表示を確認してください）",
                save_error=save_error)
            self.message_edit.setFocus()
            return True
        if self._current is draft:
            # 開いている下書きにはカーソル位置へ入れる
            # （本文は自動保存で下書きへ反映される）。
            # QTextCursor の位置は UTF-16 単位なので、絵文字等が
            # 前にあると Python 文字列基準とずれる。変換してから
            # 挿入し、戻すときも変換する。選択範囲がある場合は
            # 選択の先頭へ入れ、選択自体は残す
            text = self.message_edit.toPlainText()
            cursor = self.message_edit.textCursor()
            has_selection = cursor.hasSelection()
            sel_start = utf16_to_python_index(
                text, cursor.selectionStart())
            sel_end = utf16_to_python_index(
                text, cursor.selectionEnd())
            insert_at = sel_start if has_selection else \
                utf16_to_python_index(text, cursor.position())
            new_text, pos, inserted, insert_pos = insert_anchor_at(
                text, number, insert_at)
            if inserted:
                # setPlainText は undo 履歴と選択を消すので、
                # 差分だけをカーソル操作で当てる（undo 可能に）
                start, end, replacement = text_replacement(
                    text, new_text)
                from PySide6.QtGui import QTextCursor
                edit_cursor = self.message_edit.textCursor()
                edit_cursor.setPosition(
                    python_to_utf16_index(text, start))
                edit_cursor.setPosition(
                    python_to_utf16_index(text, end),
                    QTextCursor.MoveMode.KeepAnchor)
                edit_cursor.insertText(replacement)
                cursor = self.message_edit.textCursor()
                if has_selection:
                    delta = len(new_text) - len(text)
                    if insert_pos <= sel_start:
                        sel_start += delta
                        sel_end += delta
                    elif insert_pos < sel_end:
                        sel_end += delta
                    cursor.setPosition(python_to_utf16_index(
                        new_text, sel_start))
                    cursor.setPosition(
                        python_to_utf16_index(new_text, sel_end),
                        QTextCursor.MoveMode.KeepAnchor)
                else:
                    cursor.setPosition(
                        python_to_utf16_index(new_text, pos))
                self.message_edit.setTextCursor(cursor)
            self._anchor_status(
                f"{anchor_line(number)} を追加しました"
                if inserted else
                f"{anchor_line(number)} は既に入っています")
            self.message_edit.setFocus()
            return True
        # 別の下書きを開いている場合は、宛先一致の下書きへ
        # 先頭に足してから切り替える（既存本文は残す）
        new_text, inserted = prepend_anchor(draft.message, number)
        save_error = None
        if inserted:
            draft.message = new_text
            try:
                self.store.update(draft)
            except OSError as exc:
                save_error = exc
        drafts = self._drafts()
        self._refresh(
            select=drafts.index(draft) if draft in drafts else 0)
        self._move_cursor_after_anchor(number)
        self._anchor_status(
            f"{anchor_line(number)} を追加しました"
            if inserted
            else f"{anchor_line(number)} は既に入っています",
            save_error=save_error)
        self.message_edit.setFocus()
        return True

    def _move_cursor_after_anchor(self, number: int) -> None:
        """カーソルを >>N の行の直後へ置く（すぐ続きを書ける）。"""
        from .anchorreply import (find_anchor_line_end,
                                  python_to_utf16_index)
        text = self.message_edit.toPlainText()
        pos = find_anchor_line_end(text, number)
        if pos is None:
            pos = len(text)
        cursor = self.message_edit.textCursor()
        # QTextCursor は UTF-16 単位。絵文字が前にあると
        # Python 基準のままではカーソルが前へずれる
        cursor.setPosition(python_to_utf16_index(text, pos))
        self.message_edit.setTextCursor(cursor)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # setSizes は表示前の幅に比例配分されてしまうため、
        # 実際の幅が決まってから一覧幅を当て直す（初回だけ。
        # 以後はユーザーがドラッグした幅をそのまま保つ）
        pending = getattr(self, "_pending_list_width", None)
        total = self.splitter.width()
        if pending is not None and total > pending + 200:
            self._pending_list_width = None
            self.splitter.setSizes([pending, total - pending])

    def keyPressEvent(self, event) -> None:
        # メモ欄では Esc で閉じる（内容は自動保存済み）。
        # コンボのドロップダウン表示中などは Qt 側が先に処理する
        if self._close_on_escape \
                and event.key() == Qt.Key.Key_Escape:
            self._close()
            event.accept()
            return
        super().keyPressEvent(event)

    # --- BE（書き込み画面と同等のチェック＋アカウント選択） ---
    def _be_board_url(self) -> str:
        draft = self._current
        if draft is not None and draft.board_url:
            return draft.board_url
        # 下書き0件の画面では、入力開始時点で確定する宛先で
        # 判定する（外部板を見ているのにBEが有効に見えない）
        return self._new_draft_target().get("board_url", "")

    def _refresh_be_accounts(self, *, load: bool = True) -> None:
        """アカウント一覧を読み直し、現在の下書きへ合わせる。

        設定・BEIDList.txt の変更を、メモ欄を開き直さなくても
        拾えるようにする。選択中の意図（下書きの be_mail）は
        消さず、見つからなくなったら未選択＋理由にする。
        """
        from .befield import load_be_accounts
        settings = getattr(self.window, "settings", None)
        accounts = load_be_accounts(self.window, settings) \
            if settings is not None else []
        changed = [(a.mail, a.password) for a in accounts] != \
            [(a.mail, a.password) for a in self.be_accounts]
        self.be_accounts = accounts
        if changed:
            self._syncing_be = True
            try:
                self.be_combo.clear()
                # 表示はメアドだけ（パスワードは出さない）
                self.be_combo.addItems(
                    [a.label for a in self.be_accounts])
            finally:
                self._syncing_be = False
        if load:
            self._load_be(self._current)

    def _load_be(self, draft) -> None:
        """下書きのBE意図を欄へ出す（自動保存は走らせない）。"""
        from .be import be_applies_to_board
        from .befield import be_selection_index
        if not self.be_accounts:
            self._refresh_be_accounts(load=False)
        settings = getattr(self.window, "settings", None)
        index, missing = be_selection_index(
            self.be_accounts, draft, settings)
        self._be_missing = missing
        board_url = draft.board_url if draft is not None \
            and draft.board_url else self._be_board_url()
        applies = be_applies_to_board(board_url) \
            if board_url else True
        self._be_applies = applies
        if draft is not None and draft.be_on is not None:
            checked = bool(draft.be_on)
        else:
            # 未指定は書き込み画面の既定（アカウントがあり
            # 5ch板ならオン）に合わせる
            checked = bool(self.be_accounts) and applies
        self._syncing_be = True
        try:
            self.be_check.setChecked(checked)
            self.be_combo.setCurrentIndex(index)
        finally:
            self._syncing_be = False
        self._sync_be_controls()

    def _sync_be_controls(self) -> None:
        """BE欄の有効／無効と理由ツールチップを合わせる。"""
        from .be import be_applies_to_board
        board_url = self._be_board_url()
        applies = be_applies_to_board(board_url) \
            if board_url else True
        self._be_applies = applies
        usable = bool(self.be_accounts) and applies \
            and self.kind != "memo"
        self._be_usable = usable
        posting = getattr(self, "_direct_posting", False)
        locked = self._open_write_dialog_for() is not None
        self.be_check.setEnabled(
            usable and not posting and not locked)
        self.be_combo.setEnabled(
            usable and not posting and not locked)
        if not self.be_accounts:
            self.be_combo.setPlaceholderText("BEアカウントなし")
            reason = ("BEアカウントがありません"
                      "（configフォルダの BEIDList.txt に "
                      "メアド:パスワード を1行ずつ、"
                      "または設定のBEメール）")
            self.be_check.setToolTip(reason)
            self.be_combo.setToolTip(reason)
        elif not applies:
            self.be_combo.setPlaceholderText("")
            reason = ("BEは5ch.ioの板にだけ使えます"
                      f"（この板: {board_url}）")
            self.be_check.setToolTip(reason)
            self.be_combo.setToolTip(reason)
        elif self._be_missing \
                and self.be_combo.currentIndex() < 0:
            self.be_combo.setPlaceholderText(
                "選んだBEアカウントがありません")
            reason = ("下書きで選んだBEアカウントが見つかりません"
                      "（別アカウントを選ぶか、BEを外してください。"
                      "このままではBEなしで投稿されません）")
            self.be_check.setToolTip(reason)
            self.be_combo.setToolTip(reason)
        else:
            self.be_combo.setPlaceholderText("")
            index = self.be_combo.currentIndex()
            account = self.be_accounts[index] \
                if 0 <= index < len(self.be_accounts) else None
            if account is not None and not account.password:
                reason = ("BEパスワードが空です"
                          "（設定→書く→アカウント で入力するか "
                          "BEIDList.txt を確認してください。"
                          "このままでは投稿されません）")
                self.be_check.setToolTip(reason)
                self.be_combo.setToolTip(reason)
            elif len(self.be_accounts) > 1:
                self.be_check.setToolTip("")
                self.be_combo.setToolTip(
                    "ホイールでBEアカウントを切り替えられます"
                    "（BEIDList.txt の順、下向きで次・上向きで前）")
            else:
                self.be_check.setToolTip("")
                self.be_combo.setToolTip(
                    "BEアカウントは1件だけです")

    def _sync_be_to_draft(self) -> None:
        """欄のBE意図を現在の下書きへ写す。

        アカウントが無い／外部板で欄が無効なときは、下書きに
        保存された意図を上書きしない（本文を打っただけで
        BE付き下書きがBEなしへ化けないように）。選んだ
        アカウントが見つからず未選択のときも be_mail は残す。
        """
        draft = self._current
        if draft is None or self.kind == "memo" \
                or not getattr(self, "_be_usable", False):
            return
        draft.be_on = self.be_check.isChecked()
        index = self.be_combo.currentIndex()
        if 0 <= index < len(self.be_accounts):
            from .bewheel import occurrence_of
            draft.be_mail = self.be_accounts[index].mail
            draft.be_occurrence = occurrence_of(
                [a.mail for a in self.be_accounts], index)
            self._be_missing = False

    def _on_be_toggled(self, on: bool) -> None:
        if self._syncing_be:
            return
        # 自分で付け直した意図として、自動チェックアウト済み
        # でも直接投稿を止めない（書き込み画面で触った場合と
        # 同じ扱い）。外したときも意図として保存する
        self._be_intent_pending = True
        try:
            self._autosave()
        finally:
            self._be_intent_pending = False
        if self._current is not None:
            self._current.be_affirmed = True
        self._sync_be_controls()

    def _on_be_index_changed(self, index: int) -> None:
        if self._syncing_be or index < 0:
            return
        from .befield import remember_be_selection
        remember_be_selection(
            self.window, self.be_accounts, index,
            on_error=self._set_status)
        self._be_intent_pending = True
        try:
            self._autosave()
        finally:
            self._be_intent_pending = False
        if self._current is not None:
            self._current.be_affirmed = True
        self._sync_be_controls()

    # --- 下書き操作（従来の DraftDialog と同じ挙動） ---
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
        self._autosave(identity="mail")

    def _on_mail_text_changed(self, text: str) -> None:
        if self._syncing_sage:
            return
        # sage 手入力の途中（s/sa/sag）で上書きしない
        # （外したときに sag へ戻ってしまうため）
        if not self._is_sage(text) \
                and not self._is_sage_typing_prefix(text):
            self._mail_before_sage = text
        self._syncing_sage = True
        try:
            self.sage_check.setChecked(self._is_sage(text))
        finally:
            self._syncing_sage = False

    def _drafts(self):
        return self.store.of_kind(self.kind)

    def _refresh(self, select: int = -1) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for draft in self._drafts():
            self.list_widget.addItem(draft.label)
        self.list_widget.blockSignals(False)
        if self._drafts():
            row = select if 0 <= select < len(self._drafts()) else 0
            self.list_widget.setCurrentRow(row)
            self._load(self._drafts()[row])
        else:
            self._current = None
            for edit in (self.subject_edit, self.message_edit):
                edit.blockSignals(True)
                edit.clear()
                edit.blockSignals(False)
            for edit in (self.name_edit, self.mail_edit):
                edit.blockSignals(True)
                edit.setCurrentText("")
                edit.blockSignals(False)
            self.sage_check.blockSignals(True)
            self.sage_check.setChecked(False)
            self.sage_check.blockSignals(False)
            # 前の下書きのメールが sage 解除で戻ってこないように
            self._mail_before_sage = ""
            self._load_be(None)
            self._update_target_label()
            self._refresh_proofread()
            self._sync_write_dialog_lock()

    def _load(self, draft) -> None:
        # 同じ下書きの再表示（メモ欄を開き直す・右クリックで
        # アンカーを足す前段の refresh 等）では、内容が同じ
        # 欄へ setPlainText し直さない。し直すとカーソル位置・
        # 選択範囲・undo 履歴が消え、「カーソル位置へアンカー
        # 挿入」が先頭挿入になってしまう。別下書きへの切替では
        # 従来どおり入れ替える（undo で前の下書きへ戻らない）
        same = draft is self._current
        self._current = draft
        if not (same and self.subject_edit.text() == draft.subject):
            self.subject_edit.blockSignals(True)
            self.subject_edit.setText(draft.subject)
            self.subject_edit.blockSignals(False)
        for edit, value in ((self.name_edit, draft.name),
                            (self.mail_edit, draft.mail)):
            if same and edit.currentText() == value:
                continue
            edit.blockSignals(True)
            edit.setCurrentText(value)
            edit.blockSignals(False)
        if not same:
            # 同じ下書きの再表示で sage 前のメールを忘れると、
            # 開き直した後に sage を外しても戻らなくなる
            self._mail_before_sage = "" if self._is_sage(draft.mail) \
                else draft.mail
        self.sage_check.blockSignals(True)
        self.sage_check.setChecked(self._is_sage(draft.mail))
        self.sage_check.blockSignals(False)
        self._load_be(draft)
        if not (same and self.message_edit.toPlainText()
                == draft.message):
            self.message_edit.blockSignals(True)
            self.message_edit.setPlainText(draft.message)
            self.message_edit.blockSignals(False)
        self._update_target_label()
        self._refresh_proofread()
        self._sync_write_dialog_lock()

    def _refresh_proofread(self) -> None:
        """本文の入れ替えに校正パネルを追従させる。

        _load／_refresh は自動保存を走らせないよう
        blockSignals で本文を替えるため、パネルの
        textChanged が発火せず、前の下書きの指摘件数・
        ハイライトが残ってしまう。明示的に当て直す。
        """
        panel = getattr(self, "proofread_panel", None)
        if panel is not None:
            panel.refresh()

    def _on_select(self, row: int) -> None:
        drafts = self._drafts()
        if 0 <= row < len(drafts):
            self._load(drafts[row])

    def _new_draft_target(self) -> dict:
        """新規下書きへ固定する宛先（板・スレ）。

        表示中スレがあれば、そのスレの板を宛先にする。
        外部板のスレをURL・お気に入り・リンクから開いた場合、
        現在の板（板タブ）は前に開いていた5chの板のままな
        ことがあり、現在の板を優先すると外部板を見ながら
        作った下書きが5ch宛てになってしまうため。
        スレ立て下書きも、表示中スレの板へ立てる。
        表示中がログ検索結果（local://）のときだけ、dat を
        固定せず現在の板を使う（混ざった宛先への誤投稿防止）。
        """
        if self.kind == "memo":
            # ただのメモ欄は宛先を持たない（表示中スレへ
            # 勝手に紐付けない）
            return {"board_url": "", "board_name": "",
                    "dat_name": "", "thread_title": ""}
        board = getattr(self.window, "current_board", None)
        thread = getattr(self.window, "current_thread", None)
        # 2ペインでスレ一覧側を表示中など、スレビューが隠れて
        # いる場合は current_thread が「見ていないスレ」になる。
        # その板・スレを宛先に固定すると、一覧で見ている板とは
        # 別の板宛て下書きができてしまうので、表示中のときだけ使う
        visible_fn = getattr(
            self.window, "_visible_threads_for_post_guard", None)
        if thread is not None and callable(visible_fn):
            from .postguard import thread_key
            key = thread_key(thread.board_url, thread.dat_name)
            if all(thread_key(t.board_url, t.dat_name) != key
                   for t in visible_fn()):
                thread = None
        if thread is not None and thread.board_url \
                and not thread.board_url.startswith("local://"):
            board_url = thread.board_url
            board_name = self._board_name_for(board_url)
            if not board_name and board is not None:
                from .postguard import normalize_board_url
                if normalize_board_url(board.url) \
                        == normalize_board_url(board_url):
                    board_name = board.name
            return {
                "board_url": board_url,
                "board_name": board_name,
                "dat_name": thread.dat_name
                if self.kind == "reply" else "",
                "thread_title": thread.title
                if self.kind == "reply" else "",
            }
        if board is not None and getattr(
                board, "category", "") == "過去ログ":
            # 過去ログタブの仮想URLを下書き宛先にしない
            from .pastlog import real_board_url
            return {
                "board_url": real_board_url(board.url),
                "board_name": board.name.removesuffix(
                    "（過去ログ）"),
                "dat_name": "",
                "thread_title": "",
            }
        return {
            "board_url": board.url if board else "",
            "board_name": board.name if board else "",
            "dat_name": "",
            "thread_title": "",
        }

    def _board_name_for(self, board_url: str) -> str:
        """板URLから既知の板名を引く（無ければ空。URL表示で足りる）。"""
        from .postguard import normalize_board_url
        target = normalize_board_url(board_url)
        candidates = []
        registry = getattr(self.window, "board_registry", None)
        if isinstance(registry, dict):
            candidates.extend(registry.values())
        candidates.extend(
            getattr(self.window, "open_boards", None) or [])
        external = getattr(self.window, "external_boards", None)
        candidates.extend(getattr(external, "boards", None) or [])
        for board in candidates:
            if board is not None and getattr(board, "name", "") \
                    and normalize_board_url(
                        getattr(board, "url", "")) == target:
                return board.name
        return ""

    def _store_failed(self, exc: OSError) -> None:
        # 自動保存は入力のたびに走る。保存失敗で例外を
        # 投げ続けず、理由を出してメモリ上の下書きは保持する
        # （次の入力で再保存を試みる）
        self._set_status(
            f"下書きを保存できませんでした: {exc}")

    def _autosave(self, identity: str | None = None) -> bool:
        """自動保存する。ファイルへ書けたら True。

        呼び出し側が完了表示で保存失敗を隠さないよう、
        成否を _last_autosave_ok にも残す。
        """
        if self._open_write_dialog_for() is not None:
            # 書き込み画面で開いている下書きをメモ欄の自動保存で
            # 上書きしない（欄は無効化済みだが校正等の
            # プログラム編集経路への保険）
            self._last_autosave_ok = False
            self._set_status(
                "この下書きは書き込み画面で開いています"
                "（編集はそちらでしてください）")
            return False
        if self._current is None:
            # 下書き0件の画面で直接打ち始めても消えないよう新規作成する
            # （名前・メール・sageだけ先に入れた場合も消さない）
            if not (self.subject_edit.text().strip()
                    or self.message_edit.toPlainText().strip()
                    or self.name_edit.currentText().strip()
                    or self.mail_edit.currentText().strip()
                    or getattr(self, "_be_intent_pending", False)):
                self._last_autosave_ok = True
                return True
            from .drafts import Draft
            self._current = Draft(
                kind=self.kind, **self._new_draft_target())
            try:
                self.store.add(self._current)
            except OSError as exc:
                # 後段の update（全件保存）で書ければ回復する
                self._store_failed(exc)
            self.list_widget.blockSignals(True)
            self.list_widget.clear()
            for draft in self._drafts():
                self.list_widget.addItem(draft.label)
            self.list_widget.setCurrentRow(
                self._drafts().index(self._current))
            self.list_widget.blockSignals(False)
            self._update_target_label()
            # 宛先が確定したのでBE欄の有効／無効を合わせ直す
            # （外部板宛てなら無効＋理由。意図自体は保持する）
            self._sync_be_controls()
        from .write_identity import normalize_mail, normalize_name
        self._current.subject = self.subject_edit.text()
        self._current.name = normalize_name(
            self.name_edit.currentText())
        self._current.mail = normalize_mail(
            self.mail_edit.currentText())
        # 欄に見えている名前・メール（空欄含む）を両方とも
        # 指定済みにする。本文・件名だけを編集した自動保存でも
        # 空欄が「未指定」に戻って前回値等で埋まらないように
        # （identity は呼び出し側の区別用に残す）
        self._current.name_set = True
        self._current.mail_set = True
        self._current.message = self.message_edit.toPlainText()
        self._sync_be_to_draft()
        try:
            self.store.update(self._current)
        except OSError as exc:
            self._store_failed(exc)
            self._last_autosave_ok = False
        else:
            self._last_autosave_ok = True
        row = self.list_widget.currentRow()
        if row >= 0 and self.list_widget.item(row) is not None:
            self.list_widget.item(row).setText(self._current.label)
        return self._last_autosave_ok

    def _new(self) -> None:
        from .drafts import Draft
        draft = Draft(kind=self.kind, **self._new_draft_target())
        try:
            self.store.add(draft)
        except OSError as exc:
            self._store_failed(exc)
        self._refresh(select=0)
        self.message_edit.setFocus()

    def _delete(self) -> None:
        if self._open_write_dialog_for() is not None:
            # 開いている画面を閉じると下書きへ書き戻されるため、
            # ここで消すと「保存しました」表示のまま本文が
            # 失われる。画面を前面に出して止める
            dialog = self._open_write_dialog_for()
            raise_dialog = getattr(
                self.window, "_raise_write_dialog", None)
            if raise_dialog is not None:
                raise_dialog(dialog)
            self._set_status(
                "この下書きは書き込み画面で開いています"
                "（削除はそちらを閉じてから）")
            return
        if self._current is not None:
            try:
                self.store.remove(self._current)
            except OSError as exc:
                # 保存できなくても画面上は消す（再起動で
                # 復活する可能性は理由表示で伝える）
                self._store_failed(exc)
            self._current = None
            self._refresh(select=0)

    def _copy_status(self) -> None:
        text = self.status_label.text()
        if not text:
            return
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(text)

    def _set_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.copy_status_button.setEnabled(bool(message))

    def set_direct_posting(self, posting: bool,
                           message: str = "") -> None:
        """直接投稿中は二重投稿・削除・切替を止める。"""
        self._direct_posting = posting
        # 送信中に本文を直すと成功時の下書き削除で編集が消える
        # ので、編集欄も含めて止める
        for widget in (self.direct_post_button, self.post_button,
                       self.del_button, self.new_button,
                       self.kind_combo, self.list_widget,
                       self.subject_edit, self.name_edit,
                       self.mail_edit, self.sage_check,
                       self.be_check, self.be_combo,
                       self.message_edit,
                       # 校正の修正ボタンも本文を変える経路。
                       # 無効化した本文欄でもプログラム編集は
                       # 通るので、パネルごと止める
                       self.proofread_panel):
            widget.setEnabled(not posting)
        if message:
            # 結果文面を先に出す（後段の同期で落ちても
            # コピー可能な結果が残る）
            self._set_status(message)
        if not posting:
            # BE欄はアカウント無し／外部板では無効のままへ戻す
            # （一律に有効化すると無言BEなし投稿の入口になる）
            self._sync_be_controls()
            self._sync_write_dialog_lock()

    def _direct_post(self) -> None:
        if self.kind == "memo":
            self._set_status(
                "メモ欄は投稿しません"
                "（レス／スレ立て下書きへ切り替えてください）")
            return
        if self._direct_posting:
            return
        if self._open_write_dialog_for() is not None:
            dialog = self._open_write_dialog_for()
            raise_dialog = getattr(
                self.window, "_raise_write_dialog", None)
            if raise_dialog is not None:
                raise_dialog(dialog)
            self._set_status(
                "この下書きは書き込み画面で開いています"
                "（そちらで書き込んでください）")
            return
        shortcut = getattr(self, "_post_shortcut", None)
        if shortcut is not None and shortcut.composing:
            # Shift+Enter は PostShortcut 側で弾くが、ボタンや
            # ジェスチャ（post_submit）経由だと未確定文字列が
            # 本文に入らないまま投稿されかねない
            self._set_status(
                "IME変換中です（確定してから書き込んでください）")
            return
        if self._current is None:
            self._set_status(
                "下書きがありません"
                "（本文を入力すると自動保存されます）")
            self.message_edit.setFocus()
            return
        if not self.message_edit.toPlainText().strip():
            self._set_status("本文が空です")
            self.message_edit.setFocus()
            return
        self._autosave()
        draft = self._current
        self.set_direct_posting(True, "送信中…")

        done_once = []

        def on_done(ok: bool, message: str) -> None:
            if done_once:
                return
            done_once.append(True)
            try:
                self.set_direct_posting(False, message)
                # 成功時は下書き削除・一覧更新を投稿側
                # （window）が済ませる。失敗時も、確認画面で
                # 変えたBE指定等が下書きへ書き戻されていたら
                # 欄へ合わせ直す（古い欄のまま次の自動保存で
                # 上書きしない）
                self.refresh_from_store()
            except Exception:  # noqa: BLE001
                # 一覧更新で落ちても送信中は解けていて、
                # 結果文面は下で必ず出し直す
                self._direct_posting = False
            finally:
                self._set_status(message)

        try:
            if self._on_direct_post is not None:
                self._on_direct_post(draft, on_done)
            else:
                self.window.post_draft_direct(draft, on_done)
        except Exception as exc:  # noqa: BLE001
            # 同期的に落ちても編集欄を無効のまま残さない
            if self._direct_posting:
                on_done(False, f"エラー: {exc}"
                        "（下書きは保持しています）")

    def _post(self) -> None:
        if self.kind == "memo":
            self._set_status(
                "メモ欄は投稿しません"
                "（レス／スレ立て下書きへ切り替えてください）")
            return
        if self._direct_posting:
            return
        if self._current is None:
            # 無言の無反応にしない
            status = getattr(self.window, "statusBar", None)
            if callable(status):
                status().showMessage(
                    "下書きがありません"
                    "（本文を入力すると自動保存されます）")
            self.message_edit.setFocus()
            return
        self._autosave()
        if self._on_post is not None:
            self._on_post(self._current)
        else:
            self.window.open_draft(self._current)
            self.refresh_from_store()

    def _close(self) -> None:
        if self._on_close is not None:
            self._on_close()
