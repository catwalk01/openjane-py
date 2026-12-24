"""サムネイル上限設定（画像30／BE60／動画8の閾値変更）。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.perfcache import BoundedCache
from openjane.thumblimits import (ThumbnailLimits,
                                  limits_from_settings,
                                  sanitize_be_icon_limit,
                                  sanitize_image_limit,
                                  sanitize_video_limit,
                                  select_thumbnails)

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def test_defaults_are_previous_values():
    limits = limits_from_settings(SimpleNamespace())
    assert (limits.image, limits.be_icon, limits.video) == (30, 60, 8)
    settings = Settings()
    assert settings.thumbnail_image_limit == 30
    assert settings.thumbnail_be_icon_limit == 60
    assert settings.thumbnail_video_limit == 8


def test_sanitize_broken_and_out_of_range():
    assert sanitize_image_limit("50") == 30
    assert sanitize_image_limit(True) == 30
    assert sanitize_image_limit(float("nan")) == 30
    assert sanitize_image_limit(-1) == 0
    assert sanitize_image_limit(0) == 0
    assert sanitize_image_limit(10 ** 9) == 1000
    assert sanitize_be_icon_limit(None) == 60
    assert sanitize_be_icon_limit(120.9) == 120
    assert sanitize_video_limit(float("inf")) == 8
    assert sanitize_video_limit(101) == 100


def test_select_thumbnails_separate_quotas():
    icons = [f"i{n}" for n in range(10)]
    urls = [f"u{n}" for n in range(10)]
    limits = ThumbnailLimits(image=3, be_icon=2, video=8)
    assert select_thumbnails(icons, urls, limits) == [
        "i0", "i1", "u0", "u1", "u2"]
    # 0 はその種類を取らない（他方は残る）
    assert select_thumbnails(
        icons, urls, ThumbnailLimits(image=0, be_icon=1)) == ["i0"]
    assert select_thumbnails(
        icons, urls, ThumbnailLimits(image=1, be_icon=0)) == ["u0"]


def test_queue_and_cache_follow_raised_limits():
    default = ThumbnailLimits()
    assert default.video_queue == 24
    assert default.image_cache == 180
    assert default.video_cache == 60
    raised = ThumbnailLimits(image=500, be_icon=500, video=100)
    assert raised.video_queue == 100
    assert raised.image_cache == 1000
    assert raised.video_cache == 100


def test_config_roundtrip_and_broken_values(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.thumbnail_image_limit = 120
    settings.thumbnail_be_icon_limit = 0
    settings.thumbnail_video_limit = 20
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.thumbnail_image_limit == 120
    assert loaded.thumbnail_be_icon_limit == 0
    assert loaded.thumbnail_video_limit == 20
    # 手編集で壊れた値でも起動・設定画面が落ちない
    data = json.loads(path.read_text(encoding="utf-8"))
    data["thumbnail_image_limit"] = "多い"
    data["thumbnail_be_icon_limit"] = 10 ** 9
    data["thumbnail_video_limit"] = -5
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.thumbnail_image_limit == 30
    assert loaded.thumbnail_be_icon_limit == 1000
    assert loaded.thumbnail_video_limit == 0


def test_bounded_cache_resize_trims_oldest():
    cache = BoundedCache(3)
    for n in range(3):
        cache.put(n, n)
    cache.resize(2)
    assert len(cache) == 2
    assert 0 not in cache and 2 in cache
    cache.resize(10)
    assert cache.limit == 10 and len(cache) == 2


def test_wiring_settings_and_fetch_paths():
    dialog = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    for name in ("thumbnail_image_limit_spin",
                 "thumbnail_be_icon_limit_spin",
                 "thumbnail_video_limit_spin"):
        assert name in dialog
    assert "settings.thumbnail_image_limit" in dialog
    popup = (SRC / "popupops.py").read_text(encoding="utf-8")
    assert "select_thumbnails(icons, urls, limits)" in popup
    assert "icons[:60] + urls[:30]" not in popup
    video = (SRC / "videoops.py").read_text(encoding="utf-8")
    assert "video_limit = limits_from_settings" in video
    assert "if i >= MAX_VIDEO_THUMBS" not in video
    # 上限判定はキャッシュ参照より前（0でキャッシュ分も出ない）
    body = video[video.index("def _load_video_thumbnails"):]
    assert body.index("i >= video_limit") < \
        body.index("_video_thumb_cache().get")
    # 待ち行列も設定上限へ追随
    assert ").video_queue" in video
    # 上限を下げた直後に旧世代の非同期結果が届いても
    # 新しい上限を超えて表示しない
    assert "_next_thumbnail_generation(view)" in popup
    assert "generation=generation" in popup
    assert "_thumbnail_generation_current" in popup
    assert "generation=gen" in video
