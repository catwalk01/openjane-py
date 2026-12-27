"""フリーズ対策リファクタリングの隣接経路点検で見つけた漏れの回帰テスト。

キャッシュ／後回し／省略が陳腐化を生む経路を対象にする。
QtWidgets はこの VM で import できないため、Qt非依存の部品は
実物で、GUI 配線は静的検査で確認する（test_perf_refactor と同じ）。
"""
import sys
import types
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.model import Res, Thread  # noqa: E402
from openjane.readstate import ReadState  # noqa: E402
from openjane.tabcolorops import TabColorOpsMixin  # noqa: E402

SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def _body(name: str, start: str, end: str) -> str:
    text = _src(name)
    body = text[text.index(start):]
    return body[:body.index(end)]


class _FakeBar:
    def __init__(self):
        self.colors = {}
        self.icons = {}

    def setTabTextColor(self, index, color):
        self.colors[index] = color

    def setTabIcon(self, index, icon):
        self.icons[index] = icon


class _FakeTabs:
    def __init__(self, widgets):
        self.widgets = list(widgets)
        self.bar = _FakeBar()

    def tabBar(self):
        return self.bar

    def count(self):
        return len(self.widgets)

    def widget(self, index):
        return self.widgets[index]


def _with_fake_qtgui(fn):
    """_apply_native_tab 内の QColor/QIcon import を差し替えて実行する。"""
    saved = {k: sys.modules.get(k)
             for k in ("PySide6", "PySide6.QtGui", "PySide6.QtCore")}
    qtgui = types.ModuleType("PySide6.QtGui")
    qtgui.QColor = lambda color: color
    qtgui.QIcon = object
    qtcore = types.ModuleType("PySide6.QtCore")
    pyside = types.ModuleType("PySide6")
    sys.modules["PySide6"] = pyside
    sys.modules["PySide6.QtGui"] = qtgui
    sys.modules["PySide6.QtCore"] = qtcore
    try:
        return fn()
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


def test_native_tab_appearance_not_skipped_after_tab_shift():
    # 適用済み見た目を index だけで覚えると、タブを閉じて詰まった
    # 先のタブが「前任者と同じ見た目」になったときに省略され、
    # 実際の色（詰まる前の自分の色）が古いまま残る
    host = object.__new__(TabColorOpsMixin)
    view_a, view_b = object(), object()
    tabs = _FakeTabs([view_a, view_b])
    red = ("#ff0000", None, "新着あり")
    blue = ("#0000ff", None, "デフォルト")

    def scenario():
        assert host._apply_native_tab(tabs, 0, red) is True
        assert host._apply_native_tab(tabs, 1, blue) is True
        # 変わっていないタブは触らない（省略自体は維持）
        assert host._apply_native_tab(tabs, 1, blue) is False
        # A を閉じて B が index0 へ詰まり、同時に B の状態が
        # 赤へ変わった。index0 の適用済みは A の赤だが、B の
        # 実色は青なので当て直さなければならない
        tabs.widgets = [view_b]
        assert host._apply_native_tab(tabs, 0, red) is True
        assert tabs.bar.colors[0] == "#ff0000"

    _with_fake_qtgui(scenario)


def test_native_tab_appearance_applied_to_readded_tab():
    # 分割移動・分離から戻す・板タブ再オープンでは addTab し直した
    # タブは色・●を引き継がない。同じ index に前任者の適用済み
    # 見た目が残っていると省略されて無色のままになる
    host = object.__new__(TabColorOpsMixin)
    view_a, view_b, view_c = object(), object(), object()
    tabs = _FakeTabs([view_a, view_b])
    red = ("#ff0000", None, "新着あり")

    def scenario():
        assert host._apply_native_tab(tabs, 0, red) is True
        assert host._apply_native_tab(tabs, 1, red) is True
        tabs.widgets = [view_a]  # B を閉じる
        # 残った A は変化なしで省略されるが、閉じた分の
        # 適用済み記録はこの時点で捨てられなければならない
        assert host._apply_native_tab(tabs, 0, red) is False
        tabs.widgets = [view_a, view_c]  # 別タブを末尾へ追加
        assert host._apply_native_tab(tabs, 1, red) is True

    _with_fake_qtgui(scenario)


class _FlakyReadState:
    def __init__(self):
        self.version = 0
        self.fail = True
        self.reads = {}

    def read_count(self, board_url, dat_name):
        if self.fail:
            raise RuntimeError("boom")
        return self.reads.get((board_url, dat_name), 0)


def test_board_unread_signature_stored_only_after_success():
    # 署名を計算前に保存すると、計算で例外が出たときに
    # 「材料は同じ」と誤判定して次回以降ずっと省略され、
    # 板タブの新着点灯が古いまま固定される
    host = object.__new__(TabColorOpsMixin)
    host.settings = SimpleNamespace(tab_colors={}, theme="light",
                                    auto_reload=False,
                                    popular_threshold=3)
    host.tabs = {}
    host._board_unread = {}
    host._board_thread_counts = {
        "https://e.5ch.io/t/": [("1", 100)]}
    host._board_counts_version = 1
    host.current_board = None
    host.board_threads = []
    host.read_state = _FlakyReadState()
    try:
        host._sync_board_unread()
        raise AssertionError("例外が伝わるはず")
    except RuntimeError:
        pass
    host.read_state.fail = False
    host.read_state.reads[("https://e.5ch.io/t/", "1")] = 50
    host._sync_board_unread()
    assert host._board_unread["https://e.5ch.io/t/"] is True


