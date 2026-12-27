"""起動時復元・閲覧位置の隣接経路・第2点検分の回帰テスト。

GUIはこのVMで起動できない（libEGLなし）ため、純粋ロジックは
フェイクで、配線は最小限のソース検査で確認する。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))

from openjane.config import Settings  # noqa: E402
from openjane.model import Board, Thread, resolve_board  # noqa: E402
from openjane.readstate import ReadState  # noqa: E402
from openjane.scroll_anchor import ScrollAnchor  # noqa: E402
from openjane.session import Session  # noqa: E402
from openjane.sessionops import SessionOpsMixin  # noqa: E402

BOARD = "https://hayabusa9.5ch.io/news4vip/"


def _src(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


class FakeView:
    def __init__(self, visible=True, anchor=None):
        self._visible = visible
        self._anchor = anchor
        self._restore_position_pending = None
        self._pending_scroll_anchor = None
        self._scroll_snapshot = None
        self._font_rerender_pending = False

    def isVisible(self):  # noqa: N802 - Qt名に合わせる
        return self._visible

    def capture_scroll_anchor(self):
        return self._anchor


def _fake(tabs=None):
    fake = SessionOpsMixin.__new__(SessionOpsMixin)
    fake.settings = Settings()
    fake.read_state = ReadState()
    fake.tabs = tabs or {}
    fake.active_group = None
    fake._position_dirty = False
    fake._position_suppressed = set()
    fake._schedule_session_save = lambda delay=1000: None
    return fake


def test_closed_board_tabs_do_not_resurrect(tmp_path):
    path = tmp_path / "session.dat"
    # 新形式で boards=[] は「板タブを全部閉じて終了」。
    # board_url の名残で閉じた板を復活させない
    path.write_text(json.dumps({
        "board_url": BOARD, "board_name": "VIP",
        "boards": [], "active_board": -1,
        "tabs": [], "active_tabs": [-1], "active_group": 0}),
        encoding="utf-8")
    loaded = Session.load(path)
    assert loaded.boards == []
    # 旧形式（boardsキー無し）は従来通り補完する
    path.write_text(json.dumps({
        "board_url": BOARD, "board_name": "VIP", "tabs": []}),
        encoding="utf-8")
    assert Session.load(path).boards == [
        {"url": BOARD, "name": "VIP"}]


def test_build_session_omits_board_not_open_and_local_tabs():
    fake = _fake()
    fake.open_boards = []
    fake.board_tabs = None
    # お気に入りスレを開いただけ（板タブは開いていない）状態
    fake.current_board = Board(name="VIP", url=BOARD,
                               category="ニュース")
    fake.thread_tabs = None
    fake.thread_tabs_b = None
    local = Thread(board_url="local://VIP/", dat_name="1",
                   title="検索結果")
    normal = Thread(board_url=BOARD, dat_name="2", title="通常")
    fake.tabs = {("local://VIP/", "1"): (local, FakeView()),
                 (BOARD, "2"): (normal, FakeView())}
    session = fake._build_session()
    assert session.board_url == "" and session.boards == []
    # ログ検索結果タブは取得先が無いので復元対象にしない
    assert [t["dat_name"] for t in session.tabs] == ["2"]


def test_resolve_board_keeps_category_and_name():
    known = Board(name="ニュース速報VIP", url=BOARD,
                  category="ニュース")
    # アドレスバー（名前=URL）・お気に入り（カテゴリ無し）・
    # ドロップ（名前=板キー）の仮Boardで上書きしない
    for incoming in (Board(name=BOARD, url=BOARD),
                     Board(name="VIPお気に入り", url=BOARD),
                     Board(name="news4vip", url=BOARD),
                     Board(name="", url=BOARD)):
        assert resolve_board(incoming, [known]) is known
    # カテゴリ明示（外部板）はそのまま使う
    external = Board(name="外部", url="https://example.invalid/b/",
                     category="外部板")
    assert resolve_board(external, [known]) is external
    # 未知の板は incoming のまま
    unknown = Board(name="新規", url="https://e.5ch.io/new/")
    assert resolve_board(unknown, [known]) is unknown


def test_suppressed_position_does_not_resurrect():
    thread = Thread(board_url=BOARD, dat_name="1", title="A")
    dup = Thread(board_url=BOARD, dat_name="1", title="A")
    view = FakeView(anchor=ScrollAnchor(100, 0.0))
    dup_view = FakeView(anchor=ScrollAnchor(90, 0.0))
    dup_view._restore_position_pending = ScrollAnchor(90, 0.0)
    fake = _fake(tabs={(BOARD, "1"): (thread, view),
                       (BOARD, "1", 99): (dup, dup_view)})
    fake.read_state.set_position(BOARD, "1", 100)
    # 未読として閉じる／ログ削除の後、開いたままの重複タブの
    # 定期保存・閉じる直前の記録で位置が復活しない
    fake._suppress_position_recording(thread)
    fake.read_state.clear_read(BOARD, "1")
    assert dup_view._restore_position_pending is None
    fake._capture_all_view_positions()
    fake._note_view_position(dup, ScrollAnchor(90, 0.0))
    assert fake.read_state.position(BOARD, "1") is None
    # 新規タブで開き直したら記録を再開する（消した位置へは
    # 飛ばない。既読も消えているので先頭から）
    new_view = FakeView()
    fake._arm_view_position_restore(thread, new_view)
    assert new_view._restore_position_pending is None
    fake._note_view_position(thread, ScrollAnchor(5, 0.0))
    assert fake.read_state.position(BOARD, "1")["number"] == 5


def test_local_thread_position_not_recorded():
    fake = _fake()
    thread = Thread(board_url="local://VIP/", dat_name="1",
                    title="検索結果")
    fake._note_view_position(thread, ScrollAnchor(42, 0.0))
    assert fake.read_state.entries == {}


class FakeGroup:
    def __init__(self, views):
        self._views = views
        self.texts = ["スレッド"] * len(views)
        self.tips = [""] * len(views)

    def indexOf(self, view):  # noqa: N802
        return self._views.index(view) \
            if view in self._views else -1

    def tabText(self, index):  # noqa: N802
        return self.texts[index]

    def setTabText(self, index, text):  # noqa: N802
        self.texts[index] = text

    def setTabToolTip(self, index, text):  # noqa: N802
        self.tips[index] = text


def test_sync_thread_tab_title_group_and_detached():
    fake = _fake()
    view = FakeView()
    group = FakeGroup([view])
    fake._group_of = lambda v: group if v is view else None
    fake.detached_windows = []
    thread = Thread(board_url=BOARD, dat_name="1",
                    title="取得で分かったタイトル")
    fake._sync_thread_tab_title(thread, view)
    assert group.texts == ["取得で分かったタイトル"]
    assert group.tips == ["取得で分かったタイトル"]
    # タイトルが空の描画で既存タブ名を潰さない
    fake._sync_thread_tab_title(
        Thread(board_url=BOARD, dat_name="1", title=""), view)
    assert group.texts == ["取得で分かったタイトル"]

    class FakeWindow:
        pass

    window = FakeWindow()
    window.view = view
    window.title = "スレッド"
    window.window_title = ""
    window.setWindowTitle = lambda t: setattr(
        window, "window_title", t)
    fake._group_of = lambda v: None
    fake.detached_windows = [window]
    fake._sync_thread_tab_title(thread, view)
    assert window.window_title == "取得で分かったタイトル"


def test_adjacent2_wiring():
    contextmenus = _src("contextmenus.py")
    threadops = _src("threadops.py")
    boardops = _src("boardops.py")
    inputops = _src("inputops.py")
    dialogs = _src("dialogs.py")
    # 未読として閉じるは位置記録を止めてから消す
    assert "record_position=False" in contextmenus
    assert contextmenus.count("_suppress_position_recording") >= 2
    # 取得し直したら記録再開（通常・過去ログの両経路）
    assert threadops.count("_allow_position_recording(thread)") == 2
    # 板を開く全入口が load_board の解決を通る
    assert "board = self._resolve_board(board)" in boardops
    # 一覧のDeleteキーもジェスチャ／右クリックと同じ
    # ログ削除経路（複数選択・確認1回）
    assert "_delete_selected_logs()" in inputops
    assert "def _delete_selected_logs" in contextmenus
    # 右クリックしたビューのタブを閉じる（現在タブではない）
    assert "_close_thread_view(view)" in contextmenus
    assert "self.active_group.currentIndex()))" not in \
        contextmenus[contextmenus.index("def thread_view_menu"):]
    # 分離窓の新着チェックはその窓のスレが対象
    assert "main._thread_for_view(self.view)" in dialogs
    # 描画でタブタイトルを実タイトルへ寄せる
    assert "_sync_thread_tab_title" in threadops
