"""「このレスを全部選択」の範囲計算（Qtに触らない純粋ロジック）。

描画側（skin.py）は各レスの前後に空アンカー
``<a name="ojresstartN"></a>`` / ``<a name="ojresendN"></a>``
を置く。文字を持たないので表示・コピー・検索には出ない。
文書側でそのアンカー位置が取れればそれが正確な境界になる。
空アンカーが Qt 側で落ちた場合に備え、レス番号アンカー
（name="resN" / href="resnum:N"）位置からの推定も用意する。
どちらも表示済み文書（NGあぼーん・ReplaceStr 適用後）の
位置だけを使うので、伏せた内容が選択・コピーに漏れない。
"""

from __future__ import annotations

import re

# 描画側が置く境界マーカー（skin.py と共有する書式）
RES_START_MARKER = '<a name="ojresstart{number}"></a>'
RES_END_MARKER = '<a name="ojresend{number}"></a>'
RES_MARKER_RE = re.compile(
    r'<a name="ojresstart(\d+)"></a>(.*?)'
    r'<a name="ojresend\1"></a>', re.DOTALL)

# 選択範囲の前後から落とす区切り文字（本文中の空白は残す）
_EDGE_SEPARATORS = " \t\r\n\u2028\u2029"


def res_selection_range(entries, number: int, doc_end: int,
                        text: str = ""):
    """表示順のレス境界一覧から number の選択範囲を決める。

    entries は (レス番号, 開始位置|None, 終了位置|None,
    番号アンカー位置|None, 番号のあるブロック開始位置|None)
    の並び（表示順）。開始／終了は境界マーカー位置で、
    取れなければ番号アンカーから推定する:

    - 開始: 番号より前に名前等があるスキンではブロック先頭
      （ただし前レスのアンカー以前へは遡らない＝前レス本文を
      巻き込まない。先頭レスでブロックが文書先頭のときは
      スレタイを巻き込まないよう番号位置から）
    - 終了: 次の表示レスの開始（無ければ文書末尾）

    text（文書プレーンテキスト）があれば前後の区切り文字を
    落とす。対象が表示に無い・範囲が空なら None。
    """
    entries = list(entries or ())
    index = next((i for i, e in enumerate(entries)
                  if e[0] == number), None)
    if index is None:
        return None
    _num, start, end, anchor, block = entries[index]
    if start is None:
        if anchor is None:
            return None
        prev_anchor = entries[index - 1][3] if index else None
        if block is not None and block < anchor and (
                (prev_anchor is not None and block > prev_anchor)
                or (prev_anchor is None and block > 0)):
            start = block
        else:
            start = anchor
    if end is None:
        end = doc_end
        for nxt in entries[index + 1:]:
            cand = nxt[1] if nxt[1] is not None else nxt[3]
            if cand is not None and cand > start:
                end = cand
                break
    start = max(0, min(int(start), int(doc_end)))
    end = max(start, min(int(end), int(doc_end)))
    if text:
        # text は文書位置と1対1のはずだが、ずれても落とさない
        limit = min(end, len(text))
        while start < limit and text[start] in _EDGE_SEPARATORS:
            start += 1
        while end > start and end <= len(text) \
                and text[end - 1] in _EDGE_SEPARATORS:
            end -= 1
    if end <= start:
        return None
    return (start, end)


def res_number_at_position(entries, position: int, doc_end: int,
                           text: str = ""):
    """文書位置 position を含むレス番号（無ければ None）。

    スレタイ・しおり・新着区切り等、レスの外を右クリック
    したときは None にして、別レスの選択項目を出さない。
    """
    for entry in entries or ():
        rng = res_selection_range(entries, entry[0], doc_end, text)
        if rng is not None and rng[0] <= position < rng[1]:
            return entry[0]
    return None
