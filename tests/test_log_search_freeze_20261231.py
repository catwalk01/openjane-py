"""過去ログ検索フリーズ／0件の回帰テスト（2026-12-31）。

検索バーへ入れるだけで固まり、スレタイにある語でも
0件になっていた件。原因は (1) GUIスレッド同期検索で
3文字未満・範囲指定等が全レス fetchall 走査に落ちる、
(2) 索引の dat 削除が全レス走査で再索引が二乗オーダーに
なり索引が完成しない、(3) 壊れた dat 1件で索引全体が
巻き戻る、の複合。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import openjane.search as search_mod
from openjane.search import LogSearch

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _make_logs(tmp_path):
    board = tmp_path / "2ch" / "雑談系2" / "ニュー速(嫌儲)"
    board.mkdir(parents=True)
    dat = (
        "名無し<>sage<>2026/01/01(木) 00:00:00.00 ID:AbCdEfGh<>"
        "本文です ＡＢＣ<>"
        "【悲報】コンコンダンスでバズったホロライブ\n"
        "コテハン<><>2026/01/02(金) 00:01:00.00 ID:XyZ12345<>"
        "宣伝みたいなレス 12345円<>\n"
        "名無し<>sage<>2026/01/03(土) 00:02:00.00 ID:AbCdEfGh<>"
        "別の話題<>\n"
    )
    (board / "1700000000.dat").write_bytes(dat.encode("cp932"))
    other = tmp_path / "2ch" / "雑談系2" / "モ娘（狼）"
    other.mkdir(parents=True)
    (other / "1700000001.dat").write_bytes(
        "名無し<><>2026/01/01 ID:Q<>無関係な本文<>別スレ\n"
        .encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def test_title_hit_with_board_filter(tmp_path):
    # スクショの再現: スレタイにある語を対象板指定で検索
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search(
        "コンコンダンス",
        boards={"2ch/雑談系2/ニュー速(嫌儲)"})
    assert {h.res_number for h in hits} == {1, 2, 3}
    assert searcher.index_stats() == (2, 2)


def test_short_and_operator_queries(tmp_path):
    searcher = _make_logs(tmp_path)
    # 入力途中の1〜2文字（旧: 全レス走査に落ちていた）
    assert searcher.instant_search("コ")
    assert searcher.instant_search("コン")
    # 演算子・フィールド・範囲・日付・区別・フレーズ
    assert len(searcher.instant_search("本文です !宣伝")) == 1
    assert len(searcher.instant_search("話題|宣伝")) == 2
    assert len(searcher.instant_search("name:コテハン")) == 1
    assert len(searcher.instant_search(
        "コンコンダンス", scope="title")) == 3
    assert searcher.instant_search(
        "コンコンダンス", scope="body") == []
    import datetime
    assert len(searcher.instant_search(
        "話題", date_from=datetime.date(2026, 1, 3),
        date_to=datetime.date(2026, 1, 3))) == 1
    assert len(searcher.instant_search('"宣伝みたいな"')) == 1
    # 全角英字の大文字小文字（LIKE事前絞り込みで落とさない）
    assert len(searcher.instant_search("ａｂｃ")) == 1
    assert searcher.instant_search(
        "ａｂｃ", case_sensitive=True) == []
    # ext 定数だけで当たる語・%_ を含む語
    assert searcher.instant_search("ext:dat")
    assert searcher.instant_search("100%_x") == []


def test_cancelled_search_stops(tmp_path):
    searcher = _make_logs(tmp_path)
    assert searcher.instant_search(
        "話題|宣伝", is_cancelled=lambda: True) == []


def test_broken_dat_does_not_block_index(tmp_path, monkeypatch):
    board = tmp_path / "board"
    board.mkdir()
    (board / "1700000000.dat").write_bytes(
        "名無し<><>2026/01/01 ID:A<>正常な本文<>正常スレ\n"
        .encode("cp932"))
    (board / "1700000001.dat").write_bytes(b"BROKEN")
    real_parse = search_mod.parse_dat

    def flaky_parse(raw):
        if raw == b"BROKEN":
            raise ValueError("壊れたdat")
        return real_parse(raw)

    monkeypatch.setattr(search_mod, "parse_dat", flaky_parse)
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    assert searcher.last_index_errors
    assert len(searcher.instant_search("正常な本文")) == 1


def test_reindex_reflects_change_and_delete(tmp_path):
    searcher = _make_logs(tmp_path)
    board = tmp_path / "2ch" / "雑談系2" / "ニュー速(嫌儲)"
    dat_path = board / "1700000000.dat"
    text = dat_path.read_bytes().decode("cp932")
    dat_path.write_bytes(
        text.replace("別の話題", "差し替え後の話題").encode("cp932"))
    searcher.index_all()
    assert len(searcher.instant_search("差し替え後")) == 1
    assert searcher.instant_search("別の話題") == []
    dat_path.unlink()
    searcher.index_all()
    assert searcher.instant_search("コンコンダンス") == []


def test_dialog_search_is_async():
    # GUIスレッド同期検索に戻さない（入力で固まる）
    body = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    run = body[body.index("def _run_search"):]
    run = run[:run.index("def _show_hits")]
    assert "run_async_cancellable" in run
    assert "is_cancelled=is_cancelled" in run
    # 索引状態を0件の理由に含める
    assert "索引を更新中" in body
    assert "索引済み" in body
