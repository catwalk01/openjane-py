"""ホイールスクロール距離（倍率）の純粋ロジックと適用ヘルパー。

レス数が多いスレでは既定のホイール移動量だと末尾まで何度も
回すことになるため、スレ欄・スレ一覧・板一覧／お気に入りの
ホイールだけ倍率を掛けられるようにする。1.0倍では従来通り
Qt の既定処理に任せる（呼び出し側で分岐する）ので、既定の
ままでは挙動が一切変わらない。ポップアップ・画像／動画
ビューア・設定画面のスピン等には適用しない（全体設定の
QApplication.setWheelScrollLines は使わない）。
"""

from __future__ import annotations

import math

DEFAULT_WHEEL_SCROLL_MULTIPLIER = 1.0
MIN_WHEEL_SCROLL_MULTIPLIER = 0.5
MAX_WHEEL_SCROLL_MULTIPLIER = 10.0


def sanitize_wheel_scroll_multiplier(value) -> float:
    """壊れた値を既定（1.0倍）へ、範囲外を 0.5〜10倍へ寄せる。"""
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return DEFAULT_WHEEL_SCROLL_MULTIPLIER
    if isinstance(value, float) and not math.isfinite(value):
        return DEFAULT_WHEEL_SCROLL_MULTIPLIER
    # JSON手編集の巨大整数は float() で OverflowError になり
    # 起動時に落ちる。float化の前に範囲へ寄せる
    if value <= MIN_WHEEL_SCROLL_MULTIPLIER:
        return MIN_WHEEL_SCROLL_MULTIPLIER
    if value >= MAX_WHEEL_SCROLL_MULTIPLIER:
        return MAX_WHEEL_SCROLL_MULTIPLIER
    value = float(value)
    if not math.isfinite(value):
        return DEFAULT_WHEEL_SCROLL_MULTIPLIER
    return max(MIN_WHEEL_SCROLL_MULTIPLIER,
               min(MAX_WHEEL_SCROLL_MULTIPLIER, value))


def wheel_scroll_delta(*, angle_delta_y: float = 0,
                       pixel_delta_y: float = 0,
                       multiplier: float = 1.0,
                       lines_per_notch: float = 3,
                       line_height: float = 20,
                       per_item: bool = False,
                       viewport_height: float = 0,
                       remainder: float = 0.0) -> tuple[int, float]:
    """ホイール1イベント分のスクロールバー移動量を計算する。

    戻り値は (スクロールバー値へ加える量, 次回へ繰り越す端数)。
    ホイールを奥へ回す（angle/pixel とも正）と上へ戻るので
    移動量は負になる。per_item はスレ一覧・板一覧のような
    項目単位スクロール（バーの単位が行数）のとき True。

    タッチパッドの pixelDelta は細かいイベントが連続するため、
    1未満の端数を繰り越して失わない。ただし1イベントで
    画面1枚分を超えては進まないよう上限を掛ける（倍率を
    大きくしたときの暴走防止）。方向が反転したら繰り越しは
    捨てる（逆向きに回し始めても死に区間ができないように）。
    """
    multiplier = sanitize_wheel_scroll_multiplier(multiplier)
    if not isinstance(line_height, (int, float)) \
            or isinstance(line_height, bool) \
            or not math.isfinite(float(line_height)) \
            or line_height <= 0:
        line_height = 20
    line_height = float(line_height)
    if pixel_delta_y:
        units = float(pixel_delta_y) * multiplier
        if per_item:
            units /= line_height
    elif angle_delta_y:
        if not isinstance(lines_per_notch, (int, float)) \
                or isinstance(lines_per_notch, bool) \
                or not math.isfinite(float(lines_per_notch)) \
                or lines_per_notch <= 0:
            lines_per_notch = 3
        lines = float(angle_delta_y) / 120.0 \
            * min(10.0, float(lines_per_notch)) * multiplier
        units = lines if per_item else lines * line_height
    else:
        return 0, 0.0
    delta = -units
    if not isinstance(remainder, (int, float)) \
            or isinstance(remainder, bool) \
            or not math.isfinite(float(remainder)) \
            or (remainder > 0) != (delta > 0):
        remainder = 0.0
    total = float(remainder) + delta
    step = int(total)  # 0方向へ切り捨て、端数は繰り越す
    new_remainder = total - step
    if viewport_height and viewport_height > 0:
        cap = float(viewport_height)
        if per_item:
            cap = max(1.0, cap / line_height)
        if abs(step) > cap:
            step = int(cap) if step > 0 else -int(cap)
            new_remainder = 0.0
    return step, new_remainder


def is_default_vertical_wheel(event, multiplier) -> bool:
    """バー自身の既定処理で足りる素の縦ホイールか。

    倍率1.0・修飾キーなし・縦成分が主のホイールは、
    スクロールバーへそのまま渡せば Qt が処理する。
    ThreadView.eventFilter がこれを wheelEvent へ回すと、
    既定処理（super）がバーへ sendEvent し直して
    eventFilter と互いを呼び続ける経路になるため、
    回さずにバーへ渡す判定に使う。Ctrl（文字サイズ）・
    Shift/Meta（横移動への振り分け）・横成分が主の
    ホイール・倍率付きは wheelEvent 側の仕事なので False。
    """
    if sanitize_wheel_scroll_multiplier(multiplier) != \
            DEFAULT_WHEEL_SCROLL_MULTIPLIER:
        return False
    from PySide6.QtCore import Qt
    if event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                            | Qt.KeyboardModifier.ShiftModifier
                            | Qt.KeyboardModifier.MetaModifier
                            | Qt.KeyboardModifier.AltModifier):
        return False
    angle = event.angleDelta()
    pixel = event.pixelDelta()
    if abs(angle.x()) > abs(angle.y()) \
            or abs(pixel.x()) > abs(pixel.y()):
        return False
    return bool(angle.y() or pixel.y())


