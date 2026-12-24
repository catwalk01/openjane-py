"""選択した画像URLのキャッシュ削除のテスト。

QtWidgets はこのVMで import できない（libEGLなし）ため、
純粋ロジックはASTで取り出して実行し、配線はソース検査する。
"""

import ast
import hashlib
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def _extract(filename, class_name, method_names, namespace):
    tree = ast.parse(_src(filename))
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef)
               and n.name == class_name)
    nodes = [n for n in cls.body
             if isinstance(n, ast.FunctionDef)
             and n.name in method_names]
    assert {n.name for n in nodes} == set(method_names)
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 filename, "exec"), namespace)
    return namespace


def _cache_helpers():
    tree = ast.parse(_src("image_viewer.py"))
    names = {"image_cache_path", "delete_image_cache_files"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    namespace = {"hashlib": hashlib, "Path": Path}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "image_viewer_cache", "exec"), namespace)
    return namespace


def test_delete_only_selected_cache_files(tmp_path):
    helpers = _cache_helpers()
    path_for = helpers["image_cache_path"]
    delete = helpers["delete_image_cache_files"]
    keep = "https://example.com/keep.jpg"
    gone = "https://example.com/gone.jpg"
    missing = "https://example.com/missing.jpg"
    for url in (keep, gone):
        path_for(tmp_path, url).write_bytes(b"img")
    other = tmp_path / "other.txt"
    other.write_text("keep")
    deleted, missed, errors = delete(
        tmp_path, [gone, gone, " ", missing, None])
    assert deleted == {gone}
    assert missed == {missing}
    assert errors == []
    assert not path_for(tmp_path, gone).exists()
    assert path_for(tmp_path, keep).exists()
    assert other.exists()
    # 再削除は「無かった」として数え、例外にしない
    deleted, missed, errors = delete(tmp_path, [gone])
    assert deleted == set() and missed == {gone} and not errors
    assert delete(None, [gone]) == (set(), set(), [])


def test_bounded_cache_discard_one():
    from openjane.perfcache import BoundedCache
    cache = BoundedCache(10)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.discard("a") is True
    assert cache.discard("a") is False
    assert "b" in cache and len(cache) == 1


def test_save_cache_blocked_for_fetch_started_before_delete(
        tmp_path):
    helpers = _cache_helpers()
    namespace = {"Path": Path,
                 "image_cache_path": helpers["image_cache_path"]}
    _extract("popupops.py", "PopupOpsMixin",
             {"_image_cache_counter", "_save_image_cache"},
             namespace)
    fake = SimpleNamespace(
        _image_cache_delete_counter=1,
        _image_cache_deleted_at={
            "https://example.com/a.jpg": 1},
        statusBar=lambda: SimpleNamespace(
            showMessage=lambda _m: None))
    save = namespace["_save_image_cache"]
    url = "https://example.com/a.jpg"
    # 削除前（counter=0）に始めた取得は書き戻さない
    save(fake, url, b"old", tmp_path, cache_counter=0)
    assert not helpers["image_cache_path"](
        tmp_path, url).exists()
    # 削除後（counter=1）に始めた取得は保存できる
    save(fake, url, b"new", tmp_path, cache_counter=1)
    assert helpers["image_cache_path"](
        tmp_path, url).read_bytes() == b"new"
    # 別URLは削除世代に巻き込まれない
    other = "https://example.com/b.jpg"
    save(fake, other, b"x", tmp_path, cache_counter=0)
    assert helpers["image_cache_path"](
        tmp_path, other).exists()


