"""板一覧／お気に入り検索の判定（Qt非依存の純粋ロジック）。

単純な部分一致（大小文字を区別しない）だけ。正規表現や
migemo は使わない（ユーザー指定）。全角／半角の違いだけは
NFKC 正規化で吸収する（「ＶＩＰ」「ｶﾀｶﾅ」と打っても
「VIP」「カタカナ」に当たるように。IME の全角入力で
0件になるのを防ぐ）。
"""

from __future__ import annotations

import unicodedata

from .favorites import Favorite
from .model import Board


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold()


def simple_match(query: str, *texts: str) -> bool:
    """部分一致（大小・全半角区別なし）。空クエリは全て一致。"""
    needle = _normalize((query or "").strip())
    if not needle:
        return True
    return any(needle in _normalize(text) for text in texts)


def board_matches(query: str, board: Board, category: str = "") -> bool:
    return simple_match(query, board.name, board.url,
                        category or board.category)


def favorite_matches(query: str, fav: Favorite) -> bool:
    return simple_match(query, fav.name, fav.board_url, fav.dat_name)
