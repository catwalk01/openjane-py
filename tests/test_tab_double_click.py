"""スレタブ／板タブのダブルクリック更新の回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、既存テストと同じく
ソース検査で不変条件を確認する。tabBarDoubleClicked が実在
シグナルなのは PySide6 スタブ（QtWidgets.pyi の QTabWidget /
QTabBar）で確認済み。
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _body(src, start, end):
    body = src[src.index(start):]
    return body[:body.index(end)]


def test_native_tabs_connect_double_click():
    app = _src("app.py")
    assert "self.board_tabs.tabBarDoubleClicked.connect(" in app
    assert "self._on_board_tab_double_clicked)" in app
    assert "self.thread_tabs.tabBarDoubleClicked.connect(" in app
    # 分割ビューの2つ目グループにも配線する
    windowops = _src("windowops.py")
    assert "group_b.tabBarDoubleClicked.connect(" in windowops
    assert "group_b.tabBar().installEventFilter(self)" in windowops
    # ×上/左以外判定のためタブバーにイベントフィルタを付ける
    contextmenus = _src("contextmenus.py")
    assert "tabs.tabBar().installEventFilter(self)" in contextmenus


def test_double_click_suppressed_on_close_and_non_left():
    app = _src("inputops.py")
    body = _body(app, "# タブのダブルクリック更新",
                 "# スレ一覧のシングルクリックで開く")
    # 左ボタン以外（中・右）では更新しない
    assert "event.button() != Qt.MouseButton.LeftButton" in body
    # ×ボタン（タブボタン）上では更新しない
    assert "obj.tabButton(index, side)" in body
    assert "button.geometry().contains(pos)" in body
    # ×を押して閉じた直後、隣のタブを誤って更新しない
    assert "_tab_close_press_at" in body
    assert "recent_close" in body


def test_thread_tab_double_click_checks_that_thread():
    app = _src("threadops.py")
    body = _body(app, "def _on_thread_tab_double_clicked",
                 "def _on_board_tab_double_clicked")
    # 対象なしは理由を出す（無言で終わらない）
    assert "更新するスレタブがありません" in body
    assert "更新できません" in body
    # 表示中スレでなく、ダブルクリックしたタブのスレを更新する
    assert "for t, v in self.tabs.values() if v is view" in body
    assert "self.check_new_only(thread)" in body
    # 対象タブを前面にしてから更新する（切替が壊れない）
    assert "group.setCurrentIndex(index)" in body


def test_board_tab_double_click_reloads_list_once():
    app = _src("threadops.py")
    body = _body(app, "def _on_board_tab_double_clicked",
                 "def _finish_thread_refresh")
    assert "更新する板タブがありません" in body
    # 別板タブは1回目のクリックの切替で取得開始済みなので
    # 二重取得せず、表示中の板だけ明示的に更新する
    assert "if not was_current:" in body
    assert "self.load_board(board)" in body
    # 更新中は理由を出す
    assert "更新中です" in body


def test_multi_row_buttons_double_click():
    tabbar = _src("tabbar.py")
    # QPushButtonにダブルクリック用シグナルは無いのでフィルタで拾う
    assert "button.installEventFilter(self)" in tabbar
    body = _body(tabbar, "def eventFilter", "def _on_button_clicked")
    assert "QEvent.Type.MouseButtonDblClick" in body
    assert "Qt.MouseButton.LeftButton" in body
    assert "self.on_double_click(self.buttons.index(obj))" in body
    # 多段バー3本（板・スレ・分割2つ目）全部に配線する
    viewops = _src("viewops.py")
    assert "self.board_multi_bar.on_double_click" in viewops
    assert "self.thread_multi_bar.on_double_click" in viewops
    assert "bar_b.on_double_click" in viewops
    assert viewops.count("from_multi=True") == 3


def test_refresh_guards_and_reasons():
    app = _src("threadops.py")
    body = _body(app, "def check_new_only", "def on_dat")
    # 対象なし・キーなし・更新中は理由を出す
    assert "開いているスレッドはありません" in body
    assert "更新できません（板URL/キーがありません）" in body
    assert "は更新中です" in body
    # オートリロードは更新中でも静かにする
    assert "notify_busy=False" in _src("app.py")
    # 失敗時もガードを解除して理由を出す
    assert "_thread_refresh_failed" in body
    # on_dat/on_kako の終了経路でガードを解除する
    assert app.count("self._finish_thread_refresh(thread)") >= 4
    boardops = _src("boardops.py")
    # 板取得も二重取得ガード＋失敗理由
    assert "if board.url in self._loading_boards:" in boardops
    assert "_board_load_failed" in boardops
    assert "self._loading_boards.discard(board.url)" in boardops


def test_list_reload_keeps_thread_pane_open():
    # スレ一覧の更新だけでは2ペインの右側を一覧へ寄せない
    # （スレを見ながら更新するとスレ欄が閉じてしまう回帰防止）。
    # 板を選ぶ・板URLを開く等の移動では従来通り一覧へ寄る
    boardops = _src("boardops.py")
    body = _body(boardops, "def reload_thread_list",
                 "def load_board")
    assert 'show_pane_right_side("list")' not in body
    assert "self.load_board(self.current_board)" in body
    threadops = _src("threadops.py")
    body = _body(threadops, "def _on_board_tab_double_clicked",
                 "def _finish_thread_refresh")
    assert 'show_pane_right_side("list")' not in body
    # 板タブ右クリック「再読み込み」も更新だけなので寄せない
    contextmenus = _src("contextmenus.py")
    assert 'menu.addAction("再読み込み(&R)", ' \
        'lambda: self.load_board(board))' in contextmenus
    # 一方、板を選ぶ経路では一覧側へ寄るまま
    assert boardops.count('show_pane_right_side("list")') >= 3


def test_list_reload_in_menus():
    # スレ一覧更新はジェスチャ ↓↑ / keyconf と同じ list_reload
    # アクションをスレ覧メニューと更新メニューにも出す。
    # 同じ QAction なので keyconf でキーを割り当てれば
    # メニューにもショートカットが表示される
    menus = _src("menus.py")
    assert '"list_reload": self.reload_thread_list' in menus
    list_body = _body(menus, 'list_menu = menu_bar.addMenu("スレ覧(&L)")',
                      'thread_menu = menu_bar.addMenu')
    assert 'list_menu.addAction(a["list_reload"])' in list_body
    update_body = _body(menus, 'update_menu = menu_bar.addMenu("更新(&U)")',
                        'view_menu = menu_bar.addMenu')
    assert 'update_menu.addAction(a["list_reload"])' in update_body
    # 表記は keyconf のキャプション（スレ一覧を更新）
    keyconf = _src("keyconf.py")
    assert '"list_reload": ("", "スレ一覧を更新")' in keyconf
    # 板が無いときは理由表示（無言の無反応にしない）
    boardops = _src("boardops.py")
    body = _body(boardops, "def reload_thread_list", "def load_board")
    assert "先に板を開いてください" in body
