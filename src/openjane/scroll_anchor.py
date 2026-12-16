"""スレビューのスクロール位置をレス番号基準で保持する純粋ロジック。

再描画（新着チェック・オートリロード）や画像サムネイル挿入では
文書の高さが変わるため、スクロールバーのピクセル値をそのまま
戻すと見ていたレスがずれる（レイアウト未確定の時点で戻すと
最大値に切り詰められて数十レス戻ることもある）。代わりに
「画面上端にあるレス番号＋そのレス先頭からのずれ」を覚えて、
再描画後に同じレスの同じ位置へ戻す。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScrollAnchor:
    """見ていた位置。number が None のときは pixel だけを使う。"""

    number: int | None
    offset: float = 0.0
    pixel: int = 0


def pick_scroll_anchor(
        positions: list[tuple[int, float]],
        scroll: float) -> ScrollAnchor:
    """表示順の (レス番号, Y座標) から上端のレスを選ぶ。

    上端より上にある最後のレス（＝上端で見えているレス）を選び、
    その先頭からのずれを保持する。先頭レスより上にいる場合は
    先頭レスに負のずれで紐付ける（先頭付近で勝手に動かない）。
    """
    pixel = max(0, int(round(scroll)))
    if not positions:
        return ScrollAnchor(None, 0.0, pixel)
    chosen = positions[0]
    for number, y in positions:
        if y <= scroll + 1:
            chosen = (number, y)
        else:
            break
    return ScrollAnchor(chosen[0], scroll - chosen[1], pixel)


def resolve_scroll_anchor(
        positions: list[tuple[int, float]],
        anchor: ScrollAnchor,
        maximum: float) -> int:
    """再描画後の (レス番号, Y座標) から戻すスクロール値を決める。

    覚えたレスが表示に無い場合（抽出・折りたたみ・NGで消えた等）は
    次の番号のレス、それも無ければ前の番号のレスを基準にする。
    アンカーが取れていない場合はピクセル値をそのまま使う。
    どちらもスクロール範囲内に収める。
    """
    limit = max(0.0, float(maximum))
    value: float | None = None
    if anchor.number is not None and positions:
        by_number = dict(positions)
        if anchor.number in by_number:
            value = by_number[anchor.number] + anchor.offset
        else:
            following = [n for n in by_number if n > anchor.number]
            preceding = [n for n in by_number if n < anchor.number]
            if following:
                value = by_number[min(following)] + anchor.offset
            elif preceding:
                value = by_number[max(preceding)] + anchor.offset
    if value is None:
        value = float(anchor.pixel)
    return int(round(min(max(value, 0.0), limit)))
