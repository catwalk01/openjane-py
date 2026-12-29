"""タブ一括クローズの対象判定（Qtなしの純粋ロジック）。

書き込み不可判定はタブ色（tabcolorops）と共通にし、
「色は書き込み不可なのに一括クローズで残る／逆」を防ぐ。
1000レス到達の扱いは >>Nへレス可否（anchorreply）とも揃え、
5ch.io系だけ書き込み不可とする（上限が違う外部板で
書けるスレを灰色にしたり一括クローズしたりしない）。
"""

from __future__ import annotations

from urllib.parse import urlsplit

# 1000レス到達で書き込み不可（5chのスレ上限）
RES_LIMIT = 1000


def res_limit_applies(board_url: str) -> bool:
    """1000レス上限が効く板か（5ch.io系のみ）。"""
    return _res_limit_applies(board_url)


def _res_limit_applies(board_url: str) -> bool:
    if not board_url:
        return True  # URL不明の旧呼び出し互換
    host = urlsplit(
        board_url if "://" in board_url
        else f"//{board_url}").hostname or ""
    return host == "5ch.io" or host.endswith(".5ch.io")


def is_write_ng(dat_dropped: bool, notice: str, total: int,
                board_url: str = "") -> bool:
    """DAT落ち（過去ログ）か5chの1000レス到達なら書き込み不可。"""
    return bool(dat_dropped) or "DAT落ち" in (notice or "") \
        or (total >= RES_LIMIT and _res_limit_applies(board_url))


def thread_total(thread) -> int:
    return max(getattr(thread, "res_count", 0) or 0,
               len(getattr(thread, "res_list", None) or []))


def thread_is_write_ng(thread, total: int | None = None) -> bool:
    if total is None:
        total = thread_total(thread)
    return is_write_ng(bool(getattr(thread, "dat_dropped", False)),
                       getattr(thread, "notice", "") or "", total,
                       getattr(thread, "board_url", "") or "")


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
