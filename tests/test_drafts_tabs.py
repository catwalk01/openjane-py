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
    app = _src("writeops.py")
    body = app[app.index("def open_draft"):app.index("def open_write_dialog")]
    resolve = app[app.index("def _resolve_draft_target"):
                  app.index("def post_draft_direct")]
    # 保存された板を正とし、開いている板へ流用しない
    # （判定は直接投稿と共通の _resolve_draft_target 側）
    assert "_resolve_draft_target(draft)" in body
    assert "if board_url:" in resolve
    # 板URLの表記違い（http/https等）でも同一スレとして拾う
    assert "thread_key(t.board_url, t.dat_name)" in resolve
    assert "Thread(board_url=board.url" in resolve
    # 投稿せず閉じたら編集を下書きへ書き戻す
    assert "self.draft_store.update(draft)" in body


def test_draft_dialog_typing_with_no_drafts_autocreates():
    # 編集はダイアログ／メモ欄共通の draft_editor.py 側
    dialogs = _src("draft_editor.py")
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
    # （スレ一覧／スレ欄で別設定）
    assert "set_button_size(self.settings.board_tab_width," in viewops
    assert "set_button_size(self.settings.thread_tab_width," in viewops


def test_separate_tab_settings_have_no_stale_state():
    viewops = _src("viewops.py")
    menus = _src("menus.py")
    tabbar = _src("tabbar.py")
    # 表示メニューからも両方設定できる（以前はスレ欄だけだった）
    assert 'lambda: self.set_tab_size("board")' in menus
    assert 'lambda: self.set_tab_size("thread")' in menus
    # 右クリック切替・旧設定移行後も表示メニューのチェックを同期する
    assert "def _sync_multi_row_actions" in viewops
    assert "self._sync_multi_row_actions()" in viewops
    # 旧共通サイズは移行・再設定で消し、両方0に戻しても復活させない
    assert viewops.count("self.settings.tab_width = 0") >= 2
    # 小さいタブ高さでも入れ物40pxの余白を作らず、明示が
    # 無ければ実効フォントサイズに追随する（共通計算）
    assert "board_tab_container_height" in viewops
    assert viewops.count("self._board_tabs_height()") >= 2
    # 多段ボタンにもタブ文字サイズを効かせる
    assert "board_multi_bar" in viewops[viewops.index(
        "def apply_font_sizes"):]
    # タブ0件の多段バーは帯だけ残さず（空き領域中クリックで
    # 閉じたタブを開けるスレ用バーだけ帯を残す）、
    # 広すぎるボタンは幅で頭打ち
    assert "restore_strip = count == 0" in tabbar
    assert "on_middle_click_restore is not None" in tabbar
    assert "effective_multi_row_width(" in tabbar


def test_locked_tab_not_counted_as_closed():
    app = _src("threadops.py")
    assert "-> bool:" in app[app.index("def close_tab"):]
    context = _src("contextmenus.py")
    assert "if self.close_tab(i, group):" in context
    unread = context[context.index("def _close_tab_unread"):]
    assert "locked_views" in unread[:400]


def test_multi_row_bar_packs_by_width_and_skips_hidden():
    tabbar = _src("tabbar.py")
    # 1行8個固定ではなく幅で詰める（タブ幅大・狭い窓で右が切れない）
    assert "available = self.width() - 4" in tabbar
    assert "pack_multi_row_rows(widths, available)" in tabbar
    assert "def resizeEvent" in tabbar
    # 非表示中は組み直さず、表示時にまとめて作る
    assert "if not self.isVisible():" in tabbar
    assert "def showEvent" in tabbar
    # ロック中タブは🔒表示
    assert "🔒 " in tabbar


