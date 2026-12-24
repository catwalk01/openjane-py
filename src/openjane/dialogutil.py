"""ダイアログのサイズまわり（リサイズ可・画面内クランプ・記憶）。

設定画面が長くなり、内容の最小サイズが画面を超えて
ウィンドウを小さくできない／OKボタンが見えない、という
状態を防ぐための共通部品。純粋ロジック（サニタイズ・
クランプ）は Qt なしでテストできる。
"""

from __future__ import annotations

import math


def _finite_number(value) -> bool:
    """boolでない有限の数値か（NaN/Infinityはint化で落ちる）。"""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True  # 巨大intも有限（isfiniteはfloat化で溢れる）
    return isinstance(value, float) and math.isfinite(value)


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
        if not _finite_number(raw):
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
    # NaN/Infinity等が混ざっても落ちないよう先に寄せる
    w, h = sanitize_dialog_size(size, minimum=(0, 0))
    if not screen_size:
        return [w, h]
    try:
        sw, sh = int(screen_size[0]), int(screen_size[1])
    except (TypeError, IndexError, KeyError, ValueError,
            OverflowError):
        return [w, h]
    if sw <= 0 or sh <= 0:
        return [w, h]
    return [max(min(w, sw), min(minimum[0], sw)),
            max(min(h, sh), min(minimum[1], sh))]


def sanitize_splitter_width(value, default=180,
                            minimum=110, maximum=600):
    """設定画面の左ツリー幅を安全な形へ寄せる。"""
    if not _finite_number(value):
        return default
    return max(minimum, min(maximum, int(value)))


def resolve_captured_geometry(current_size, current_tree_width,
                              baseline_size, baseline_tree_width,
                              saved_size, saved_tree_width):
    """閉じた時点の大きさから、保存すべき大きさとツリー幅を決める。

    小さい画面では保存サイズが画面内へクランプされて開くため、
    そのまま閉じただけ（表示直後の大きさ＝baselineのまま）で
    保存し直すと、元の大きい保存値が小さい画面の大きさへ
    浸食されてしまう。未変更なら保存値をそのまま返し、
    ユーザーが実際に変えた場合だけ現在値を保存する。
    最大化・最小化中の通常サイズが取れない（0以下）場合も
    保存値を壊さない。
    """
    saved_size = sanitize_dialog_size(saved_size)
    saved_tree_width = sanitize_splitter_width(saved_tree_width)
    try:
        width, height = int(current_size[0]), int(current_size[1])
    except (TypeError, IndexError, KeyError, ValueError,
            OverflowError):
        width = height = 0
    if width <= 0 or height <= 0:
        size = saved_size
    elif baseline_size is not None \
            and [width, height] == list(baseline_size):
        size = saved_size
    else:
        size = sanitize_dialog_size([width, height])
    if not _finite_number(current_tree_width) \
            or int(current_tree_width) <= 0:
        tree_width = saved_tree_width
    elif baseline_tree_width is not None \
            and int(current_tree_width) == int(baseline_tree_width):
        tree_width = saved_tree_width
    else:
        tree_width = sanitize_splitter_width(current_tree_width)
    return size, tree_width


def clamp_dialog_position(pos, size, screen_rect):
    """ダイアログ左上位置を画面（作業領域）内へ寄せる。

    pos/size/screen_rect は (x, y) / (幅, 高さ) /
    (x, y, 幅, 高さ)。画面が取れない・値が壊れている場合は
    pos をそのまま返す。ダイアログが画面より大きい場合は
    左上を画面左上に合わせる（OKボタン側がはみ出すより
    タイトルバーと左上が見える方を優先）。
    """
    try:
        x, y = int(pos[0]), int(pos[1])
        w, h = int(size[0]), int(size[1])
        sx, sy, sw, sh = (int(screen_rect[0]), int(screen_rect[1]),
                          int(screen_rect[2]), int(screen_rect[3]))
    except (TypeError, IndexError, KeyError, ValueError,
            OverflowError):
        return pos
    if sw <= 0 or sh <= 0:
        return (x, y)
    x = max(sx, min(x, sx + max(0, sw - w)))
    y = max(sy, min(y, sy + max(0, sh - h)))
    return (x, y)


def ensure_dialog_on_screen(dialog) -> None:
    """表示直後のダイアログが画面外にいたら画面内へ寄せる。

    保存サイズ・親ウィンドウ位置・モニタ構成の変化で
    ダイアログが画面外に出ると「開かない」ように見えるため、
    表示のたびに（少なくとも初回表示で）位置を保証する。
    画面が取れなければ何もしない。
    """
    try:
        _ensure_dialog_on_screen(dialog)
    except Exception:  # noqa: BLE001
        pass  # 位置保証の失敗でダイアログ自体を開けなくしない


def _ensure_dialog_on_screen(dialog) -> None:
    from PySide6.QtGui import QGuiApplication
    screen = None
    parent = dialog.parentWidget() \
        if hasattr(dialog, "parentWidget") else None
    if parent is not None:
        handle = parent.window().windowHandle() \
            if parent.window() is not None else None
        if handle is not None:
            screen = handle.screen()
    if screen is None:
        handle = dialog.windowHandle() \
            if hasattr(dialog, "windowHandle") else None
        if handle is not None:
            screen = handle.screen()
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    if screen is None:
        return
    rect = screen.availableGeometry()
    frame = dialog.frameGeometry()
    x, y = clamp_dialog_position(
        (frame.x(), frame.y()), (frame.width(), frame.height()),
        (rect.x(), rect.y(), rect.width(), rect.height()))
    if (x, y) != (frame.x(), frame.y()):
        dialog.move(x, y)
    dialog.raise_()
    dialog.activateWindow()


def make_dialog_resizable(dialog, minimum=(0, 0),
                          size_grip=True):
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
    dialog.setSizeGripEnabled(size_grip)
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


def guard_wheel_focus(dialog) -> None:
    """配下のコンボ／スピン／日付をフォーカス必須にする。

    スクロール中にカーソルが乗ったままホイールしても値が
    変わらないようにする（設定画面だけでなく、下書きの
    名前・メール履歴等、誤爆が保存・投稿に直結する欄も
    含む）。例外は書き込み画面のBEアカウント欄で、そこは
    カーソルを乗せてホイールで切り替えるのが使い方なので
    BEWheelComboBox 側でフォーカスなしでも受ける。
    ウィジェットを作り終えた後に呼ぶこと。
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QComboBox, QDateEdit,
                                   QDateTimeEdit, QDoubleSpinBox,
                                   QSpinBox, QTimeEdit)
    # PySide6 の findChildren は型タプルを受け付けない
    # （TypeError）ので型ごとに探して結合する
    for widget_type in (QComboBox, QSpinBox, QDoubleSpinBox,
                        QDateEdit, QTimeEdit, QDateTimeEdit):
        for widget in dialog.findChildren(widget_type):
            widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
