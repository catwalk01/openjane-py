"""ログ検索ウィンドウの立ち上げ軽量化の回帰テスト（2027-01-01）。

検索バーから開くと、全板・全ログの走査を表示前にGUIスレッドで
回していたため窓が出るまで固まって見えた。板ツリー・簡易選択の
材料作りはワーカースレッドへ移し、窓を先に出す。全取得ログ・
手動選択は読み込みを待たず検索でき、簡易選択は対象が決まる
まで古い対象／全件で探さない。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Board
from openjane.searchboards import (MODE_ACTIVE, MODE_ALL,
                                   MODE_FAVORITES, MODE_OPEN,
                                   MODE_THREAD_BOARD, BoardChoice,
                                   build_board_panel,
                                   log_board_choices)

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _write_dat(folder: Path, key="1700000000", url=""):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.dat").write_bytes(
        "名無し<><>2026/01/01 ID:X<>本文<>題\n".encode("cp932"))
    if url:
        lines = ["題", "", "1", "0", "", url, "0", "0", "", "",
                 "1", "1", "0"]
        (folder / f"{key}.idx").write_bytes(
            ("\r\n".join(lines) + "\r\n").encode("cp932"))


def test_build_board_panel_matches_real_folders(tmp_path):
    # カテゴリ違いの実フォルダ（URLで寄せる）／ログ無し板／
    # お気に入りの仮Board／過去ログタブ／local://
    _write_dat(tmp_path / "2ch" / "旧カテゴリ" / "板A",
               url="https://a.5ch.io/boarda")
    _write_dat(tmp_path / "2ch" / "カテゴリ" / "板B")
    registry = [
        Board("板A", "https://a.5ch.io/boarda/", "新カテゴリ"),
        Board("板B", "https://b.5ch.io/boardb/", "カテゴリ"),
        Board("ログ無し", "https://c.5ch.io/boardc/", "カテゴリ"),
        Board("", "", "カテゴリ"),  # 空URLは幻板にしない
    ]
    data = build_board_panel(
        log_dir=tmp_path, registry_boards=registry,
        favorite_boards=[Board("", "https://a.5ch.io/boarda/")],
        active_board=Board("板B", "https://b.5ch.io/boardb/",
                           "過去ログ"),
        open_boards=[Board("板A", "https://a.5ch.io/boarda/",
                           "新カテゴリ")],
        thread_board_url="local://2ch/旧カテゴリ/板A")
    tree = dict(data.categories)
    assert tree["お気に入り"][0].board_path == "2ch/旧カテゴリ/板A"
    by_name = {c.name: c for c in tree["新カテゴリ"]}
    assert by_name["板A"].board_path == "2ch/旧カテゴリ/板A"
    cat = {c.name: c for c in tree["カテゴリ"]}
    assert cat["板B"].board_path == "2ch/カテゴリ/板B"
    # ログ無し板は正規の場所を指すだけ（全カテゴリ列挙しない）
    assert cat["ログ無し"].board_path == "2ch/カテゴリ/ログ無し"
    assert data.simple[MODE_ALL] is None
    assert data.simple[MODE_FAVORITES][0].board_path == \
        "2ch/旧カテゴリ/板A"
    assert data.simple[MODE_OPEN][0].board_path == \
        "2ch/旧カテゴリ/板A"
    assert data.simple[MODE_THREAD_BOARD][0].board_path == \
        "2ch/旧カテゴリ/板A"
    # 過去ログタブ（#past-log付きで来る形）も実板へ寄せる
    past = build_board_panel(
        log_dir=tmp_path, registry_boards=registry,
        active_board=Board("板B", "https://b.5ch.io/boardb/#past-log",
                           "過去ログ"))
    assert past.simple[MODE_ACTIVE][0].board_path == \
        "2ch/カテゴリ/板B"


def test_build_board_panel_many_boards_without_logs(tmp_path):
    # 板一覧の全板ごとにフォルダ探しをしない（表引き＋正規の場所）
    registry = [
        Board(f"板{i}", f"https://a.5ch.io/b{i}/", f"カテゴリ{i % 20}")
        for i in range(1000)]
    data = build_board_panel(log_dir=tmp_path,
                             registry_boards=registry)
    total = sum(len(choices) for _title, choices in data.categories)
    assert total == 1000
    assert data.log_choices == ()


def test_log_board_choices_jane_root_and_category_layout(tmp_path):
    # Janeルート指定（Log/2ch）と2chフォルダ自体指定
    _write_dat(tmp_path / "Log" / "2ch" / "カテゴリ" / "板A")
    _write_dat(tmp_path / "カテゴリB" / "板B")
    _write_dat(tmp_path / "旧板")
    paths = {c.board_path for c in log_board_choices(tmp_path)}
    assert paths == {"Log/2ch/カテゴリ/板A", "カテゴリB/板B", "旧板"}


def test_board_url_from_log_does_not_stat_every_idx(tmp_path,
                                                    monkeypatch):
    from openjane.searchboards import _board_url_from_log
    folder = tmp_path / "2ch" / "カテゴリ" / "板"
    folder.mkdir(parents=True)
    for i in range(200):
        lines = ["題", "", "1", "0", "",
                 "https://a.5ch.io/board", "0", "0", "", "",
                 "1", "1", "0"]
        (folder / f"{1700000000 + i}.idx").write_bytes(
            ("\r\n".join(lines) + "\r\n").encode("cp932"))
    calls = []
    real_stat = Path.stat

    def counting_stat(self, *args, **kwargs):
        calls.append(self.name)
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", counting_stat)
    assert _board_url_from_log(folder) == "https://a.5ch.io/board/"
    # 読めた1件＋setting.idb確認程度。全idxをstatしない
    assert len(calls) <= 3


def test_dialog_shows_before_board_scan_wiring():
    dialog = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    # 表示前に全板走査・索引更新を同期で始めない
    init = dialog[dialog.index("def __init__"):
                  dialog.index("def _start_indexing")]
    assert "_fill_board_tree()" not in init
    assert "log_board_choices(" not in dialog
    assert "_start_indexing()" not in init
    # 窓を出した後にワーカースレッドで材料を作る
    assert "板一覧を読み込み中…" in dialog
    assert "QTimer.singleShot(0, self._start_board_load)" in dialog
    assert "build_board_panel(**snapshot)" in dialog
    assert "run_async(self, lambda: build_board_panel" in dialog
    # 簡易選択は対象が決まるまで検索を待つ（全件へ広げない）
    assert "_pending_simple_mode" in dialog
    assert "読み込み後に自動で検索します" in dialog
    # 索引更新は板一覧の読み込み後
    load = dialog[dialog.index("def _start_board_load"):
                  dialog.index("def _invalidate_board_panel")]
    assert load.index("_fill_board_tree(data.categories)") \
        < load.index("self._start_indexing()")
    # 開き直しも同期走査しない
    reopen = dialog[dialog.index("def refresh_on_reopen"):
                    dialog.index("def _hit_colors")]
    assert "_fill_board_tree" not in reopen
    assert "_start_indexing" not in reopen


def test_build_board_panel_does_not_pick_same_name_other_board(tmp_path):
    # 同名でも idx の板URLが別板を指すフォルダは名前だけで
    # 寄せない（別板のログを検索対象にしない）
    _write_dat(tmp_path / "2ch" / "旧カテゴリ" / "板X",
               url="https://b.example/other")
    board = Board("板X", "https://a.example/boardx/", "新カテゴリ")
    data = build_board_panel(log_dir=tmp_path,
                             registry_boards=[board],
                             active_board=board)
    assert data.simple[MODE_ACTIVE][0].board_path == \
        "2ch/新カテゴリ/板X"
    # 別板のフォルダ自体は取得済みログとして選べるまま残る
    rest = dict(data.categories)["取得済みログ"]
    assert [c.board_path for c in rest] == ["2ch/旧カテゴリ/板X"]


def test_build_board_panel_prefers_canonical_folder(tmp_path):
    # 同じ板URLのフォルダがカテゴリ移動前後で2つあるときは
    # 正規の場所を優先する（古いフォルダだけ検索しない）
    _write_dat(tmp_path / "2ch" / "あカテゴリ" / "板A",
               url="https://a.example/boarda")
    _write_dat(tmp_path / "2ch" / "新カテゴリ" / "板A",
               url="https://a.example/boarda")
    board = Board("板A", "https://a.example/boarda/", "新カテゴリ")
    data = build_board_panel(log_dir=tmp_path,
                             registry_boards=[board],
                             active_board=board)
    assert data.simple[MODE_ACTIVE][0].board_path == \
        "2ch/新カテゴリ/板A"


def test_build_board_panel_key_folder_with_subject_only_canonical(
        tmp_path):
    # 正規フォルダが subject.txt だけでも、実ログのある
    # 仮名（板キー）フォルダを見失わない（簡易選択の少数だけ
    # 従来のフォルダ探しへ落とす）
    canon = tmp_path / "2ch" / "新カテゴリ" / "板B"
    canon.mkdir(parents=True)
    (canon / "subject.txt").write_bytes(b"1700000000.dat<>x\n")
    _write_dat(tmp_path / "2ch" / "外部板" / "boardb")
    board = Board("板B", "https://a.example/boardb/", "新カテゴリ")
    data = build_board_panel(log_dir=tmp_path,
                             registry_boards=[board],
                             active_board=board)
    assert data.simple[MODE_ACTIVE][0].board_path == \
        "2ch/外部板/boardb"


def test_build_board_panel_reuses_log_choices(tmp_path):
    # 簡易選択の切り替えでは取得済みログを走査し直さず、
    # 前回の走査結果を渡して再利用できる
    cached = [BoardChoice(name="板A", category="旧カテゴリ",
                          url="https://a.example/boarda/",
                          board_path="2ch/旧カテゴリ/板A")]
    board = Board("板A", "https://a.example/boarda/", "新カテゴリ")
    data = build_board_panel(log_dir=tmp_path,
                             registry_boards=[board],
                             active_board=board,
                             log_choices=cached)
    assert data.simple[MODE_ACTIVE][0].board_path == \
        "2ch/旧カテゴリ/板A"
    assert list(data.log_choices) == cached


def test_dialog_reuses_scan_and_index_on_simple_switch():
    dialog = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    # 簡易選択の切り替えで全ログ走査・索引更新を回し直さない
    # （索引開始は板一覧読み込みの完了・失敗の2経路だけ。
    # 開き直し時の30秒スキップ表示は開始経路ではない）
    assert 'snapshot["log_choices"]' in dialog
    load = dialog[dialog.index("def _start_board_load"):
                  dialog.index("def _invalidate_board_panel")]
    assert load.count("if self._index_start_pending:") == 2
    # 読み込み失敗時は確定済み検索として履歴に残さない
    failed = dialog[dialog.index("def failed(message: str) -> None:",
                                  dialog.index("def _start_board_load")):]
    assert "_search_record_pending = False" in failed[:1200]
    # 前回の読み込み失敗文面を次の読み込み開始で捨てる
    schedule = dialog[dialog.index("def _schedule_board_load"):
                      dialog.index("def _start_board_load")]
    assert '_board_load_error = ""' in schedule
