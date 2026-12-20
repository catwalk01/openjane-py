"""検索ハイライトずれ修正の隣接経路点検で見つけた漏れの回帰テスト。

実行済み検索の状態が、重複タブ・タブを閉じて開き直す・
オプション変更・抽出中の未実行クエリ・エラー実行などの
隣接経路で古いまま残ったり復活したりしないことを対象にする。
QtWidgets はこの VM で import できないため、Qt非依存の部品は
実物で、GUI 配線は静的検査で確認する（test_find_extract と同じ）。
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from openjane.findquery import FindOptions, compile_find  # noqa: E402

SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _body(name, start, end):
    text = _src(name)
    body = text[text.index(start):]
    return body[:body.index(end)]


def _regex_width(query):
    return compile_find(
        query, FindOptions(mode="regex", width_insensitive=True))


def test_regex_width_spans_match_extract_for_composed_chars():
    # ｶﾞ→ガ のような合成は、抽出（matches）では当たるのに
    # ハイライト（spans）では当たらない／逆、にならない
    for query, text, spans in (
            ("ガ", "ｶﾞ", [(0, 2)]),
            ("カ", "ｶﾞ", []),
            ("가", "가", [(0, 2)]),
            ("é", "é", [(0, 2)]),
            ("はじめ", "ｶﾞはじめ", [(2, 5)]),
            ("ss", "ß", [(0, 1)])):
        matcher = _regex_width(query)
        assert matcher.spans(text) == spans, (query, text)
        assert matcher.matches(text) == bool(spans), (query, text)


def test_spans_cap_is_document_order_for_multiword():
    # 語ごとに打ち切ると後ろの語の一致だけで cap が埋まり、
    # 文書先頭側の一致がハイライトから漏れる
    matcher = compile_find("b a", FindOptions())
    assert matcher.spans("a " * 10 + "b " * 10, cap=5) == [
        (0, 1), (2, 3), (4, 5), (6, 7), (8, 9)]


class _FakeView:
    def __init__(self, visible=True):
        self.selections = ["stale"]
        self._visible = visible
        self._font_rerender_pending = False

    def setExtraSelections(self, selections):
        self.selections = selections

    def isVisible(self):
        return self._visible


class _FakeThread:
    def __init__(self, dat_name):
        self.board_url = "https://example.test/board/"
        self.dat_name = dat_name
        self.res_list = [object()]
        self.notice = ""


class _FakeTimer:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


def _fake_find_ops():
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
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    ops = object.__new__(FindOpsMixin)
    ops.tabs = {}
    ops.find_extract_mode = "none"
    ops.highlighted = []
    ops._highlight_thread_matches = (
        lambda view, query, announce=True:
        ops.highlighted.append((view, query)))
    return ops


def test_set_active_clears_duplicate_tab_stale_highlight():
    # 同じスレの重複タブを例外にすると、実行したタブだけ
    # 新しい語で光り、重複側に前の語が残る
    ops = _fake_find_ops()
    thread_a = _FakeThread("1.dat")
    dup = _FakeThread("1.dat")
    view_a, view_dup = _FakeView(), _FakeView()
    ops.tabs = {("b", "1.dat"): (thread_a, view_a),
                ("b", "1.dat", 2): (dup, view_dup)}
    ops._set_active_find("新しい語", thread=thread_a)
    assert view_a.selections == []
    assert view_dup.selections == []
    # 重複側へ切り替えたときの当て直しで新しい語になる
    ops._refresh_find_highlight(view_dup, dup)
    assert ops.highlighted == [(view_dup, "新しい語")]


def test_set_active_without_thread_does_not_execute():
    # スレが無い状態で打った語を仮キーに紐付けると、後で
    # 開いたスレで勝手に検索されてしまう
    ops = _fake_find_ops()
    ops._set_active_find("はじめ", thread=None)
    assert ops._active_find is None
    assert ops._extract_query() == ""
    # 抽出の材料は全タブ共通の実行済み検索だけ
    thread_a = _FakeThread("1.dat")
    ops._set_active_find("はじめ", thread=thread_a)
    assert ops._extract_query() == ""
    ops._set_active_find("はじめ", global_scope=True)
    assert ops._extract_query() == "はじめ"


def test_tab_closed_drops_tied_find_unless_duplicate_remains():
    ops = _fake_find_ops()
    thread_a, thread_b = _FakeThread("1.dat"), _FakeThread("2.dat")
    view_a, view_b = _FakeView(), _FakeView()
    ops.tabs = {("b", "2.dat"): (thread_b, view_b)}
    ops._set_active_find("はじめ", thread=thread_a)
    view_b.selections = ["stale"]
    # 重複タブが残っていないので捨てる（開き直しても復活しない）
    ops._on_thread_tab_closed(thread_a)
    assert ops._active_find is None
    assert view_b.selections == []
    # 重複タブが残っていれば保持する
    ops.tabs = {("b", "1.dat"): (thread_a, view_a),
                ("b", "2.dat"): (thread_b, view_b)}
    ops._set_active_find("はじめ", thread=thread_a)
    ops._on_thread_tab_closed(thread_a)
    assert ops._active_find is not None
    # 抽出中（全タブ共通）はタブを閉じても捨てない
    ops._set_active_find("はじめ", global_scope=True)
    ops._on_thread_tab_closed(thread_a)
    assert ops._active_find == ("はじめ", None)


def test_refresh_all_highlights_tied_tab_and_clears_others():
    # オプション変更時に現在タブだけ当て直すと、別タブ・
    # 分離側のハイライトが旧オプションのまま残る
    ops = _fake_find_ops()
    thread_a, thread_b = _FakeThread("1.dat"), _FakeThread("2.dat")
    view_a, view_b = _FakeView(), _FakeView()
    ops.tabs = {("b", "1.dat"): (thread_a, view_a),
                ("b", "2.dat"): (thread_b, view_b)}
    ops._set_active_find("はじめ", thread=thread_a)
    view_a.selections = view_b.selections = ["stale"]
    ops._refresh_all_find_highlights()
    assert ops.highlighted == [(view_a, "はじめ")]
    assert view_b.selections == []


def test_fail_find_clears_active_and_rerenders_extract():
    # 空・不正な語で実行に失敗したとき、現在タブだけ消して
    # 実行済み検索を残すと再描画で前の語が復活する
    ops = _fake_find_ops()
    thread_a = _FakeThread("1.dat")
    view_a = _FakeView()
    ops.tabs = {("b", "1.dat"): (thread_a, view_a)}
    ops.find_extract_mode = "extract"
    events = []
    ops._rerender_for_extract = lambda: events.append("rerender")
    ops.statusBar = lambda: types.SimpleNamespace(
        showMessage=lambda message: events.append(message))
    ops._set_active_find("はじめ", global_scope=True)
    view_a.selections = ["stale"]
    ops._fail_find_in_thread("正規表現が不正です")
    assert ops._active_find is None
    assert view_a.selections == []
    # 理由表示は抽出再描画の注記で上書きされない順序
    assert events == ["rerender", "正規表現が不正です"]


def test_clear_active_cancels_pending_extract_debounce():
    # バーを閉じた後に保留中の抽出再描画が遅れて走らない
    ops = _fake_find_ops()
    ops._find_debounce = _FakeTimer()
    ops._clear_active_find()
    assert ops._find_debounce.stopped


def test_extract_render_uses_executed_query_not_bar_text():
    # 抽出の描画・折りたたみ文脈がバーの現在値を読むと、
    # インクリメンタルOFFで書き換えただけの未実行の語で
    # 再描画のたびに勝手に抽出し直してしまう
    threadops = _src("threadops.py")
    render = threadops[threadops.index("def render_thread_tab"):]
    assert "_extract_query" in render
    context = _body("threadops.py", "def _tree_collapse_context",
                    "def _collapsed_numbers")
    assert "_extract_query" in context
    assert "find_edit" not in context
    # オプション変更でも未実行の語を実行しない。実行済みは
    # 全タブへ当て直す（別タブ・分離側を旧条件のままにしない）
    options = _body("findops.py", "def _on_find_options_changed",
                    "def toggle_find_bar")
    assert "find_edit.currentText" not in options
    assert "_refresh_all_find_highlights" in options


def test_find_wiring_adjacent_paths():
    findops = _src("findops.py")
    threadops = _src("threadops.py")
    # 2ペインでスレビューが隠れていても、開いているバーの語で
    # 検索する（過去ログ検索欄の語にすり替わらない）
    find = _body("findops.py", "def find_in_thread",
                 "def _highlight_thread_matches")
    assert "find_bar.isHidden()" in find
    assert "_fail_find_in_thread" in find
    # タブを閉じたら実行済み検索を捨てる通知、タブ切替での
    # 当て直し（再描画中は描画後の当て直しに任せる）
    close = _body("threadops.py", "def close_tab",
                  "def restore_closed_tab")
    assert "_on_thread_tab_closed" in close
    changed = _body("threadops.py", "def on_thread_tab_changed",
                    "# --- スレッドタブ ---")
    assert "_refresh_find_highlight" in changed
    assert "_suppress_find_refresh" in changed
    assert "_suppress_find_refresh" in threadops[
        threadops.index("def render_thread_tab"):]
    # 抽出できなかった理由を「解除しました」で上書きしない。
    # 切替時は保留中のデバウンス再描画も止める
    extract = _body("findops.py", "def set_find_extract",
                    "def toggle_find_extract_from_menu")
    assert 'prev_mode != "none"' in extract
    assert "_cancel_find_debounce" in extract
    assert findops.count("_cancel_find_debounce") >= 3


def _status_recorder(ops):
    messages = []
    ops.statusBar = lambda: types.SimpleNamespace(
        showMessage=messages.append)
    return messages


def test_extract_apply_without_current_tab_still_rerenders():
    # 全タブ分離中は現在のタブが無い。抽出は全タブ共通なので、
    # 入力・オプション変更・語の消去が分離側へ反映されなければ
    # 旧クエリの抽出表示が残る
    ops = _fake_find_ops()
    ops.find_extract_mode = "extract"
    ops.active_group = types.SimpleNamespace(
        currentWidget=lambda: None)
    events = []
    ops._rerender_for_extract = lambda: events.append("rerender")
    ops._apply_find_to_thread()
    assert events == ["rerender"]
    # デバウンス経路（インクリメンタル入力）も同じ
    started = []
    ops._find_debounce = types.SimpleNamespace(
        start=started.append, stop=lambda: None)
    ops._apply_find_to_thread(debounce_extract=True)
    assert started == [250]
    # 非抽出では現在のタブが無ければ何もしない（従来通り）
    ops.find_extract_mode = "none"
    ops._apply_find_to_thread()
    assert events == ["rerender"]


def test_find_enter_in_extract_without_current_tab_executes():
    # インクリメンタルOFF・全タブ分離中でEnterしても、抽出は
    # 全タブ共通の実行として反映される（移動だけしない）
    ops = _fake_find_ops()
    ops.settings = types.SimpleNamespace(
        find_mode="normal", find_multiword="and",
        find_incremental=False, find_width_insensitive=False)
    ops.find_extract_mode = "extract"
    ops.find_bar = types.SimpleNamespace(isHidden=lambda: False)
    ops.find_edit = types.SimpleNamespace(
        currentText=lambda: "はじめ")
    ops.active_group = types.SimpleNamespace(
        currentWidget=lambda: None)
    ops._record_search_history = lambda query: None
    events = []
    ops._rerender_for_extract = lambda: events.append("rerender")
    messages = _status_recorder(ops)
    ops.find_in_thread(forward=True)
    assert ops._active_find == ("はじめ", None)
    assert events == ["rerender"]
    assert "反映しました" in messages[-1]
    # 非抽出では現在のタブが無ければ実行しない（従来通り）
    ops.find_extract_mode = "none"
    ops._active_find = None
    ops.find_in_thread(forward=True)
    assert ops._active_find is None
    assert messages[-1] == "開いているスレッドタブはありません"


def test_failed_extract_keeps_reason_and_drops_active():
    # 抽出中に空・不正な語で抽出を押し直すと、理由表示が
    # 「解除しました」で上書きされ、前の抽出検索も現在スレの
    # ハイライトとして引き継がれてしまっていた
    for query, reason in (("", "抽出する検索語を入力してください"),
                          ("(", "正規表現が不正です")):
        ops = _fake_find_ops()
        ops.settings = types.SimpleNamespace(
            find_mode="regex", find_multiword="and",
            find_incremental=True, find_width_insensitive=False)
        ops.find_extract_mode = "extract"
        ops.find_edit = types.SimpleNamespace(
            currentText=lambda q=query: q)
        ops.current_thread = _FakeThread("1.dat")
        ops._set_active_find("はじめ", global_scope=True)
        ops._rerender_all_tabs = lambda: None
        messages = _status_recorder(ops)
        ops.set_find_extract("extract_tree")
        assert ops.find_extract_mode == "none"
        assert ops._active_find is None
        assert messages[-1].startswith(reason), messages
    # 明示的に解除したときは従来通り解除メッセージが出る
    ops = _fake_find_ops()
    ops.find_extract_mode = "extract"
    ops.find_edit = types.SimpleNamespace(
        currentText=lambda: "はじめ")
    ops.current_thread = _FakeThread("1.dat")
    ops._set_active_find("はじめ", global_scope=True)
    ops._rerender_all_tabs = lambda: None
    messages = _status_recorder(ops)
    ops.set_find_extract("none")
    assert messages[-1].startswith("抽出を解除しました")


def _fake_view_ops():
    saved = {k: sys.modules.get(k) for k in
             ("PySide6", "PySide6.QtWidgets", "openjane.dialogs",
              "openjane.viewops")}
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    for name in ("QApplication", "QDialog", "QMessageBox",
                 "QTreeWidgetItem"):
        setattr(qtwidgets, name, object)
    dialogs = types.ModuleType("openjane.dialogs")
    dialogs.ExternalBoardDialog = object
    dialogs.set_window_on_top = lambda window, on: None
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtWidgets"] = qtwidgets
    sys.modules["openjane.dialogs"] = dialogs
    sys.modules.pop("openjane.viewops", None)
    try:
        from openjane.viewops import ViewOpsMixin
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    return object.__new__(ViewOpsMixin)


def test_detach_or_pane_show_syncs_find_highlight():
    # 重複タブの片方で検索すると他方は消えたままになる。その側を
    # 分離・ペイン再表示してもタブ切替が起きず、再描画保留も
    # 無ければハイライトが付かないままだった
    ops = _fake_view_ops()
    thread = _FakeThread("1.dat")
    view = _FakeView()
    ops.tabs = {("b", "1.dat"): (thread, view)}
    refreshed = []
    ops._refresh_find_highlight = (
        lambda v, t: refreshed.append((v, t)))
    assert ops._render_font_pending(thread, view) is False
    assert refreshed == [(view, thread)]
    # 非表示・未登録ビューには当てない
    hidden = _FakeView(visible=False)
    ops.tabs = {("b", "1.dat"): (thread, hidden)}
    assert ops._render_font_pending(thread, hidden) is False
    assert refreshed == [(view, thread)]
    # 再描画保留があるときは描画後の当て直しに任せる（二重にしない）
    view._font_rerender_pending = True
    ops.tabs = {("b", "1.dat"): (thread, view)}
    ops.thread_tabs = ops.thread_tabs_b = None
    ops.active_group = None
    rendered = []
    ops.render_thread_tab = rendered.append
    assert ops._render_font_pending(thread, view) is True
    assert rendered == [thread]
    assert refreshed == [(view, thread)]


def test_option_toggle_to_invalid_regex_announces_reason(tmp_path):
    # 通常モードで実行した「はじ(」を正規表現へ切り替えると、
    # ハイライトが理由なしに消えるだけだった（当て直しは
    # announce=False）。切替時点で不正理由を表示する
    from openjane.config import Settings
    ops = _fake_find_ops()
    ops.settings = Settings()
    ops.config_dir = tmp_path
    ops.list_search = None
    messages = _status_recorder(ops)
    thread = _FakeThread("1.dat")
    view = _FakeView()
    ops.tabs = {("b", "1.dat"): (thread, view)}
    ops._set_active_find("はじ(", thread=thread)

    class _Combo:
        def __init__(self, data):
            self._data = data

        def currentData(self):
            return self._data

    class _Check:
        def __init__(self, on):
            self._on = on

        def isChecked(self):
            return self._on

    widgets = {"mode": _Combo("regex"), "multi": _Combo("and"),
               "incremental": _Check(True), "width": _Check(False)}
    ops._find_option_widgets = []
    ops._on_find_options_changed(widgets)
    assert ops.settings.find_mode == "regex"
    assert messages[-1].startswith("正規表現が不正です"), messages
    # 有効な語への切替では理由表示で上書きしない
    ops._set_active_find("はじ|はじめ", thread=thread)
    ops._on_find_options_changed(widgets)
    assert "正規表現" in messages[-1]
    assert "不正" not in messages[-1]


def test_log_search_error_clears_stale_results():
    # ログ検索で不正な正規表現になると、エラー表示の下に
    # 前の検索結果が残ってそのまま開けてしまっていた
    body = _body("search_dialog.py", "def _run_search",
                 "def _record_history_and_search")
    error = body[body.index("except Exception"):]
    assert error.index("self.results.clear()") < \
        error.index("検索エラー")
