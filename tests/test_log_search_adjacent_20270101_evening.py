"""過去ログ検索の隣接監査の回帰テスト（2027-01-01夕）。

索引高速化・進捗表示・disk full対処の隣接経路で見つけた分:
長い失敗文面の折り返し、手動選択で開き直したときの再検索、
板一覧読み直し後の簡易選択対象の作り直し、読み込み失敗時の
読み直し待ち、30秒スキップの明示、索引エラーの上書き防止、
進捗コールバックの例外隔離、大きさ表示の単位。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import format_index_error

ROOT = Path(__file__).resolve().parents[1]
DIALOG = (ROOT / "src" / "openjane" / "search_dialog.py") \
    .read_text(encoding="utf-8")


def test_long_index_error_label_wraps():
    # 空き容量不足の文面は長く、折り返さないと窓からはみ出して
    # 読めない／コピーできない部分が出る
    assert DIALOG.count("setWordWrap(True)") >= 2
    assert "self.count_label.setWordWrap(True)" in DIALOG
    assert "self.index_progress_label.setWordWrap(True)" in DIALOG


def test_reopen_custom_mode_searches_again():
    reopen = DIALOG[DIALOG.index("def refresh_on_reopen"):
                    DIALOG.index("def _hit_colors")]
    custom = reopen[reopen.index("if self._board_mode == MODE_CUSTOM:"):]
    # 手動選択は対象が決まっているので開き直しで検索し直す
    # （前回の結果が残らない）。他のモードは対象作り直しで走る
    assert "self._timer.start()" in custom
    # 30秒スキップは省略したことを出す（直前に取得したログが
    # 当たらない0件を「一致なし」に見せない）
    assert "30秒以内の" in reopen
    assert "省略しました" in reopen


def test_board_rescan_reapplies_simple_targets():
    load = DIALOG[DIALOG.index("def _start_board_load"):
                  DIALOG.index("def _invalidate_board_panel")]
    # 実フォルダを走査し直した分では、簡易選択の対象も新しい
    # 材料で作り直す（ツリーだけ新しく検索は古いフォルダ、
    # という0件を断つ）。手動選択・全取得ログは触らない
    assert "fresh_scan = cached is None" in load
    assert "MODE_CUSTOM, MODE_ALL" in load
    assert "data.simple.get(self._board_mode)" in load
    # 読み込み失敗時も読み直し待ちを回す（古い板一覧キャッシュ
    # が残り続けない）。索引開始待ちの分は従来通り索引へ
    failed = load[load.index("def failed(message: str) -> None:"):]
    assert "self._maybe_board_rescan()" in failed


def test_index_error_not_overwritten_by_reason_or_search_error():
    # 対象なし・検索エラーの表示で索引更新の失敗を消さない
    assert "def _with_index_note" in DIALOG
    assert "self._with_index_note(reason)" in DIALOG
    assert 'f"検索エラー: {message}"' in DIALOG
    assert "_with_index_note(\n                f\"検索エラー:" in DIALOG \
        or "_with_index_note(f\"検索エラー:" in DIALOG


def test_progress_callback_error_is_isolated():
    # 進捗表示側の例外でGUIスロット例外にしない（完了・失敗は
    # 従来通り保護され、進捗だけ未保護だった）
    from openjane.asyncutil import _CallbackReceiver

    def broken(_value):
        raise RuntimeError("表示側の失敗")

    receiver = _CallbackReceiver(
        None, lambda _r: None, lambda _m: None, lambda: None,
        on_progress=broken)
    receiver.progress(("scan", 1, None, 0))  # 例外を上げない
    seen = []
    receiver2 = _CallbackReceiver(
        None, lambda _r: None, lambda _m: None, lambda: None,
        on_progress=seen.append)
    receiver2.progress(("update", 1, 2, 1))
    assert seen == [("update", 1, 2, 1)]


def test_disk_full_sizes_use_readable_units(tmp_path):
    db_path = tmp_path / "search.db"
    db_path.write_bytes(b"x" * 2048)
    Path(str(db_path) + "-wal").write_bytes(b"y" * 4096)
    text = format_index_error(
        "OperationalError: database or disk is full", db_path)
    # 小さいWALを「0MB」に潰さない（肥大かどうか切り分け用）
    assert "WAL 4KB" in text
    assert "索引DB 2KB" in text
    # 空き容量の表示（例: 500MB）に部分一致しないよう、
    # 項目名付きで「0MBに潰れていない」ことを見る
    assert "索引DB 0MB" not in text
    assert "WAL 0MB" not in text
    # 大きい分はMB／GBで出す
    with open(db_path, "wb") as handle:
        handle.truncate(3 * 1024 ** 2)
    text = format_index_error(
        "OperationalError: database or disk is full", db_path)
    assert "索引DB 3MB" in text
