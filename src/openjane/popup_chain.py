"""重ねポップアップの段数・循環・閉じ方の純粋ロジック。

Jane のようにポップアップの中の >>N / ID / 画像・動画リンクへ
ホバーすると子ポップアップを重ねる。Qt に触らない判定だけを
ここへ分離し、ヘッドレスでテストできるようにする。
"""

from __future__ import annotations

import html as _html
import re
from urllib.parse import urlparse

# 親（スレ表示からの1段目）を含めた最大段数。これ以上は
# ホバーしても開かない（循環と画面占有の防止）
MAX_POPUP_DEPTH = 5

# 親から子へマウスを移す途中で閉じないための猶予（ms）。
# これは上限で、遠くへ離れたら下の間隔で判定して早く閉じる。
# 以前は近傍に居るたび猶予を張り直していたため、親の中で
# 子の近傍に居続けると子が無期限に残り、閉じる反応が遅い
# ときがあった（2026-12-29 実機報告、原因はコード確認済み）
POPUP_CLOSE_GRACE_MS = 350

# 猶予中のカーソル位置判定間隔（ms）
POPUP_CLOSE_POLL_MS = 50

# この距離（px）より遠くへ離れたら猶予満了を待たず閉じる
POPUP_CLOSE_NEAR_PX = 96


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


def popup_key_identity(key):
    """循環判定用の対象同一性。(thread id, 対象, レス数) 形式の
    キーからレス数を落とし、数字キー表示（reskey:N）と
    アンカー表示（#resN）を同じ対象として揃える。

    レス数を含めたままだと、ポップアップ表示中にスレが更新
    されただけで同じ ID・同じレスを子段に重ね直せてしまう。
    """
    if isinstance(key, tuple) and key and key[0] == "resurl":
        # レスURLは板・スレ・レス範囲までが対象同一性。
        # 先頭2要素に潰すと同板の別スレへの子ポップアップが
        # 循環扱いで無言で開かなかった
        return key
    if isinstance(key, tuple) and len(key) >= 2:
        target = str(key[1])
        if target.startswith("reskey:"):
            target = f"#res{target[7:]}"
        return (key[0], target)
    return key


def popup_ancestor_allows(chain_keys, key, level: int) -> bool:
    """level 段目に開いてよいか（祖先との循環だけを見る）。

    同じ段の差し替え（スレ更新後に同じリンクをホバーし直して
    作り直す等）はここでは止めない。同じ段に同じものが表示中
    かどうかの判定は呼び出し側が先に行う。

    IDポップアップだけは例外で、祖先に同じIDがあっても子段に
    開ける。IDポップアップ内のIDや、アンカー先レスから戻った
    同じIDへホバーしても無反応だと、ポップアップ先から辿れ
    なくなる（2026-12-22 実機報告）。無限に重なることは
    MAX_POPUP_DEPTH で止まる。
    """
    if level < 0 or level >= MAX_POPUP_DEPTH:
        return False
    identity = popup_key_identity(key)
    if isinstance(identity, tuple) and len(identity) >= 2 \
            and str(identity[1]).startswith("id:"):
        return True
    return all(popup_key_identity(ancestor) != identity
               for ancestor in list(chain_keys)[:level])


def internal_res_number(url_text: str) -> int | None:
    """スレ内アンカー（#resN）ならレス番号、違えば None。

    外部URLの断片がたまたま #res42 でもスレ内ジャンプに
    化けないよう、http/https/mailto 等のスキーム付きは除く。
    """
    if not url_text:
        return None
    try:
        parsed = urlparse(url_text)
    except ValueError:
        return None
    if parsed.scheme:
        return None
    fragment = parsed.fragment
    if fragment.startswith("res") and fragment[3:].isdigit():
        return int(fragment[3:])
    return None


def is_image_popup_url(url_text: str, exts) -> bool:
    """画像直リンクか。クエリ・断片付き（a.jpg?x=1#y）も拾う。"""
    try:
        path = urlparse(url_text or "").path
    except ValueError:
        return False
    return path.lower().endswith(tuple(exts))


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


