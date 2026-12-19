"""自分／返信／重要レス判定（MYPOST/REPLY/MARK）の回帰テスト。"""

from pathlib import Path

from openjane.model import Res, Thread
from openjane.ng import NGFilter
from openjane.readstate import ReadState
from openjane.resmarks import (find_my_res_number,
                               parse_resnum_header, reply_numbers,
                               sanitize_numbers)
from openjane.skin import Skin

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _res(number, body, name="名無し"):
    return Res(number=number, name=name, mail="",
               date_id="2026/12/20(日) 08:00:00 ID:abcd1234",
               body=body)


def test_reply_numbers():
    res_list = [_res(1, "スレ立て"), _res(2, "自分のレス"),
                _res(3, "&gt;&gt;2 それな"), _res(4, ">>2-3 まとめて"),
                _res(5, ">>5 自分自身"), _res(6, ">>99 未来"),
                _res(7, ">>1 関係ない")]
    assert reply_numbers(res_list, [2]) == {3, 4}
    # 自分のレス同士のアンカーは返信にしない
    res_list.append(_res(8, ">>2 自分の続き"))
    assert reply_numbers(res_list, [2, 8]) == {3, 4}
    assert reply_numbers(res_list, []) == set()


def test_find_my_res_number():
    res_list = [_res(1, "同じ文"), _res(2, "他人のレス"),
                _res(3, "同じ文"), _res(4, "行1<br>行2 &gt;&gt;1"),
                _res(5, "絵文字 &#127994;")]
    # 投稿前（after_number 以前）の同文は拾わない
    assert find_my_res_number(res_list, "同じ文",
                              after_number=1) == 3
    # 候補が複数なら特定しない
    assert find_my_res_number(res_list, "同じ文") is None
    # <br>・実体参照の違いを吸収
    assert find_my_res_number(res_list, "行1\n行2 >>1") == 4
    assert find_my_res_number(res_list, "絵文字 \U0001f3fa") == 5
    assert find_my_res_number(res_list, "無い文") is None
    # 名前一致で絞れる
    named = [_res(1, "w", name="甲"), _res(2, "w", name="乙")]
    assert find_my_res_number(named, "w", name="乙") == 2


def test_parse_resnum_header():
    assert parse_resnum_header({"X-Resnum": "42"}) == 42
    assert parse_resnum_header({"x-resnum": "7"}) == 7
    assert parse_resnum_header({"X-Resnum": "abc"}) is None
    assert parse_resnum_header({}) is None
    assert parse_resnum_header(None) is None


def test_readstate_marks_persist_and_clear(tmp_path):
    state = ReadState()
    url, dat = "https://example.5ch.io/board/", "1700000000"
    assert state.set_my_post(url, dat, 3)
    assert not state.set_my_post(url, dat, 3)
    assert state.set_marked(url, dat, 5)
    # 既読・しおり更新で消えない
    state.mark_read(url, dat, 10)
    state.set_bookmark(url, dat, 4)
    state.set_bookmark(url, dat, None)
    assert state.my_posts(url, dat) == [3]
    assert state.marked(url, dat) == [5]
    path = tmp_path / "readstate.json"
    state.save(path)
    loaded = ReadState.load(path)
    assert loaded.my_posts(url, dat) == [3]
    assert loaded.marked(url, dat) == [5]
    # 未読として閉じる（keep_marks）では残り、ログ削除では消える
    loaded.clear_read(url, dat, keep_marks=True)
    assert loaded.my_posts(url, dat) == [3]
    assert loaded.read_count(url, dat) == 0
    loaded.clear_read(url, dat)
    assert loaded.my_posts(url, dat) == []
    assert loaded.marked(url, dat) == []


def test_sanitize_numbers():
    assert sanitize_numbers([3, 1, 3, "2", True, 0, -1]) == [1, 3]
    assert sanitize_numbers("3") == []
    assert sanitize_numbers(None) == []


def test_marked_exempt_from_ng():
    ng = NGFilter()
    assert ng.add("word", "伏せ語")
    res_list = [_res(1, "伏せ語あり"), _res(2, "伏せ語あり"),
                _res(3, "通常")]
    visible = ng.apply(res_list, exempt_numbers={2})
    assert [r.body for r in visible] == ["あぼーん", "伏せ語あり",
                                         "通常"]
    ng.transparent = True
    visible = ng.apply(res_list, exempt_numbers={2})
    assert [r.number for r in visible] == [2, 3]


def test_skin_markers_render_and_popup(tmp_path):
    skin_dir = tmp_path / "skin"
    skin_dir.mkdir()
    tmpl = ("<dt><NUMBER/>"
            "<!--MYPOSTBEGIN/><b>自分</b><MYPOSTEND/-->"
            "<!--REPLYBEGIN/><b>返信</b><REPLYEND/-->"
            "<!--MARKBEGIN/><b>重要</b><MARKEND/-->"
            "<!--NOMARKBEGIN/>名前<NOMARKEND/-->"
            "：<NAME/></dt><dd><MESSAGE/></dd>")
    for name in ("Res.html", "NewRes.html", "PopupRes.html"):
        (skin_dir / name).write_text(tmpl, encoding="utf-8")
    (skin_dir / "Header.html").write_text(
        "<html><body>", encoding="utf-8")
    skin = Skin(skin_dir)
    thread = Thread(board_url="https://example.5ch.io/board/",
                    dat_name="1700000000", title="t",
                    res_list=[_res(1, "a"), _res(2, "b"),
                              _res(3, "c"), _res(4, "d")])
    html = skin.render_thread(
        thread, {r.number: r.body for r in thread.res_list},
        my_post_numbers={1}, reply_numbers={2}, marked_numbers={3})
    assert html.count("自分") == 1
    assert html.count("返信") == 1
    assert html.count("重要") == 1
    assert html.count("名前") == 1  # NOMARK は通常レスだけ
    popup = skin.render_popup(thread.res_list[1], "b", reply=True)
    assert "返信" in popup and "名前" not in popup


def test_wiring():
    threadops = (SRC / "threadops.py").read_text(encoding="utf-8")
    assert "my_post_numbers=my_posts" in threadops
    assert "exempt_numbers=marked" in threadops
    assert "_resolve_pending_my_posts" in threadops
    writeops = (SRC / "writeops.py").read_text(encoding="utf-8")
    assert "_pending_my_posts" in writeops
    assert "res_number" in writeops
    dialog = (SRC / "write_dialog.py").read_text(encoding="utf-8")
    assert "res_number=result.res_number" in dialog
    menus = (SRC / "contextmenus.py").read_text(encoding="utf-8")
    assert "自分の書き込みにする" in menus
    assert "チェック（重要レス）" in menus
    assert "keep_marks=True" in menus
    popupops = (SRC / "popupops.py").read_text(encoding="utf-8")
    assert "_is_ng_res" in popupops
    assert "my_post=res.number in my_posts" in popupops