def test_split_group_b_has_context_menu_and_multi_row():
    app = _src("windowops.py")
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
        "currentTextChanged",  # QComboBox（PySide6スタブで確認）
        # QTreeWidget.currentItemChanged／
        # QTableWidget.currentCellChanged／QLineEdit.textEdited
        # （PySide6スタブで確認）
        "currentItemChanged", "currentCellChanged", "textEdited",
        "editingFinished",  # QLineEdit（PySide6スタブで確認）
        # QKeySequenceEdit.keySequenceChanged(QKeySequence)
        # （PySide6スタブで確認）
        "keySequenceChanged",
        "customContextMenuRequested", "dateChanged", "editTextChanged",
        "finished", "itemClicked", "itemDoubleClicked", "rejected",
        "aboutToShow",  # QMenu（PySide6スタブで確認）
        "canceled",  # QProgressDialog（同上）
        "progress",  # 自前Signal（実Qtで発火確認）
        "itemChanged",  # QListWidget（同上）
        "orientationChanged",  # QToolBar（PySide6スタブで確認）
        "itemActivated",  # QListWidget（PySide6スタブで確認）
        # QLabel.linkHovered/linkActivated(QString)（スタブで確認）
        "linkHovered", "linkActivated",
        "returnPressed", "sectionPressed", "sortIndicatorChanged",
        "sectionResized",  # QHeaderView（PySide6スタブで確認）
        "sectionHandleDoubleClicked",  # QHeaderView（同上）
        "started", "tabBarClicked", "tabBarDoubleClicked",
        "tabCloseRequested",
        "tabMoved",
        # QTableWidget.itemSelectionChanged（スタブで確認）
        "itemSelectionChanged",
        "textChanged", "valueChanged", "visibilityChanged",
        "dockLocationChanged",  # QDockWidget（スタブで確認）
        "topLevelChanged",  # QDockWidget.topLevelChanged(bool)
        "changed",  # QAction.changed()（スタブで確認）
        # QSplitter.splitterMoved(int,int)／QShortcut.activated()
        # （PySide6スタブで確認）
        "splitterMoved", "activated",
        "timeout", "toggled", "triggered",
        # QAbstractSlider.actionTriggered(int)（スタブで確認）
        "actionTriggered",
        # QAbstractSlider.rangeChanged(int,int)／
        # QAbstractTextDocumentLayout.documentSizeChanged(QSizeF)
        "rangeChanged", "documentSizeChanged",
        # QAbstractSlider.sliderPressed/sliderReleased（スタブで確認）
        "sliderPressed", "sliderReleased",
        # QMediaPlayer/QVideoSink（QtMultimediaスタブで確認）
        "positionChanged", "durationChanged", "playbackStateChanged",
        "errorOccurred", "mediaStatusChanged", "videoFrameChanged",
        # QAudioBufferOutput.audioBufferReceived(QAudioBuffer)
        # （Qt 6.8+、PySide6公式ドキュメントで確認）
        "audioBufferReceived",
        # QWebView（QtWebViewスタブで確認。cookieAddedは
        # (domain, name) のみで値を渡さない）
        "cookieAdded", "loadingChanged", "titleChanged",
        "urlChanged",
        # QMovie.error(QImageReader::ImageReaderError)／finished()／
        # frameChanged(int)（QtGuiスタブで確認）
        "error", "finished", "frameChanged",
        # asyncutil.Workerの自前Signal
        "done", "failed",
        # QAbstractItemModel（実Qtで発火確認。スレ一覧の
        # 大きい選択の付け替え用）
        "layoutAboutToBeChanged", "layoutChanged", "modelReset",
        # QAbstractItemView.doubleClicked(QModelIndex)／
        # QItemSelectionModel.selectionChanged（スタブで確認）
        "doubleClicked", "selectionChanged",
    }
    used = set()
    for path in (ROOT / "src" / "openjane").glob("*.py"):
        used |= set(re.findall(r"\.(\w+)\.connect\b",
                               path.read_text(encoding="utf-8")))
    assert used <= known, f"実在未確認のシグナル接続: {sorted(used - known)}"
