"""アウトライン/ツリー/人気レス抽出のアンカー解析テスト。

実datのアンカーは &gt;&gt;1 形式なので、それを中心に確認する。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import Res
from openjane.tree import anchor_counts, anchor_targets, reply_parents, tree_order


def _res(number: int, body: str) -> Res:
    return Res(number=number, name="名無し", mail="", date_id="",
               body=body, title="")


def test_anchor_targets_dat_form():
    assert anchor_targets("&gt;&gt;1 それな") == [1]
    assert anchor_targets(">>2 生の形") == [2]
    assert anchor_targets(
        '<a href="../test/read.cgi/x/3">&gt;&gt;3</a> リンク形') == [3]
    assert anchor_targets("&gt;&gt;1-3 範囲") == [1, 2, 3]
    assert anchor_targets("アンカーなし") == []


def test_reply_parents_and_tree_order():
    res = [_res(1, "本文"), _res(2, "&gt;&gt;1 それな"),
           _res(3, "&gt;&gt;2 同意"), _res(4, "独立")]
    assert reply_parents(res) == {2: 1, 3: 2}
    assert [(r.number, d) for r, d in tree_order(res)] == [
        (1, 0), (2, 1), (3, 2), (4, 0)]


def test_anchor_counts_distinct_res():
    res = [_res(1, "本文"),
           _res(2, "&gt;&gt;1 &gt;&gt;1 &gt;&gt;1 連打"),
           _res(3, "&gt;&gt;1 同意"),
           _res(4, "&gt;&gt;1-2 範囲"),
           _res(5, "&gt;&gt;99 存在しない &gt;&gt;5 自分")]
    # 1へのアンカーは 2,3,4 の3レス分（2の連打は1回だけ）
    assert anchor_counts(res) == {1: 3, 2: 1}


def test_tree_rows_guides_and_collapse():
    from openjane.tree import tree_rows
    res = [_res(1, "本文"), _res(2, "&gt;&gt;1 a"),
           _res(3, "&gt;&gt;1 b"), _res(4, "&gt;&gt;2 c"),
           _res(5, "独立")]
    rows = tree_rows(res)
    assert [(r["res"].number, r["guide"]) for r in rows] == [
        (1, ""), (2, "├─"), (4, "│└─"), (3, "└─"), (5, "")]
    assert rows[0]["children"] == 2
    assert rows[0]["descendants"] == 3
    collapsed = tree_rows(res, {1})
    assert [r["res"].number for r in collapsed] == [1, 5]
    assert collapsed[0]["collapsed"] is True


def test_tree_render_guide_and_toggle():
    from pathlib import Path as _P
    from openjane.model import Thread
    from openjane.skin import Skin
    skin = Skin(_P(__file__).resolve().parents[1] / "skins" / "default")
    res = [_res(1, "本文"), _res(2, "&gt;&gt;1 a"),
           _res(3, "&gt;&gt;1 b")]
    thread = Thread(board_url="https://x/", dat_name="1",
                    title="t", res_list=res)
    html = skin.render_thread(
        thread, {r.number: r.body for r in res}, view_mode="tree")
    assert "├─" in html and "└─" in html
    assert "treetoggle:1" in html and "▼" in html
    html2 = skin.render_thread(
        thread, {r.number: r.body for r in res}, view_mode="tree",
        collapsed_numbers={1})
    assert "▶" in html2 and "折りたたみ中" in html2
    outline = skin.render_thread(
        thread, {r.number: r.body for r in res}, view_mode="outline")
    assert "border-left" in outline and "treetoggle" not in outline
