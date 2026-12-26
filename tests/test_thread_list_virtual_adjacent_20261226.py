"""スレ一覧仮想化の隣接監査（2026-12-26）の回帰テスト。

実Qt（offscreen）・190,600行の合成データで再現した不具合:
- 選択100行でソートすると persistent index 付け替えが
  「選択セル数×全件数」の二乗コストで数秒固まる
- 90行前後以上の選択で絞り込みが範囲の角を隠すと選択が全消え
- 全選択時の selectedRows() 展開で十数秒固まる
- 選択復元の1行ずつ select が二乗コストで終わらない
- 現行扱い19万件（ログ一覧）のソートで表示材料を全件生成
- 19万件一覧の絞り込みが1キー入力ごとに100ms超

GUIはこのVMで起動できないため、既存テストと同じく
ソース検査で不変条件を確認する。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _body(src, start, end=None):
    body = src[src.index(start):]
    if end is not None:
        body = body[:body.index(end)]
    return body


def test_layout_change_maps_persistent_via_dict():
    threadlist = _src("threadlist.py")
    body = _body(threadlist, "def _layout_change",
                 "def reorder")
    # 多いときは表示位置辞書を1回だけ作って引く
    assert "pos_by_id" in body
    assert "len(persistent) > 32" in body
    assert "pos_by_id.get(id(record), -1)" in body


def test_large_selection_survives_filter_hiding_range_corner():
    threadlist = _src("threadlist.py")
    # 大きい選択だけレコード基準で覚えて付け替える
    assert "def _snapshot_large_selection(self):" in threadlist
    assert "def _restore_large_selection(self):" in threadlist
    assert "layoutAboutToBeChanged.connect(" in threadlist
    assert "layoutChanged.connect(" in threadlist
    body = _body(threadlist, "def _restore_large_selection",
                 "# --- QTableWidget 互換 ---")
    # 復元は連続区間一括（1行ずつ select しない）
    assert "QItemSelection()" in body
    assert "SelectionFlag.NoUpdate" in body


def test_selected_threads_reads_ranges_not_all_cells():
    boardops = _src("boardops.py")
    body = _body(boardops, "def _selected_table_threads",
                 "def _remember_thread_selection")
    assert "model.selection()" in body
    assert "model.selectedRows()" not in body
    # 絞り込み後の残り選択も範囲の先頭だけ見る
    body = _body(boardops, "def _filter_thread_list")
    assert "rng.top() for rng in model.selection()" in body
    assert "model.selectedRows()" not in body


def test_restore_selections_bulk_and_wanted_keys_only():
    boardops = _src("boardops.py")
    body = _body(boardops, "def _restore_thread_selections",
                 "def _restore_thread_selection(")
    assert "visible_candidates_for_keys(keys)" in body
    assert "QItemSelection()" in body
    # 全件索引を構築・保持する経路は残っていない
    assert "build_lookup_indexes" not in boardops
    threadlist = _src("threadlist.py")
    assert "def build_lookup_indexes" not in threadlist


def test_sort_uses_sort_provider_without_materializing():
    threadlist = _src("threadlist.py")
    body = _body(threadlist, "def sort(self, column",
                 "def update_record")
    assert "self._sort_provider(record, column)" in body
    # 生成済みキャッシュ（当て直し済み）が正
    assert "record._cache is None" in body
    boardops = _src("boardops.py")
    assert "sort_provider=self._thread_row_sort_value" in boardops
    # 表示材料とソート材料は同じ計算を共用する
    assert "def _thread_row_sort_material(self, record):" in boardops
    material = _body(boardops, "def _thread_row_material",
                     "def _fill_thread_table_rows")
    assert "_thread_row_sort_material(record)" in material


def test_list_filter_debounced_only_for_large_lists():
    findops = _src("findops.py")
    body = _body(findops, "def _on_list_search_text_changed",
                 "def _on_list_search_committed")
    assert "len(records) <= 20000" in body
    assert "timer.start(150)" in body
    # 語の消去は即時
    assert "not text.strip()" in body
    # 詰め直し等の当て直しで保留中デバウンスを捨てる
    boardops = _src("boardops.py")
    body = _body(boardops, "def _filter_thread_list")
    assert "_cancel_list_filter_debounce" in body


def test_log_clean_check_short_circuits():
    logclean = _src("logcleanops.py")
    body = _body(logclean, "table = getattr(self, \"thread_table\"",
                 "refresh_colors = getattr")
    assert "log_list = all(" in body
    assert "rows = [self._table_thread(r)" not in body
