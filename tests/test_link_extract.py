"""リンクを含むレスのみ抽出のテスト。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_has_link():
    from openjane.render import has_link
    # 外部URL（http/https、画像・動画・通常ページ問わず）
    assert has_link("見て https://example.com/page.html")
    assert has_link("http://example.com/")
    assert has_link("https://example.com/a.jpg")
    assert has_link("https://www.youtube.com/watch?v=abcdefghijk")
    # 実体参照・末尾句読点・括弧
    assert has_link("https://example.com/?x=1&amp;y=2")
    assert has_link("見て https://example.com/page。")
    assert has_link("（https://example.com/page）")
    # sssp の非画像リンクは表示でも https リンクになる
    assert has_link("sssp://example.com/page")
    # 対象外: アンカーのみ・BEアイコンだけ・URLでない文字列
    assert not has_link("&gt;&gt;42 それな")
    assert not has_link(">>42")
    assert not has_link("sssp://img.5ch.io/ico/4ou.gif BEアイコンだけ")
    assert not has_link("ただの文章 example.com")
    assert not has_link("www.example.com")
    assert not has_link("https://。")
    assert not has_link("")
    # タグ内のURLは表示でも消えるので拾わない
    assert not has_link(
        '<a href="https://example.com/page">リンク</a>')
    # アンカー＋URLなら対象
    assert has_link("&gt;&gt;42 https://example.com/page")


def test_link_extract_wiring():
    # 表示メニューのトグル＋ジェスチャ/keyconfアクション
    menus = _src("menus.py")
    assert 'QAction("リンクを含むレスのみ抽出", self)' in menus
    assert "self.link_action.setCheckable(True)" in menus
    assert "self.link_action.triggered.connect(self.toggle_link)" \
        in menus
    assert '"link_toggle": self.toggle_link_action' in menus
    keyconf = _src("keyconf.py")
    assert '"link_toggle": ("", "リンクを含むレスのみ抽出の切替")' \
        in keyconf
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "link_toggle = \n" in sample
    assert "link_toggle = リンクを含むレスのみ抽出の切替" in sample
    # トグルは全タブ再描画（分割・分離・重複タブへ反映）。
    # 件数は描画側注記が正で数え直さない
    viewops = _src("viewops.py")
    body = viewops.split("def toggle_link(")[1] \
        .split("def toggle_link_action")[0]
    assert "self._rerender_all_tabs()" in body
    assert "has_link" not in body
    assert "_filter_note" in body
    # 描画側: NG適用後の visible へANDで絞る（NGは復活しない）。
    # 人気・メディアの後・検索抽出の前。判定は ReplaceStr
    # 適用後の本文（伏せたURLは対象外）
    threadops = _src("threadops.py")
    assert threadops.index("visible = self.ng_filter.apply") \
        < threadops.index("has_link(")
    assert threadops.index("has_image_or_video(") \
        < threadops.index("has_link(")
    assert threadops.index("has_link(") \
        < threadops.index("# 検索抽出（抽出／抽出＋ツリー）")
    # 0件理由と件数注記は最終表示基準
    assert "リンクを含む" in threadops
    assert "現在の条件に合う" in threadops
    # 閲覧位置: リンク抽出中は前回位置を当てず保留する
    assert "or link_only" in threadops.split("filtered =")[1] \
        .split("if scroll_to_latest")[0]
    # 検索抽出解除時に「全レス表示」と言わない判定にも入る
    findops = _src("findops.py")
    assert 'getattr(self, "link_only", False)' in findops


def test_link_collapse_context():
    # リンク抽出のON/OFFで折りたたみ文脈が変わる
    from openjane.tree import extract_collapse_context
    base = extract_collapse_context(
        "extract_tree", "foo", None, "normal", "and", False)
    link = extract_collapse_context(
        "extract_tree", "foo", None, "normal", "and", False,
        link=True)
    media = extract_collapse_context(
        "extract_tree", "foo", None, "normal", "and", False,
        media=True)
    assert base != link
    assert media != link
    threadops = _src("threadops.py")
    assert '("popular", popular, media, link)' in threadops
    assert '("ref", ref_tree[2], media, link,' in threadops
    # 返信ツリー×検索抽出でも語・モードが文脈に入る
    assert "extract_part" in threadops
    assert "media=media, link=link" in threadops
