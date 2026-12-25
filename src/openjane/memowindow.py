"""メモ欄の切り離しウィンドウ — 簡易タブ型メモ帳。

メモ欄パネル（writeops.py）から切り離して開く別ウィンドウ。
宛先なしメモ（Draft kind="memo"）だけをタブで扱い、
レス／スレ立て下書きやBE欄には触らない。保存先はパネルと
同じ DraftStore（drafts.json）で、入力のたび自動保存する。
"""

from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .memopanel import memo_tab_title


class MemoWindow(QWidget):
    """切り離したメモ欄。複数メモをタブで切り替える簡易メモ帳。"""

    def __init__(self, parent, window, *,
                 on_reattach=None, on_closed=None,
                 on_changed=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.window = window
        self.store = window.draft_store
        self._on_reattach = on_reattach
        self._on_closed = on_closed
        self._on_changed = on_changed
        self._editors: list[tuple[object, QPlainTextEdit]] = []
        self._rebuilding = False
        self._on_geometry_changed = None
        self._on_always_on_top_changed = None
        self._saved_geometry_values = None
        self._shown_geometry_values = None
        self.setWindowTitle("メモ欄")
        self.setObjectName("memo_window")
        self.resize(640, 480)
        self.setMinimumSize(320, 240)

        self.new_button = QPushButton("新規メモ", self)
        self.new_button.setToolTip("新しいメモタブを作ります（Ctrl+T）")
        self.new_button.clicked.connect(
            lambda _checked=False: self.new_memo())
        self.delete_button = QPushButton("削除", self)
        self.delete_button.setToolTip("表示中のメモを削除します")
        self.delete_button.clicked.connect(
            lambda _checked=False: self.delete_current())
        self.always_on_top_check = QCheckBox("最前面", self)
        self.always_on_top_check.toggled.connect(
            self.set_always_on_top)
        self.reattach_button = QPushButton("パネルに戻す", self)
        self.reattach_button.setToolTip(
            "このウィンドウを閉じてメモ欄パネルへ戻します")
        self.reattach_button.clicked.connect(
            lambda _checked=False: self._reattach())
        for button in (self.new_button, self.delete_button,
                       self.reattach_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        top = QHBoxLayout()
        top.addWidget(self.new_button)
        top.addWidget(self.delete_button)
        top.addStretch(1)
        top.addWidget(self.always_on_top_check)
        top.addWidget(self.reattach_button)

        self.tabs = QTabWidget(self)
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.status_label = QLabel(
            "宛先なしメモ（投稿しません）・自動保存", self)
        self.status_label.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.status_label)

        new_shortcut = QShortcut(QKeySequence("Ctrl+T"), self)
        new_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut)
        new_shortcut.activated.connect(self.new_memo)
        self._new_shortcut = new_shortcut
        close_shortcut = QShortcut(QKeySequence("Escape"), self)
        close_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut)
        close_shortcut.activated.connect(self.close)
        self._close_shortcut = close_shortcut

        # 移動・リサイズのたびに config を書かないよう少し待つ
        self._geometry_timer = QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(500)
        self._geometry_timer.timeout.connect(self._save_geometry)
        self.refresh()
        self.apply_memo_style()

    # --- タブ構築・同期 ---
    def _memos(self):
        return self.store.of_kind("memo")

    def current_draft(self):
        index = self.tabs.currentIndex()
        if 0 <= index < len(self._editors):
            return self._editors[index][0]
        return None

    def refresh(self, select=None) -> None:
        """ストアのメモ一覧へタブを合わせ直す。

        select は選択したい Draft。無ければ表示中だったメモを
        identity で保ち、消えていれば先頭へ寄せる。メモが
        0件なら理由の分かる空タブを1枚出す（勝手に作らない）。
        """
        current = select if select is not None \
            else self.current_draft()
        memos = self._memos()
        self._rebuilding = True
        try:
            while self.tabs.count():
                page = self.tabs.widget(0)
                self.tabs.removeTab(0)
                if page is not None:
                    page.deleteLater()
            self._editors = []
            if not memos:
                empty = QLabel(
                    "メモはまだありません。"
                    "「新規メモ」で作れます。", self)
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setWordWrap(True)
                self.tabs.addTab(empty, "メモなし")
            for draft in memos:
                editor = QPlainTextEdit(self)
                editor.setPlaceholderText("メモ（自動保存）")
                editor.setPlainText(draft.message)
                editor.textChanged.connect(
                    partial(self._autosave, draft, editor))
                self._editors.append((draft, editor))
                self.tabs.addTab(
                    editor, memo_tab_title(draft.message))
            index = 0
            if current is not None and current in memos:
                index = memos.index(current)
            if self.tabs.count():
                self.tabs.setCurrentIndex(index)
        finally:
            self._rebuilding = False
        self.delete_button.setEnabled(bool(memos))
        self.apply_memo_style()

    def apply_memo_style(self) -> None:
        """色・フォント設定（メモ欄）を各タブへ当てる。"""
        settings = getattr(self.window, "settings", None)
        if settings is None:
            return
        from .colors import apply_style_to_widget, area_style
        memo = area_style(settings.area_styles, "memo")
        for _draft, editor in self._editors:
            apply_style_to_widget(editor, memo, "QPlainTextEdit")

    def focus_current(self) -> None:
        index = self.tabs.currentIndex()
        if 0 <= index < len(self._editors):
            self._editors[index][1].setFocus()

    def _on_tab_changed(self, _index: int) -> None:
        if not self._rebuilding:
            self.delete_button.setEnabled(
                self.current_draft() is not None)

    def _notify_changed(self) -> None:
        if self._on_changed is not None:
            self._on_changed()

    def _store_failed(self, exc: OSError) -> None:
        self.status_label.setText(
            f"メモを保存できませんでした: {exc}"
            "（再起動で戻ることがあります）")

    def _autosave(self, draft, editor) -> None:
        if self._rebuilding or draft not in self.store.drafts:
            # 削除済みメモの遅れた変更で復活させない
            return
        draft.message = editor.toPlainText()
        try:
            self.store.update(draft)
        except OSError as exc:
            self._store_failed(exc)
        else:
            self.status_label.setText(
                "宛先なしメモ（投稿しません）・自動保存")
        index = self.tabs.indexOf(editor)
        if index >= 0:
            self.tabs.setTabText(
                index, memo_tab_title(draft.message))
        self._notify_changed()

    def new_memo(self) -> None:
        from .drafts import Draft
        draft = Draft(kind="memo")
        try:
            self.store.add(draft)
        except OSError as exc:
            # 画面上は作る（後段の自動保存で書ければ回復する）
            self._store_failed(exc)
        self.refresh(select=draft)
        self.focus_current()
        self._notify_changed()

    def delete_current(self) -> None:
        draft = self.current_draft()
        if draft is None:
            return
        if draft.message.strip():
            answer = QMessageBox.question(
                self, "メモの削除",
                "表示中のメモを削除しますか？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self.store.remove(draft)
        except OSError as exc:
            self._store_failed(exc)
        self.refresh()
        self.focus_current()
        self._notify_changed()

    # --- 切り離し／戻し・最前面・位置記憶 ---
    def _reattach(self) -> None:
        if self._on_reattach is not None:
            self._on_reattach()
        else:
            self.close()

    def set_always_on_top(self, on: bool) -> None:
        on = bool(on)
        if self.always_on_top_check.isChecked() != on:
            self.always_on_top_check.blockSignals(True)
            self.always_on_top_check.setChecked(on)
            self.always_on_top_check.blockSignals(False)
        flags = self.windowFlags()
        if on:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        if flags == self.windowFlags():
            return
        was_visible = self.isVisible()
        state = self.windowState()
        # 最大化・最小化中は通常時の矩形を保つ（ビューアと同じ）
        geometry = self.normalGeometry() if state & (
            Qt.WindowState.WindowMaximized
            | Qt.WindowState.WindowFullScreen
            | Qt.WindowState.WindowMinimized) else self.geometry()
        self.setWindowFlags(flags)  # 窓が一旦隠れる
        if was_visible:
            self.setGeometry(geometry)
            self.show()
            if state & (Qt.WindowState.WindowMaximized
                        | Qt.WindowState.WindowFullScreen):
                self.setWindowState(state)
        if self._on_always_on_top_changed is not None:
            self._on_always_on_top_changed(on)

    def _save_geometry(self) -> None:
        if self._on_geometry_changed is None:
            return
        if self.isFullScreen() or self.isMaximized() \
                or self.isMinimized():
            geo = self.normalGeometry()
            if not geo.isValid() or geo.width() <= 0 \
                    or geo.height() <= 0:
                return
        else:
            geo = self.geometry()
        values = [geo.x(), geo.y(), geo.width(), geo.height()]
        saved = self._saved_geometry_values
        shown = self._shown_geometry_values
        if shown is not None and values == list(shown) \
                and saved and list(saved) != list(shown):
            return  # 画面内クランプ表示のまま未変更: 保存値を守る
        self._saved_geometry_values = values
        self._shown_geometry_values = values
        self._on_geometry_changed(values)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self._geometry_timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.isVisible():
            self._geometry_timer.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._geometry_timer.stop()
        self._save_geometry()
        super().closeEvent(event)
        if self._on_closed is not None:
            self._on_closed()
