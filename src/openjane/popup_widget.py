"""中身のリンクをホバーできるポップアップ用ウィジェット。

文字ポップアップは QTextBrowser で描く。従来の QLabel は
sizeHint が折り返し幅を自分で決めるため、最大幅で表示しても
狭い幅基準の高さで窓が大きくなり（中身の下に空きが残る）、
その高さで ID ポップアップの件数を減らすと最大7レスのはずが
1レスまで減ってしまった（2026-12-22 実機スクショ）。
また QLabel の linkHovered はポップアップ内の ID リンクで
子段が開かなかった。スレビュー（ThreadView）と同じ
QTextBrowser＋anchorAt の自前ホバー判定に揃え、文書の
実寸で窓を決める。IDポップアップは件数が最初から収まる
よう自動縮小し、下限でも収まらない分だけスクロールで見せる。

画像ポップアップは従来通り QLabel（HoverPopupLabel）。
どちらも Tool + フレームレス + 最前面で、アクティブ化
しない（フォーカスを奪わない）窓にする。
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QTextBrowser


def _popup_window_flags():
    return (Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint)


class _PopupCallbacks:
    """段管理（popupops）とのコールバックと選択状態の共通部。"""

    def _init_popup_state(self) -> None:
        self.on_enter = lambda: None
        self.on_leave = lambda: None
        self.on_plain_click = lambda: None
        self.on_context_menu = lambda global_pos: None
        self.on_select_end = lambda: None
        self._popup_hover_url = ""
        self._popup_selecting = False
        self._popup_press_pos = None
        self._popup_drag_selected = False
        self._is_popup_widget = True
        self.setAttribute(
            Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        # sizeHint の最小高さで窓が中身より大きくならないよう、
        # 最小サイズとサイズポリシーの下限を外す（表示側が
        # 文書の実寸で resize する）
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Ignored)

    def enterEvent(self, event):  # noqa: N802
        self.on_enter()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802
        self._popup_hover_url = ""
        self.on_leave()
        super().leaveEvent(event)

    def contextMenuEvent(self, event):  # noqa: N802
        self.on_context_menu(event.globalPos())
        event.accept()


class HoverPopupLabel(_PopupCallbacks, QLabel):
    """画像ポップアップ用ラベル（リンクホバーは文字段が担当）。"""

    def __init__(self, parent=None):
        super().__init__(parent, _popup_window_flags())
        self._init_popup_state()
        self.setWordWrap(True)
        self.setOpenExternalLinks(False)
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.TextSelectableByMouse)

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_selecting = True
            self._popup_drag_selected = False
            self._popup_press_pos = event.position().toPoint()
            self.on_plain_click()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._popup_selecting \
                and not event.buttons() & Qt.MouseButton.LeftButton:
            # 窓外で離して release が届かなかった場合に
            # 選択中目印が残り、以後ホバーが効かなくなるのを防ぐ
            self._popup_selecting = False
        if self._popup_selecting \
                and self._popup_press_pos is not None:
            delta = event.position().toPoint() \
                - self._popup_press_pos
            if delta.manhattanLength() > 4:
                self._popup_drag_selected = True
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_selecting = False
            self.on_select_end()
        super().mouseReleaseEvent(event)


class HoverPopupBrowser(_PopupCallbacks, QTextBrowser):
    """文字ポップアップ用ブラウザ。

    linkHovered / linkActivated は QLabel 互換の文字列シグナル
    （段管理の配線を共通にする）。ホバー判定はスレビューと
    同じ anchorAt の自前判定で、QLabel の linkHovered に
    頼らない。setText / text / setWordWrap / selectedText /
    setSelection は QLabel 互換の薄い包み。
    """

    linkHovered = Signal(str)  # noqa: N815 - QLabel 互換名
    linkActivated = Signal(str)  # noqa: N815 - QLabel 互換名

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(_popup_window_flags())
        self._init_popup_state()
        self.setReadOnly(True)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.document().setDocumentMargin(3)
        self.viewport().setMouseTracking(True)
        self._popup_html = ""
        self._hover_anchor = ""
        self._press_anchor = ""

    def setText(self, text):  # noqa: N802
        self._popup_html = text or ""
        self._hover_anchor = ""
        self._press_anchor = ""
        self.setHtml(self._popup_html)
        bar = self.verticalScrollBar()
        if bar is not None:
            bar.setValue(0)

    def text(self):
        return self._popup_html

    def clear(self):
        self._popup_html = ""
        self._hover_anchor = ""
        self._press_anchor = ""
        super().clear()

    def setWordWrap(self, wrap):  # noqa: N802
        self.setLineWrapMode(
            QTextBrowser.LineWrapMode.WidgetWidth if wrap
            else QTextBrowser.LineWrapMode.NoWrap)

    def pixmap(self):
        return None

    def selectedText(self):  # noqa: N802
        return self.textCursor().selectedText()

    def setSelection(self, start, length):  # noqa: N802
        """表示時 plain_text 基準の区間を選択する（互換包み）。"""
        plain = getattr(self, "_popup_plain_text", "") or ""
        if start <= 0 and length >= max(1, len(plain)):
            bar = self.verticalScrollBar()
            pos = bar.value() if bar is not None else 0
            self.selectAll()
            if bar is not None:
                bar.setValue(pos)
            return
        segment = plain[start:start + length].strip()
        if segment:
            self._select_plain_segment(segment)

    def _select_plain_segment(self, segment: str) -> bool:
        doc_plain = self.toPlainText().replace("\u2029", "\n")
        needle = segment.replace("\u2029", "\n")
        found = doc_plain.find(needle)
        if found < 0:
            first = needle.split("\n", 1)[0].strip()
            found = doc_plain.find(first) if first else -1
            if found < 0:
                return False
            needle = first
        from PySide6.QtGui import QTextCursor
        bar = self.verticalScrollBar()
        pos = bar.value() if bar is not None else 0
        cursor = self.textCursor()
        cursor.setPosition(found)
        cursor.setPosition(
            found + len(needle), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        if bar is not None:
            bar.setValue(pos)
        return bool(self.textCursor().selectedText().strip())

    def select_res(self, number: int) -> bool:
        """その番号のレスだけを選択する（フォーカスは奪わない）。"""
        segments = getattr(self, "_popup_res_segments", None) or {}
        segment = segments.get(number)
        plain = getattr(self, "_popup_plain_text", "") or ""
        if segment is None:
            return False
        text = plain[segment[0]:segment[0] + segment[1]].strip()
        return bool(text) and self._select_plain_segment(text)

    def setFont(self, font):  # noqa: N802
        super().setFont(font)
        self.document().setDefaultFont(font)
        viewport = self.viewport()
        if viewport is not None:
            viewport.setFont(font)

    def setStyleSheet(self, style):  # noqa: N802
        super().setStyleSheet(style)
        # ビューポートはテーマ QSS で塗られるため、背景・
        # 文字色だけビューポートへも当てる（枠・余白は本体側。
        # 空き領域が白地に残らないようにする）
        rules = []
        for prop in ("background", "background-color", "color"):
            match = re.search(
                rf"(?:^|;)\s*{prop}\s*:\s*([^;]+)", style or "")
            if match:
                rules.append(f"{prop}:{match.group(1).strip()}")
        viewport = self.viewport()
        if viewport is not None:
            viewport.setStyleSheet(
                ";".join(rules) + ";" if rules else "")

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_selecting = True
            self._popup_drag_selected = False
            self._popup_press_pos = event.position().toPoint()
            self._press_anchor = self.anchorAt(event.pos()) or ""
            if self._press_anchor != self._hover_anchor:
                # 右クリックメニューの対象リンクを最新にする。
                # emit側で例外が出たら重複排除を戻し、同じ
                # アンカーで再試行できるようにする（Qtに
                # 飲まれると離れて戻るまで無反応になる）
                self._hover_anchor = self._press_anchor
                try:
                    self.linkHovered.emit(self._press_anchor)
                except Exception:
                    self._hover_anchor = ""
                    raise
            self.on_plain_click()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._popup_selecting \
                and not event.buttons() & Qt.MouseButton.LeftButton:
            self._popup_selecting = False
        if self._popup_selecting \
                and self._popup_press_pos is not None:
            delta = event.position().toPoint() \
                - self._popup_press_pos
            if delta.manhattanLength() > 4:
                self._popup_drag_selected = True
        if not self._popup_selecting:
            anchor = self.anchorAt(event.pos()) or ""
            if anchor != self._hover_anchor:
                self._hover_anchor = anchor
                try:
                    self.linkHovered.emit(anchor)
                except Exception:
                    self._hover_anchor = ""
                    raise
            viewport = self.viewport()
            if viewport is not None:
                viewport.setCursor(
                    Qt.CursorShape.PointingHandCursor if anchor
                    else Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        clicked = ""
        if event.button() == Qt.MouseButton.LeftButton:
            self._popup_selecting = False
            anchor = self.anchorAt(event.pos()) or ""
            if anchor and anchor == self._press_anchor \
                    and not self._popup_drag_selected:
                clicked = anchor
            self._press_anchor = ""
        super().mouseReleaseEvent(event)
        if clicked:
            # クリックで子段を開く／閉じる経路の後に猶予
            # クローズを張ると、開いた子段がすぐ閉じてしまう
            self.linkActivated.emit(clicked)
        elif event.button() == Qt.MouseButton.LeftButton:
            self.on_select_end()

    def leaveEvent(self, event):  # noqa: N802
        self._hover_anchor = ""
        super().leaveEvent(event)
