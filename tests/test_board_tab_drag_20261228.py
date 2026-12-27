"""板タブのドラッグ並べ替え（通常タブ・多段タブ）。

実Qt（offscreen）で確認した経路:
- 多段ボタン A を C の位置までドラッグすると B,C,A になり、
  open_boards・セッション保存予約・ボタン表示が追随する
- 非選択タブ D を先頭へドラッグしても選択中の板は変わらず、
  解放で位置のボタン（別の板）へクリック切替しない
- クリック（ドラッグなし）では従来通りタブ切替する
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.tabsize import move_item, multi_row_drop_index

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_move_item():
    assert move_item(["A", "B", "C"], 0, 2) == ["B", "C", "A"]
    assert move_item(["A", "B", "C"], 2, 0) == ["C", "A", "B"]
    assert move_item(["A", "B", "C"], 1, 1) == ["A", "B", "C"]
    # 範囲外では元の並び（閉じる等の対象がずれない）
    assert move_item(["A", "B"], 0, 5) == ["A", "B"]
    assert move_item(["A", "B"], -1, 0) == ["A", "B"]
    items = ["A", "B"]
    assert move_item(items, 0, 1) is not items


def test_multi_row_drop_index():
    rects = [(2, 2, 80, 25), (84, 2, 80, 25), (166, 2, 80, 25),
             (2, 29, 80, 25)]
    assert multi_row_drop_index(rects, 10, 10) == 0
    assert multi_row_drop_index(rects, 200, 10) == 2
    # 行をまたいだ位置・末尾より先・間隔でもいちばん近い位置
    assert multi_row_drop_index(rects, 10, 40) == 3
    assert multi_row_drop_index(rects, 500, 10) == 2
    assert multi_row_drop_index(rects, 83, 10) in (0, 1)
    assert multi_row_drop_index([], 0, 0) is None


def test_normal_board_tabs_are_movable_and_synced():
    app = _src("app.py")
    assert "self.board_tabs.setMovable(True)" in app
    assert "self.board_tabs.tabBar().tabMoved.connect(" in app
    assert "self._on_board_tab_moved)" in app
    boardops = _src("boardops.py")
    handler = boardops[boardops.index("def _on_board_tab_moved"):]
    handler = handler[:handler.index("def move_board_tab")]
    # open_boards（セッション保存の並び）をタブ位置へ合わせる
    assert "move_item(boards, from_index, to_index)" in handler
    assert "_schedule_session_save" in handler
    assert "board_multi_bar" in handler


def test_multi_row_board_drag_wiring():
    viewops = _src("viewops.py")
    assert "board_multi_bar.on_tab_move" in viewops
    assert "self.move_board_tab(" in viewops
    boardops = _src("boardops.py")
    move = boardops[boardops.index("def move_board_tab"):]
    move = move[:move.index("def on_board_tab_clicked")]
    # 多段側も moveTab 経由で tabMoved の追随を共有する
    assert "tabs.tabBar().moveTab(from_index, to_index)" in move
    tabbar = _src("tabbar.py")
    assert "self.on_tab_move = None" in tabbar
    assert "multi_row_drop_index(" in tabbar
    # ドラッグ後の解放は消費し、別の板へクリック切替しない。
    # 直後の連打もダブルクリック更新にしない
    assert "_reorder_done_at" in tabbar
    # スレタブの分割ドラッグ経路はそのまま
    assert "thread_multi_bar.on_tab_drag" in viewops
