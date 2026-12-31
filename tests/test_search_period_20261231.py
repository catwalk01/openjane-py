"""ログ検索の年単位・月単位がその単位になっていない件。

入力欄が常に年月日表示で、年単位でも日まで選ばされ、
実際にどの範囲で絞るのか見えなかった。2025年を指定
したら2025年全体、月を指定したらその月全体で検索する。
"""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import LogSearch
from openjane.searchperiod import (PERIOD_FORMATS, period_label,
                                   period_range)

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"
D = datetime.date


def test_year_unit_is_whole_year():
    # 入力した月日は範囲に影響しない
    assert period_range("年単位", D(2025, 6, 15), D(2026, 1, 1)) == (
        D(2025, 1, 1), D(2025, 12, 31))
    assert period_label("年単位", D(2025, 6, 15), D(2026, 1, 1)) == \
        "2025/01/01〜2025/12/31"


def test_month_unit_is_whole_month():
    assert period_range("月単位", D(2025, 2, 15), D(2025, 3, 1)) == (
        D(2025, 2, 1), D(2025, 2, 28))
    # うるう年の2月
    assert period_range("月単位", D(2024, 2, 15), D(2024, 3, 1)) == (
        D(2024, 2, 1), D(2024, 2, 29))
    assert period_range("月単位", D(2025, 12, 31), D(2026, 1, 1)) == (
        D(2025, 12, 1), D(2025, 12, 31))
    assert period_label("月単位", D(2025, 2, 15), D(2025, 3, 1)) == \
        "2025/02/01〜2025/02/28"


def test_other_modes():
    assert period_range("全期間", D(2025, 1, 1), D(2025, 2, 1)) == \
        (None, None)
    assert period_label("全期間", D(2025, 1, 1), D(2025, 2, 1)) == ""
    assert period_range("日単位", D(2025, 1, 2), D(2025, 2, 1)) == (
        D(2025, 1, 2), D(2025, 1, 2))
    assert period_range("期間指定", D(2025, 1, 2), D(2025, 2, 1)) == (
        D(2025, 1, 2), D(2025, 2, 1))


def test_input_format_matches_unit():
    # 年単位は年だけ、月単位は年月だけ選ばせる
    assert PERIOD_FORMATS["年単位"] == "yyyy年"
    assert PERIOD_FORMATS["月単位"] == "yyyy/MM"
    body = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    assert "PERIOD_FORMATS.get(mode" in body
    assert "period_range_label" in body
    # 使わない終了日欄は隠す（無効化したまま残さない）
    assert 'self.date_to.setVisible(mode == "期間指定")' in body
    assert 'self.date_from.setVisible(mode != "全期間")' in body


def test_year_search_includes_boundaries(tmp_path):
    board = tmp_path / "2ch" / "雑談系2" / "板A"
    board.mkdir(parents=True)
    lines = [
        "名無し<>sage<>2024/12/31(火) 23:59:59 ID:Aaa<>"
        "コンコンダンス前年<>スレ",
        "名無し<>sage<>2025/01/01(水) 00:00:00 ID:Bbb<>"
        "コンコンダンス年初<>",
        "名無し<>sage<>2025/12/31(水) 23:59:59 ID:Ccc<>"
        "コンコンダンス年末<>",
        "名無し<>sage<>2026/01/01(木) 00:00:00 ID:Ddd<>"
        "コンコンダンス翌年<>",
    ]
    (board / "1700000000.dat").write_bytes(
        "\n".join(lines).encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    date_from, date_to = period_range(
        "年単位", D(2025, 6, 15), D(2025, 6, 15))
    hits = searcher.instant_search(
        "コンコンダンス", scope="body",
        date_from=date_from, date_to=date_to)
    assert sorted(h.res_number for h in hits) == [2, 3]
    date_from, date_to = period_range(
        "月単位", D(2025, 12, 15), D(2025, 12, 15))
    hits = searcher.instant_search(
        "コンコンダンス", scope="body",
        date_from=date_from, date_to=date_to)
    assert [h.res_number for h in hits] == [3]
