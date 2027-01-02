"""ログ検索上限の隣接監査の回帰テスト（2027-01-02）。

上限設定（cf321d9）と contentless 索引（596ed8d）の相互作用で
見つけた分:
- 拡張子の定数 "dat" に当たるだけの語が dat 走査の事前
  絞り込みで落とされ、0件になっていた
- 索引検索のキャンセルが候補バッチの内側で効かず、古い検索が
  上限まで集めて返していた
- 上限値に NaN／Infinity が来ると例外で落ちていた
- 簡易選択で開き直したとき、板一覧の読み込み中・失敗時に
  前回の結果と「上限で打ち切り」表示が残っていた
あわせて、板・時期・タイトル経路でも上限ちょうど／上限+1 の
判定がずれないことを固定する。
"""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import LogSearch

ROOT = Path(__file__).resolve().parents[1]
DIALOG = (ROOT / "src" / "openjane" / "search_dialog.py") \
    .read_text(encoding="utf-8")


def _make_logs(tmp_path, boards):
    """boards: [(板パス, dat名, タイトル, [(日付, 本文)])]"""
    for board_path, dat_name, title, rows in boards:
        folder = tmp_path / board_path
        folder.mkdir(parents=True, exist_ok=True)
        lines = []
        for i, (date, body) in enumerate(rows):
            lines.append(
                f"名無し<>sage<>{date} ID:X{i:07d}<>{body}<>"
                f"{title if i == 0 else ''}")
        (folder / f"{dat_name}.dat").write_bytes(
            ("\n".join(lines) + "\n").encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def _rows(count, body="共通の検索語です",
          date="2026/01/15(木) 00:00:00"):
    return [(date, f"{body}{i}") for i in range(count)]


def test_ext_constant_term_hits_via_scan(tmp_path):
    # 本文・タイトル・板名のどこにも "dat" は無いが、拡張子の
    # 定数に当たるので全レスがヒットするはず（候補側は
    # 「全行一致」と判定しているのに、dat走査の事前絞り込みが
    # 生バイト列に無いとして落としていた）
    searcher = _make_logs(tmp_path, [
        ("2ch/カテ/板A", "1700000000", "普通の題", _rows(11))])
    assert len(searcher.instant_search("dat", limit=11)) == 11
    assert len(searcher.instant_search("dat", limit=10)) == 10
    assert len(searcher.instant_search("da", limit=11)) == 11
    # OR の片側だけが拡張子定数でも落とさない
    assert len(searcher.instant_search(
        "dat|存在しない語句", limit=11)) == 11


def test_indexed_cancel_inside_candidate_batch(tmp_path):
    # 入力が進んだ古い検索は、候補バッチの途中でも止まって
    # 空を返す（上限まで集めた結果を返さない）
    searcher = _make_logs(tmp_path, [
        ("2ch/カテ/板A", "1700000000", "普通の題", _rows(30))])
    calls = [0]

    def is_cancelled():
        calls[0] += 1
        return calls[0] > 4

    assert searcher.instant_search(
        "共通の検索語", limit=11,
        is_cancelled=is_cancelled) == []


def test_non_finite_limit_falls_back_to_default(tmp_path):
    searcher = _make_logs(tmp_path, [
        ("2ch/カテ/板A", "1700000000", "普通の題", _rows(11))])
    for limit in (float("nan"), float("inf"), float("-inf")):
        assert len(searcher.instant_search(
            "共通の検索語", limit=limit)) == 11


def test_limit_boundary_board_date_title(tmp_path):
    # ダイアログは上限+1件を要求し、返りが上限を超えたら
    # 打ち切りと判定する。板・時期・タイトルの各経路で
    # ちょうど上限なら上限件、上限+1あれば上限+1件返ること
    searcher = _make_logs(tmp_path, [
        ("2ch/カテ/板A", "1700000000", "普通の題",
         _rows(10)),
        ("2ch/カテ/板B", "1700000001", "普通の題",
         _rows(11, date="2025/06/15(日) 00:00:00")),
        ("2ch/カテ/板A", "1700000002", "共通の検索語の題",
         _rows(11, body="無関係な本文",
               date="2026/02/15(日) 00:00:00"))])
    # 板絞り込み: 板Aは本文10＋タイトル11=21件
    assert len(searcher.instant_search(
        "共通の検索語", limit=11,
        boards={"2ch/カテ/板B"})) == 11
    assert len(searcher.instant_search(
        "共通の検索語", limit=11,
        boards={"2ch/カテ/板A"},
        date_from=datetime.date(2026, 1, 1),
        date_to=datetime.date(2026, 1, 31))) == 10
    # 時期絞り込み: 2025年は11件ちょうど
    assert len(searcher.instant_search(
        "共通の検索語", limit=11,
        date_from=datetime.date(2025, 1, 1),
        date_to=datetime.date(2025, 12, 31))) == 11
    assert len(searcher.instant_search(
        "共通の検索語", limit=12,
        date_from=datetime.date(2025, 1, 1),
        date_to=datetime.date(2025, 12, 31))) == 11
    # タイトルのみ: 11件
    assert len(searcher.instant_search(
        "共通の検索語", limit=11, scope="title")) == 11
    assert len(searcher.instant_search(
        "共通の検索語", limit=12, scope="title")) == 11
    assert len(searcher.instant_search(
        "title:共通の検索語", limit=11)) == 11


def test_reopen_simple_mode_clears_stale_results():
    # 簡易選択で開き直すと板一覧の読み込みが終わるまで検索
    # できない。その間（と読み込み失敗時）に前回の結果と
    # 「上限で打ち切り」表示が残らないよう、対象が決まる前に
    # 結果を消して読み込み中であることを出す
    apply_mode = DIALOG[DIALOG.index("def _apply_simple_mode"):
                        DIALOG.index("def _selected_tree_choices")]
    pending = apply_mode[apply_mode.index(
        "# 簡易選択は現在の板"):]
    assert "self._clear_results()" in pending
    assert "板一覧を読み込み中です" in pending
