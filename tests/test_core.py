"""コア機能のテスト — dat解析・絵文字・スキン・検索・差分結合。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.dat import parse_bbsmenu, parse_dat, parse_subject
from openjane.model import Thread
from openjane.net import merge_diff
from openjane.render import body_to_html, decode_ncr
from openjane.search import LogSearch
from openjane.skin import Skin

SAMPLE_DAT = (
    "名無しさん<>sage<>2026/12/13(日) 00:31:40.12 ID:abcd1234<> "
    "絵文字テスト &#x1F600; &#128512; <br>改行あり <>テストスレッド\n"
    "名無しさん<><>2026/12/13(日) 00:32:00.00 ID:efgh5678<> "
    "&gt;&gt;1 それな https://example.com/ <>\n"
).encode("cp932")


def test_parse_dat():
    res = parse_dat(SAMPLE_DAT)
    assert len(res) == 2
    assert res[0].title == "テストスレッド"
    assert res[0].is_sage
    assert res[1].number == 2


def test_emoji_ncr():
    assert decode_ncr("&#x1F600;") == "\U0001F600"
    assert decode_ncr("&#128512;") == "\U0001F600"
    html = body_to_html(parse_dat(SAMPLE_DAT)[0].body)
    assert "\U0001F600" in html
    assert "<br>" in html


def test_anchor_and_url():
    html = body_to_html(parse_dat(SAMPLE_DAT)[1].body)
    assert 'href="#res1"' in html
    assert 'href="https://example.com/"' in html


def test_subject_and_bbsmenu():
    entries = parse_subject(
        "1700000000.dat<>テスト (123)\n".encode("cp932"))
    assert entries[0].dat_name == "1700000000"
    assert entries[0].res_count == 123
    boards = parse_bbsmenu(
        "<B>カテゴリ</B>\n<A HREF=https://example.5ch.io/test/>テスト板</A>\n"
        .encode("cp932"))
    assert boards[0].name == "テスト板"
    assert boards[0].category == "カテゴリ"


def test_skin_render(tmp_path=None):
    skin_dir = Path(__file__).resolve().parents[1] / "skins" / "default"
    skin = Skin(skin_dir)
    thread = Thread(board_url="https://example.5ch.io/test/",
                    dat_name="1700000000", title="テストスレッド")
    thread.res_list = parse_dat(SAMPLE_DAT)
    body = {r.number: body_to_html(r.body) for r in thread.res_list}
    html = skin.render_thread(thread, body, new_from=2)
    assert "テストスレッド" in html
    assert "\U0001F600" in html
    assert "NEW" in html
    assert "<NUMBER/>" not in html and "<MESSAGE/>" not in html


def test_search(tmp_path):
    board_dir = tmp_path / "test"
    board_dir.mkdir()
    (board_dir / "1700000000.dat").write_bytes(SAMPLE_DAT)
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    assert searcher.index_all() == 1
    assert searcher.index_all() == 0  # 差分なし
    hits = searcher.search("絵文字")
    assert len(hits) == 1 and hits[0].res_number == 1
    assert searcher.search("存在しない語句xyz") == []


def test_merge_diff():
    old = b"abc\n"
    assert merge_diff(old, b"\ndef\n") == b"abc\ndef\n"
    assert merge_diff(old, b"Xdef\n") is None  # 末尾不一致 → 作り直し
    assert merge_diff(b"", b"new\n") == b"new\n"


def test_entities_in_plain_fields_and_body():
    # &quot; / セミコロン無し数値参照が名前・タイトル・本文でほどける
    raw = ("&quot;&#127994;名<>&#127994;<>2026 ID:&#127994;<> "
           "&quot;本文&#127994 &amp;#127994; &lt;b&gt; <>"
           "&quot;&#127994;題\n").encode("cp932")
    res = parse_dat(raw)[0]
    # 名前は生タグ（ワッチョイ区切り）と偽装の区別を保つため、
    # ほどいた実体参照を再エスケープして保持する（表示で戻る）
    assert res.name == '&quot;\U0001F3FA名'
    from openjane.ng import clean_ng_name
    from openjane.skin import name_to_html
    assert clean_ng_name(res.name) == '"\U0001F3FA名'
    assert name_to_html(res.name) == '<b>&quot;\U0001F3FA名</b>'
    assert res.mail == "\U0001F3FA"
    assert res.title == '"\U0001F3FA題'
    html = body_to_html(res.body)
    assert "&quot;本文\U0001F3FA" in html
    # 文字として書かれた &#127994; は絵文字に化けない（二重デコード防止）
    assert "&amp;#127994;" in html
    assert "&lt;b&gt;" in html
    entries = parse_subject(
        "1700000000.dat<>&quot;&#127994;題 (3)\n".encode("cp932"))
    assert entries[0].title == '"\U0001F3FA題'
    # 不正な数値参照で落ちない・サロゲートを渡さない
    assert decode_ncr("&#0;") == "\ufffd"
    assert decode_ncr("&#xD800;") == "\ufffd"
    assert decode_ncr("&#999999999;") == "\ufffd"
