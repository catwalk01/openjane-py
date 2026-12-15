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
    body = viewops[viewops.index("def apply_font_sizes"):]
    body = body[:body.index("def change_thread_font")]
    # 分まで表示したsinceが文字サイズ次第で見切れないよう、
    # 足りないときだけ列幅を広げる（広げた幅は縮めない）
    assert 'horizontalAdvance(\n            "99/99/99 99:99")' in body
    assert "if self.thread_table.columnWidth(5) < needed:" in body
    assert "self.thread_table.setColumnWidth(5, needed)" in body


def test_s_key_toggles_title_sort_order():
    app = _src("app.py")
    body = app[app.index('if text == "S":'):]
    body = body[:body.index("return False")]
    assert "sortIndicatorSection() == 1" in body
    assert "Qt.SortOrder.DescendingOrder" in body
    assert "header.setSortIndicator(1, order)" in body
    assert "self.thread_table.sortItems(1, order)" in body