def test_delete_urls_counts_variants_and_invalidates(tmp_path):
    helpers = _cache_helpers()
    from openjane.video import (classify_video_url,
                                youtube_thumbnail_url)
    namespace = {
        "__name__": "openjane.popupops",
        "__package__": "openjane",
        "Path": Path,
        "classify_video_url": classify_video_url,
        "youtube_thumbnail_url": youtube_thumbnail_url,
        "delete_image_cache_files":
            helpers["delete_image_cache_files"],
        "selected_image_urls": lambda text, classifier=None: [
            "https://example.com/a.jpg"],
    }
    _extract("popupops.py", "PopupOpsMixin",
             {"_image_cache_counter",
              "_forced_thumbnail_urls",
              "delete_selected_image_cache",
              "delete_image_cache_urls"}, namespace)
    from openjane.perfcache import BoundedCache
    messages = []
    forgotten = []
    calls = []
    original = "https://example.com/a.jpg"
    corrected = "https://cdn.example.com/a.jpg"
    missing = "https://example.com/missing.jpg"
    helpers["image_cache_path"](
        tmp_path, corrected).write_bytes(b"img")
    thumbs = BoundedCache(10)
    thumbs.put(original, object())
    thumbs.put(corrected, object())

    def resolve(url, _purpose):
        return SimpleNamespace(
            url=corrected if url == original else url,
            original_url=url, extracache=False)

    fake = SimpleNamespace(
        _image_cache_dir=lambda: tmp_path,
        resolve_image_target=resolve,
        image_classifier=lambda url: None,
        _thumb_pixmap_cache=thumbs,
        _image_viewer=SimpleNamespace(
            cache_dir=None,
            forget_pages=lambda urls: forgotten.extend(urls)),
        close_popups=lambda: calls.append("close"),
        _rerender_all_tabs=lambda: calls.append("rerender"),
        statusBar=lambda: SimpleNamespace(
            showMessage=messages.append))
    fake._image_cache_counter = lambda: namespace[
        "_image_cache_counter"](fake)
    fake._forced_thumbnail_urls = lambda: namespace[
        "_forced_thumbnail_urls"](fake)
    namespace["delete_image_cache_urls"](
        fake, [original, missing, original])
    # 補正後キーで消えた分を対象1件として数える
    assert messages[-1].startswith(
        "画像キャッシュを削除しました: 1件（対象2件）")
    assert "キャッシュが無かった1件" in messages[-1]
    assert len(thumbs) == 0
    assert original in forgotten and corrected in forgotten
    assert calls == ["close", "rerender"]
    assert fake._image_cache_deleted_at[corrected] == 1
    # キャッシュ無効時は理由表示で何もしない
    fake._image_cache_dir = lambda: None
    namespace["delete_image_cache_urls"](fake, [original])
    assert "画像キャッシュが無効" in messages[-1]


def test_wiring_menus_keyconf_and_viewer():
    popup = _src("popupops.py")
    context = _src("contextmenus.py")
    viewer = _src("image_viewer.py")
    # スレビュー／ポップアップ選択・リンク上・ビューア
    assert "選択した画像のキャッシュを削除" in popup
    assert "この画像のキャッシュを削除" in popup
    assert "この画像のキャッシュを削除" in context
    assert "この画像のキャッシュを削除" in viewer
    assert "開いている全画像のキャッシュを削除" in viewer
    assert "delete_selected_image_cache_action" in context
    assert "delete_cache_handler=self.delete_image_cache_urls" \
        in popup
    # ビューア保持画像の無効化と取得中世代ガード
    assert "def forget_pages" in viewer
    assert "load_generation" in viewer
    assert "generation != page.load_generation" in viewer
    # keyconf・メニュー・sample・カタログ
    from openjane.keyconf import DEFAULT_ACTIONS
    key, caption = DEFAULT_ACTIONS["delete_selected_image_cache"]
    assert key == "" and caption == "選択した画像のキャッシュを削除"
    assert "delete_selected_image_cache_action" in _src("menus.py")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "delete_selected_image_cache = \n" in sample
    assert "delete_selected_image_cache = " \
        "選択した画像のキャッシュを削除" in sample
    from openjane.menuconfig import CONTEXT_CATALOG
    for kind in ("context.thread_view", "context.popup"):
        assert "選択した画像のキャッシュを削除" \
            in CONTEXT_CATALOG[kind]
        assert "この画像のキャッシュを削除" \
            in CONTEXT_CATALOG[kind]
