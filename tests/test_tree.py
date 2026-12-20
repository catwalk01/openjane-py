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


def test_outline_ignores_collapse_and_leaf_not_collapsed():
    # ツリーで畳んだままアウトラインへ切り替えても、▼▶の無い
    # アウトラインで子孫が消えたままにならない
    from pathlib import Path as _P
    from openjane.model import Thread
    from openjane.skin import Skin
    from openjane.tree import tree_rows
    skin = Skin(_P(__file__).resolve().parents[1] / "skins" / "default")
    res = [_res(1, "parent"), _res(2, "&gt;&gt;1 childbody"),
           _res(3, "&gt;&gt;2 grandchild")]
    thread = Thread(board_url="https://x/", dat_name="1",
                    title="t", res_list=res)
    bodies = {r.number: r.body for r in res}
    outline = skin.render_thread(
        thread, bodies, view_mode="outline", collapsed_numbers={1})
    assert "childbody" in outline and "grandchild" in outline
    # 子がNG・抽出で欠けた（表示対象に子がいない）レスは
    # 折りたたみ扱いにしない。「返信0件を折りたたみ中」で
    # 戻す手段が無い状態を作らない
    rows = tree_rows(res[:1], {1})
    assert rows[0]["collapsed"] is False
    html = skin.render_thread(
        Thread(board_url="https://x/", dat_name="1", title="t",
               res_list=res[:1]),
        {1: "parent"}, view_mode="tree", collapsed_numbers={1})
    assert "折りたたみ中" not in html and "treetoggle" not in html


def test_collapsed_note_mentions_hidden_new_res():
    from pathlib import Path as _P
    from openjane.model import Thread
    from openjane.skin import Skin
    skin = Skin(_P(__file__).resolve().parents[1] / "skins" / "default")
    res = [_res(1, "parent"), _res(2, "&gt;&gt;1 old"),
           _res(3, "&gt;&gt;1 new")]
    thread = Thread(board_url="https://x/", dat_name="1",
                    title="t", res_list=res)
    bodies = {r.number: r.body for r in res}
    html = skin.render_thread(
        thread, bodies, view_mode="tree", collapsed_numbers={1},
        new_from=3)
    assert "折りたたみ中・新着あり" in html
    html = skin.render_thread(
        thread, bodies, view_mode="tree", collapsed_numbers={1},
        new_from=99)
    assert "折りたたみ中）" in html and "新着あり" not in html


def test_collapsed_note_bookmark_only_when_inside():
    from pathlib import Path as _P
    from openjane.model import Thread
    from openjane.skin import Skin
    from openjane.tree import ancestors_of
    skin = Skin(_P(__file__).resolve().parents[1] / "skins" / "default")
    # 1の子は10だけ。既読境界5は別枝なので注記に出ない
    res = [_res(1, "parent"), _res(5, "other"),
           _res(10, "&gt;&gt;1 child")]
    thread = Thread(board_url="https://x/", dat_name="1",
                    title="t", res_list=res)
    bodies = {r.number: r.body for r in res}
    html = skin.render_thread(
        thread, bodies, view_mode="tree", collapsed_numbers={1},
        bookmark_at=5)
    assert "しおり（ここまで読んだ）含む" not in html
    html = skin.render_thread(
        thread, bodies, view_mode="tree", collapsed_numbers={1},
        bookmark_at=10)
    assert "しおり（ここまで読んだ）含む" in html
    assert ancestors_of(res, 10) == [1]
    assert ancestors_of(res, 5) == []


def test_tree_rows_deep_chain_1000():
    # >>直前 への返信チェーン1000段。再帰実装だと
    # RecursionError、子孫数の数え直しだと O(n^2) になる
    from openjane.tree import tree_rows
    res = [_res(1, "本文")] + [
        _res(i, f"&gt;&gt;{i - 1} r") for i in range(2, 1001)]
    rows = tree_rows(res)
    assert len(rows) == 1000
    assert rows[0]["descendants"] == 999
    assert rows[0]["max_descendant"] == 1000
    assert rows[-1]["depth"] == 999
    assert [r.number for r, _d in tree_order(res)] == \
        list(range(1, 1001))
    collapsed = tree_rows(res, {500})
    assert [r["res"].number for r in collapsed] == list(range(1, 501))


def test_collapse_store_per_thread_and_context():
    from openjane.tree import (PLAIN_CONTEXT, collapsed_for,
                               prune_collapsed, toggle_collapsed)
    store = {}
    toggle_collapsed(store, "https://a/", "1", PLAIN_CONTEXT, 5)
    # 別スレで畳んでも前のスレの状態は消えない
    toggle_collapsed(store, "https://b/", "2", PLAIN_CONTEXT, 7)
    assert collapsed_for(store, "https://a/", "1",
                         PLAIN_CONTEXT) == {5}
    # 抽出・返信ツリー文脈は通常表示と別（一致レスを隠さない）
    assert collapsed_for(store, "https://a/", "1",
                         ("ref", 5)) == set()
    toggle_collapsed(store, "https://a/", "1", ("ref", 5), 5)
    # 通常表示へ戻る描画で古い文脈だけ捨て、通常表示は残す
    prune_collapsed(store, "https://a/", "1", PLAIN_CONTEXT)
    assert collapsed_for(store, "https://a/", "1",
                         PLAIN_CONTEXT) == {5}
    assert collapsed_for(store, "https://a/", "1", ("ref", 5)) == set()
    assert collapsed_for(store, "https://b/", "2",
                         PLAIN_CONTEXT) == {7}
    # もう一度押すと展開に戻り、空集合は残らない
    toggle_collapsed(store, "https://a/", "1", PLAIN_CONTEXT, 5)
    assert ("https://a/", "1", PLAIN_CONTEXT) not in store


