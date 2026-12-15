"""下書き・多段タブ・タブロックの回帰テスト。"""
import json
import re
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
    # tabInserted/tabRemovedはシグナルではなくprotected仮想関数。
    # connectすると起動時に落ちる（2026-12-15の2回のクラッシュ）。
    # 追加・削除は定期チェック、切替はcurrentChangedで追随する
    assert "tabInserted.connect" not in tabbar
    assert "tabRemoved.connect" not in tabbar
    assert "tabs.currentChanged.connect" in tabbar
    assert "self._timer.timeout.connect(self._poll)" in tabbar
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


def test_multi_row_bar_packs_by_width_and_skips_hidden():
    tabbar = _src("tabbar.py")
    # 1行8個固定ではなく幅で詰める（タブ幅大・狭い窓で右が切れない）
    assert "available = self.width() - 4" in tabbar
    assert "row_width + button_width > available" in tabbar
    assert "def resizeEvent" in tabbar
    # 非表示中は組み直さず、表示時にまとめて作る
    assert "if not self.isVisible():" in tabbar
    assert "def showEvent" in tabbar
    # ロック中タブは🔒表示
    assert "🔒 " in tabbar


def test_split_group_b_has_context_menu_and_multi_row():
    app = _src("app.py")
    body = app[app.index("def split_view"):app.index("def unsplit_view")]
    # 2つ目のグループでもタブ右クリック（ロック等）が使える
    assert "_thread_tab_menu(group_b, pos)" in body
    assert "MultiRowTabBar(group_b, self)" in body
    assert "self.apply_multi_row_tabs()" in body
    assert "self.apply_tab_size()" in body
    viewops = _src("viewops.py")
    assert "thread_multi_bar_b" in viewops
    # 分割解除でバーの参照も落とす
    unsplit = app[app.index("def unsplit_view"):app.index("def move_tab_other")]
    assert "self.thread_multi_bar_b = None" in unsplit


def test_no_connect_to_nonexistent_qt_signals():
    """実在しないシグナルへのconnectは起動時クラッシュになる。

    tabInserted/tabRemoved（protected仮想関数）への接続で
    2026-12-15に2回起動できなくなった再発防止。全ソースの
    ``.名前.connect`` を、実在するQtシグナル＋自前Signalの
    許可リストと照合する（新しい接続を足したらここにも足す）。
    """
    known = {
        # QtWidgets/QtCore/QtGuiの実在シグナル（PySide6スタブで確認）
        "accepted", "anchorClicked", "clicked", "currentChanged",
        "currentIndexChanged", "currentRowChanged",
        "customContextMenuRequested", "dateChanged", "editTextChanged",
        "finished", "itemClicked", "itemDoubleClicked", "rejected",
        "returnPressed", "started", "tabCloseRequested", "textChanged",
        "timeout", "toggled", "triggered",
        # asyncutil.Workerの自前Signal
        "done", "failed",
    }
    used = set()
    for path in (ROOT / "src" / "openjane").glob("*.py"):
        used |= set(re.findall(r"\.(\w+)\.connect\b",
                               path.read_text(encoding="utf-8")))
    assert used <= known, f"実在未確認のシグナル接続: {sorted(used - known)}"
