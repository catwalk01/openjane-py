"""スレ一覧シングルクリック・複数選択・一括タブ開きの回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、既存テストと同じく
ソース検査で不変条件を確認する。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _body(src, start, end):
    body = src[src.index(start):]
    return body[:body.index(end)]


def test_single_click_opens_without_modifiers_or_right_button():
    app = _src("inputops.py")
    # ダブルクリック配線は外し、viewport の左クリック判定で開く
    assert "thread_table.itemDoubleClicked" not in app
    assert "thread_table.itemDoubleClicked" not in _src("app.py")
    body = _body(app, "# スレ一覧のシングルクリックで開く",
                 "# 右ボタンドラッグのジェスチャ")
    # 左ボタン・Shift/Ctrl/Meta なしのときだけ
    assert "Qt.MouseButton.LeftButton" in body
    assert "Qt.KeyboardModifier.ShiftModifier" in body
    assert "Qt.KeyboardModifier.ControlModifier" in body
    # 押した行と離した行が同じで、ドラッグ距離未満のときだけ開く
    # （範囲選択ドラッグや見出しソートでは開かない）
    assert "item.row() == row" in body
    assert "QApplication.startDragDistance()" in body
    assert "self.on_thread_chosen(item)" in body
    # 判定対象は viewport だけ（見出しは含まない）
    assert "obj is thread_viewport.viewport()" in body


def test_open_from_list_reuses_existing_tab():
    app = _src("threadops.py")
    body = _body(app, "def _existing_tab_thread",
                 "def on_thread_chosen")
    # 重複タブのキー形式でも値側を探して既存タブへ移動する。
    # 板URL表記・.dat有無のゆれでも同一スレとして拾う
    assert "for existing, _view in self.tabs.values():" in body
    assert "thread_identity(existing.board_url," in body
    assert "self.open_tab(existing)" in body
    # 既存なら再取得（load_thread）しない
    assert body.index("self.open_tab(existing)") < \
        body.index("self.load_thread(thread)")


def test_open_selected_threads_dedupes_and_reports():
    app = _src("threadops.py")
    body = _body(app, "def open_selected_threads",
                 "def on_thread_chosen")
    assert "key not in seen" in body
    assert "self._open_thread_from_list(t)" in body
    assert "開くスレが選択されていません" in body
    assert "件のスレをタブで開きました" in body


def test_context_menu_opens_all_selected():
    menus = _src("contextmenus.py")
    body = _body(menus, "def _thread_list_menu",
                 "def _open_thread_window")
    assert "選択したスレを全部タブで開く" in body
    assert "self.open_selected_threads(selected)" in body
    # 右クリック行が選択外ならその行だけに選び直す
    assert "selected = self._selected_table_threads()" in body
    assert "selected = [thread]" in body


def test_multi_selection_survives_sort_refill_filter():
    boardops = _src("boardops.py")
    # 選択全部を表示順・重複なし・隠れた行除きで覚える
    body = _body(boardops, "def _selected_table_threads",
                 "def _remember_thread_selection")
    # selectedRows() の全セル展開は19万件全選択で十数秒
    # 固まるため、選択範囲から行番号だけを引く
    assert "model.selection()" in body
    assert "model.selectedRows()" not in body
    assert "record_at(row)" in body
    assert "key not in seen" in body
    # 復元は複数行を選択し、現在行は NoUpdate で移す（選択を潰さない）
    body = _body(boardops, "def _restore_thread_selections",
                 "def _restore_thread_selection(")
    assert "SelectionFlag.Select" in body
    # 1行ずつの select は二乗コストになるため区間一括で選ぶ
    assert "QItemSelection()" in body
    assert "SelectionFlag.NoUpdate" in body
    # 絞り込みでは隠れた選択だけ外れる（モデル側の
    # persistent index 付け替え）。現在行は残った選択へ移す
    body = boardops[boardops.index("def _filter_thread_list"):]
    assert "set_hidden_flags(flags)" in body
    assert "currentRow() < 0" in body
    threadlist = _src("threadlist.py")
    assert "changePersistentIndexList" in threadlist
