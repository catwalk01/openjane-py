"""簡易校正のUI部品 — 書き込み欄／下書き／メモ欄で共通。

本文欄の下に「校正」ボタンと指摘一覧パネルを付ける。
入力のたび（少し待って）自動で校正し、指摘箇所を
ハイライトする。指摘をクリックすると該当箇所を選択し、
修正できるものは行の「修正」ボタンでワンクリック修正
できる。警告のみで投稿はブロックしない。
ルール本体は proofread.py（Qtなし）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .proofread import (LONG_SENTENCE_LIMIT, RULE_LABELS, lint,
                        sanitize_long_sentence_limit)


class ProofreadPanel(QWidget):
    """本文欄に付ける校正ボタン＋指摘一覧。

    settings_getter(): 現在の Settings を返す callable
    （設定保存でオン/オフやルールが変わっても追従する）。
    """

    def __init__(self, parent, edit: QPlainTextEdit,
                 settings_getter, on_disable=None):
        super().__init__(parent)
        self._edit = edit
        self._settings_getter = settings_getter
        # 「オフにする」の入口。設定の保存・他パネルへの反映は
        # 呼び出し側（MainWindow）が行う。無ければボタン自体出さない
        self._on_disable = on_disable
        self._issues = []
        self._applying_fix = False

        self.toggle_button = QPushButton("校正", self)
        self.toggle_button.setAutoDefault(False)
        self.toggle_button.setDefault(False)
        self.toggle_button.setToolTip(
            "簡易校正の指摘一覧を開閉します"
            "（警告のみで、投稿は止めません）")
        self.toggle_button.clicked.connect(self._toggle_panel)
        self.fix_all_button = QPushButton("すべて修正", self)
        self.fix_all_button.setAutoDefault(False)
        self.fix_all_button.setDefault(False)
        self.fix_all_button.setToolTip(
            "自動修正できる指摘をまとめて直します")
        self.fix_all_button.clicked.connect(self._fix_all)
        self.fix_all_button.setVisible(False)
        self.summary_label = QLabel("", self)
        self.disable_button = QPushButton("オフにする", self)
        self.disable_button.setAutoDefault(False)
        self.disable_button.setDefault(False)
        self.disable_button.setToolTip(
            "校正機能をオフにします（校正欄とハイライトが消えます）。"
            "戻すときは設定→基本→校正か、"
            "スレメニューの「簡易校正」から")
        # clicked(bool) をそのまま渡さない
        self.disable_button.clicked.connect(
            lambda _checked=False: self._disable())
        self.disable_button.setVisible(on_disable is not None)

        self.list_widget = QListWidget(self)
        self.list_widget.setMaximumHeight(140)
        # currentRowChanged / itemClicked は QListWidget の
        # 実在シグナル（PySide6 スタブで確認済み）
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        # キーボードのEnterでも該当箇所へ飛べるように
        self.list_widget.itemActivated.connect(
            self._on_item_clicked)
        self.list_widget.setVisible(False)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.toggle_button)
        row.addWidget(self.fix_all_button)
        row.addWidget(self.summary_label, 1)
        row.addWidget(self.disable_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(row)
        layout.addWidget(self.list_widget)

        # 入力のたびに即校正すると重い／ちらつくので少し待つ
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(600)
        self._timer.timeout.connect(self.refresh)
        edit.textChanged.connect(self._schedule)
        self.refresh()

    # --- 設定 ---
    def _enabled(self) -> bool:
        settings = self._settings_getter()
        return getattr(settings, "proofread_enabled", True) \
            is not False

    def _rules(self):
        settings = self._settings_getter()
        return getattr(settings, "proofread_rules", None)

    def _long_sentence_limit(self) -> int:
        settings = self._settings_getter()
        return sanitize_long_sentence_limit(getattr(
            settings, "proofread_long_sentence_limit",
            LONG_SENTENCE_LIMIT))

    def _lint(self, text):
        return lint(text, self._rules(),
                    self._long_sentence_limit())

    # --- 校正・表示 ---
    def _schedule(self) -> None:
        if self._applying_fix:
            return
        self._timer.start()

    def _disable(self) -> None:
        if self._on_disable is not None:
            self._on_disable()

    def refresh(self) -> None:
        """現在の本文を校正し直してボタン・一覧・ハイライト更新。"""
        if not self._enabled():
            # オフ: 欄・一覧・ハイライトを確実に消し、予約済みの
            # 自動校正も止める（後から復活しない）
            self._timer.stop()
            self._issues = []
            self.list_widget.setVisible(False)
            self.fix_all_button.setVisible(False)
            self.summary_label.setText("")
            # 「オフにする」ボタンや一覧にフォーカスがあるまま
            # 欄を消すと、フォーカスが行き先不明になって
            # そのまま打ち始められない（次のボタンへ移って
            # Space／Enter が誤爆する恐れもある）。欄内に
            # あった場合だけ本文欄へ戻す（設定保存等で
            # 別の場所を見ていたときは奪わない）
            from PySide6.QtWidgets import QApplication
            focus = QApplication.focusWidget()
            focus_in_panel = focus is not None and (
                focus is self or self.isAncestorOf(focus))
            self.setVisible(False)
            self._edit.setExtraSelections([])
            if focus_in_panel:
                self._edit.setFocus()
            return
        self.setVisible(True)
        text = self._edit.toPlainText()
        self._issues = self._lint(text)
        count = len(self._issues)
        self.toggle_button.setText(
            f"校正（{count}件）" if count else "校正（指摘なし）")
        fixable = sum(1 for issue in self._issues if issue.fixable)
        self.fix_all_button.setVisible(
            fixable > 0 and self.list_widget.isVisible())
        self.summary_label.setText(
            f"自動修正できる指摘 {fixable}件" if fixable else "")
        # 一覧が閉じている間は行ウィジェットを作らない
        # （指摘が多い本文で入力のたびに重くなる）。
        # 開くときは _toggle_panel が refresh し直す
        if self.list_widget.isVisible():
            self._rebuild_list()
        self._highlight(text)

    def _rebuild_list(self) -> None:
        self.list_widget.clear()
        for issue in self._issues:
            label = RULE_LABELS.get(issue.rule, issue.rule)
            item = QListWidgetItem(
                f"[{label}] {issue.message}", self.list_widget)
            item.setData(Qt.ItemDataRole.UserRole, issue)
            if issue.fixable:
                row = QWidget(self.list_widget)
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(4, 0, 4, 0)
                text_label = QLabel(
                    f"[{label}] {issue.message}", row)
                fix_button = QPushButton("修正", row)
                fix_button.setAutoDefault(False)
                fix_button.setDefault(False)
                fix_button.clicked.connect(
                    lambda _checked=False, target=issue:
                    self._apply_issue_fix(target))
                row_layout.addWidget(text_label, 1)
                row_layout.addWidget(fix_button)
                item.setSizeHint(row.sizeHint())
                self.list_widget.setItemWidget(item, row)

    def _highlight(self, text: str) -> None:
        from .anchorreply import python_to_utf16_index
        selections = []
        fmt = QTextCharFormat()
        fmt.setUnderlineStyle(
            QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        fmt.setUnderlineColor(QColor("#d32f2f"))
        fmt.setBackground(QColor(255, 193, 7, 60))
        for issue in self._issues:
            if issue.end <= issue.start:
                continue
            cursor = QTextCursor(self._edit.document())
            # QTextCursor は UTF-16 単位（絵文字でずれる）
            cursor.setPosition(
                python_to_utf16_index(text, issue.start))
            cursor.setPosition(
                python_to_utf16_index(text, issue.end),
                QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = fmt
            selections.append(selection)
        self._edit.setExtraSelections(selections)

    def _toggle_panel(self) -> None:
        if not self._enabled():
            # オフ切替直後の遅延クリック等で一覧だけ復活させない
            self.refresh()
            return
        visible = not self.list_widget.isVisible()
        self.list_widget.setVisible(visible)
        self.refresh()

    # --- クリック・修正 ---
    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        if not self._enabled():
            # オフのまま古い指摘へ選択を飛ばさない
            self.refresh()
            return
        issue = item.data(Qt.ItemDataRole.UserRole)
        if issue is not None:
            self._select_issue(issue)

    def _select_issue(self, issue) -> None:
        from .anchorreply import python_to_utf16_index
        text = self._edit.toPlainText()
        start = max(0, min(issue.start, len(text)))
        end = max(start, min(issue.end, len(text)))
        cursor = self._edit.textCursor()
        cursor.setPosition(python_to_utf16_index(text, start))
        cursor.setPosition(python_to_utf16_index(text, end),
                           QTextCursor.MoveMode.KeepAnchor)
        self._edit.setTextCursor(cursor)
        self._edit.setFocus()
        self._edit.ensureCursorVisible()

    def _apply_issue_fix(self, issue) -> None:
        """指摘1件をワンクリック修正する（undo 可能）。"""
        if not self._enabled() or not issue.fixable:
            return
        text = self._edit.toPlainText()
        # 校正後に本文が変わっていたら、ずれた位置を直さない
        current = self._lint(text)
        if issue not in current:
            self.refresh()
            return
        self._replace_range(issue.start, issue.end, issue.fix)
        self.refresh()
        # 修正ボタンは再構築で消えるので、Ctrl+Z等が届くよう
        # フォーカスを本文へ戻す
        self._edit.setFocus()

    def _fix_all(self) -> None:
        """修正できる指摘を後ろから全部当てる（undo は1回分）。

        重なって後回しになった指摘や、修正で新たに生まれた
        指摘（連続空白→句読点前空白、半角カナ→「。。」等）も
        拾えるよう、直せるものが無くなるまで繰り返す
        （proofread.apply_all_fixes と同じ上限）。
        """
        if not self._enabled():
            return
        cursor = self._edit.textCursor()
        cursor.beginEditBlock()
        try:
            for _ in range(5):
                text = self._edit.toPlainText()
                issues = [issue for issue in self._lint(text)
                          if issue.fixable]
                if not issues:
                    break
                for issue in reversed(issues):
                    self._replace_range(
                        issue.start, issue.end, issue.fix,
                        in_edit_block=True)
        finally:
            cursor.endEditBlock()
        self.refresh()
        self._edit.setFocus()

    def _replace_range(self, start: int, end: int,
                       replacement: str,
                       in_edit_block: bool = False) -> None:
        from .anchorreply import python_to_utf16_index
        text = self._edit.toPlainText()
        self._applying_fix = True
        try:
            cursor = QTextCursor(self._edit.document())
            cursor.setPosition(python_to_utf16_index(text, start))
            cursor.setPosition(python_to_utf16_index(text, end),
                               QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(replacement)
        finally:
            self._applying_fix = False
