"""書き込み実行ショートカット（既定 Shift+Enter）。

書き込みダイアログと下書き／メモ欄で共通に使う。
本文欄の Enter は改行のまま、Shift+Enter だけが投稿になる。
IME 変換中（未確定文字列がある間）は発火させない。
キー割り当ては keyconf.ini の post_submit（空なら無効）。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt

# QtGui は GUI のある環境でだけ読む（純粋ロジックの
# post_key_sequences / resolve_post_key はヘッドレスでも使える）

DEFAULT_POST_KEY = "Shift+Return"


def post_key_sequences(key: str | None) -> list[str]:
    """keyconf の値から実際に張るキー列を作る。

    既定の Shift+Return はテンキーの Shift+Enter でも
    効くように両方張る。カスタム指定はそのまま1つだけ。
    空文字は無効（ユーザーが割り当てを外した場合）。
    """
    if key is None:
        key = DEFAULT_POST_KEY
    key = key.strip()
    if not key:
        return []
    if key.replace(" ", "").lower() in (
            "shift+return", "shift+enter"):
        return ["Shift+Return", "Shift+Enter"]
    return [key]


def resolve_post_key(window) -> str | None:
    """ウィンドウの keyconf から投稿キーを読む（無ければ既定）。"""
    keyconf = getattr(window, "keyconf", None)
    keys = getattr(keyconf, "keys", None)
    if isinstance(keys, dict) and "post_submit" in keys:
        return keys["post_submit"]
    return None


class PostShortcut(QObject):
    """親ウィジェット配下で投稿キーを拾う。

    IME の未確定文字列を InputMethod イベントで追跡し、
    変換中の Shift+Enter（確定操作）では投稿しない。
    長押しのオートリピートも無効にして二重投稿を防ぐ。
    """

    def __init__(self, parent, callback, *, key=None,
                 ime_widgets=()):
        super().__init__(parent)
        from PySide6.QtGui import QKeySequence, QShortcut
        self._callback = callback
        self._composing = False
        self.shortcuts = []
        for sequence in post_key_sequences(key):
            shortcut = QShortcut(QKeySequence(sequence), parent)
            shortcut.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(False)
            # activated は QShortcut の実在シグナル
            shortcut.activated.connect(self._on_activated)
            self.shortcuts.append(shortcut)
        for widget in ime_widgets:
            if widget is not None:
                widget.installEventFilter(self)

    def set_key(self, key) -> None:
        """キー割り当てを設定変更へ追随させる（開いたままの画面用）。"""
        from PySide6.QtGui import QKeySequence, QShortcut
        sequences = post_key_sequences(key)
        while len(self.shortcuts) > len(sequences):
            shortcut = self.shortcuts.pop()
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        while len(self.shortcuts) < len(sequences):
            shortcut = QShortcut(QKeySequence(""), self.parent())
            shortcut.setContext(
                Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(self._on_activated)
            self.shortcuts.append(shortcut)
        for shortcut, sequence in zip(self.shortcuts, sequences):
            shortcut.setKey(QKeySequence(sequence))
            shortcut.setEnabled(True)

    @property
    def composing(self) -> bool:
        return self._composing

    def _on_activated(self) -> None:
        if self._composing:
            return
        self._callback()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.InputMethod:
            # preeditString は QInputMethodEvent の実在メソッド。
            # 未確定文字列がある間だけ変換中とみなす
            preedit = getattr(event, "preeditString", None)
            self._composing = bool(preedit()) if callable(
                preedit) else False
        elif event.type() == QEvent.Type.FocusOut:
            self._composing = False
        return False
