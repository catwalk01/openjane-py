"""投稿日時・ID欄だけに滑らかな描画指定を当てる。

縦方向だけのヒンティング（PreferVerticalHinting）は小さい
英数字（投稿日時・ID）のギザギザを抑えるが、文書全体へ
当てるとスキンの本文（日本語・AA用フォント・暗い背景）まで
細くギザギザに見えた（実機報告）。本文は Qt 既定の描画に
戻し、日時欄の範囲だけへ文字単位で指定する。

描画側（skin.wrap_date_font）は日時欄の前後に空アンカー
``<a name="ojdatestart"></a>`` / ``<a name="ojdateend"></a>``
を置く。文字を持たないので表示・コピー・検索には出ない。
"""

from __future__ import annotations

DATE_START_MARKER = '<a name="ojdatestart"></a>'
DATE_END_MARKER = '<a name="ojdateend"></a>'
DATE_START_NAME = "ojdatestart"
DATE_END_NAME = "ojdateend"


def date_hint_ranges(markers):
    """(種別, 位置) の並びから日時欄の (開始, 終了) 範囲を作る。

    種別は "start" / "end"。対応しない開始・終了、空範囲、
    逆転した範囲は捨てる（マーカーが落ちても本文へ広げない）。
    """
    ranges = []
    start = None
    for kind, pos in markers or ():
        try:
            pos = int(pos)
        except (TypeError, ValueError, OverflowError):
            continue
        if kind == "start":
            start = pos
        elif kind == "end" and start is not None:
            if pos > start:
                ranges.append((start, pos))
            start = None
    return ranges


def apply_date_hinting(document) -> int:
    """文書内の日時欄だけへ縦ヒンティング＋AA優先を当てる。

    戻り値は当てた範囲数。マーカーが無ければ何もしない。
    """
    markers = []
    block = document.firstBlock()
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            for name in fragment.charFormat().anchorNames():
                if name == DATE_START_NAME:
                    markers.append(("start", fragment.position()))
                elif name == DATE_END_NAME:
                    markers.append(("end", fragment.position()))
            iterator += 1
        block = block.next()
    ranges = date_hint_ranges(markers)
    if not ranges:
        return 0
    from PySide6.QtGui import QFont, QTextCharFormat, QTextCursor
    fmt = QTextCharFormat()
    fmt.setFontHintingPreference(
        QFont.HintingPreference.PreferVerticalHinting)
    fmt.setFontStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    cursor = QTextCursor(document)
    cursor.beginEditBlock()
    try:
        for start, end in ranges:
            cursor.setPosition(start)
            cursor.setPosition(
                end, QTextCursor.MoveMode.KeepAnchor)
            cursor.mergeCharFormat(fmt)
    finally:
        cursor.endEditBlock()
    return len(ranges)