def apply_wheel_scroll(widget, event, multiplier,
                       remainder: float = 0.0) -> tuple[bool, float]:
    """倍率付きホイールを widget の縦スクロールへ適用する。

    処理したら (True, 繰り越し端数)。1.0倍・Ctrl/Shift/Meta
    付き（Ctrl+ホイールの文字サイズ変更や横スクロール）・
    横方向が主のホイールでは何もせず (False, 0.0) を返し、
    呼び出し側の既定処理に任せる。
    """
    multiplier = sanitize_wheel_scroll_multiplier(multiplier)
    if multiplier == DEFAULT_WHEEL_SCROLL_MULTIPLIER:
        return False, 0.0
    from PySide6.QtCore import Qt
    modifiers = event.modifiers()
    if modifiers & (Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.MetaModifier):
        return False, 0.0
    angle = event.angleDelta()
    pixel = event.pixelDelta()
    if abs(angle.x()) > abs(angle.y()) \
            or abs(pixel.x()) > abs(pixel.y()):
        return False, 0.0
    if not angle.y() and not pixel.y():
        return False, 0.0
    from PySide6.QtWidgets import QAbstractItemView, QApplication
    per_item = isinstance(widget, QAbstractItemView) and \
        widget.verticalScrollMode() == \
        QAbstractItemView.ScrollMode.ScrollPerItem
    line_height = widget.fontMetrics().lineSpacing()
    header = getattr(widget, "verticalHeader", None)
    if callable(header):
        try:
            section = header().defaultSectionSize()
        except Exception:  # noqa: BLE001 - 取れなければ行高で代用
            section = 0
        if section and section > 0:
            line_height = section
    viewport = widget.viewport()
    step, new_remainder = wheel_scroll_delta(
        angle_delta_y=angle.y(), pixel_delta_y=pixel.y(),
        multiplier=multiplier,
        lines_per_notch=QApplication.wheelScrollLines(),
        line_height=line_height, per_item=per_item,
        viewport_height=viewport.height() if viewport else 0,
        remainder=remainder)
    bar = widget.verticalScrollBar()
    if step:
        bar.setValue(max(bar.minimum(),
                         min(bar.maximum(), bar.value() + step)))
    # 斜めタッチパッド入力（縦が主でも横成分がある）では
    # 横も倍率付きで動かす。縦だけ処理して accept すると
    # 1.0倍では効いていた横ドリフトが倍率変更で消える。
    # 横は端数繰り越しなし（1px未満は捨てる）
    if angle.x() or pixel.x():
        h_step, _ = wheel_scroll_delta(
            angle_delta_y=angle.x(), pixel_delta_y=pixel.x(),
            multiplier=multiplier,
            lines_per_notch=QApplication.wheelScrollLines(),
            line_height=line_height, per_item=False,
            viewport_height=viewport.width() if viewport else 0)
        h_bar = widget.horizontalScrollBar()
        if h_step and h_bar is not None:
            h_bar.setValue(max(h_bar.minimum(),
                               min(h_bar.maximum(),
                                   h_bar.value() + h_step)))
    # 端数だけのイベントでも親へ流さない（タッチパッドの
    # 細かいスクロールが二重に効くのを防ぐ）
    event.accept()
    return True, new_remainder


def apply_wheel_scroll_horizontal(widget, event,
                                  multiplier) -> bool:
    """横スクロールバー上のホイールを倍率付きで横へ適用する。

    縦バー上だけ倍率が効いて横バー上は1倍のまま、という
    食い違いを防ぐ。横バー上では縦ホイール成分が横移動に
    なる（Qtの既定と同じ向き）。1.0倍・修飾キー付きでは
    何もせず False を返し、既定処理に任せる。
    """
    multiplier = sanitize_wheel_scroll_multiplier(multiplier)
    if multiplier == DEFAULT_WHEEL_SCROLL_MULTIPLIER:
        return False
    from PySide6.QtCore import Qt
    modifiers = event.modifiers()
    if modifiers & (Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.MetaModifier):
        return False
    angle = event.angleDelta()
    pixel = event.pixelDelta()
    angle_y = angle.y() or angle.x()
    pixel_y = pixel.y() or pixel.x()
    if not angle_y and not pixel_y:
        return False
    from PySide6.QtWidgets import QApplication
    viewport = widget.viewport() \
        if hasattr(widget, "viewport") else None
    step, _remainder = wheel_scroll_delta(
        angle_delta_y=angle_y, pixel_delta_y=pixel_y,
        multiplier=multiplier,
        lines_per_notch=QApplication.wheelScrollLines(),
        line_height=widget.fontMetrics().lineSpacing(),
        per_item=False,
        viewport_height=viewport.width() if viewport else 0)
    bar = widget.horizontalScrollBar()
    if bar is None:
        return False
    if step:
        bar.setValue(max(bar.minimum(),
                         min(bar.maximum(), bar.value() + step)))
    event.accept()
    return True
