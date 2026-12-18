"""ダイアログのサイズまわり（リサイズ可・画面内クランプ・記憶）。

設定画面が長くなり、内容の最小サイズが画面を超えて
ウィンドウを小さくできない／OKボタンが見えない、という
状態を防ぐための共通部品。純粋ロジック（サニタイズ・
クランプ）は Qt なしでテストできる。
"""

from __future__ import annotations


def sanitize_dialog_size(values, default=(880, 600),
                         minimum=(320, 240), maximum=(10000, 10000)):
    """保存した [幅, 高さ] を安全な形へ寄せる。

    壊れた値（文字列・欠け・bool・極端な値）は既定へ戻し、
    数値なら最小〜最大の範囲へ挟み込む。
    """
    dw, dh = default
    try:
        raw_w, raw_h = values[0], values[1]
    except (TypeError, IndexError, KeyError):
        return [dw, dh]
    out = []
    for raw, fallback, low, high in (
            (raw_w, dw, minimum[0], maximum[0]),
            (raw_h, dh, minimum[1], maximum[1])):
        if isinstance(raw, bool) \
                or not isinstance(raw, (int, float)):
            out.append(fallback)
        else:
            out.append(max(low, min(high, int(raw))))
    return out


def clamp_dialog_size(size, screen_size, minimum=(320, 240)):
    """初期サイズを画面（作業領域）より大きくしない。

    screen_size が取れない（None/0）場合はそのまま返す。
    画面が最小サイズより小さい場合は画面に合わせる
    （はみ出してボタンが見えなくなるより優先）。
    """
    w, h = int(size[0]), int(size[1])
    if not screen_size:
        return [w, h]
    sw, sh = int(screen_size[0]), int(screen_size[1])
    if sw <= 0 or sh <= 0:
        return [w, h]
    return [max(min(w, sw), min(minimum[0], sw)),
            max(min(h, sh), min(minimum[1], sh))]


def sanitize_splitter_width(value, default=180,
                            minimum=110, maximum=600):
    """設定画面の左ツリー幅を安全な形へ寄せる。"""
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return default
    return max(minimum, min(maximum, int(value)))


def make_dialog_resizable(dialog, minimum=(0, 0)):
    """ダイアログをリサイズ可能にする（最大化・最小化・×付き）。

    QDialog 既定では最大化・最小化ボタンが出ず、内容の
    最小サイズ次第では小さくもできない。サイズグリップも
    明示して右下から引っ張れるようにする。
    """
    from PySide6.QtCore import Qt
    dialog.setWindowFlags(
        dialog.windowFlags()
        | Qt.WindowType.WindowMinimizeButtonHint
        | Qt.WindowType.WindowMaximizeButtonHint
        | Qt.WindowType.WindowCloseButtonHint)
    dialog.setSizeGripEnabled(True)
    if minimum[0] or minimum[1]:
        dialog.setMinimumSize(minimum[0], minimum[1])
    return dialog


def available_screen_size(dialog):
    """ダイアログを出す画面の作業領域 (幅, 高さ)。取れなければ None。"""
    from PySide6.QtGui import QGuiApplication
    screen = None
    parent = dialog.parentWidget() if hasattr(
        dialog, "parentWidget") else None
    if parent is not None:
        handle = parent.window().windowHandle() \
            if parent.window() is not None else None
        if handle is not None:
            screen = handle.screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:
        return None
    rect = screen.availableGeometry()
    return (rect.width(), rect.height())


def resize_dialog_clamped(dialog, size, minimum=(320, 240)):
    """保存サイズ／既定サイズを画面内に収めて適用する。"""
    clamped = clamp_dialog_size(
        size, available_screen_size(dialog), minimum)
    # 画面が最小サイズより小さいときは最小サイズも画面へ合わせる
    # （最小サイズが画面を超えるとはみ出してボタンが見えない）
    dialog.setMinimumSize(min(minimum[0], clamped[0]),
                          min(minimum[1], clamped[1]))
    dialog.resize(clamped[0], clamped[1])
    return clamped


def scrollable_page(widget):
    """長いページをスクロール可能にして返す。

    中身の最小サイズがダイアログ全体の最小サイズへ伝播して
    小さくできなくなるのを防ぐため、スクロール領域自体の
    最小サイズは小さく保つ。横方向は内容が広いときだけ出す。
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QScrollArea, QSizePolicy
    scroll = QScrollArea(widget.parentWidget())
    scroll.setWidget(widget)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setVerticalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setSizePolicy(QSizePolicy.Policy.Expanding,
                         QSizePolicy.Policy.Expanding)
    scroll.setMinimumSize(0, 0)
    return scroll
