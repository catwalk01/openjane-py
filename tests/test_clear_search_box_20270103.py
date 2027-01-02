"""検索後に検索欄を空にするオプション（既定オフ）の回帰テスト。

欄だけ空になり、結果・絞り込み・抽出・次へ／前へは
実行済みの語で続くこと、手で書き換えたら引き継ぎが
終わることを対象にする。QtWidgets はこの VM で import
できないため、実メソッドを偽コンボで駆動する。
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


class _FakeCombo:
    def __init__(self, text=""):
        self._text = text
        self.blocked = False

    def currentText(self):
        return self._text

    def setCurrentText(self, text):
        self._text = text

    def blockSignals(self, on):
        self.blocked = on


def _load_module(name, qtcore_attrs, qtwidgets_attrs):
    saved = {k: sys.modules.get(k) for k in
             ("PySide6", "PySide6.QtCore", "PySide6.QtWidgets",
              f"openjane.{name}")}
    qtcore = types.ModuleType("PySide6.QtCore")
    for attr in qtcore_attrs:
        setattr(qtcore, attr, object)
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    for attr in qtwidgets_attrs:
        setattr(qtwidgets, attr, object)
    sys.modules["PySide6"] = types.ModuleType("PySide6")
    sys.modules["PySide6.QtCore"] = qtcore
    sys.modules["PySide6.QtWidgets"] = qtwidgets
    sys.modules.pop(f"openjane.{name}", None)
    try:
        module = __import__(f"openjane.{name}", fromlist=[name])
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    return module


def _fake_ops(clear=True):
    module = _load_module(
        "findops", ("QTimer",), ("QCheckBox", "QComboBox"))
    ops = object.__new__(module.FindOpsMixin)
    ops.settings = types.SimpleNamespace(
        clear_search_box_after_search=clear,
        find_mode="normal", find_multiword="and",
        find_incremental=True, find_width_insensitive=False,
        find_extract_in_new_tab=False)
    ops.tabs = {}
    ops.find_extract_mode = "none"
    ops._active_find = None
    ops._active_find_view = None
    ops.history = []
    ops._record_search_history = ops.history.append
    ops.statusBar = lambda: types.SimpleNamespace(
        showMessage=lambda _m: None)
    return ops


def test_config_default_off_and_only_true_enables(tmp_path):
    import json
    from openjane.config import Settings
    assert Settings().clear_search_box_after_search is False
    path = tmp_path / "config.json"
    path.write_text(json.dumps(
        {"clear_search_box_after_search": "yes"}),
        encoding="utf-8")
    assert Settings.load(
        path).clear_search_box_after_search is False
    path.write_text(json.dumps(
        {"clear_search_box_after_search": True}),
        encoding="utf-8")
    assert Settings.load(
        path).clear_search_box_after_search is True


def test_past_log_search_clears_boxes_after_opening_dialog():
    ops = _fake_ops(clear=True)
    ops.search_edit = _FakeCombo("コンコンダンス")
    ops.vertical_search_edit = _FakeCombo("コンコンダンス")
    opened = []
    ops.open_search_dialog = opened.append
    ops.do_search()
    # ダイアログへは語が渡り、欄だけ空になる
    assert opened == ["コンコンダンス"]
    assert ops.search_edit.currentText() == ""
    assert ops.vertical_search_edit.currentText() == ""
    assert ops.history == ["コンコンダンス"]


def test_past_log_search_keeps_boxes_by_default():
    ops = _fake_ops(clear=False)
    ops.search_edit = _FakeCombo("語")
    ops.vertical_search_edit = _FakeCombo("語")
    ops.open_search_dialog = lambda _q: None
    ops.do_search()
    assert ops.search_edit.currentText() == "語"
    assert ops.vertical_search_edit.currentText() == "語"


def test_list_filter_clears_box_but_keeps_filter():
    ops = _fake_ops(clear=True)
    ops.list_search = _FakeCombo("タイトル")
    ops.vertical_list_search = _FakeCombo("タイトル")
    filtered = []

    def fake_filter(text, announce=False):
        filtered.append(text)
        ops._thread_list_filtered_query = text
    ops._filter_thread_list = fake_filter
    ops._on_list_search_committed()
    assert filtered == ["タイトル"]
    assert ops.list_search.currentText() == ""
    assert ops.vertical_list_search.currentText() == ""
    # 並べ替え・再読み込みの当て直しでも絞り込みが外れない
    assert ops._list_filter_query() == "タイトル"
    # 手で書き換えたら引き継ぎは終わる
    ops._on_list_search_text_changed("別")
    ops.list_search.setCurrentText("別")
    assert ops._list_filter_query() == "別"
    # 空欄Enterは絞り込み解除
    ops.list_search.setCurrentText("")
    ops._list_query_cleared = True
    ops._on_list_search_committed()
    assert filtered[-1] == ""
    assert ops._list_filter_query() == ""


def test_extract_clears_find_boxes_but_keeps_query():
    ops = _fake_ops(clear=True)
    ops.find_edit = _FakeCombo("本文の語")
    ops.vertical_find_edit = _FakeCombo("本文の語")
    ops._rerender_all_tabs = lambda: None
    ops._find_extract_buttons = lambda: []
    ops.set_find_extract("extract")
    assert ops.find_extract_mode == "extract"
    assert ops.find_edit.currentText() == ""
    assert ops.vertical_find_edit.currentText() == ""
    # 空欄でも実行済みの語で抽出・次へ／前へを続けられる
    assert ops._find_box_query() == "本文の語"
    assert ops._extract_query() == "本文の語"
    # 解除しても同じ語のハイライトへ引き継ぐ
    ops.current_thread = types.SimpleNamespace(
        board_url="https://example.test/board/",
        dat_name="1.dat")
    ops.set_find_extract("none")
    assert ops._active_find == (
        "本文の語", ("https://example.test/board/", "1.dat"))


def test_manual_find_edit_ends_query_carryover():
    ops = _fake_ops(clear=True)
    ops.find_edit = _FakeCombo("")
    ops._active_find = ("前の語", None)
    ops._find_query_cleared = True
    assert ops._find_box_query() == "前の語"
    ops._on_find_text_changed("")
    assert ops._find_box_query() == ""


def _fake_dialog(clear=True):
    # search_dialog の依存モジュールは Qt を引くので先に差し替える
    stubs = {}
    for name, attrs in (
            ("asyncutil", ("run_async", "run_async_cancellable")),
            ("dialogutil", ("guard_wheel_focus",
                            "make_dialog_resizable",
                            "resize_dialog_clamped")),
            ("model", ("Board",)),
            ("searchboards", ("EMPTY_REASONS", "MODE_ALL",
                              "MODE_CUSTOM", "SIMPLE_MODES",
                              "BoardChoice", "build_board_panel",
                              "dedupe_choices", "target_keys")),
            ("searchperiod", ("PERIOD_FORMATS", "PERIOD_MODES",
                              "period_label", "period_range"))):
        stub = types.ModuleType(f"openjane.{name}")
        for attr in attrs:
            setattr(stub, attr, object)
        stub.MODE_ALL = "all"
        stub.MODE_CUSTOM = "custom"
        stub.SIMPLE_MODES = ()
        stub.EMPTY_REASONS = {}
        stub.target_keys = lambda choices: choices
        stubs[f"openjane.{name}"] = stub
    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        module = _load_module(
        "search_dialog", ("Qt", "QTimer"),
        ("QAbstractItemView", "QButtonGroup", "QCheckBox",
         "QComboBox", "QDialog", "QGroupBox", "QHBoxLayout",
         "QLabel", "QLineEdit", "QListWidget", "QListWidgetItem",
         "QTextBrowser", "QPushButton", "QRadioButton",
         "QTreeWidget", "QTreeWidgetItem", "QVBoxLayout",
         "QWidget"))
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    dialog = object.__new__(module.SearchDialog)
    dialog.window = types.SimpleNamespace(
        settings=types.SimpleNamespace(
            clear_search_box_after_search=clear))
    dialog.query_edit = _FakeCombo("検索語")
    return module, dialog


def test_log_search_dialog_clears_after_enter_only_when_started():
    _module, dialog = _fake_dialog(clear=True)
    dialog._run_search = lambda record_history=False: True
    dialog._record_history_and_search()
    assert dialog.query_edit.currentText() == ""
    assert dialog._query_cleared_after_search is True
    # 対象待ち等で検索が始まらなかったら欄は残す
    _module, dialog = _fake_dialog(clear=True)
    dialog._run_search = lambda record_history=False: False
    dialog._record_history_and_search()
    assert dialog.query_edit.currentText() == "検索語"
    # 既定オフでは残す
    _module, dialog = _fake_dialog(clear=False)
    dialog._run_search = lambda record_history=False: True
    dialog._record_history_and_search()
    assert dialog.query_edit.currentText() == "検索語"


def test_log_search_dialog_reuses_executed_query_after_clear():
    module, dialog = _fake_dialog(clear=True)
    dialog.query_edit = _FakeCombo("")
    dialog._query_cleared_after_search = True
    dialog._last_search_query = "実行済みの語"
    dialog._search_generation = 0
    dialog._search_cancel = None
    dialog._search_record_pending = False
    dialog._pending_simple_mode = None
    dialog._defer_search_until_indexed = False
    dialog._target_choices = None
    dialog._empty_target_reason = lambda: ""
    dialog._period_range = lambda: (None, None)
    dialog._search_mode = lambda: "scan"
    dialog.regex_check = types.SimpleNamespace(
        isChecked=lambda: False)
    dialog.case_check = types.SimpleNamespace(
        isChecked=lambda: False)
    dialog.scope_combo = types.SimpleNamespace(
        currentIndex=lambda: 0)
    dialog.count_label = types.SimpleNamespace(
        setText=lambda _t: None)
    dialog.window.searcher = object()
    captured = {}

    def fake_run(_parent, work, done, on_error=None):
        captured["work"] = work
        return object()
    original = module.run_async_cancellable
    module.run_async_cancellable = fake_run
    try:
        assert dialog._run_search() is True
    finally:
        module.run_async_cancellable = original
    assert dialog._last_search_query == "実行済みの語"
    # 手で書き換えたら引き継ぎは終わり、空欄は空欄として扱う
    dialog._timer = types.SimpleNamespace(start=lambda: None)
    dialog._on_query_text_changed("")
    assert dialog._query_cleared_after_search is False


def test_settings_page_has_clear_search_box_option():
    text = _src("settings_dialog.py")
    assert "検索したら検索欄を空にする" in text
    assert "clear_search_box_after_search" in text
    # 検索・抽出ページに置く
    page = text[text.index('add_page("見つける・隠す", "検索・抽出"'):]
    assert "self.clear_search_box_check" in page[:2000]
