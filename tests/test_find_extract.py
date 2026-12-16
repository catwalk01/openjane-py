"""スレビュー内検索・抽出・スレ一覧絞り込みの検索オプションのテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.findquery import (FindOptions, compile_find,
                                extract_numbers, sanitize_find_options,
                                split_terms)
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
    # 閉じたら抽出解除（隠れたままにしない）
    assert 'set_find_extract("none", rerender=True)' in findops
