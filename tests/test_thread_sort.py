"""スレ一覧ソートまわりの回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、既存テストと同じく
ソース検査で不変条件を確認する。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _fill_body():
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def _fill_thread_table"):]
    return body[:body.index("def _note_server_date")]


def test_ikioi_sort_uses_raw_value_not_rounded_text():
    body = _fill_body()
    # 表示用に小数1桁へ丸めた文字列から比較値を作らない
    assert "float(ikioi_text)" not in body
    assert "ikioi = t.res_count / days" in body
    assert 'ikioi_text = f"{ikioi:.1f}"' in body


def test_sort_tie_breaks_by_original_row():
    boardops = _src("boardops.py")
    sort_item = boardops[boardops.index("class _SortItem"):]
    sort_item = sort_item[:sort_item.index("class BoardOpsMixin")]
    # 同値では元の行順（UserRole+2）で決める
    assert "UserRole + 2" in sort_item
    assert "if mine != theirs" in sort_item
    # 詰める側が全セルに元の行順を持たせる
    assert "item.setData(Qt.ItemDataRole.UserRole + 2, row)" in _fill_body()


def test_board_column_uses_registry():
    body = _fill_body()
    # 現在の板だけでなくレジストリから板名を引く
    # （お気に入り一覧で「板」列が空にならない）
    assert 'board_registry", {}).get(t.board_url)' in body
    assert "board_name = board.name" in body


def test_refill_reapplies_list_filter_and_keeps_column_widths():
    body = _fill_body()
    # 検索欄の文字と一覧表示が食い違わないよう絞り込みを掛け直す
    assert "self._filter_thread_list(search.currentText())" in body
    # 詰めるたび全セル走査して列幅を上書きしない
    assert "self.thread_table.resizeColumnsToContents()" not in body


def test_since_shows_minutes_and_survives_bogus_keys():
    body = _fill_body()
    # 分まで表示する
    assert '"%y/%m/%d %H:%M"' in body
    # 日時として扱えないキー（外部板の桁数の大きい数字など）で
    # localtime が例外を投げて一覧表示ごと落ちない
    assert "except (OverflowError, OSError, ValueError):" in body
    assert "created = 0" in body


def test_since_column_widens_with_list_font():
    viewops = _src("viewops.py")
    body = viewops[viewops.index("def _widen_since_column"):]
    body = body[:body.index("def change_thread_font")]
    # 分まで表示したsinceが文字サイズ次第で見切れないよう、
    # 足りないときだけ列幅を広げる（広げた幅は縮めない）。
    # 表示設定・領域フォントの両経路から呼ぶ
    assert 'horizontalAdvance(\n            "99/99/99 99:99")' in body
    assert "if table.columnWidth(5) < needed:" in body
    assert "table.setColumnWidth(5, needed)" in body
    assert viewops.count("self._widen_since_column()") >= 2


def test_s_key_toggles_title_sort_order():
    app = _src("inputops.py")
    body = app[app.index('if text == "S":'):]
    body = body[:body.index("return False")]
    assert "sortIndicatorSection() == 1" in body
    assert "Qt.SortOrder.DescendingOrder" in body
    assert "header.setSortIndicator(1, order)" in body
    assert "self.thread_table.sortItems(1, order)" in body


def test_startup_sort_is_number_ascending():
    app = _src("app.py")
    # Qt既定は番号の降順で、起動直後の一覧が逆順になる
    assert "header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)" in app


def test_s_key_works_without_selection():
    app = _src("inputops.py")
    body = app[app.index("def _thread_table_key"):]
    body = body[:body.index("def on_gesture")]
    # Sは一覧全体の操作。未選択で return False する前に処理する
    assert body.index('if text == "S":') < body.index(
        "if thread is None:")
    assert "self._remember_thread_selection()" in body


def test_sort_keeps_filter_and_selection():
    app = _src("app.py")
    boardops = _src("boardops.py")
    # 見出しクリック前に選択を覚え、並べ替え後に後始末する配線
    assert "header.sectionPressed.connect(" \
        "self._remember_thread_selection)" in app
    assert "header.sortIndicatorChanged.connect(" \
        "self._on_thread_sort_changed)" in app
    after = boardops[boardops.index("def _after_thread_sort"):]
    after = after[:after.index("def _fill_thread_table")]
    # 隠れた行は行番号に付くので、並べ替え後に絞り込みを掛け直す
    assert "self._filter_thread_list(search.currentText())" in after
    assert "self._restore_thread_selections(" in after
    restore = boardops[boardops.index("def _find_thread_row"):]
    restore = restore[:restore.index("def _on_thread_sort_changed")]
    # 同じスレを板URL+キーで探し、隠れた行は選択しない
    assert "cand.board_url == thread.board_url" in restore
    assert "cand.dat_name == thread.dat_name" in restore
    assert "isRowHidden(row)" in restore


def test_refill_keeps_selection_and_clears_stale_hidden_rows():
    body = _fill_body()
    # 再読み込みで選択が消えない
    assert "selected = self._selected_table_threads()" in body
    assert "self._restore_thread_selections(" in body
    # 絞り込みが空でも前回の隠れた行を残さない（全件から
    # 絞り込み済みの表示だけは二重に掛けない）
    assert "_thread_list_filtered_query" in body
    assert "self._filter_thread_list(search.currentText())" in body


def test_refill_clears_selection_when_thread_gone_or_hidden():
    body = _fill_body()
    # 選択スレが消えた／隠れた再読み込み・板切替で、行番号に残った
    # 選択が別のスレを指さないよう外す
    assert "(selected or selected_current is not None) and not" in body
    assert "self.thread_table.clearSelection()" in body
    assert "self.thread_table.setCurrentCell(-1, -1)" in body


def test_filter_clears_hidden_current_row():
    boardops = _src("boardops.py")
    body = boardops[boardops.index("def _filter_thread_list"):]
    # 絞り込みで選択行が隠れたら選択を外す（Enterで見えない
    # スレを開かない）
    assert "isRowHidden(current)" in body
    assert "self.thread_table.clearSelection()" in body
    assert "self.thread_table.setCurrentCell(-1, -1)" in body


def test_thread_table_extended_selection():
    app = _src("app.py")
    # Shift/Ctrlで複数選択でき、選択保持はスレ基準（板URL+キー）で
    # ソート後に選択が別のスレへずれない
    assert "QTableWidget.SelectionMode.ExtendedSelection" in app
    boardops = _src("boardops.py")
    assert "def _selected_table_threads" in boardops
    assert "def _restore_thread_selections" in boardops
