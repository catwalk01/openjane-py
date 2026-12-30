"""スレ一覧・大量選択まわりの隣接監査（2026-12-27）の回帰テスト。

実Qt（offscreen）・190,600行の合成データで再現した不具合:
- 全選択すると見出し再描画のたびに約30秒固まる
  （QHeaderView が列ごとに isColumnSelected で全行判定）
- 一括ログ削除が1件ごとに既読全件走査・全件保存・
  履歴メニュー再構築・選択全件の行同期を繰り返す
- 「選択したスレを全部タブで開く」に件数ガードが無い
- Home/End が列移動だけで末尾行へ行けない
- 大選択ソートで選択復元がモデル側と二重に走る

GUIはこのVMで起動できないため、既存テストと同じく
ソース検査と、Qtなしで動く既読まわりの実挙動で確認する。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.readstate import ReadState  # noqa: E402

BOARD = "https://hayabusa9.5ch.io/news4vip/"


def _src(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def _body(src, start, end=None):
    body = src[src.index(start):]
    if end is not None:
        body = body[:body.index(end)]
    return body


def test_header_does_not_scan_all_rows_for_selection():
    threadlist = _src("threadlist.py")
    assert "class ThreadListHeader(QHeaderView):" in threadlist
    body = _body(threadlist, "def initStyleOptionForIndex",
                 "class ThreadListView")
    # 列選択判定（全行走査）を呼ばない
    assert "isColumnSelected" not in body
    assert "isRowSelected" not in body
    # ソート表示・ホバー・押下は従来通り材料に入れる
    assert "sortIndicatorSection" in body
    assert "State_MouseOver" in body
    assert "State_Sunken" in body
    # 差し替え後は clickable を明示する（立てないと
    # 見出しクリックでソートできなくなる）
    view = _body(threadlist, "class ThreadListView",
                 "def _discard_large_selection_snapshot")
    assert "setHorizontalHeader(header)" in view
    assert "setSectionsClickable(True)" in view


def test_home_end_jump_to_first_last_row():
    threadlist = _src("threadlist.py")
    body = _body(threadlist, "def keyPressEvent",
                 "def keyboardSearch")
    assert "Qt.Key.Key_Home" in body
    assert "Qt.Key.Key_End" in body
    assert "total - 1" in body
    # Shift 併用で選択を伸ばし、Ctrl 併用はQt既定へ流す
    assert "ShiftModifier" in body
    assert "super().keyPressEvent(event)" in body


def test_clear_read_variants_still_cleared():
    rs = ReadState()
    rs.entries = {
        f"{BOARD}|123": {"read": 1},
        "http://hayabusa9.5ch.io/news4vip|123.dat": {"read": 2},
        f"{BOARD}|124": {"read": 3},
        "https://other.5ch.io/board/|123": {"read": 4},
    }
    rs.clear_read(BOARD, "123")
    assert rs.entries == {
        f"{BOARD}|124": {"read": 3},
        "https://other.5ch.io/board/|123": {"read": 4},
    }


def test_clear_read_many_one_scan_variants():
    rs = ReadState()
    rs.entries = {
        f"{BOARD}|123": {"read": 1},
        "http://hayabusa9.5ch.io/news4vip|124.dat": {"read": 2},
        f"{BOARD}|125": {"read": 3},
        "https://other.5ch.io/board/|123": {"read": 4},
    }
    rs.clear_read_many([(BOARD, "123"), (BOARD, "124")])
    assert rs.entries == {
        f"{BOARD}|125": {"read": 3},
        "https://other.5ch.io/board/|123": {"read": 4},
    }
    # 空でも落ちない・版数は進めない
    version = rs.version
    rs.clear_read_many([])
    assert rs.version == version


def test_readstate_save_compact_and_loadable(tmp_path):
    rs = ReadState()
    rs.entries = {f"{BOARD}|{1700000000 + i}": {"read": i, "opened": 1}
                  for i in range(100)}
    path = tmp_path / "readstate.json"
    rs.save(path)
    text = path.read_text(encoding="utf-8")
    assert "\n" not in text  # コンパクト（インデントなし）
    loaded = ReadState.load(path)
    # キーは正規化形（板URL表記ゆれ吸収）で読み戻る
    assert loaded.entries == {
        ReadState._key(BOARD, str(1700000000 + i)):
        {"read": i, "opened": 1} for i in range(100)}
    # 従来のインデント付き形式も読める
    import json
    path.write_text(json.dumps(rs.entries, indent=2),
                    encoding="utf-8")
    assert ReadState.load(path).entries == loaded.entries


def test_bulk_delete_defers_per_item_work():
    contextmenus = _src("contextmenus.py")
    purge = _body(contextmenus, "def _purge_thread_log",
                  "def _delete_logs")
    # 一括時は既読消去を集めて最後に1回、行同期と
    # 履歴メニュー更新も最後に1回
    assert '"_clear_read_pairs"' in purge
    assert "if stats is None:" in purge
    delete_logs = _body(contextmenus, "def _delete_logs",
                        "def delete_log_action")
    assert "clear_read_many(pairs)" in delete_logs
    assert "_clear_deleted_list_row_caches(deleted_threads)" in delete_logs
    # 候補フォルダは同一板で再利用する
    assert '"_folders_cache"' in purge


def test_open_selected_threads_confirms_large_counts():
    threadops = _src("threadops.py")
    assert "OPEN_SELECTED_CONFIRM_THRESHOLD = 50" in threadops
    body = _body(threadops, "def open_selected_threads",
                 "def on_thread_chosen")
    assert "len(targets) > OPEN_SELECTED_CONFIRM_THRESHOLD" in body
    # 既定は開かない側
    assert "setDefaultButton(QMessageBox.StandardButton.No)" in body


def test_sort_value_is_column_specific():
    boardops = _src("boardops.py")
    body = _body(boardops, "def _thread_row_sort_value",
                 "def _thread_row_material")
    # 全材料を作る経路は未知の列のフォールバックだけ
    assert body.count("_thread_row_sort_material(record)") == 1
    assert "if column == 2:" in body
    assert "if column == 6:" in body


def test_large_selection_sort_skips_double_restore():
    boardops = _src("boardops.py")
    remember = _body(boardops, "def _remember_thread_selection",
                     "def _find_thread_row")
    assert "selected_rows > 64" in remember
    after = _body(boardops, "def _after_thread_sort",
                  "def _apply_unread_first")
    assert "threads is not None" in after
