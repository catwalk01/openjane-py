"""ログ検索上限の隣接監査（2回目）の回帰テスト（2027-01-02）。

65cad18（上限の隣接修正4件）の周辺経路を再監査して見つけた分:
- 簡易選択へ切り替えたとき、前の条件で実行中だった検索が
  完了して、消したはずの前回結果と「上限で打ち切り」表示を
  戻していた（板一覧の読み込み失敗時も残る）
- 全取得ログ・手動選択で開き直すと、再検索が終わるまで
  前回の結果と打ち切り表示が残っていた（閉じている間に
  上限設定を変えると古い上限の表示になる）
- ext:txt のような定数 "dat" に当たらない語が、0件のために
  dat 全走査へ落ちていた（!ext:dat も同じ）
- 板一覧の読み込み失敗表示が索引更新の失敗（空き容量不足等）
  を上書きして消していた
- Enter確定の履歴記録が、完了までに編集された未実行の語を
  記録していた
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import LogSearch

ROOT = Path(__file__).resolve().parents[1]
DIALOG = (ROOT / "src" / "openjane" / "search_dialog.py") \
    .read_text(encoding="utf-8")


def _body(start, end):
    return DIALOG[DIALOG.index(start):DIALOG.index(end)]


def _make_logs(tmp_path, count=11):
    folder = tmp_path / "2ch" / "カテ" / "板A"
    folder.mkdir(parents=True)
    lines = []
    for i in range(count):
        lines.append(
            f"名無し<>sage<>2026/01/15(木) 00:00:00 "
            f"ID:X{i:07d}<>共通の検索語です{i}<>"
            f"{'普通の題' if i == 0 else ''}")
    (folder / "1700000000.dat").write_bytes(
        ("\n".join(lines) + "\n").encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def test_impossible_ext_term_does_not_scan_all_dat(tmp_path):
    # 拡張子は定数 "dat" なので、当たらない ext: 語は
    # 0件が確定する。dat 走査へ落とすと、上限を小さくしても
    # 0件のために全ログを解析してしまう
    searcher = _make_logs(tmp_path)
    scanned = []
    original = searcher._scan_search

    def spy(*args, **kwargs):
        scanned.append(True)
        return original(*args, **kwargs)

    searcher._scan_search = spy
    assert searcher.instant_search("ext:txt", limit=11) == []
    assert searcher.instant_search("ext:datx", limit=11) == []
    assert searcher.instant_search("!ext:dat", limit=11) == []
    assert searcher.instant_search(
        "ext:DA", limit=11, case_sensitive=True) == []
    assert searcher.instant_search(
        "ext:txt 共通の検索語", limit=11) == []
    # OR の片側が不可能でも、もう片側は索引で答える
    assert len(searcher.instant_search(
        "ext:txt|共通の検索語", limit=11)) == 11
    assert not scanned
    # 当たる ext: 語は従来通り全レスに当たる
    assert len(searcher.instant_search("ext:dat", limit=11)) == 11
    assert len(searcher.instant_search(
        "ext:da", limit=11, case_sensitive=True)) == 11
    assert len(searcher.instant_search("ext:DA", limit=11)) == 11


def test_clearing_results_invalidates_running_search():
    # 結果を消す経路（簡易選択の読み込み待ち・空クエリ・
    # 検索エラー・開き直し）では、実行中の古い検索の完了が
    # 結果と打ち切り表示を戻さないよう世代を進めて止める
    clear = _body("def _clear_results", "def _show_hits")
    assert "self._invalidate_search()" in clear
    invalidate = _body("def _invalidate_search",
                       "def _clear_results")
    assert "_search_generation" in invalidate
    assert "cancel.set()" in invalidate


def test_target_change_invalidates_running_search():
    # 対象の差し替え（簡易選択・追加・削除・読み込み完了）
    # でも、前の対象で走っていた検索の完了を捨てる
    targets = _body("def _set_targets", "def _sync_simple_radios")
    assert "self._invalidate_search()" in targets


def test_reopen_clears_stale_results_in_every_mode():
    # 全取得ログ・手動選択でも、開き直した時点で前回の
    # 結果と打ち切り表示を消す（モード分岐より前で消す）
    reopen = _body("def refresh_on_reopen", "def _hit_colors")
    assert reopen.index("self._clear_results()") < \
        reopen.index("if self._board_mode == MODE_CUSTOM:")
    assert "self.count_label.setText(self._index_note())" in reopen


def test_board_panel_invalidate_clears_results():
    # ログ一括削除の無効化単体でも、表示中の結果と実行中の
    # 検索を捨てる（消した本文が戻らない）
    invalidate = _body("def _invalidate_board_panel",
                       "def _set_panel_loading")
    assert "self._clear_results()" in invalidate


def test_board_load_failure_keeps_index_error():
    # 板一覧の読み込み失敗で、索引更新の失敗（空き容量不足
    # 等の対処文面）を上書きして消さない
    load = _body("def _start_board_load",
                 "def _invalidate_board_panel")
    failed = load[load.index("def failed(message: str) -> None:"):]
    assert failed.count(
        "self._with_index_note(self._board_load_error)") == 2
    assert "count_label.setText(self._board_load_error)" \
        not in failed


def test_history_records_executed_query():
    # Enter確定の履歴は、完了までに編集された未実行の語
    # ではなく実際に検索した語を記録する
    run = _body("def _run_search", "def _invalidate_search")
    assert "self.window._record_search_history(query)" in run
    assert "_record_search_history(\n                    " \
        "self.query_edit.currentText())" not in run
