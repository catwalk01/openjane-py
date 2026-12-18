"""板一覧／お気に入り検索の判定（Qt非依存の純粋ロジック）。

単純な部分一致（大小文字を区別しない）だけ。正規表現や
migemo は使わない（ユーザー指定）。
"""

from __future__ import annotations

from .favorites import Favorite
from .model import Board


def simple_match(query: str, *texts: str) -> bool:
    """部分一致（大小文字区別なし）。空クエリは全て一致。"""
    needle = (query or "").strip().casefold()
    if not needle:
        return True
    return any(needle in (text or "").casefold() for text in texts)


def board_matches(query: str, board: Board, category: str = "") -> bool:
    return simple_match(query, board.name, board.url,
                        category or board.category)


def favorite_matches(query: str, fav: Favorite) -> bool:
    return simple_match(query, fav.name, fav.board_url, fav.dat_name)
