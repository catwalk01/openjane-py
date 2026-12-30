"""動画お気に入り（2026-12-30）の回帰テスト。"""

import json
from pathlib import Path

import pytest

from openjane.keyconf import DEFAULT_ACTIONS
from openjane.paths import CONFIG_FILES
from openjane.videofavorites import VideoFavoritesStore

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_toggle_persists_and_searches(tmp_path):
    store = VideoFavoritesStore(tmp_path)
    assert store.toggle("https://example.com/a.mp4",
                        title="猫 動画", kind="file") is True
    assert store.toggle("https://www.youtube.com/watch?v=abc",
                        title="YouTube abc", kind="youtube") is True
    assert store.save() == ""
    raw = json.loads(
        (tmp_path / "video_favorites.json").read_text("utf-8"))
    assert len(raw["entries"]) == 2

    reopened = VideoFavoritesStore(tmp_path)
    assert reopened.contains("https://example.com/a.mp4")
    assert [e.url for e in reopened.entries("猫")] == [
        "https://example.com/a.mp4"]
    assert [e.kind_label for e in reopened.entries("youtube")] == [
        "YouTube"]
    assert reopened.toggle("https://example.com/a.mp4") is False
    assert reopened.save() == ""
    assert not VideoFavoritesStore(tmp_path).contains(
        "https://example.com/a.mp4")


def test_remove_and_broken_file(tmp_path):
    (tmp_path / "video_favorites.json").write_text(
        "{broken", encoding="utf-8")
    store = VideoFavoritesStore(tmp_path)
    assert store.entries() == []
    assert store.load_error
    store.toggle("https://example.com/b.webm", kind="file")
    assert store.remove(["https://example.com/b.webm",
                         "https://example.com/none.mp4"]) == 1
    assert store.entries() == []


def test_profile_separation_is_config_local(tmp_path):
    a = VideoFavoritesStore(tmp_path / "a" / "config")
    b = VideoFavoritesStore(tmp_path / "b" / "config")
    a.toggle("https://example.com/a.mp4", kind="file")
    assert a.save() == ""
    assert not b.contains("https://example.com/a.mp4")
    # プロファイル複製の対象ファイルに入っていない
    assert "video_favorites" not in _src("profiles.py")
    assert "video_favorites.json" in CONFIG_FILES
    assert '"video_favorites.json"' in _src("backup.py")


def test_viewer_and_menu_wiring():
    player = _src("video_player.py")
    assert "☆ お気に入り" in player
    assert "★ お気に入り済み" in player
    assert "この動画をお気に入りに入れる" in player
    assert "toggle_current_favorite" in player
    ops = _src("videoops.py")
    assert "show_video_favorites_action" in ops
    assert "toggle_current_video_favorite_action" in ops
    assert DEFAULT_ACTIONS["show_video_favorites"] == (
        "", "動画お気に入りを表示")
    assert DEFAULT_ACTIONS["toggle_video_favorite"][1] == \
        "この動画をお気に入りに入れる／外す"
    menus = _src("menus.py")
    assert 'view_menu.addAction(a["show_video_favorites"])' in menus
    assert 'view_menu.addAction(a["toggle_video_favorite"])' in menus
    # 画像キャッシュ履歴の索引とは別ファイル
    assert "image_cache_index" not in _src("videofavorites.py")


def test_thumbnail_and_title_persist_and_cleanup(tmp_path):
    store = VideoFavoritesStore(tmp_path)
    url = "https://example.com/cat.mp4"
    assert store.toggle(url, title="cat.mp4", kind="file")
    assert store.set_thumbnail(url, b"\x89PNG-fake")
    assert store.set_title(url, "猫の動画")
    assert store.save() == ""
    entry = VideoFavoritesStore(tmp_path).get(url)
    assert entry.title == "猫の動画"
    assert entry.thumb.endswith(".png")
    thumb_path = VideoFavoritesStore(tmp_path).thumb_path(entry)
    assert thumb_path.read_bytes() == b"\x89PNG-fake"
    assert thumb_path.parent.name == "video_favorite_thumbs"
    assert thumb_path.parent.parent == tmp_path

    reopened = VideoFavoritesStore(tmp_path)
    assert reopened.remove([url]) == 1
    # 保存成功までは実体を消さない
    assert thumb_path.exists()
    assert reopened.save() == ""
    assert not thumb_path.exists()


def test_thumbnail_not_resurrected_after_unregister(tmp_path):
    store = VideoFavoritesStore(tmp_path)
    url = "https://example.com/a.mp4"
    store.toggle(url, kind="file")
    store.toggle(url)  # 解除
    assert store.set_thumbnail(url, b"png") is False
    assert store.set_title(url, "復活しない") is False
    assert store.entries() == []


def test_orphan_thumbnail_swept_on_load(tmp_path):
    thumb_dir = tmp_path / "video_favorite_thumbs"
    thumb_dir.mkdir()
    orphan = thumb_dir / ("a" * 64 + ".png")
    orphan.write_bytes(b"x")
    keep = thumb_dir / "memo.txt"
    keep.write_text("keep", encoding="utf-8")
    store = VideoFavoritesStore(tmp_path)
    assert store.entries() == []
    assert not orphan.exists()
    assert keep.exists()


def test_backfill_pump_sync_finish_no_recursion_or_slot_leak(
        tmp_path):
    # 同期完了が続いても件数分の再帰にならず、同期例外でも
    # 同時実行枠が漏れて以後の補完が止まらない
    # libEGLの無いVMではQtGuiが読めないのでskip（実機/CIで実行）
    try:
        from openjane.videoops import VideoOpsMixin
    except ImportError as e:
        pytest.skip(f"QtGuiを読めない環境: {e}")
    ops = object.__new__(VideoOpsMixin)
    store = VideoFavoritesStore(tmp_path)
    urls = [f"https://example.com/{i}.mp4" for i in range(300)]
    for url in urls:
        store.toggle(url, kind="file")
    ops._video_favorites = store
    ops.config_dir = tmp_path
    done = []

    def fake_fetch(url, kind):
        if url.endswith("/7.mp4"):
            raise RuntimeError("boom")
        done.append(url)
        ops._finish_favorite_metadata(url)

    ops._fetch_favorite_metadata = fake_fetch
    ops._backfill_video_favorite_metadata()
    assert len(done) == 299
    assert ops._fav_meta_active == set()
    assert ops._fav_meta_queue == []


def test_dialog_shows_thumbnail_and_mosaic_wiring():
    dialog = _src("videofavdialog.py")
    assert "setIconSize(QSize(160, 90))" in dialog
    assert "サムネイルなし" in dialog
    assert "mosaic_pixmap" in dialog
    assert "モザイクを解除" in dialog
    ops = _src("videoops.py")
    assert "_backfill_video_favorite_metadata" in ops
    assert "oembed" in ops
    assert "_capture_favorite_frame" in ops
    assert "mosaic_needed=" in ops
