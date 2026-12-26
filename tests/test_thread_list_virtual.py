"""スレ一覧仮想化（QTableView＋モデル）の回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、既存テストと
同じくソース検査＋純粋ロジックで不変条件を確認する。
実Qtでの19万件計測は別途手動確認（fill/描画/ソート/絞り込み）。
"""
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_thread_table_is_virtual_view_not_widget():
    app = _src("app.py")
    assert "self.thread_table = ThreadListView(THREAD_COLUMNS, self)" \
        in app
    assert "QTableWidget(0, len(THREAD_COLUMNS)" not in app
    threadlist = _src("threadlist.py")
    assert "class ThreadListView(QTableView):" in threadlist
    assert "class ThreadListModel(QAbstractTableModel):" in threadlist
    # セル実体を作らない（QTableWidgetItem を使わない）
    assert "import QTableWidgetItem" not in threadlist
    boardops = _src("boardops.py")
    assert "QTableWidgetItem" not in boardops
    assert "setItem(" not in boardops
    assert "takeItem" not in boardops


def test_material_is_lazy_and_past_rows_skip_read_state():
    boardops = _src("boardops.py")
    fill = boardops[boardops.index("def _fill_thread_table"):]
    fill = fill[:fill.index("def _note_server_date")]
    # 表示材料は provider 経由で必要な行だけ作る
    assert "def _thread_row_material(self, record):" in fill
    assert "thread_model.set_rows(" in fill
    assert "self._thread_row_material" in fill
    # 過去ログ行は既読材料を引かない（全件引き当て回避）
    assert "ThreadListRow(t, None, tie, False, True)" in fill
    threadlist = _src("threadlist.py")
    assert "def materialize(self, provider):" in threadlist
    # 絞り込みはタイトルだけ、材料生成を伴わない
    filt = boardops[boardops.index("def _filter_thread_list"):]
    assert "matcher.matches(record.title)" in filt
    assert "materialize" not in filt


def test_sort_pins_past_below_current_date_order():
    threadlist = _src("threadlist.py")
    sort = threadlist[threadlist.index("    def sort(self, column"):]
    sort = sort[:sort.index("    def update_record")]
    # 現行だけ並べ替え、過去ログは下・日付順に固定
    assert "current = self._records[:self._current_count]" in sort
    assert "past = self._records[self._current_count:]" in sort
    assert "new_records = current + past" in sort
    # 同値は元の行順、降順でも tie は昇順
    assert "current.sort(key=lambda r: r.tie)" in sort


def test_selection_survives_layout_changes():
    threadlist = _src("threadlist.py")
    # ソート・絞り込み・並べ替えで選択が別スレへずれない
    assert "persistentIndexList()" in threadlist
    assert "changePersistentIndexList" in threadlist
    assert "layoutAboutToBeChanged" in threadlist
    # 隠れた行はモデル行として存在しない
    assert "def set_hidden_flags(self, flags):" in threadlist


def test_compat_api_for_existing_callers():
    threadlist = _src("threadlist.py")
    for name in ("def rowCount(self):", "def columnCount(self):",
                 "def item(self, row, col):",
                 "def itemAt(self, pos):",
                 "def currentRow(self):",
                 "def currentColumn(self):",
                 "def setCurrentCell(self, row, col, flags=None):",
                 "def isRowHidden(self, row):",
                 "def setRowHidden(self, row, hidden):",
                 "def sortItems(self, column",
                 "def setHorizontalHeaderLabels(self, labels):",
                 "def horizontalHeaderItem(self, section):",
                 "def scrollToItem(self, item):"):
        assert name in threadlist, name


def test_qss_covers_table_view():
    theme = _src("theme.py")
    assert "QTableView::item" in theme
    assert "QTableView::item:selected" in theme
    colors = _src("colors.py")
    assert "QTableWidget, QTableView{" in colors
    assert "QTableView::item:selected:disabled{" in colors


def test_current_then_past_descending_check():
    from openjane.list_order import current_then_past

    def t(key, past=False):
        return SimpleNamespace(dat_name=key, past_log=past)

    # 桁数違いでも数値順（長い方が大きい）
    mixed = [t("999999999", past=True), t("1000000000", past=True),
             t("1900000000")]
    ordered = current_then_past(mixed)
    assert [x.dat_name for x in ordered] == [
        "1900000000", "1000000000", "999999999"]
    # 既に降順ならそのまま（同一オブジェクト順を保つ）
    past = [t("1800000000", past=True), t("1700000000", past=True)]
    ordered = current_then_past(past)
    assert ordered[0] is past[0] and ordered[1] is past[1]


def test_layout_change_takes_persistent_after_emit():
    # 選択モデルの persistent index は layoutAboutToBeChanged
    # を受けて作られる。emit 前に取得すると複数選択が
    # 絞り込み・ソートで消える（実Qtで再現確認済み）
    threadlist = _src("threadlist.py")
    emit = threadlist.index("self.layoutAboutToBeChanged.emit()")
    take = threadlist.index("persistent = self.persistentIndexList()")
    assert emit < take


def test_keyboard_search_title_only_and_bulk_index():
    threadlist = _src("threadlist.py")
    assert "def keyboardSearch(self, search):" in threadlist
    assert "record.title.casefold().startswith(needle)" in threadlist
    # 大量選択の復元は全件索引を保持せず、欲しいキーだけ
    # 1回の走査で集める
    assert "def visible_candidates_for_keys(self, keys):" in threadlist
    boardops = _src("boardops.py")
    assert "visible_candidates_for_keys(keys)" in boardops