def _near_geometry(geo, pos, margin: int) -> bool:
    if geo is None:
        return False
    x, y, width, height = geo
    return x - margin <= pos[0] < x + width + margin \
        and y - margin <= pos[1] < y + height + margin


def popup_close_decision(geometries, pos, expired: bool,
                         near_px: int = POPUP_CLOSE_NEAR_PX):
    """猶予中の判定。閉じ始める段、待つなら None を返す。

    カーソルが最深段の中なら段数（何も閉じない）。閉じる
    対象の段から遠く離れていれば猶予満了を待たず閉じる。
    近傍（親→子へ移る途中）では猶予満了まで待つが、満了
    したら近傍でも閉じる（無期限に延ばさない）。
    """
    close_from = levels_to_close(geometries, pos)
    if close_from >= len(geometries):
        return close_from
    if expired:
        return close_from
    if close_from == 0:
        near = any(_near_geometry(geo, pos, near_px)
                   for geo in geometries)
    else:
        near = _near_geometry(
            geometries[close_from], pos, near_px)
    return None if near else close_from


def levels_to_close(geometries, pos, margin: int = 4) -> int:
    """猶予タイマー満了時に閉じ始める段を返す。

    カーソルがどの段にも無ければ全段（0から）、段 i の中に
    あればそれより深い段だけ（i+1から）を閉じる。戻り値が
    段数以上なら何も閉じない。
    """
    return deepest_level_at(geometries, pos, margin) + 1


# ブロック要素の終わり・<br> はコピー時に改行として残す
_POPUP_BLOCK_END = re.compile(
    r"</(?:p|div|dd|dt|li|tr|h[1-6]|blockquote)>", re.IGNORECASE)
_POPUP_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_POPUP_TAG = re.compile(r"<[^>]*>")
_POPUP_STYLE_SCRIPT = re.compile(
    r"<(style|script)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)


def popup_plain_text(html_text: str) -> str:
    """ポップアップ表示HTMLをコピー用プレーンテキストへ。

    表示済みHTML（NGあぼーん・ReplaceStr適用後）から作るので、
    伏せた名前・本文・URLがコピーで漏れることはない。
    <br>とブロック要素の区切りは改行にし、行末空白と
    3つ以上の連続改行は詰める。
    """
    text = _POPUP_STYLE_SCRIPT.sub("", html_text or "")
    text = _POPUP_BR.sub("\n", text)
    text = _POPUP_BLOCK_END.sub("\n", text)
    text = _POPUP_TAG.sub("", text)
    text = _html.unescape(text)
    lines = [line.rstrip() for line in text.split("\n")]
    out: list[str] = []
    for line in lines:
        if not line.strip() and (not out or not out[-1].strip()):
            continue
        out.append(line)
    return "\n".join(out).strip("\n")


def popup_copy_text(selected: str, plain: str) -> str:
    """コピー対象: 選択範囲があれば選択、無ければ本文全体。"""
    return selected if selected else plain


def popup_res_segments(html_text: str, plain: str) -> dict:
    """ポップアップHTML内のレス境界マーカーから選択範囲を作る。

    戻り値は {レス番号: (開始位置, 長さ)}。位置は plain
    （popup_plain_text で作ったコピー用テキスト）内の文字位置。
    表示済みHTML（NGあぼーん・ReplaceStr適用後）だけから
    作るので、伏せた内容は選択対象に入らない。同じレスが
    複数回出る場合は最初の1つ。plain 内で見つからない
    セグメントは落とす（ずれた位置を選択しない）。
    """
    from .resselect import RES_MARKER_RE
    segments: dict[int, tuple[int, int]] = {}
    cursor = 0
    for match in RES_MARKER_RE.finditer(html_text or ""):
        number = int(match.group(1))
        if number in segments:
            continue
        segment = popup_plain_text(match.group(2))
        if not segment:
            continue
        found = (plain or "").find(segment, cursor)
        if found < 0:
            continue
        segments[number] = (found, len(segment))
        cursor = found + len(segment)
    return segments
