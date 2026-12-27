"""タブバー上のホイール操作（切替・中クリックで閉じる）の純粋ロジック。

板タブ・スレタブ（分割・多段含む）と画像／動画ビューアの
タブで共通に使う。設定は config.json の
``tab_wheel_switch`` / ``tab_wheel_reverse`` /
``tab_middle_click_close`` /
``tab_middle_click_restore_closed`` で、既定は切替オン・
下回しで次・中クリックで閉じるオン・板／スレタブバーの
空き領域中クリックで閉じたタブを開くオン。ホイールスクロール倍率
（scrollspeed）とは独立で、倍率はタブ切替には掛けない
（1ノッチ＝1タブ）。
"""

from __future__ import annotations

import math

# タッチパッドの pixelDelta で1タブ分とみなす量。
# マウスホイールの1ノッチ（angleDelta 120）に相当させる
PIXELS_PER_TAB = 40.0
ANGLE_PER_TAB = 120.0
# 1イベントで進むタブ数の上限（勢いの強いフリックで
# 何十タブも飛ばないように）
MAX_STEPS_PER_EVENT = 10


def sanitize_tab_wheel_switch(value) -> bool:
    """既定オン。明示的に False のときだけオフ。"""
    return value is not False


def sanitize_tab_wheel_reverse(value) -> bool:
    """既定オフ（下回しで次のタブ）。True のときだけ反転。"""
    return value is True


def sanitize_tab_middle_click_close(value) -> bool:
    """既定オン。明示的に False のときだけオフ。"""
    return value is not False


def sanitize_tab_middle_click_restore_closed(value) -> bool:
    """既定オン。明示的に False のときだけオフ。"""
    return value is not False


def tab_middle_click_restore_closed(settings) -> bool:
    """板／スレタブバー空き領域の中クリックで閉じたタブを開くか。

    中クリックで閉じる設定とは独立（閉じるをオフにしても
    空き領域から戻す操作だけは残せる）。
    """
    return sanitize_tab_middle_click_restore_closed(
        getattr(settings, "tab_middle_click_restore_closed", True))


def tab_wheel_settings(settings) -> tuple[bool, bool, bool]:
    """(ホイール切替, 方向反転, 中クリックで閉じる)。"""
    return (
        sanitize_tab_wheel_switch(
            getattr(settings, "tab_wheel_switch", True)),
        sanitize_tab_wheel_reverse(
            getattr(settings, "tab_wheel_reverse", False)),
        sanitize_tab_middle_click_close(
            getattr(settings, "tab_middle_click_close", True)),
    )


def wheel_tab_steps(angle_delta_y: float = 0,
                    pixel_delta_y: float = 0,
                    remainder: float = 0.0,
                    reverse: bool = False) -> tuple[int, float]:
    """ホイール1イベント分のタブ移動量（+1=次 / -1=前）。

    下へ回す（angle/pixel とも負）と次のタブへ進むのが既定で、
    reverse で逆になる。タッチパッドの細かい pixelDelta や
    半ノッチの angleDelta は端数を繰り越して失わない。
    方向が反転したら繰り越しは捨てる（逆向きに回し始めても
    死に区間ができないように）。
    """
    for value in (angle_delta_y, pixel_delta_y, remainder):
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or (isinstance(value, float)
                    and not math.isfinite(value)):
            return 0, 0.0
    if pixel_delta_y:
        units = -float(pixel_delta_y) / PIXELS_PER_TAB
    elif angle_delta_y:
        units = -float(angle_delta_y) / ANGLE_PER_TAB
    else:
        return 0, 0.0
    if reverse:
        units = -units
    if remainder and (remainder > 0) != (units > 0):
        remainder = 0.0
    total = float(remainder) + units
    steps = int(total)  # 0方向へ切り捨て、端数は繰り越す
    new_remainder = total - steps
    if abs(steps) > MAX_STEPS_PER_EVENT:
        steps = MAX_STEPS_PER_EVENT if steps > 0 \
            else -MAX_STEPS_PER_EVENT
        new_remainder = 0.0
    return steps, new_remainder


def cycled_tab_index(current: int, count: int, step: int) -> int:
    """巡回する次タブ番号（端で反対側へ回る）。対象なしは -1。"""
    if count <= 0 or step == 0:
        return -1
    if not 0 <= current < count:
        current = 0
    return (current + step) % count
