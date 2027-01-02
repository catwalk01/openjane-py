"""スレビューのスクロール位置をレス番号基準で保持する純粋ロジック。

再描画（新着チェック・オートリロード）や画像サムネイル挿入では
文書の高さが変わるため、スクロールバーのピクセル値をそのまま
戻すと見ていたレスがずれる（レイアウト未確定の時点で戻すと
最大値に切り詰められて数十レス戻ることもある）。代わりに
「画面上端にあるレス番号＋そのレス先頭からのずれ」を覚えて、
再描画後に同じレスの同じ位置へ戻す。横スクロールは再描画で
左端へ戻ってしまうため、ピクセル値を併せて覚える。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScrollAnchor:
    """見ていた位置。number が None のときは pixel だけを使う。"""

    number: int | None
    offset: float = 0.0
    pixel: int = 0
    h_pixel: int = 0
    # True なら最新レス（文書末尾）に固定する。新着チェックで
    # 新着があったときは見ていた位置でなく末尾へ移動して保持する
    bottom: bool = False


def _dedupe(
        positions: list[tuple[int, float]],
) -> list[tuple[int, float]]:
    """同じレス番号のアンカーが複数あるスキンでは最初の1つだけ使う。

    スキンの <NUMBER/> が複数回出ると同じ name="resN" が重複する。
    取得側と復元側で違う出現を選ぶと、その分だけ位置がずれる。
    """
    seen: set[int] = set()
    unique = []
    for number, y in positions:
        if number in seen:
            continue
        seen.add(number)
        unique.append((number, y))
    return unique


def pick_scroll_anchor(
        positions: list[tuple[int, float]],
        scroll: float,
        h_pixel: int = 0) -> ScrollAnchor:
    """表示順の (レス番号, Y座標) から上端のレスを選ぶ。

    上端より上にある最後のレス（＝上端で見えているレス）を選び、
    その先頭からのずれを保持する。先頭レスより上にいる場合は
    先頭レスに負のずれで紐付ける（先頭付近で勝手に動かない）。
    """
    pixel = max(0, int(round(scroll)))
    h_pixel = max(0, int(h_pixel))
    positions = _dedupe(positions)
    if not positions:
        return ScrollAnchor(None, 0.0, pixel, h_pixel)
    chosen = positions[0]
    for number, y in positions:
        if y <= scroll + 1:
            chosen = (number, y)
        else:
            break
    return ScrollAnchor(chosen[0], scroll - chosen[1], pixel, h_pixel)


def is_at_bottom(scroll: float, maximum: float,
                 tolerance: float = 4.0) -> bool:
    """スクロールが末尾（最新レス）にあるか。

    末尾にいるとき上端レス（例: 最新212番表示中の上端194番）を
    覚えて再描画で戻すと、新着分だけ最新レスが画面外へ押し出され
    「194番まで戻った」ように見える。末尾にいたら bottom として
    覚え、再描画後も末尾へ張り付けるための判定。文書が画面に
    収まる（maximum=0）ときは末尾扱いにしない（先頭表示のまま）。
    """
    return maximum > 0 and scroll >= maximum - tolerance


def desired_scroll_anchor_value(
        positions: list[tuple[int, float]],
        anchor: ScrollAnchor) -> float | None:
    """スクロール範囲で切り詰める前の、戻したい位置。

    覚えたレスが表示に無い場合（抽出・折りたたみ・NGで消えた等）は
    次の番号のレス、それも無ければ前の番号のレスを基準にする。
    その際のずれは基準レスの表示間隔までに抑える（長いレスの
    途中を見ていたとき、ずれをそのまま足すと次のレスを何件も
    飛び越えてしまうため）。アンカーが取れていない場合は
    ピクセル値をそのまま使う。末尾固定は範囲そのものが目標
    なので None。
    """
    if anchor.bottom:
        return None
    value: float | None = None
    positions = _dedupe(positions)
    if anchor.number is not None and positions:
        by_number = dict(positions)
        if anchor.number in by_number:
            value = by_number[anchor.number] + anchor.offset
        else:
            following = [n for n in by_number if n > anchor.number]
            preceding = [n for n in by_number if n < anchor.number]
            fallback = None
            if following:
                fallback = min(following)
            elif preceding:
                fallback = max(preceding)
            if fallback is not None:
                offset = anchor.offset
                index = [n for n, _y in positions].index(fallback)
                if index + 1 < len(positions):
                    spacing = (positions[index + 1][1]
                               - positions[index][1])
                    offset = min(offset, max(0.0, spacing))
                value = by_number[fallback] + offset
    if value is None:
        value = float(anchor.pixel)
    return max(value, 0.0)


def resolve_scroll_anchor(
        positions: list[tuple[int, float]],
        anchor: ScrollAnchor,
        maximum: float) -> int:
    """戻すスクロール値を現在のスクロール範囲内に収める。"""
    limit = max(0.0, float(maximum))
    if anchor.bottom:
        return int(round(limit))
    value = desired_scroll_anchor_value(positions, anchor)
    return int(round(min(max(value or 0.0, 0.0), limit)))


def scroll_anchor_reached(desired: float | None,
                          maximum: float,
                          document_height: float,
                          viewport_height: float,
                          tolerance: float = 2.0) -> bool:
    """当て直しが目標位置まで届いたか。

    読み込みが遅い再描画では、文書高さは確定していても
    スクロール範囲（maximum）の拡大が遅れ、目標値が小さい
    maximum で切り詰められて先頭付近（2番あたり）に残る
    ことがある。その状態で保留を消すと、後から範囲が広がっても
    誰も当て直さない。maximum が「文書高さ−画面高さ」に
    追いついていない間は未達として保留を残す。

    逆に範囲が文書全体まで広がり切っているなら、目標が
    maximum より先（末尾付近のレス）でも切り詰めが最終位置
    なので到達扱いにする（保留が残り続けないように）。
    """
    if desired is None:
        return True
    limit = max(0.0, float(maximum))
    if desired <= limit + tolerance:
        return True
    expected = max(
        0.0, float(document_height) - float(viewport_height))
    return limit >= expected - tolerance


def centered_scroll_value(scroll: float, cursor_top: float,
                          cursor_height: float,
                          viewport_height: float,
                          minimum: float = 0.0,
                          maximum: float = 0.0) -> int:
    """カーソル（検索一致箇所）が画面中央に来るスクロール値。

    cursor_top / cursor_height はビューポート座標（現在の
    スクロール位置で見えている位置）。ensureCursorVisible は
    一致箇所を画面の上端／下端へ寄せるため、次へ／前へで
    飛ぶたびに該当レスが端に張り付いて前後が読めない。
    中央へ寄せ、文書の先頭・末尾付近では範囲内に収める
    （可能な範囲で中央）。一致箇所自体が画面より高い場合は
    中央寄せで先頭が見切れるため上端合わせにする。
    """
    limit_low = float(minimum)
    limit_high = max(limit_low, float(maximum))
    if viewport_height <= 0:
        return int(round(min(max(scroll, limit_low), limit_high)))
    if cursor_height >= viewport_height:
        value = scroll + cursor_top
    else:
        value = (scroll + cursor_top + cursor_height / 2.0
                 - viewport_height / 2.0)
    return int(round(min(max(value, limit_low), limit_high)))


def scrollbar_range_broken(document_height: float,
                           viewport_height: float,
                           bar_maximum: float,
                           bar_visible: bool) -> bool:
    """文書が画面より高いのにスクロールできない状態か。

    非表示タブ・ペイン切替・分離の最中に再描画（setHtml）や
    サムネイル挿入でレイアウトが変わると、Qt 側のスクロール
    範囲の再計算が古い（小さい）文書サイズや表示前の
    ビューポート寸法を基準にしたまま残り、範囲が0になって
    右のスクロールバーが消え、ホイールも効かなくなることが
    ある（実機報告。原因は推定）。文書がビューポートより
    明らかに高いのに最大値が0、またはバーが隠れている場合を
    「壊れている」とみなして再計算のきっかけにする。
    文書が画面に収まる場合は正常（バーが無くて正しい）。
    """
    if viewport_height <= 0:
        return False  # 表示前は寸法が確定していない
    if document_height <= viewport_height + 1:
        return False  # 収まっているならスクロール不要
    return bar_maximum <= 0 or not bar_visible
