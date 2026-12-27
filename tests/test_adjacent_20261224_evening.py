"""2026-12-24夕方〜夜4件の隣接監査で見つけた実バグの回帰テスト。

対象: 設定文言見直し / command.dat編集 / 黒板テーマ /
選択画像URLキャッシュ削除。GUIは起動できないため、純粋ロジックは
直接、配線はAST抽出・ソース検査で見る。
"""
import ast
import hashlib
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def _extract(filename, class_name, method_names, namespace):
    tree = ast.parse(_src(filename))
    # 分割後は継承先クラスにもメソッドがあるため全クラスから集める
    nodes = [n for c in tree.body if isinstance(c, ast.ClassDef)
             for n in c.body
             if isinstance(n, ast.FunctionDef)
             and n.name in method_names]
    assert {n.name for n in nodes} == set(method_names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 filename, "exec"), namespace)
    return namespace


# --- 黒板テーマ -------------------------------------------------------

def test_image_popup_style_readable_on_blackboard():
    from openjane.theme import image_popup_style
    style = image_popup_style("blackboard")
    # 白地固定だとチョーク色の読み込み中・失敗文が読めない
    assert "background:#264237" in style
    assert "color:#f0ecd9" in style
    assert "#ffffff" not in style
    assert "background:#ffffff" in image_popup_style("light")
    assert image_popup_style("bogus") == image_popup_style("light")
    # 表示のたびに現在のテーマで当てる（初期表示だけではない）
    assert "image_popup_style(" in _src("popupops.py")
    assert "background:#ffffff" not in _src("popupops.py")
    assert "background:#ffffff" not in _src("app.py")


def test_settings_previews_use_selected_theme_background():
    dialog = _src("settings_dialog.py")
    # ライト表示中に黒板を選んでもプレビュー文字が読めるよう、
    # 被アンカー/リンク/ID/タブのプレビューへ選択中テーマの地色
    assert "_selected_theme_background" in dialog
    assert dialog.count("_selected_theme_background()") >= 5


def test_blackboard_palette_contrast_core_colors():
    from openjane.skin import THEME_CSS_PALETTES
    palette = THEME_CSS_PALETTES["blackboard"]

    def luminance(color):
        channels = [int(color[i:i + 2], 16) / 255
                    for i in (1, 3, 5)]
        channels = [c / 12.92 if c <= 0.04045
                    else ((c + 0.055) / 1.055) ** 2.4
                    for c in channels]
        return (0.2126 * channels[0] + 0.7152 * channels[1]
                + 0.0722 * channels[2])

    def contrast(a, b):
        hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    for key in ("TEXT", "MUTED", "LINK", "ANCHOR", "NAME",
                "ACCENT"):
        assert contrast(palette[key], palette["BG"]) >= 4.5, key


# --- command.dat 編集 -------------------------------------------------

def test_command_validate_blocks_unusable_names_and_empty_leaf():
    from openjane.commandedit import CommandDocument
    doc = CommandDocument.parse("a=cmd\n")
    node = doc.items()[0]
    node.modified = True
    for name in ("[TAB]検索", "[tab]検索", "//検索"):
        node.name = name
        assert doc.validate(), name
    # 追加したまま未入力の項目は保存を止める
    doc = CommandDocument.parse("a=cmd\n")
    doc.add_item()
    assert any("未入力" in p for p in doc.validate())
    # 子を全部消して親だけ残った場合も止める
    doc = CommandDocument.parse("親=\n\t子=a\n")
    doc.remove(doc.items()[1])
    assert any("未入力" in p for p in doc.validate())
    # 元からある空項目（区切り等の手編集）と、子のある親は通す
    assert CommandDocument.parse("区切り=\n").validate() == []
    doc = CommandDocument.parse("親=\n")
    child = doc.add_child(doc.items()[0])
    child.command = "cmd"
    assert doc.validate() == []


def test_command_preserves_tail_and_broken_bytes():
    from openjane.commandedit import CommandDocument
    for text in ("a=cmd", "a=cmd\n", "a=cmd\n\n\n", "\n\n"):
        assert CommandDocument.parse(text).serialize() == text
    # Shift_JISとして壊れたバイトは置換文字へ潰さず書き戻す
    raw = b"a=cmd \x82\x20\nb=cmd2\n"
    doc = CommandDocument.from_bytes(raw)
    node = doc.items()[1]
    node.command = "x"
    node.modified = True
    assert doc.to_bytes() == b"a=cmd \x82\x20\nb=x\n"


# --- 画像キャッシュ削除 ------------------------------------------------

def _cache_helpers():
    tree = ast.parse(_src("image_viewer.py"))
    names = {"image_cache_path", "delete_image_cache_files"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    namespace = {"hashlib": hashlib, "Path": Path}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "cache_helpers", "exec"), namespace)
    return namespace


