"""インラインサムネイル取得上限（Qt非依存）。

表示中レス分から取るサムネイルの上限は種類ごとに別枠:
通常画像（YouTube公式サムネイル含む）／BEアイコン／
動画ファイルのフレーム取得。既定は従来値（30／60／8）で、
設定→ビューア→キャッシュで変更できる。0 はその種類を
取らない（埋め込み自体のオン／オフとは別）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

DEFAULT_IMAGE_LIMIT = 30
DEFAULT_BE_ICON_LIMIT = 60
DEFAULT_VIDEO_LIMIT = 8
MAX_IMAGE_LIMIT = 1000
MAX_BE_ICON_LIMIT = 1000
MAX_VIDEO_LIMIT = 100
# 動画フレーム取得の待ち行列は従来24件。動画上限をそれより
# 大きくしたら上限分は並べられるよう追随させる（上限を
# 上げても「待ち行列上限」で打ち切られないため）
MIN_VIDEO_QUEUE = 24
# デコード済みサムネイルのメモリキャッシュ従来容量。
# 上限を上げた分は保持できるよう追随させる
MIN_IMAGE_CACHE = 180
MIN_VIDEO_CACHE = 60


def _sanitize(value, default: int, high: int) -> int:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    if value <= 0:
        return 0
    if value >= high:
        return high
    return int(value)


def sanitize_image_limit(value) -> int:
    return _sanitize(value, DEFAULT_IMAGE_LIMIT, MAX_IMAGE_LIMIT)


def sanitize_be_icon_limit(value) -> int:
    return _sanitize(value, DEFAULT_BE_ICON_LIMIT,
                     MAX_BE_ICON_LIMIT)


def sanitize_video_limit(value) -> int:
    return _sanitize(value, DEFAULT_VIDEO_LIMIT, MAX_VIDEO_LIMIT)


@dataclass(frozen=True)
class ThumbnailLimits:
    image: int = DEFAULT_IMAGE_LIMIT
    be_icon: int = DEFAULT_BE_ICON_LIMIT
    video: int = DEFAULT_VIDEO_LIMIT

    @property
    def video_queue(self) -> int:
        return max(MIN_VIDEO_QUEUE, self.video)

    @property
    def image_cache(self) -> int:
        return max(MIN_IMAGE_CACHE, self.image + self.be_icon)

    @property
    def video_cache(self) -> int:
        return max(MIN_VIDEO_CACHE, self.video)


def limits_from_settings(settings) -> ThumbnailLimits:
    """設定オブジェクト（旧版・手編集含む）から安全な上限を得る。"""
    return ThumbnailLimits(
        image=sanitize_image_limit(
            getattr(settings, "thumbnail_image_limit",
                    DEFAULT_IMAGE_LIMIT)),
        be_icon=sanitize_be_icon_limit(
            getattr(settings, "thumbnail_be_icon_limit",
                    DEFAULT_BE_ICON_LIMIT)),
        video=sanitize_video_limit(
            getattr(settings, "thumbnail_video_limit",
                    DEFAULT_VIDEO_LIMIT)))


def select_thumbnails(icons, urls, limits: ThumbnailLimits):
    """BEアイコン優先で、種類ごとの上限まで取得対象を選ぶ。"""
    return list(icons[:limits.be_icon]) + list(urls[:limits.image])
