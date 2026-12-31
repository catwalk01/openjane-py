"""ログ検索の時期指定（年単位・月単位・日単位・期間指定）。

入力欄は単位に合わせた表示（年単位は年だけ、月単位は年月だけ）
にして、実際に絞る範囲はここで月初〜月末・年初〜年末へ広げる。
表示と範囲が食い違うと「月単位なのに日まで選ばされる」形に
なって検索しにくいため、範囲計算は表示側と分けてここに置く。
"""

from __future__ import annotations

import calendar
import datetime

PERIOD_MODES = ["全期間", "年単位", "月単位", "日単位", "期間指定"]

# 単位ごとの入力欄の表示形式。選ぶ単位より細かい欄は出さない
PERIOD_FORMATS = {
    "年単位": "yyyy年",
    "月単位": "yyyy/MM",
    "日単位": "yyyy/MM/dd",
    "期間指定": "yyyy/MM/dd",
}


def period_range(mode: str, start: datetime.date,
                 end: datetime.date):
    """時期指定 → (date_from, date_to)。全期間は (None, None)。

    年単位はその年の1/1〜12/31、月単位はその月の1日〜月末
    （うるう年の2月も含む）で、入力した日は範囲に影響しない。
    """
    if mode == "全期間":
        return None, None
    if mode == "年単位":
        return (datetime.date(start.year, 1, 1),
                datetime.date(start.year, 12, 31))
    if mode == "月単位":
        last = calendar.monthrange(start.year, start.month)[1]
        return (datetime.date(start.year, start.month, 1),
                datetime.date(start.year, start.month, last))
    if mode == "日単位":
        return start, start
    return start, end


def period_label(mode: str, start: datetime.date,
                 end: datetime.date) -> str:
    """実際に絞る範囲の表示（入力欄の横に出す）。"""
    date_from, date_to = period_range(mode, start, end)
    if date_from is None:
        return ""
    if date_from == date_to:
        return date_from.strftime("%Y/%m/%d")
    return (f"{date_from.strftime('%Y/%m/%d')}〜"
            f"{date_to.strftime('%Y/%m/%d')}")
