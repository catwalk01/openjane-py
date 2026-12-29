"""高速モード（メモリを多く使う設定）と詰まり対策。

- 既定オフで従来値。オンで保持容量・同時取得・先読みが広がる
- 保持はバイト上限でも頭打ち（メモリ目安の裏付け）
- サムネイル／ホバーのデコード＋縮小はワーカースレッド側
- アンカー位置はキャッシュし、スクロールごとの全走査をしない
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.fastmode import (FAST_PROFILE, NORMAL_PROFILE,
                               fast_mode_enabled,
                               pixmap_bytes,
                               profile_from_settings)
from openjane.perfcache import BoundedCache, anchor_positions_slice
from openjane.thumblimits import (ThumbnailLimits,
                                  limits_from_settings)

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def test_default_off_is_previous_values():
    assert Settings().fast_mode is False
    assert fast_mode_enabled(SimpleNamespace()) is False
    # 壊れた値は既定オフへ寄せる
    assert fast_mode_enabled(
        SimpleNamespace(fast_mode="yes")) is False
    assert profile_from_settings(
        SimpleNamespace()) is NORMAL_PROFILE
    limits = limits_from_settings(SimpleNamespace())
    assert limits.image_cache == 180
    assert limits.video_cache == 60
    assert limits.fetch_active == 16
    assert limits.image_cache_bytes == 0


def test_fast_mode_widens_caches_fetch_and_prefetch():
    settings = SimpleNamespace(fast_mode=True)
    assert profile_from_settings(settings) is FAST_PROFILE
    limits = limits_from_settings(settings)
    assert limits.image_cache == 1200
    assert limits.video_cache == 240
    assert limits.fetch_active == 24
    assert limits.image_cache_bytes == 512 * 1024 * 1024
    assert limits.video_cache_bytes == 128 * 1024 * 1024
    assert FAST_PROFILE.viewport_margin_screens == 3.0
    assert FAST_PROFILE.centered_radius == 90
    assert FAST_PROFILE.body_html_cache == 12000
    # 取得上限件数そのものは変えない（サーバー負荷配慮）
    assert (limits.image, limits.be_icon, limits.video) == (30, 60, 8)
    # 上限設定を上げた分は高速モードでも保持できる
    raised = ThumbnailLimits(image=1000, be_icon=1000,
                             fast_mode=True)
    assert raised.image_cache == 2000


def test_byte_limit_evicts_oldest():
    cache = BoundedCache(
        100, byte_limit=1000,
        value_size=lambda v: v)
    cache.put("a", 400)
    cache.put("b", 400)
    cache.put("c", 400)
    assert "a" not in cache
    assert cache.total_bytes == 800
    # 同じキーへ入れ直したら二重に数えない
    cache.put("c", 100)
    assert cache.total_bytes == 500
    # バイト上限を後付けしたら保持済みも数え直す
    cache2 = BoundedCache(100, value_size=lambda v: v)
    cache2.put("x", 600)
    cache2.put("y", 600)
    cache2.resize(100, byte_limit=1000)
    assert "x" not in cache2
    assert cache2.total_bytes == 600
    # オフへ戻す（上限なし）では捨てない
    cache2.resize(100, byte_limit=0)
    assert len(cache2) == 1
    cache2.clear()
    assert cache2.total_bytes == 0


def test_pixmap_bytes_estimate():
    fake = SimpleNamespace(width=lambda: 320, height=lambda: 240)
    assert pixmap_bytes(fake) == 320 * 240 * 4
    assert pixmap_bytes(object()) == 0
    assert pixmap_bytes(None) == 0


def test_anchor_positions_slice_matches_old_cutoff():
    positions = [(1, 0.0), (2, 100.0), (3, 200.0), (4, 300.0)]
    assert anchor_positions_slice(positions) == positions
    assert anchor_positions_slice(positions, upto_y=150.0) == [
        (1, 0.0), (2, 100.0), (3, 200.0)]
    assert anchor_positions_slice(positions, target=2) == [
        (1, 0.0), (2, 100.0)]
    assert anchor_positions_slice([], upto_y=10.0) == []


def test_settings_roundtrip_and_broken_value(tmp_path=None):
    import tempfile
    settings = Settings()
    settings.fast_mode = True
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        settings.save(path)
        loaded = Settings.load(path)
        assert loaded.fast_mode is True
        path.write_text('{"fast_mode": "yes"}',
                        encoding="utf-8")
        assert Settings.load(path).fast_mode is False


def test_wiring_in_source():
    dialog = (SRC / "settings_dialog.py").read_text(
        encoding="utf-8")
    assert "高速モード（メモリを多く使って読み込みを早くする）" \
        in dialog
    assert "settings.fast_mode = self.fast_mode_check.isChecked()" \
        in dialog
    thumb = (SRC / "thumbnailops.py").read_text(encoding="utf-8")
    # デコード＋縮小はワーカースレッド側（_fetch_with_decode）
    assert "_decode_qimage_worker" in thumb
    assert "_fetch_with_decode" in thumb
    # 取得経路のタプル長を揃えてから QImage を添える
    assert "normalized[:3] + (image,)" in thumb
    popup = (SRC / "popupops.py").read_text(encoding="utf-8")
    assert "_fetch_with_decode" in popup
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert "_anchor_positions_cache" in dialogs
    assert "_scan_res_anchor_positions" in dialogs
    app = (SRC / "app.py").read_text(encoding="utf-8")
    assert "_apply_fast_mode_settings" in app
