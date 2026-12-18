"""Everything式検索・正規表現検索のテスト（datフォルダ内のみ）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.query import parse_query
from openjane.search import LogSearch


def _make_logs(tmp_path):
    board = tmp_path / "news4vip"
    board.mkdir()
    dat = (
        "名無し<>sage<>2026/01/01(木) 00:00:00.00 ID:AbCdEfGh<>テスト本文です<>テストスレ\n"
        "コテハン<><>2026/01/01(木) 00:01:00.00 ID:XyZ12345<>宣伝みたいなレス 12345円<>\n"
        "名無し<>sage<>2026/01/01(木) 00:02:00.00 ID:AbCdEfGh<>別の話題<>\n"
    )
    (board / "1700000000.dat").write_bytes(dat.encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def test_query_operators():
    q = parse_query("テスト !宣伝")
    assert q.matches({"body": "テスト本文"})
    assert not q.matches({"body": "テストと宣伝"})
    q = parse_query("りんご|みかん")
    assert q.matches({"body": "みかん"})
    assert not q.matches({"body": "バナナ"})
    q = parse_query("title:テスト")
    assert q.matches({"title": "テストスレ", "body": "無関係"})
    assert not q.matches({"title": "別スレ", "body": "テスト"})


def test_instant_search(tmp_path):
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search("テスト本文")
    assert len(hits) == 1 and hits[0].res_number == 1
    hits = searcher.instant_search("name:コテハン")
    assert len(hits) == 1 and hits[0].res_number == 2
    hits = searcher.instant_search("id:AbCdEfGh")
    assert len(hits) == 2
    hits = searcher.instant_search("話題|宣伝")
    assert len(hits) == 2
    hits = searcher.instant_search("title:テストスレ")
    assert len(hits) == 3


def test_regex_search(tmp_path):
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search(r"\d+円", regex_mode=True)
    assert len(hits) == 1 and hits[0].res_number == 2
    hits = searcher.instant_search(r"ID:[A-Za-z]{8}", regex_mode=True)
    assert len(hits) == 2  # 数字混じりのIDは除外
    hits = searcher.instant_search(r"本文|話題", regex_mode=True)
    assert len(hits) == 2
    # 空白入り・全角｜でも選択として効く（スレ内検索と同じ）
    for query in (r"本文 | 話題", r"本文｜話題", r"(本文|話題)+"):
        hits = searcher.instant_search(query, regex_mode=True)
        assert len(hits) == 2, query
    # 演算子モードのORも全角｜を受け付ける（正規表現とは別物）
    assert parse_query("りんご｜みかん").matches({"body": "みかん"})
    hits = searcher.instant_search("話題｜宣伝")
    assert len(hits) == 2


def test_search_threads(tmp_path):
    searcher = _make_logs(tmp_path)
    rows = searcher.search_threads("テスト")
    assert len(rows) == 1 and rows[0][2] == "テストスレ"


def test_empty_alternatives_and_no_term_query(tmp_path):
    # ログ検索でも空の選択肢で全件一致にしない（スレ内検索と
    # 同じ正規化）。「|」「!」だけは理由付きで例外にし、
    # ダイアログが検索エラーとして表示する
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search("本文|", regex_mode=True)
    assert len(hits) == 1 and hits[0].res_number == 1
    hits = searcher.instant_search("|話題", regex_mode=True)
    assert len(hits) == 1 and hits[0].res_number == 3
    hits = searcher.instant_search("話題|", regex_mode=False)
    assert len(hits) == 1 and hits[0].res_number == 3
    for query, regex_mode in (("|", True), ("｜", True),
                              ("|", False), ("!", False)):
        try:
            parse_query(query, regex_mode=regex_mode)
        except Exception as exc:
            assert str(exc), query
        else:
            raise AssertionError(query)
