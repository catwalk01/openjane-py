"""画像・動画レスのみ抽出のテスト。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_has_image_or_video():
    from openjane.render import has_image_or_video
    # 画像（サムネイルと同じ拡張子、クエリ付き・大文字可）
    assert has_image_or_video("見て https://example.com/a.jpg")
    assert has_image_or_video("https://example.com/a.PNG?w=100")
    assert has_image_or_video("https://example.com/a.gif")
    assert has_image_or_video("https://example.com/a.webp")
    assert has_image_or_video("https://example.com/a.jpeg")
    # 実体参照で書かれたURLも拾う
    assert has_image_or_video("https://example.com/a.jpg?x=1&amp;y=2")
    # 動画ファイル＋YouTube
    assert has_image_or_video("https://example.com/movie.mp4")
    assert has_image_or_video("https://example.com/movie.webm?t=3")
    assert has_image_or_video(
        "https://www.youtube.com/watch?v=abcdefghijk")
    assert has_image_or_video("https://youtu.be/abcdefghijk")
    assert has_image_or_video(
        "https://www.youtube.com/shorts/abcdefghijk")
    # 対象外: 通常リンク・BEアイコン・拡張子だけの文字列
    assert not has_image_or_video("https://example.com/page.html")
    assert not has_image_or_video("ただの文章 a.jpg")
    assert not has_image_or_video(
        "sssp://img.5ch.io/ico/4ou.gif BEアイコンだけ")
    assert not has_image_or_video("")


def test_media_extract_wiring():
    # 表示メニューのトグル＋ジェスチャ/keyconfアクション
    menus = _src("menus.py")
    assert 'QAction("画像・動画レスのみ抽出", self)' in menus
    assert "self.media_action.setCheckable(True)" in menus
    assert "self.media_action.triggered.connect(self.toggle_media)" \
        in menus
    assert '"media_toggle": self.toggle_media_action' in menus
    keyconf = _src("keyconf.py")
    assert '"media_toggle": ("", "画像・動画レスのみ抽出の切替")' \
        in keyconf
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "media_toggle = \n" in sample
    assert "media_toggle = 画像・動画レスのみ抽出の切替" in sample
    # トグルは全タブ再描画＋件数表示
    viewops = _src("viewops.py")
    body = viewops.split("def toggle_media(")[1].split("def ")[0]
    assert "self._rerender_all_tabs()" in body
    assert "画像・動画レス抽出: {count}レス" in body
    # 描画側: NG適用後の visible へANDで絞る（NGは復活しない）。
    # 人気レスの後・検索抽出の前なので併用できる
    threadops = _src("threadops.py")
    assert threadops.index("visible = self.ng_filter.apply") \
        < threadops.index("has_image_or_video(r.body)")
    assert threadops.index("has_image_or_video(r.body)") \
        < threadops.index("# 検索抽出（抽出／抽出＋ツリー）")
    # 0件理由と件数注記
    assert "画像・動画を含む" in threadops
    assert "media_note" in threadops
    # サムネイルは表示中レス分だけ取る既存経路のまま
    assert "visible_numbers={r.number for r in visible}" in threadops


def test_media_collapse_context():
    # 画像・動画抽出のON/OFFで折りたたみ文脈が変わる
    # （通常表示で畳んだ枝が抽出結果を隠さない）
    from openjane.tree import extract_collapse_context
    base = extract_collapse_context(
        "extract_tree", "foo", None, "normal", "and", False)
    media = extract_collapse_context(
        "extract_tree", "foo", None, "normal", "and", False,
        media=True)
    assert base != media
    threadops = _src("threadops.py")
    assert '("popular", popular, media)' in threadops
    assert '("ref", ref_tree[2], media)' in threadops
