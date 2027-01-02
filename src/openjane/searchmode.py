"""ログ検索の方式（索引／走査）の設定値の正規化。

索引方式は事前インデックス式のDB検索で、構築に時間と容量が
かかる代わりに構築後の検索が速い。走査方式は索引を作らず
検索のたびに dat を直接走査するので、索引の容量はゼロで
構築待ちも無い代わり、検索1回ごとの待ちは長くなる。
外部の検索バイナリには依存せず、走査も内蔵実装で行う。
"""

from __future__ import annotations

MODE_INDEX = "index"
MODE_SCAN = "scan"
DEFAULT_LOG_SEARCH_MODE = MODE_INDEX

# 設定画面の選択肢（表示名, 値）
LOG_SEARCH_MODES = (
    ("索引方式（事前インデックス）", MODE_INDEX),
    ("走査方式（索引なし・毎回dat走査）", MODE_SCAN),
)


def sanitize_log_search_mode(value) -> str:
    """手編集config等でも安全な検索方式へ寄せる。"""
    if isinstance(value, str) \
            and value.strip().lower() == MODE_SCAN:
        return MODE_SCAN
    return MODE_INDEX


def log_search_mode(settings) -> str:
    return sanitize_log_search_mode(
        getattr(settings, "log_search_mode",
                DEFAULT_LOG_SEARCH_MODE))
