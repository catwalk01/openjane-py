"""ログ検索の結果上限（設定値の正規化）。"""

from __future__ import annotations

import math

DEFAULT_LOG_SEARCH_LIMIT = 300
MIN_LOG_SEARCH_LIMIT = 10
MAX_LOG_SEARCH_LIMIT = 5000


def sanitize_log_search_limit(value) -> int:
    """手編集config等でも安全な検索上限へ寄せる。"""
    if isinstance(value, bool) or not isinstance(
            value, (int, float)):
        return DEFAULT_LOG_SEARCH_LIMIT
    if isinstance(value, float) and not math.isfinite(value):
        return DEFAULT_LOG_SEARCH_LIMIT
    return max(MIN_LOG_SEARCH_LIMIT,
               min(MAX_LOG_SEARCH_LIMIT, int(value)))


def log_search_limit(settings) -> int:
    return sanitize_log_search_limit(
        getattr(settings, "log_search_limit",
                DEFAULT_LOG_SEARCH_LIMIT))