def test_important_unread_cache_keyed_by_res_list_identity():
    # レス数が同じまま中身が差し替わる経路（416→全取得・
    # あぼーんでの作り直し）で、重要レス判定が古いまま残らない
    host = object.__new__(TabColorOpsMixin)
    host.settings = SimpleNamespace(popular_threshold=2)
    thread = Thread(board_url="https://e.5ch.io/t/", dat_name="1",
                    res_list=[
                        Res(number=1, name="n", mail="",
                            date_id="", body="a"),
                        Res(number=2, name="n", mail="",
                            date_id="", body="b"),
                        Res(number=3, name="n", mail="",
                            date_id="", body="c"),
                    ])
    assert host._has_important_unread(thread, 0) is False
    thread.res_list = [
        Res(number=1, name="n", mail="", date_id="", body="a"),
        Res(number=2, name="n", mail="", date_id="",
            body="&gt;&gt;1"),
        Res(number=3, name="n", mail="", date_id="",
            body="&gt;&gt;1"),
    ]
    assert host._has_important_unread(thread, 0) is True


def test_readstate_clear_read_actually_clears():
    # 「未読として閉じる」は既読を消す操作。mark_read(0) は
    # max で巻き戻らないため、専用の消去経路が要る
    state = ReadState()
    state.mark_read("https://e.5ch.io/t/", "1", 100)
    version = state.version
    state.clear_read("https://e.5ch.io/t/", "1")
    assert state.read_count("https://e.5ch.io/t/", "1") == 0
    assert state.version > version  # 省略判定の材料も進む
    ctx = _body("contextmenus.py", "def _close_tab_unread",
                "def _close_other_thread_tabs")
    assert "clear_read(thread.board_url" in ctx


def test_subject_fingerprint_stored_after_fill():
    # 詰め直しで例外が出たときに指紋だけ残ると、半端な一覧の
    # まま次回以降ずっと省略される。指紋は成功後に保存する。
    # 勢いは時刻で減るので時間バケットも材料に入れる
    body = _body("boardops.py", "def _show_subject",
                 "def _thread_list_scroll")
    assert body.index("self._fill_thread_table(") < \
        body.index("self._shown_subject_fingerprint =")
    assert "unread_first" in body
    assert "// 3600" in body


def test_global_display_changes_rerender_all_tabs():
    # 抽出クエリ変更・NG変更・板別スキン変更は全タブ共通の
    # 表示材料。現在タブだけ描くと、分割・分離側が古いまま
    # 残り、非表示タブにも保留印が付かない
    extract = _body("findops.py", "def _rerender_for_extract",
                    "def find_in_thread")
    assert "self._rerender_all_tabs()" in extract
    manage = _body("app.py", "def manage_ng", "def log_path")
    assert "self._rerender_all_tabs()" in manage
    add_ng = _body("threadops.py", "def add_ng",
                   "# --- スレッド表示 ---")
    # NG追加は _add_ng_rule に集約され、そちらで全タブ再描画
    assert "self._add_ng_rule(kind, pattern)" in add_ng
    add_rule = _body("contextmenus.py", "def _add_ng_rule",
                     "def _add_ng_name")
    assert "self._rerender_all_tabs()" in add_rule
    board_skin = _body("threadops.py", "def _set_board_skin",
                       "def _body_html_cached")
    assert "self._rerender_all_tabs()" in board_skin


def test_rerender_restores_current_and_marks_failed_pending():
    # 1タブの描画で例外が出ても、残りのタブ・現在タブの復元を
    # 止めない。失敗したタブは保留印を付けて表示時に描き直す
    for name, start, end in (
            ("viewops.py", "def _rerender_all_tabs",
             "def set_always_on_top"),
            ("viewops.py", "def _rerender_font_change",
             "def _render_font_pending"),
            ("threadops.py", "def _rerender_same_thread_tabs",
             "def toggle_ref_tree")):
        body = _body(name, start, end)
        assert "finally:" in body, name + start
        assert "_font_rerender_pending = True" in body, name + start


def test_thumbnail_flush_skips_closed_view():
    # 60ms の溜め込み中にタブを閉じたら、孤児ビューへ
    # サムネイルとスクロール復元を当てない
    body = _body("popupops.py", "def _flush_thumbnails",
                 "def _thumbnail_failure_pixmap")
    assert "tabs.values()" in body
    # 縦長画像でキャッシュが膨らまないよう高さも頭打ちにする
    on_thumb = _src("popupops.py")
    on_thumb = on_thumb[on_thumb.index("def _on_thumbnail"):]
    assert "thumbnail_box(" in on_thumb


def test_multi_row_signature_after_refresh_and_includes_lock():
    # 多段タブの署名を組み直し前に保存すると、例外時に
    # 次回ポーリングで省略されて古いボタンが固定される。
    # ロック表示（🔒）も署名の材料に入れる
    body = _body("tabbar.py", "def _poll", "def _ensure_polling")
    assert body.index("self.refresh()") < \
        body.index("self._signature = signature")
    assert "is_locked" in body
    apply_body = _body("tabbar.py", "def _apply_appearance",
                       "def _on_current_changed")
    assert apply_body.index("button.setStyleSheet") < \
        apply_body.index("self._appearances[index] = appearance")


def test_fill_thread_table_restores_sorting_on_error():
    # 詰める途中で例外が出ても並べ替え無効のまま残らない
    body = _body("boardops.py", "def _fill_thread_table_rows",
                 "def _note_server_date")
    assert "finally:" in body
    assert "setSortingEnabled(True)" in body
