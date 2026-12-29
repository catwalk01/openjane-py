"""動画お気に入り（2026-12-30）の回帰テスト。"""

import json
from pathlib import Path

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
