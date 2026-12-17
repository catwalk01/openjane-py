"""重ねポップアップの段数・循環・閉じ方の純粋ロジック。

Jane のようにポップアップの中の >>N / ID / 画像・動画リンクへ
ホバーすると子ポップアップを重ねる。Qt に触らない判定だけを
ここへ分離し、ヘッドレスでテストできるようにする。
"""

from __future__ import annotations

# 親（スレ表示からの1段目）を含めた最大段数。これ以上は
# ホバーしても開かない（循環と画面占有の防止）
MAX_POPUP_DEPTH = 5

# 親から子へマウスを移す途中で閉じないための猶予（ms）
POPUP_CLOSE_GRACE_MS = 350


def popup_chain_allows(chain_keys, key, level: int) -> bool:
    """level 段目に key のポップアップを開いてよいか。

    chain_keys は現在開いている段ごとのキー（親から順）。
    同じキーが祖先（level より上）に既にあれば循環なので
    開かない。同じ段に同じキーが開いている場合も作り直さない。
    """
    if level < 0 or level >= MAX_POPUP_DEPTH:
        return False
    if key is not None and key in list(chain_keys)[:level + 1]:
        return False
    return True


def deepest_level_at(geometries, pos, margin: int = 4) -> int:
    """カーソルが入っている最も深い段を返す（無ければ -1）。

    geometries は段ごとの (x, y, width, height) か None の列、
    pos は (x, y)。段が重なっているときは深い段を優先する。
    """
    px, py = pos
    deepest = -1
    for level, geo in enumerate(geometries):
        if geo is None:
            continue
        x, y, width, height = geo
        if x - margin <= px < x + width + margin \
                and y - margin <= py < y + height + margin:
            deepest = level
    return deepest


def levels_to_close(geometries, pos, margin: int = 4) -> int:
    """猶予タイマー満了時に閉じ始める段を返す。

    カーソルがどの段にも無ければ全段（0から）、段 i の中に
    あればそれより深い段だけ（i+1から）を閉じる。戻り値が
    段数以上なら何も閉じない。
    """
    return deepest_level_at(geometries, pos, margin) + 1