def test_toggle_click_routed_to_source_thread():
    # 分離ウィンドウ・分割の非アクティブ側・重複タブでは
    # current_thread が別スレを指す。▼▶／レス番号右クリックは
    # クリック元ビューに束縛されたスレで処理すること
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    threadops = (root / "threadops.py").read_text(encoding="utf-8")
    contextmenus = (root / "contextmenus.py").read_text(
        encoding="utf-8")
    inputops = (root / "inputops.py").read_text(encoding="utf-8")
    assert "self.on_res_key(payload, thread=t, view=v)" in threadops
    assert "self.on_res_key(payload, thread=t, view=v)" in contextmenus
    assert "view.on_res_key = self.on_res_key" not in threadops
    assert "view.on_res_key = self.on_res_key" not in contextmenus
    # 折りたたみ文脈はビューごと（別タブ抽出）なので view も渡す
    assert "toggle_tree_collapse(int(payload[11:])," in inputops
    assert "thread=thread, view=view" in inputops
    assert "toggle_ref_tree(int(payload[8:]), thread=thread)" in inputops
    # 表示モード切替は全タブへ（他タブが旧モードで残らない）
    viewops = (root / "viewops.py").read_text(encoding="utf-8")
    assert "_rerender_all_tabs()" in \
        viewops.split("def set_res_view_mode")[1].split("def ")[0]


def test_extract_context_includes_find_options():
    # 同じ検索語でも検索方法（通常/正規表現/migemo・AND/OR・
    # 全半角一致）を変えると一致集合が変わる。文脈が同じだと
    # 前の一致集合で畳んだ枝が新しい一致レスを隠す
    from openjane.tree import (collapsed_for, extract_collapse_context,
                               prune_collapsed, toggle_collapsed)
    base = extract_collapse_context(
        "extract_tree", "foo bar", None, "normal", "and", False)
    for changed in (
            extract_collapse_context(
                "extract_tree", "foo bar", None, "regex", "and", False),
            extract_collapse_context(
                "extract_tree", "foo bar", None, "normal", "or", False),
            extract_collapse_context(
                "extract_tree", "foo bar", None, "normal", "and", True)):
        assert changed != base
    store = {}
    toggle_collapsed(store, "https://a/", "1", base, 5)
    # 同じ dat 名でも板が違えば別スレ（折りたたみが混ざらない）
    assert collapsed_for(store, "https://b/", "1", base) == set()
    # 方法を変えた文脈で描画すると古い文脈は捨てられ、展開から始まる
    changed = extract_collapse_context(
        "extract_tree", "foo bar", None, "regex", "and", False)
    prune_collapsed(store, "https://a/", "1", changed)
    assert collapsed_for(store, "https://a/", "1", changed) == set()
    assert collapsed_for(store, "https://a/", "1", base) == set()


def test_global_filter_and_duplicate_tabs_rerender():
    # 人気レス・抽出は全タブ共通の状態なので、トグル時は全タブ
    # 再描画（他タブ旧表示のまま▼▶で文脈が突然切り替わらない）。
    # 折りたたみ・返信ツリー・ジャンプ展開は同じスレの重複タブ
    # 全部を描き直す（片方だけ古い▼▶が残らない）
    root = Path(__file__).resolve().parents[1] / "src" / "openjane"
    viewops = (root / "viewops.py").read_text(encoding="utf-8")
    findops = (root / "findops.py").read_text(encoding="utf-8")
    threadops = (root / "threadops.py").read_text(encoding="utf-8")
    assert "_rerender_all_tabs()" in \
        viewops.split("def toggle_popular")[1].split("def ")[0]
    assert "_rerender_all_tabs()" in \
        findops.split("def set_find_extract")[1].split("def ")[0]
    for name in ("toggle_ref_tree", "toggle_tree_collapse",
                 "reveal_collapsed_res"):
        body = threadops.split(f"def {name}")[1].split("\n    def ")[0]
        assert "_rerender_same_thread_tabs(thread)" in body, name
        assert "self.render_thread_tab(thread)" not in body, name
    # 全タブ再描画で別タブの抽出注記がステータスに残らない
    assert "was_current" in threadops
    assert "extract_note and was_current" in threadops


def test_res_view_mode_config_compat(tmp_path=None):
    # 設定値は normal/outline/tree のまま互換。未知の値は通常へ
    import json
    import tempfile
    from openjane.config import Settings
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        for value, expected in (("tree", "tree"),
                                ("outline", "outline"),
                                ("bogus", "normal")):
            path.write_text(json.dumps({"res_view_mode": value}),
                            encoding="utf-8")
            assert Settings.load(path).res_view_mode == expected
