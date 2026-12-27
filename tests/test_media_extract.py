"""画像・動画レスのみ抽出のテスト。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    text = (ROOT / "src" / "openjane" / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((ROOT / "src" / "openjane" / _extra).read_text(encoding="utf-8") if _extra else "")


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
    # トグルは全タブ再描画。件数は描画側注記（全条件適用後）が
    # 正で、単独条件の数を数え直して上書きしない
    viewops = _src("viewops.py")
    body = viewops.split("def toggle_media(")[1].split("def ")[0]
    assert "self._rerender_all_tabs()" in body
    assert "has_image_or_video" not in body
    assert "_filter_note" in body
    # 描画側: NG適用後の visible へANDで絞る（NGは復活しない）。
    # 人気レスの後・検索抽出の前なので併用できる。判定材料は
    # ReplaceStr 適用後の本文（表示と揃える）
    threadops = _src("threadops.py")
    assert threadops.index("visible = self.ng_filter.apply") \
        < threadops.index("has_image_or_video(")
    assert threadops.index("has_image_or_video(") \
        < threadops.index("# 検索抽出（抽出／抽出＋ツリー）")
    assert "replacer.apply(r.body)" in threadops
    # 0件理由と件数注記は最終表示基準（併用時は誤帰属しない）
    assert "画像・動画を含む" in threadops
    assert "現在の条件に合う" in threadops
    assert "shown = displayed_count()" in threadops
    # タブ切替で前タブの件数が残らない
    assert "view._filter_note = extract_note" in threadops
    assert "note = view._filter_note" in threadops
    # サムネイルは表示中レス実体分だけ取る
    # （あぼーん化したレスの元本文を取得しない）
    assert "visible_res=thumb_res" in threadops
    popupops = _src("popupops.py")
    thumb = popupops.split("def _load_inline_thumbnails")[1] \
        .split("def _thumbnail_pixmap_cache")[0]
    assert "visible_res" in thumb
    assert "replacer.apply(res.body)" in thumb


def test_media_url_judgement_edges():
    from openjane.render import (body_to_html, has_image_or_video,
                                 image_urls)
    from openjane.video import video_urls
    # パス末尾でない .jpg は画像ではない（クエリ内・中間一致）
    for body in ("https://example.com/a.jpg.html",
                 "https://example.com/a.jpgbar",
                 "https://example.com/page.html?x=a.jpg",
                 "https://example.com/a.png.exe",
                 "https://example.com/page?f=movie.mp4"):
        assert not has_image_or_video(body), body
        assert image_urls(body) == [], body
    # タグ内のURLは表示でも消えるので抽出・取得でも拾わない
    body = '<a href="https://example.com/a.jpg">リンク</a>'
    assert not has_image_or_video(body)
    assert image_urls(body) == []
    # 末尾の文中の句読点は外して拾う（画像・動画・YouTube共通）
    assert has_image_or_video("見て https://example.com/a.jpg。")
    assert image_urls("（https://example.com/a.jpg）") == [
        "https://example.com/a.jpg"]
    assert has_image_or_video("https://example.com/movie.mp4。")
    assert video_urls("（https://example.com/movie.mp4）") == [
        "https://example.com/movie.mp4"]
    assert has_image_or_video(
        "https://www.youtube.com/watch?v=abcdefghijk。")
    # 表示側も同じ判定（クエリ内 .jpg でサムネイルを付けず、
    # a.jpg。では付ける）
    html = body_to_html("https://example.com/page.html?x=a.jpg",
                        embed_images=True)
    assert '<img class="thumb"' not in html
    html = body_to_html("見て https://example.com/a.jpg。",
                        embed_images=True)
    assert '<img class="thumb" src="https://example.com/a.jpg"' in html
    assert "</a>。" in html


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
    assert '("popular", popular, media, link)' in threadops
    assert '("ref", ref_tree[2], media, link,' in threadops
    # 返信ツリー×検索抽出でも語・モードが文脈に入る
    assert "extract_part" in threadops
