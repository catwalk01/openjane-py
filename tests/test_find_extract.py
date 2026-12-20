"""スレビュー内検索・抽出・スレ一覧絞り込みの検索オプションのテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.findquery import (FindOptions, compile_find,
                                extract_numbers,
                                normalize_regex_pattern,
                                sanitize_find_options, split_terms,
                                to_utf16_spans)
from openjane.model import Res

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _m(query, mode="normal", **kw):
    return compile_find(query, FindOptions(mode=mode, **kw))


def _res(number, body):
    return Res(number=number, name="名無し", mail="", date_id="",
               body=body, title="")


def test_normal_multiword_and_or():
    assert _m("foo bar").matches("foo and bar")
    assert not _m("foo bar").matches("foo only")
    assert _m("foo bar", multiword="or").matches("foo only")
    assert _m("foo　bar").matches("bar foo")  # 全角空白区切り
    assert _m('"foo bar" baz').matches("xx foo bar yy baz")
    assert split_terms('"a b" c') == ["a b", "c"]
    assert _m("FOO").matches("foo")  # 大文字小文字は常時吸収


def test_regex_mode_and_error():
    assert _m(r"a.c", "regex").matches("abc")
    assert not _m(r"a.c", "regex").matches("ac")
    bad = _m("[", "regex")
    assert bad.error and not bad.usable and not bad.matches("[")
    # 正規表現ではマルチワード分割しない
    assert _m(r"foo bar", "regex").matches("foo bar")
    assert not _m(r"foo bar", "regex").matches("bar foo")


def test_regex_alternation_input_variants():
    # 「|が機能してない」報告の再現: 空白入り・全角｜だと
    # 空白込み／全角文字そのものを探しに行って当たらなかった
    for query in ("猫|犬", "猫 | 犬", "猫　|　犬", "猫｜犬",
                  "猫 ｜ 犬"):
        matcher = _m(query, "regex")
        assert matcher.matches("猫がいる"), query
        assert matcher.matches("犬がいる"), query
        assert not matcher.matches("鳥がいる"), query
        assert matcher.spans("x犬y") == [(1, 2)], query
    # グループ・量指定子・文字クラスも通常通り
    assert _m(r"(猫|犬)+", "regex").matches("猫犬猫")
    assert _m(r"(猫 | 犬)+", "regex").spans("猫犬") == [(0, 2)]
    assert _m(r"[0-9]{2,3}円|無料", "regex").matches("無料")
    assert _m(r"a.c|xyz", "regex").matches("xyz")
    # エスケープと文字クラス内の |・空白はそのまま
    assert normalize_regex_pattern(r"a \| b | c") == r"a \| b|c"
    assert normalize_regex_pattern("[ | ] | x") == "[ | ]|x"
    assert _m(r"a \| b", "regex").matches("a | b")
    assert _m("[ | ]", "regex").matches("|")
    # 通常モードでは | は文字そのもの（マルチワードORは別）
    assert not _m("猫|犬").matches("犬")
    assert _m("猫|犬").matches("猫|犬")
    # マルチワード設定は正規表現に影響しない（分割しない）
    assert _m("猫 | 犬", "regex", multiword="and").matches("犬")
    assert _m("猫 | 犬", "regex", multiword="or").matches("猫")


def test_regex_width_insensitive_kana():
    # 全半角一致の説明通り、かな種別の揺れも吸収する
    for query, text in (("かたかな", "カタカナ"),
                        ("カタカナ", "かたかな"),
                        ("ｶﾀｶﾅ", "かたかな"),
                        ("かたかな|ひらがな", "カタカナ")):
        matcher = _m(query, "regex", width_insensitive=True)
        assert matcher.matches(text), (query, text)
    assert _m("かたかな", "regex",
              width_insensitive=True).spans("xカタカナy") == [(1, 5)]
    # 全半角一致オフではかな種別は区別する
    assert not _m("かたかな", "regex").matches("カタカナ")


def test_width_insensitive():
    assert _m("ＡＢＣ123", width_insensitive=True).matches("abc１２３")
    assert _m("ｶﾀｶﾅ", width_insensitive=True).matches("かたかな")
    assert _m("かたかな", width_insensitive=True).matches("カタカナ")
    assert not _m("ＡＢＣ").matches("abc")
    # ハイライト位置が元の文字列基準でずれない
    assert _m("ＡＢ", width_insensitive=True).spans("xabＡＢ") == [
        (1, 3), (3, 5)]


def test_migemo_kana():
    assert _m("kensaku", "migemo").matches("けんさくする")
    assert _m("kensaku", "migemo").matches("ケンサク")
    assert _m("kensaku", "migemo").matches("kensaku")  # ローマ字自体
    # 辞書なし簡易版の限界: 漢字の読みには当たらない
    assert not _m("kensaku", "migemo").matches("検索")
    assert _m("toukyou", "migemo").matches("とうきょう")
    assert _m("toukyou", "migemo").matches("トーキョー")
    assert _m("gakkou", "migemo").matches("がっこう")
    assert _m("sensei", "migemo").matches("せんせー")
    assert _m("shinbun", "migemo").matches("しんぶん")
    assert _m("kyou", "migemo").matches("きょう")


def test_migemo_incremental_prefix():
    # 入力途中の未完成音節でも絞り込める
    assert _m("k", "migemo").matches("かきくけこ")
    assert _m("ky", "migemo").matches("きょう")
    assert _m("ken", "migemo").matches("けんさく")
    assert _m("sh", "migemo").matches("しゃしん")
    assert not _m("ky", "migemo").matches("かきくけこ")


def test_migemo_multiword_and_japanese_query():
    assert _m("ken saku", "migemo").matches("けん さく")
    assert _m("けんさく", "migemo").matches("ケンサク")
    assert _m("kensaku", "migemo").spans("xけんさくy") == [(1, 5)]


def test_extract_numbers():
    res = [_res(1, "本文"), _res(2, "&gt;&gt;1 返信"),
           _res(3, "&gt;&gt;2 返信の返信"), _res(4, "独立"),
           _res(5, "&gt;&gt;4 独立への返信")]
    assert extract_numbers(res, {3}, tree=False) == {3}
    # ツリー: 祖先（文脈）と子孫を含む
    assert extract_numbers(res, {2}, tree=True) == {1, 2, 3}
    assert extract_numbers(res, {4}, tree=True) == {4, 5}
    assert extract_numbers(res, set(), tree=True) == set()
    assert extract_numbers(res, {99}, tree=True) == set()


def test_options_sanitize_and_config(tmp_path):
    opts = sanitize_find_options("bogus", "xor", "yes", 1)
    assert (opts.mode, opts.multiword) == ("normal", "and")
    assert opts.incremental is True
    assert opts.width_insensitive is False
    settings = Settings(find_mode="migemo", find_multiword="or",
                        find_incremental=False,
                        find_width_insensitive=True)
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.find_mode == "migemo"
    assert loaded.find_multiword == "or"
    assert loaded.find_incremental is False
    assert loaded.find_width_insensitive is True
    # 壊れた値は既定へ
    path.write_text('{"find_mode": 3, "find_incremental": "x"}',
                    encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.find_mode == "normal"
    assert loaded.find_incremental is True


def test_gui_wiring():
    app = _src("app.py")
    findops = _src("findops.py")
    boardops = _src("boardops.py")
    threadops = _src("threadops.py")
    # 両バーに共有オプション、抽出ボタン
    assert app.count("build_find_option_widgets") == 2
    assert '"抽出"' in app and '"抽出＋返信ツリー"' in app
    assert "FindOpsMixin" in app
    # インクリメンタル設定を両方で尊重
    assert "_on_list_search_text_changed" in app
    assert "find_options().incremental" in findops
    # 抽出はNG・人気レスの後段で、0件理由を表示
    body = threadops[threadops.index("def render_thread_tab"):]
    assert body.index("ng_filter.apply") < body.index("extract_numbers")
    assert "一致なし" in body
    assert 'extract_mode == "extract_tree"' in body
    # 一覧絞り込みも同じマッチャ、不正正規表現は理由表示
    filt = boardops[boardops.index("def _filter_thread_list"):]
    assert "_find_matcher" in filt and "matcher.error" in filt
    # 閉じたら全タブ共通抽出だけ解除（隠れたままにしない。
    # 別タブ抽出タブは残す）
    assert "global_only=True" in findops


def test_highlight_spans_utf16_emoji_offset():
    # QTextCursor の位置はUTF-16単位。絵文字（BMP外）が前にあると
    # Python基準の位置のままでは無関係な文字列が光る
    # （「はじめ」検索で「の子供」が光った報告の再現）
    text = "🍆🍆の子供はじめ"
    spans = _m("はじめ", "regex").spans(text)
    assert spans == [(5, 8)]  # Python基準
    assert to_utf16_spans(text, spans) == [(7, 10)]  # UTF-16基準
    # 一致自体に絵文字を含む場合も幅が2単位になる
    text2 = "a🍆b🍆"
    assert to_utf16_spans(text2, _m("🍆").spans(text2)) == [
        (1, 3), (4, 6)]
    assert to_utf16_spans("abc", []) == []


def test_regex_width_spans_map_back_to_original():
    # 正規化で文字数が変わっても元の位置へ戻す（ß→ss、ﬁ→fi）
    assert _m("はじめ", "regex",
              width_insensitive=True).spans("ßはじめ") == [(1, 4)]
    assert _m("はじめ", "regex",
              width_insensitive=True).spans("ﬁはじめ") == [(1, 4)]
    assert _m("ss", "regex",
              width_insensitive=True).spans("aßb") == [(1, 2)]


class _FakeView:
    def __init__(self):
        self.selections = ["stale"]

    def setExtraSelections(self, selections):
        self.selections = selections


class _FakeThread:
    def __init__(self, dat_name):
        self.board_url = "https://example.test/board/"
        self.dat_name = dat_name


def _fake_find_ops():
    # このVMはlibEGLなしでQtWidgetsをimportできないので差し替える
    import types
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


def test_refresh_highlight_only_executed_same_thread():
    ops = _fake_find_ops()
    thread_a, thread_b = _FakeThread("1.dat"), _FakeThread("2.dat")
    view_a, view_b = _FakeView(), _FakeView()
    ops.tabs = {("b", "1.dat"): (thread_a, view_a),
                ("b", "2.dat"): (thread_b, view_b)}
    # 未実行（バーに語が残っているだけ）では読み込みで検索せず、
    # 旧ハイライトも消える
    ops._refresh_find_highlight(view_b, thread_b)
    assert view_b.selections == [] and ops.highlighted == []
    # スレAで実行した検索はAの再描画でのみ当て直し、Bへは
    # 引き継がずBの旧ハイライトを消す
    ops._set_active_find("はじめ", thread=thread_a)
    assert view_b.selections == []
    view_b.selections = ["stale"]
    ops._refresh_find_highlight(view_a, thread_a)
    assert ops.highlighted == [(view_a, "はじめ")]
    ops._refresh_find_highlight(view_b, thread_b)
    assert view_b.selections == []
    assert ops.highlighted == [(view_a, "はじめ")]
    # 抽出中（全タブ共通）は別スレでも当て直す
    ops._set_active_find("はじめ", global_scope=True)
    ops._refresh_find_highlight(view_b, thread_b)
    assert ops.highlighted[-1] == (view_b, "はじめ")
    # 解除で全タブ消える
    view_a.selections = view_b.selections = ["stale"]
    ops._clear_active_find()
    assert view_a.selections == [] and view_b.selections == []


def test_find_wiring_no_auto_search_on_load():
    findops = _src("findops.py")
    threadops = _src("threadops.py")
    # 再描画は実行済み検索の当て直しだけ（バー残留語で検索しない）
    body = threadops[threadops.index("def render_thread_tab"):]
    assert "_refresh_find_highlight" in body
    assert "find_edit.currentText" not in body
    # オプション変更だけでは未実行の語を検索しない
    opts = findops[findops.index("def _on_find_options_changed"):]
    opts = opts[:opts.index("def toggle_find_bar")]
    assert "_active_find" in opts
    # バーを閉じたら全タブのハイライトを消す
    toggle = findops[findops.index("def toggle_find_bar"):]
    toggle = toggle[:toggle.index("def set_find_extract")]
    assert "_clear_active_find" in toggle
    # ハイライト/ジャンプ位置はUTF-16基準へ変換する
    assert findops.count("to_utf16_spans") >= 2


def test_regex_haji_hajime_and_mode_change_applies(tmp_path):
    # 「はじ|はじめ」がスレ欄検索で効かない報告の回帰。
    # 真因は検索エンジンではなく、モード変更が設定へ反映されて
    # いなかったこと: lambda接続では QObject.sender() が None に
    # なり（PySide6実測）、変更元が見つからず変更が捨てられて
    # いた。正規表現を選んでも通常検索のままだった
    matcher = _m("はじ|はじめ", "regex")
    assert matcher.matches("はじめまして")
    assert matcher.spans("はじめまして はじ") == [(0, 2), (7, 9)]
    # 通常モードでは | は文字そのもの（仕様）
    assert not _m("はじ|はじめ").matches("はじめまして")

    findops = _src("findops.py")
    assert "self.sender()" not in findops
    assert "lambda _i, w=widgets: self._on_find_options_changed(w)" \
        in findops

    ops = _fake_find_ops()
    ops.settings = Settings()
    ops.config_dir = tmp_path
    ops.list_search = None
    ops._active_find = None
    messages = []

    class _Bar:
        def showMessage(self, text):
            messages.append(text)

    ops.statusBar = lambda: _Bar()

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
               "incremental": _Check(False), "width": _Check(False)}
    ops._find_option_widgets = []
    ops._on_find_options_changed(widgets)
    assert ops.settings.find_mode == "regex"
    assert ops.settings.find_incremental is False
    assert ops.find_options().mode == "regex"
    # 保存もされている（再起動後も正規表現のまま）
    loaded = Settings.load(tmp_path / "config.json")
    assert loaded.find_mode == "regex"
    assert any("正規表現" in m for m in messages)
    # 変更元なしでは何もしない（旧sender()経路の再発防止）
    ops._on_find_options_changed()
    assert ops.settings.find_mode == "regex"
    # 通常モードで | を含む語が0件のときのヒント
    ops.settings.find_mode = "normal"
    assert "正規表現モード" in ops._find_zero_hint("はじ|はじめ")
    ops.settings.find_mode = "regex"
    assert ops._find_zero_hint("はじ|はじめ") == ""


def test_regex_empty_alternatives_do_not_match_everything():
    # 「a|」「|a」「a||b」は空文字列にも当たる正規表現で、
    # 抽出・一覧では全件一致なのにハイライトは付かなかった。
    # 最上位の空の選択肢は落とし、入力途中の末尾 | でも
    # 前の語だけを探す（演算子モードのORと揃える）
    for query in ("猫|", "|猫", "猫||犬", "猫 | ", " | 猫",
                  "猫| |犬", "猫｜"):
        matcher = _m(query, "regex")
        assert not matcher.error, query
        assert matcher.matches("猫がいる"), query
        assert not matcher.matches("鳥がいる"), query
        assert matcher.spans("鳥") == [], query
    assert _m("猫||犬", "regex").matches("犬がいる")
    assert normalize_regex_pattern("猫|") == "猫"
    assert normalize_regex_pattern("|猫") == "猫"
    assert normalize_regex_pattern("猫||犬") == "猫|犬"
    # グループ内・文字クラス内・エスケープの | はそのまま
    assert normalize_regex_pattern("(猫|)") == "(猫|)"
    assert normalize_regex_pattern("[|]|猫") == "[|]|猫"
    assert normalize_regex_pattern(r"猫\|") == r"猫\|"
    # 全半角一致でも同じ
    matcher = _m("猫|", "regex", width_insensitive=True)
    assert matcher.matches("猫") and not matcher.matches("鳥")
    # 「|」だけは全件一致にせず理由付きエラー
    for query in ("|", "｜", "| |"):
        matcher = _m(query, "regex")
        assert matcher.error and not matcher.usable, query
        assert not matcher.matches("何でも"), query
        assert matcher.spans("何でも") == [], query
