"""Ctrl+F のフォーカス面・最後に触った面による振り分け。"""

from pathlib import Path

from openjane.searchfocus import choose_search_surface, classify_widget

ROOT = Path(__file__).resolve().parents[1]


class FakeWidget:
    def __init__(self, parent=None):
        self._parent = parent

    def parentWidget(self):  # noqa: N802
        return self._parent


def test_classify_uses_ancestor_chain_and_specific_roots_first():
    review = FakeWidget()
    thread_tab_bar = FakeWidget(review)
    tab_button = FakeWidget(thread_tab_bar)
    view = FakeWidget(review)
    groups = (
        ("list", (thread_tab_bar,)),
        ("review", (review,)),
    )
    # タブバーはスレビューの入れ物の中でも一覧側
    assert classify_widget(tab_button, groups) == "list"
    assert classify_widget(view, groups) == "review"
    assert classify_widget(None, groups) is None
    assert classify_widget(FakeWidget(), groups) is None


def test_choose_prefers_last_touched_list_over_review_focus():
    # スレ一覧・タブを押してもフォーカスがスレビューに
    # 残る場合（見出し・空き領域・タブバー等）
    assert choose_search_surface("review", "list", None) == "list"
    assert choose_search_surface("review", "board", None) == "board"
    assert choose_search_surface(None, "fav", None) == "fav"


def test_choose_prefers_search_controls_and_concrete_focus():
    # 検索欄にいる間の Ctrl+F は開閉・解除として働く
    assert choose_search_surface(
        "vertical_find", "list", None) == "vertical_find"
    assert choose_search_surface(
        "find", "list", None) == "find"
    assert choose_search_surface(
        "vertical_list", "board", None) == "vertical_list"
    # フォーカス自体が一覧・板側なら最後に触った面より優先
    assert choose_search_surface("list", "board", None) == "list"
    assert choose_search_surface("board", "list", None) == "board"


def test_choose_falls_back_to_cursor_then_review():
    assert choose_search_surface(None, None, "list") == "list"
    assert choose_search_surface("review", "review", "list") \
        == "review"
    assert choose_search_surface(None, None, None) == "review"


def test_ctrl_f_wiring_covers_tabs_list_and_vertical():
    viewops = (ROOT / "src/openjane/viewops.py").read_text(
        encoding="utf-8")
    groups = viewops[viewops.index("def _search_surface_groups"):]
    groups = groups[:groups.index("def _classify_search_surface")]
    # 板タブ・スレタブ（分割両側）・多段タブ・一覧ドック
    for needle in ('getattr(self, "board_tabs", None)',
                   'getattr(self, "thread_tabs", None)',
                   'getattr(self, "thread_tabs_b", None)',
                   '"thread_multi_bar"', '"thread_multi_bar_b"',
                   '"board_multi_bar"', '"list_dock"',
                   '"list_search_bar"', '"board_tree"',
                   '"fav_tree"', '"vertical_list_search"',
                   '"vertical_search_panel"'):
        assert needle in groups, needle
    toggle = viewops[viewops.index("def toggle_search_bar"):]
    toggle = toggle[:toggle.index("def focus_search")]
    assert "choose_search_surface" in toggle
    assert "_last_search_surface" in toggle
    assert "widgetAt" in toggle
    # 縦バー併用（横表示）時は横の一覧検索を使う
    list_toggle = viewops[
        viewops.index("def _toggle_list_search_surface"):]
    list_toggle = list_toggle[:list_toggle.index(
        "def toggle_search_bar")]
    assert "vertical_bars_enabled" in list_toggle
    assert "vertical_hide_horizontal" in list_toggle
    assert 'show_pane_right_side("list")' in list_toggle
    # 最後に触った面の記録は起動時に仕込む
    app = (ROOT / "src/openjane/app.py").read_text(
        encoding="utf-8")
    assert "_install_search_surface_tracking()" in app
    assert app.index("_build_vertical_bars()") < app.index(
        "_install_search_surface_tracking()")
    # 縦スレ内検索の操作部品からも Ctrl+F で解除できる
    findops = (ROOT / "src/openjane/findops.py").read_text(
        encoding="utf-8")
    assert "in_vertical_find" in findops
    assert "vertical_search_panel" in findops