def _delete_fake(tmp_path, helpers, **overrides):
    from openjane.video import (classify_video_url,
                                video_thumbnail_resource,
                                youtube_thumbnail_url)
    namespace = {
        "__name__": "openjane.popupops",
        "__package__": "openjane",
        "Path": Path,
        "classify_video_url": classify_video_url,
        "youtube_thumbnail_url": youtube_thumbnail_url,
        "video_thumbnail_resource": video_thumbnail_resource,
        "QPixmap": object,
        "QUrl": lambda url: url,
        "delete_image_cache_files":
            helpers["delete_image_cache_files"],
    }
    _extract("popupops.py", "PopupOpsMixin",
             {"_image_cache_counter",
              "_forced_thumbnail_urls",
              "_remember_image_cache_final",
              "delete_image_cache_urls"}, namespace)
    messages = []
    calls = []
    fake = SimpleNamespace(
        _image_cache_dir=lambda: tmp_path,
        resolve_image_target=lambda url, _p: SimpleNamespace(
            url=url, original_url=url, extracache=False),
        close_popups=lambda: calls.append("close"),
        _rerender_all_tabs=lambda: calls.append("rerender"),
        statusBar=lambda: SimpleNamespace(
            showMessage=messages.append))
    for key, value in overrides.items():
        setattr(fake, key, value)
    fake._image_cache_counter = lambda: namespace[
        "_image_cache_counter"](fake)
    fake._remember_image_cache_final = lambda a, b: namespace[
        "_remember_image_cache_final"](fake, a, b)
    fake._forced_thumbnail_urls = lambda: namespace[
        "_forced_thumbnail_urls"](fake)
    return fake, namespace["delete_image_cache_urls"], messages, calls


def test_delete_also_removes_extract_final_key(tmp_path):
    helpers = _cache_helpers()
    original = "https://example.com/page"
    final = "https://cdn.example.com/final.jpg"
    for url in (original, final):
        helpers["image_cache_path"](tmp_path, url).write_bytes(b"x")
    fake, delete, messages, _calls = _delete_fake(tmp_path, helpers)
    # 取得完了時に覚えた最終URLも一緒に消える
    fake._remember_image_cache_final(original, final)
    delete(fake, [original])
    assert not helpers["image_cache_path"](
        tmp_path, original).exists()
    assert not helpers["image_cache_path"](tmp_path, final).exists()
    assert "1件（対象1件）" in messages[-1]


def test_delete_when_cache_disabled_still_discards_memory(tmp_path):
    helpers = _cache_helpers()
    from openjane.perfcache import BoundedCache
    url = "https://example.com/a.jpg"
    thumbs = BoundedCache(10)
    thumbs.put(url, object())
    forgotten = []
    fake, delete, messages, calls = _delete_fake(
        tmp_path, helpers,
        _image_cache_dir=lambda: None,
        _thumb_pixmap_cache=thumbs,
        _image_viewer=SimpleNamespace(
            cache_dir=tmp_path, pages=[],
            forget_pages=lambda urls: forgotten.extend(urls)))
    delete(fake, [url])
    assert len(thumbs) == 0
    assert url in forgotten
    assert calls == ["close", "rerender"]
    assert "画像キャッシュが無効" in messages[-1]


def test_thumbnail_deleted_during_fetch_not_put_back_in_memory():
    popup = _src("popupops.py")
    # 取得中削除のガードがメモリ投入・表示・取り直しより前にある
    guard = popup.index("取得中に削除された分は、ファイルだけでなく")
    put = popup.index("self._thumbnail_pixmap_cache().put")
    assert guard < put
    assert "_remember_image_cache_final" in popup
    # 動画フレーム・YouTubeサムネイルも世代ガードを通る
    videoops = _src("videoops.py")
    assert "取得中に削除された旧フレーム" in videoops
    player = _src("video_player.py")
    assert "def forget_youtube_thumbs" in player
    assert "generation != self._thumb_generation" in player


def test_viewer_delete_passes_original_url_once():
    viewer = _src("image_viewer.py")
    section = viewer[viewer.index("def delete_cache_for_pages"):]
    section = section[:section.index("\n    def ", 10)]
    # 本体経由では元URLだけ渡す（件数膨張・再補正防止）
    handler_part = section.split("urls = []")[0]
    assert "page.fetch_url" not in handler_part


# --- 設定文言 -----------------------------------------------------------

def test_settings_safety_notes_survive_wording_review():
    dialog = _src("settings_dialog.py")
    assert "既定では認証情報を保存しません" in dialog
    assert "既定では認証情報を除外します" \
        in dialog
    assert "復元後は再起動が必要です" in dialog


def test_theme_rerender_preserves_selection():
    viewops = _src("viewops.py")
    threadops = _src("threadops.py")
    assert "_rerender_all_tabs(preserve_selection=True)" in viewops
    assert "preserve_selection: bool = False" in threadops
    # 内容が変わった文書へ古い位置を当てない
    assert "plain[start:end]" in threadops
