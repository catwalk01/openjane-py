"""オートリロードを止める終端判定（Qtなしの純粋ロジック）。

スレッドがこれ以上増えない状態（DAT落ち・過去ログ、5chの
1000レス到達）まで読み込んだら、オートリロードを自動で
切るための判定。書き込み不可判定（tabclose）と同じ材料を
使うが、1000レスは「読み込み済み件数」で見る。subject等で
既知数（res_count）が1000でも本文がまだ途中までしか
読み込まれていない場合は、最後まで取りに行く余地がある
ので終端にしない（取り終えた時点で切れる）。

外部板はレス上限が分からないため、1000レスでは終端に
しない（上限が違う板でまだ増えるスレを誤って止めない）。
DAT落ちは板を問わず終端。
"""

from __future__ import annotations

from .tabclose import RES_LIMIT, res_limit_applies


def terminal_reason(thread) -> str:
    """これ以上増えないスレなら理由、まだ増え得るなら空文字。"""
    if thread is None:
        return ""
    if getattr(thread, "dat_dropped", False) \
            or "DAT落ち" in (getattr(thread, "notice", "") or ""):
        return "DAT落ち"
    loaded = len(getattr(thread, "res_list", None) or ())
    board_url = getattr(thread, "board_url", "") or ""
    if loaded >= RES_LIMIT and board_url \
            and res_limit_applies(board_url):
        return f"{RES_LIMIT}レス到達"
    return ""
