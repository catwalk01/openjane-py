"""サムネ上限の再取得とログ削除時の画像キャッシュ削除。"""

import json
from pathlib import Path

from openjane.config import Settings
from openjane.logdeleteconfirm import (
    log_delete_image_cache_enabled, multi_delete_summary)
from openjane.render import selected_media_urls
from openjane.thumblimits import (ThumbnailLimits,
                                  remember_forced_thumbnails,
                                  select_thumbnails,
                                  select_video_thumbnails)

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name):
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def test_cached_thumbnails_do_not_consume_quota():
    urls = [f"u{n}" for n in range(6)]
    limits = ThumbnailLimits(image=2, be_icon=0, video=2)
    # 先頭2件がキャッシュ済みでも未取得を2件進める
    # （ログ削除・再取得で後方が上限表示のままにならない）
    assert select_thumbnails(
        [], urls, limits, cached={"u0", "u1"}) == [
            "u0", "u1", "u2", "u3"]
    assert select_video_thumbnails(
        urls, 2, cached={"u0", "u1"}) == ["u0", "u1", "u2", "u3"]
    # 0 はキャッシュ済みも出さない
    assert select_thumbnails(
        [], urls, ThumbnailLimits(image=0, be_icon=0),
        cached={"u0"}) == []
    assert select_video_thumbnails(urls, 0, cached={"u0"}) == []


def test_forced_thumbnails_bypass_limit_and_zero():
    urls = [f"u{n}" for n in range(6)]
    # 全選択してキャッシュ削除した分は上限を超えて取り直す
    assert select_thumbnails(
        [], urls, ThumbnailLimits(image=2, be_icon=0),
        forced={"u4", "u5"}) == ["u0", "u1", "u4", "u5"]
    assert select_video_thumbnails(
        urls, 0, forced={"u5"}) == ["u5"]
    forced = {}
    remember_forced_thumbnails(forced, ["a", "b", "a"], cap=2)
    assert list(forced) == ["b", "a"]
    remember_forced_thumbnails(forced, ["c"], cap=2)
    assert list(forced) == ["a", "c"]


def test_selected_media_urls_include_video_and_youtube():
    text = ("https://example.com/a.jpg "
            "https://example.com/movie.mp4 "
            "https://www.youtube.com/watch?v=abcdefghijk "
            "sssp://img.5ch.io/ico/4ou.gif")
    urls = selected_media_urls(text)
    assert "https://example.com/a.jpg" in urls
    assert "https://example.com/movie.mp4" in urls
    assert any("youtube.com" in u for u in urls)
    assert not any(u.startswith("sssp://") for u in urls)


def test_log_delete_image_cache_option_default_off(tmp_path):
    settings = Settings()
    assert settings.log_delete_include_image_cache is False
    assert not log_delete_image_cache_enabled(settings)
    assert not log_delete_image_cache_enabled(None)
    path = tmp_path / "config.json"
    Settings(log_delete_include_image_cache=True).save(path)
    assert Settings.load(path).log_delete_include_image_cache \
        is True
    data = json.loads(path.read_text(encoding="utf-8"))
    data["log_delete_include_image_cache"] = "yes"
    path.write_text(json.dumps(data), encoding="utf-8")
    # 壊れた値で勝手に消さない
    assert Settings.load(path).log_delete_include_image_cache \
        is False


def test_log_delete_cache_wiring_and_summary():
    ctx = _src("contextmenus.py")
    # 対象は dat 削除前に拾い、成功後だけ消す。取り直し
    # 予約・全タブ再描画はしない
    assert "_thread_media_urls" in ctx
    assert "force_refetch=False" in ctx
    assert "rerender=False" in ctx
    assert ctx.index("media_urls = self._thread_media_urls") < \
        ctx.index("dat_path.unlink")
    confirm = _src("logdeleteconfirm.py")
    assert "LOG_DELETE_IMAGE_CACHE_LABEL" in confirm
    assert "cache_check" in confirm
    dialog = _src("settings_dialog.py")
    assert "log_delete_image_cache_check" in dialog
    assert "settings.log_delete_include_image_cache" in dialog
    summary = multi_delete_summary(
        2, 2, {"image_cache_deleted": 5})
    assert "画像キャッシュ5件も削除" in summary
