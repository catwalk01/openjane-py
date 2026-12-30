"""検索抽出を別タブで開く設定の回帰テスト。

QtWidgets はこの VM で import できないため、状態遷移は
フェイクで実物を動かし、GUI 配線は静的検査で確認する
（test_find_adjacent と同じ作法）。
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _fake_ops(new_tab=True):
    saved = {k: sys.modules.get(k) for k in
             ("PySide6", "PySide6.QtCore", "PySide6.QtWidgets",
              "openjane.findops")}
    qtcore = types.ModuleType("PySide6.QtCore")
    qtcore.QTimer = object
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    qtwidgets.QCheckBox = qtwidgets.QComboBox = object
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = qtcore
    sys.modules["PySide6.QtWidgets"] = qtwidgets
    sys.modules.pop("openjane.findops", None)
    try:
        from openjane.findops import FindOpsMixin
        from openjane.findquery import extract_tab_title
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    ops = object.__new__(FindOpsMixin)
    ops.settings = types.SimpleNamespace(
        find_mode="normal", find_multiword="and",
        find_incremental=True, find_width_insensitive=False,
        find_extract_in_new_tab=new_tab)
    ops.find_extract_mode = "none"
    ops.media_only = ops.link_only = ops.popular_only = False
    ops._ref_tree = None
    ops.messages = []
    ops.statusBar = lambda: types.SimpleNamespace(
        showMessage=ops.messages.append)
    ops.rendered = []
    ops.render_thread_tab = ops.rendered.append
    ops._record_search_history = lambda query: None
    ops._rerender_all_tabs = lambda: ops.rendered.append("ALL")
    ops.highlighted = []
    ops._highlight_thread_matches = (
        lambda view, query, announce=True:
        ops.highlighted.append((view, query)))
    return ops, extract_tab_title


class _View:
    def __init__(self):
        self.selections = ["stale"]
        self._find_extract_state = None

    def setExtraSelections(self, selections):
        self.selections = selections


class _Thread:
    def __init__(self, dat_name="1.dat", title="スレタイ"):
        self.board_url = "https://example.test/board/"
        self.dat_name = dat_name
        self.title = title


def _setup(ops, query="はじめ"):
    thread, view = _Thread(), _View()
    ops.tabs = {(thread.board_url, thread.dat_name): (thread, view)}
    ops.current_thread = thread
    ops.active_group = types.SimpleNamespace(
        currentWidget=lambda: view)
    ops.find_edit = types.SimpleNamespace(
        currentText=lambda: query)
    ops.find_bar = types.SimpleNamespace(isVisible=lambda: True)
    return thread, view


def test_extract_opens_duplicate_tab_and_keeps_original():
    ops, _title = _fake_ops()
    thread, view = _setup(ops)
    dup_thread, dup_view = _Thread(), _View()

    def open_new_tab(source):
        assert source is thread
        ops.tabs[(dup_thread.board_url, dup_thread.dat_name,
                  id(dup_view))] = (dup_thread, dup_view)
        ops.current_thread = dup_thread
        ops.active_group = types.SimpleNamespace(
            currentWidget=lambda: dup_view)
        return dup_view

    ops.open_thread_new_tab = open_new_tab
    ops.set_find_extract("extract")
    # 元タブは抽出状態にならず再描画もされない
    assert view._find_extract_state is None
    assert dup_view._find_extract_state == ("extract", "はじめ")
    assert ops.rendered == [dup_thread]
    assert ops.find_extract_mode == "none"
    # 抽出タブでの再抽出は新しいタブを増やさない
    ops.find_edit = types.SimpleNamespace(
        currentText=lambda: "つぎ")
    ops.open_thread_new_tab = lambda source: (_ for _ in ()).throw(
        AssertionError("再抽出でタブが増えた"))
    ops.set_find_extract("extract_tree")
    assert dup_view._find_extract_state == ("extract_tree", "つぎ")
    # 解除はそのタブだけ全表示へ戻す
    ops.set_find_extract("none")
    assert dup_view._find_extract_state is None
    assert ops.rendered[-1] is dup_thread


def test_extract_tab_title_and_highlight_scope():
    ops, extract_tab_title = _fake_ops()
    thread, view = _setup(ops)
    assert extract_tab_title("題", ("extract", "語")) == \
        "[抽出: 語] 題"
    assert extract_tab_title("題", ("extract_tree", "語")) == \
        "[抽出＋返信ツリー: 語] 題"
    assert extract_tab_title("題", None) == "題"
    # 抽出語のハイライトは抽出タブだけ（元タブは同じ板+キー
    # でも光らない）
    dup_view = _View()
    dup_view._find_extract_state = ("extract", "はじめ")
    ops._set_active_find("はじめ", thread=thread)
    ops._active_find_view = dup_view
    ops._refresh_find_highlight(view, thread)
    assert view.selections == []
    ops._refresh_find_highlight(dup_view, thread)
    assert ops.highlighted == [(dup_view, "はじめ")]


def test_failed_extract_keeps_extract_tab():
    ops, _title = _fake_ops()
    thread, view = _setup(ops, query="")
    view._find_extract_state = ("extract", "はじめ")
    ops.set_find_extract("extract_tree")
    assert view._find_extract_state == ("extract", "はじめ")
    assert "検索語を入力" in ops.messages[-1]


def test_config_default_off_and_sanitize(tmp_path):
    from openjane.config import Settings
    assert Settings().find_extract_in_new_tab is False
    path = tmp_path / "config.json"
    for raw, expected in (("true", True), ("false", False),
                          ('"yes"', False), ("1", False)):
        path.write_text(
            '{"find_extract_in_new_tab": %s}' % raw,
            encoding="utf-8")
        assert Settings.load(
            path).find_extract_in_new_tab is expected, raw


def test_wiring_settings_render_and_position():
    config = _src("config.py")
    assert "find_extract_in_new_tab: bool = False" in config
    assert "obj.find_extract_in_new_tab is True" in config
    dialog = _src("settings_dialog.py")
    assert "検索の抽出を別タブで開く" in dialog
    assert "settings.find_extract_in_new_tab = " in dialog
    threadops = _src("threadops.py")
    # 描画はビューごとの状態で抽出を決める
    assert "state_for(view)" in threadops
    assert "_collapsed_numbers(\n            thread, view=view)" \
        in threadops
    # 抽出表示中（別タブ・全タブ共通）の位置で元タブの
    # 閲覧位置を上書きしない
    assert "_note_view_position_from_view(t, v, anchor)" in threadops
    assert "not self._view_position_filtered(view)" in threadops
    sessionops = _src("sessionops.py")
    assert "extract_tab_title" in sessionops
    assert "_view_position_filtered(pair[1])" in sessionops
    findops = _src("findops.py")
    assert "_set_find_extract_in_tab" in findops
    assert "open_thread_new_tab(thread)" in findops


def test_clear_global_extract_after_setting_turned_on():
    # 全タブ共通抽出中に設定をオンへ切り替えても解除できる
    # （ビュー単位経路で「抽出表示ではありません」にならない）
    ops, _title = _fake_ops(new_tab=True)
    _thread, view = _setup(ops)
    ops.find_extract_mode = "extract"
    ops.set_find_extract("none")
    assert ops.find_extract_mode == "none"
    assert view._find_extract_state is None
    # 抽出タブと全タブ共通が両方ある場合の解除は両方消す
    view._find_extract_state = ("extract", "はじめ")
    ops.find_extract_mode = "extract"
    ops.set_find_extract("none")
    assert view._find_extract_state is None
    assert ops.find_extract_mode == "none"
    # 検索バーを閉じる経路（global_only）は抽出タブを残す
    view._find_extract_state = ("extract", "はじめ")
    ops.find_extract_mode = "extract"
    ops.set_find_extract("none", global_only=True)
    assert view._find_extract_state == ("extract", "はじめ")
    assert ops.find_extract_mode == "none"
