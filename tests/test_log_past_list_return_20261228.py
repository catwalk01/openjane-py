"""ログ一覧・過去ログ一覧を開いた後にスレ一覧へ戻れない件。

実Qt（offscreen）で確認した経路:
- ログ一覧・お気に入りは板タブを持たないため、選択中の
  板タブを押し直しても currentChanged が出ず戻れなかった
- 一覧ペインを隠した状態／スレビューのみ配置で開くと
  詰めた一覧が見えず「機能していない」ように見えた
- subject キャッシュが無い板では、取得完了（200/304/失敗）
  でも表示判定（source 一致）で弾かれて戻らなかった
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def test_same_board_tab_click_returns_to_thread_list():
    app = _src("app.py")
    assert "self.board_tabs.tabBarClicked.connect(" in app
    assert "self.on_board_tab_clicked)" in app
    boardops = _src("boardops.py")
    handler = boardops[boardops.index("def on_board_tab_clicked"):]
    handler = handler[:handler.index("def _board_display_pending")]
    # 別タブでは tabBarClicked が currentChanged より先に来る
    # ので、既に選択中のタブだけここで処理する
    assert "index != self.board_tabs.currentIndex()" in handler
    assert "_thread_list_source" in handler
    assert "ensure_thread_list_visible" in handler
    assert "load_board(board)" in handler


def test_multi_row_board_button_same_click_returns():
    tabbar = _src("tabbar.py")
    assert "self.on_current_tab_clicked = None" in tabbar
    clicked = tabbar[tabbar.index("def _on_button_clicked"):]
    clicked = clicked[:clicked.index("def _apply_button_size")]
    assert "already_current" in clicked
    assert "on_current_tab_clicked(index)" in clicked
    viewops = _src("viewops.py")
    assert "board_multi_bar.on_current_tab_clicked" in viewops
    assert "already_current=True" in viewops


def test_explicit_list_open_shows_hidden_list_pane():
    windowops = _src("windowops.py")
    helper = windowops[windowops.index(
        "def ensure_thread_list_visible"):]
    helper = helper[:helper.index("def _capture_pane_sizes")]
    assert 'show_pane_right_side("list")' in helper
    assert "dock.show()" in helper
    assert "dock.raise_()" in helper
    pastlog = _src("pastlog.py")
    # ログ一覧・過去ログ一覧の両入口で必ず出す
    assert pastlog.count("ensure_thread_list_visible()") >= 2
    assert "ensure_thread_list_visible()" in _src("app.py")


def test_board_fetch_completion_displays_after_other_list():
    boardops = _src("boardops.py")
    # 明示オープンで表示待ちを立て、別リストの明示オープンで
    # 解除する（巡回完了がログ一覧等を上書きしない）
    assert "_board_list_display_pending = board.url" in boardops
    for name in ("pastlog.py", "app.py", "commandops.py"):
        assert '_board_list_display_pending = ""' in _src(name)
    # 200 完了は表示待ちなら display=True、304/失敗は
    # キャッシュ／空一覧で出し直す
    assert "display = True if self._board_display_pending(board)" \
        in boardops
    assert boardops.count("_redisplay_board_list(board)") >= 4
    redisplay = boardops[boardops.index(
        "def _redisplay_board_list"):]
    redisplay = redisplay[:redisplay.index(
        "def on_board_tab_changed")]
    assert "_show_subject(board, raw, display=True)" in redisplay
    assert "source=board.url" in redisplay


def test_past_log_list_reentry_and_log_list_failure_reason():
    pastlog = _src("pastlog.py")
    assert "_showing_past_log_list" in pastlog
    assert "_show_past_log_list_inner" in pastlog
    # ログ一覧の走査失敗は理由付きで出す（空のまま固まらない）
    assert "ログ一覧を読み込めませんでした" in pastlog
    assert "on_error=failed" in pastlog
    # 板一覧キャッシュをスレログとして出さない
    assert '("2ch", "bbsmenu.dat")' in pastlog
