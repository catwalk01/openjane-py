"""タブ一括クローズの対象判定（Qtなしの純粋ロジック）。

書き込み不可判定はタブ色（tabcolorops）と共通にし、
「色は書き込み不可なのに一括クローズで残る／逆」を防ぐ。
"""

from __future__ import annotations

# 1000レス到達で書き込み不可（5chのスレ上限）
RES_LIMIT = 1000


def is_write_ng(dat_dropped: bool, notice: str, total: int) -> bool:
    """DAT落ち（過去ログ）か1000レス到達なら書き込み不可。"""
    return bool(dat_dropped) or "DAT落ち" in (notice or "") \
        or total >= RES_LIMIT


def thread_is_write_ng(thread) -> bool:
    total = max(getattr(thread, "res_count", 0) or 0,
                len(getattr(thread, "res_list", None) or []))
    return is_write_ng(bool(getattr(thread, "dat_dropped", False)),
                       getattr(thread, "notice", "") or "", total)


def has_no_new(read: int, fetched: int, total: int) -> bool:
    """新着なし（既読が取得済み・既知レス数に追いついている）か。

    未取得（fetched=0）は新着の有無が分からないので対象に
    しない。subject等で既知数が取得済みより多い場合も、
    未取得の新着があるので対象にしない。既読が取得済み以上
    でも既知数がそれより多ければ同様。
    """
    if fetched <= 0 or read <= 0:
        return False
    return read >= fetched and read >= total
