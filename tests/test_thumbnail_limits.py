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
    dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    for name in ("thumbnail_image_limit_spin",
                 "thumbnail_be_icon_limit_spin",
                 "thumbnail_video_limit_spin"):
        assert name in dialog
    assert "settings.thumbnail_image_limit" in dialog
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    assert "select_thumbnails(" in popup
    assert "cached=cached" in popup
    assert "forced=forced" in popup
    assert "icons[:60] + urls[:30]" not in popup
    video = (SRC / "videoops.py").read_text(encoding="utf-8")
    assert "video_limit = limits_from_settings" in video
    assert "if i >= MAX_VIDEO_THUMBS" not in video
    # キャッシュ済みは枠を消費せず、明示削除分は上限超えで
    # 取り直す（0では明示削除分以外出ない）
    body = video[video.index("def _load_video_thumbnails"):]
    assert "select_video_thumbnails(" in body
    assert "cached=cached" in body
    assert "上限のため省略" in body
    # 待ち行列も設定上限へ追随
    assert ").video_queue" in video
    # 上限を下げた直後に旧世代の非同期結果が届いても
    # 新しい上限を超えて表示しない
    assert "_next_thumbnail_generation(view)" in popup
    assert "generation=generation" in popup
    assert "_thumbnail_generation_current" in popup
    assert "generation=gen" in video


def test_fetch_queue_bounds_concurrency_at_raised_limits():
    # 上限を最大（画像1000＋BE1000）まで上げても、取得の
    # 同時実行は枠内（スレッド・ソケットが際限なく増えない）
    from openjane.thumblimits import (MAX_THUMBNAIL_FETCH_ACTIVE,
                                      ThumbnailFetchQueue)
    queue = ThumbnailFetchQueue()
    for n in range(2000):
        queue.enqueue(n)
    started = queue.pump(lambda entry: True)
    assert len(started) == MAX_THUMBNAIL_FETCH_ACTIVE
    assert queue.active == MAX_THUMBNAIL_FETCH_ACTIVE
    # 1件終わるごとに1件だけ次が始まる
    for _ in range(10):
        nxt = queue.finish(lambda entry: True)
        assert len(nxt) == 1
        assert queue.active == MAX_THUMBNAIL_FETCH_ACTIVE


def test_fetch_queue_drops_stale_generation_waiting():
    # 上限を下げた／0にした直後、旧世代の待ち分は開始せず
    # 捨て、新世代分が枠を使える
    from openjane.thumblimits import ThumbnailFetchQueue
    queue = ThumbnailFetchQueue(max_active=2)
    for entry in ("old1", "old2", "old3", "new1"):
        queue.enqueue(entry)
    started = queue.pump(lambda e: True)
    assert started == ["old1", "old2"]  # 実行中は止めない
    # 世代が進んだ（old3 は旧世代、new1 が現行）
    nxt = queue.finish(lambda e: e.startswith("new"))
    assert nxt == ["new1"]
    assert len(queue) == 0


def test_video_queue_prunes_only_fully_stale_entries():
    from openjane.thumblimits import partition_video_queue
    view_a, view_b = object(), object()
    queue = [
        (view_a, "stale.mp4", None, 0, 1),
        (view_a, "waited.mp4", None, 0, 1),
        (view_b, "current.mp4", None, 0, 2),
    ]
    waiters = {
        "stale.mp4": [(view_a, 1)],
        # 本体は旧世代でも現行世代のビューが待てば取得は要る
        "waited.mp4": [(view_b, 2)],
    }
    current = {(id(view_b), 2)}
    kept, dropped = partition_video_queue(
        queue, waiters,
        lambda v, g: (id(v), g) in current)
    assert [e[1] for e in kept] == ["waited.mp4", "current.mp4"]
    assert dropped == ["stale.mp4"]


def test_fetch_paths_go_through_bounded_queue():
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    body = popup[popup.index("def _load_inline_thumbnails"):]
    body = body[:body.index("def _thumbnail_pixmap_cache")]
    # 通常取得は待ち行列経由（直接 run_async で一斉取得しない）
    assert "_enqueue_thumbnail_fetch(" in body
    assert "run_async(" not in body
    # 壊れたキャッシュの取り直しも枠内
    on_thumb = popup[popup.index("def _on_thumbnail"):]
    assert "_enqueue_thumbnail_fetch(" in on_thumb
    assert "run_async(" not in on_thumb
    # 旧世代・閉じたタブ分は開始しない判定がある
    assert "_thumbnail_fetch_current" in popup
    video = (SRC / "videoops.py").read_text(encoding="utf-8")
    # 動画待ち行列は上限判定の前と pump の両方で旧世代を捨てる
    assert video.count("self._prune_stale_frame_captures()") == 2


def test_thumbnail_size_px_default_sanitize_and_box():
    from openjane.thumblimits import (
        sanitize_thumbnail_size_px, thumbnail_box,
        thumbnail_size_from_settings)
    assert Settings().thumbnail_size_px == 320
    assert sanitize_thumbnail_size_px("480") == 320
    assert sanitize_thumbnail_size_px(True) == 320
    assert sanitize_thumbnail_size_px(float("nan")) == 320
    assert sanitize_thumbnail_size_px(10) == 64
    assert sanitize_thumbnail_size_px(480.9) == 480
    assert sanitize_thumbnail_size_px(10 ** 9) == 1024
    assert thumbnail_size_from_settings(SimpleNamespace()) == 320
    assert thumbnail_size_from_settings(
        SimpleNamespace(thumbnail_size_px=480)) == 480
    # 既定は従来枠、変更時は高さ上限も従来比で追随する
    assert thumbnail_box(320) == (320, 720)
    assert thumbnail_box(320, "video") == (320, 240)
    assert thumbnail_box(480) == (480, 1080)
    assert thumbnail_box(480, "video") == (480, 360)
    assert thumbnail_box(160) == (160, 360)


def test_thumbnail_size_px_config_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings()
    settings.thumbnail_size_px = 480
    settings.save(path)
    assert Settings.load(path).thumbnail_size_px == 480
    data = json.loads(path.read_text(encoding="utf-8"))
    data["thumbnail_size_px"] = "大きい"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert Settings.load(path).thumbnail_size_px == 320


def test_thumbnail_size_wiring():
    # 画像・動画とも固定320で縮小せず設定の枠を使う
    popup = ((SRC / "popupops.py").read_text(encoding="utf-8") + (SRC / "thumbnailops.py").read_text(encoding="utf-8"))
    on_thumb = popup[popup.index("def _on_thumbnail"):]
    assert "thumbnail_box(" in on_thumb
    assert "pixmap.width() > 320" not in popup
    video = (SRC / "videoops.py").read_text(encoding="utf-8")
    assert video.count("thumbnail_box(") >= 2
    assert "pixmap.width() > 320" not in video
    # 設定画面の項目と保存、変更時の旧サイズ保持分の破棄
    dialog = ((SRC / "settings_dialog.py").read_text(encoding="utf-8") + (SRC / "settings_pages.py").read_text(encoding="utf-8"))
    assert "thumbnail_size_px_spin" in dialog
    assert "サムネイルの表示サイズ" in dialog
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "pts" in app
    assert "_thumb_resized" in app
    assert "_thumb_resized" in popup
