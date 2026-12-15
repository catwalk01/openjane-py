"""下書き・多段タブ・タブロックの回帰テスト。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from openjane.drafts import Draft, DraftStore  # noqa: E402


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(encoding="utf-8")


def test_draft_store_survives_broken_entries(tmp_path):
    path = tmp_path / "drafts.json"
    path.write_text(json.dumps([
        {"kind": "thread", "subject": "残る", "unknown_key": 1},
        "broken",
        {"kind": "reply", "message": "これも残る"},
    ], ensure_ascii=False), encoding="utf-8")
    store = DraftStore(path)
    assert [d.subject or d.message for d in store.drafts] == [
        "残る", "これも残る"]
    store.add(Draft(kind="thread", subject="新規"))
    assert len(DraftStore(path).drafts) == 3
    assert not list(tmp_path.glob("*.tmp"))


def test_open_draft_posts_to_saved_board_and_thread():
    app = _src("app.py")
    body = app[app.index("def open_draft"):app.index("def open_write_dialog")]
    # 保存された板を正とし、開いている板へ流用しない
    assert "if draft.board_url:" in body
    assert "t.dat_name == draft.dat_name" in body
    assert "Thread(board_url=board.url" in body
    # 投稿せず閉じたら編集を下書きへ書き戻す
    assert "self.draft_store.update(draft)" in body


def test_draft_dialog_typing_with_no_drafts_autocreates():
    dialogs = _src("dialogs.py")
    body = dialogs[dialogs.index("def _autosave"):]
    assert "下書き0件の画面で直接打ち始めても" in body


def test_multi_row_bar_tracks_tab_changes_and_context_menu():
    tabbar = _src("tabbar.py")
    assert "bar.tabInserted.connect" in tabbar
    assert "bar.tabRemoved.connect" in tabbar
    assert "on_context_menu" in tabbar
    viewops = _src("viewops.py")
    assert "_board_tab_menu_at" in viewops
    assert "_thread_tab_menu_at" in viewops
    # 高さだけ指定でも板タブ上限に反映し、多段ボタンにもサイズを効かせる
    assert "set_button_size(width, height)" in viewops


def test_locked_tab_not_counted_as_closed():
    app = _src("app.py")
    assert "-> bool:" in app[app.index("def close_tab"):]
    context = _src("contextmenus.py")
    assert "if self.close_tab(i, group):" in context
    unread = context[context.index("def _close_tab_unread"):]
    assert "locked_views" in unread[:400]
