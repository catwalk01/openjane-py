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


# 画像サムネイル取得の同時実行上限。上限設定は最大で
# 画像1000＋BEアイコン1000件まで選べるため、選んだ分を
# そのまま全部並行取得するとスレッド・ソケットが際限なく
# 増える。取得自体は待ち行列でこの件数までに絞る
MAX_THUMBNAIL_FETCH_ACTIVE = 16


class ThumbnailFetchQueue:
    """画像サムネイル取得の待ち行列（同時実行を絞る）。

    entry は呼び出し側の不透明な値。is_current(entry) が
    False の待ち分（再描画・上限変更で旧世代になった分、
    閉じたタブ分）は開始せず捨てる。上限を下げた直後に
    旧世代の取得が待ち行列を占めて、新しい上限分の取得が
    後回しになる／0にしたのに取り続けるのを防ぐ。
    """

    def __init__(self, max_active: int =
                 MAX_THUMBNAIL_FETCH_ACTIVE):
        self.max_active = max(1, int(max_active))
        self.active = 0
        self._waiting: list = []

    def __len__(self) -> int:
        return len(self._waiting)

    def enqueue(self, entry) -> None:
        self._waiting.append(entry)

    def prune(self, is_current) -> int:
        """旧世代の待ち分を捨てる。捨てた件数を返す。"""
        kept = [e for e in self._waiting if is_current(e)]
        dropped = len(self._waiting) - len(kept)
        self._waiting = kept
        return dropped

    def pump(self, is_current) -> list:
        """今開始してよい entry を順に返す（active に数える）。"""
        self.prune(is_current)
        start = []
        while self._waiting and self.active < self.max_active:
            self.active += 1
            start.append(self._waiting.pop(0))
        return start

    def finish(self, is_current) -> list:
        """1件終わったので次に開始してよい entry を返す。"""
        self.active = max(0, self.active - 1)
        return self.pump(is_current)


def partition_video_queue(queue, waiters, is_current):
    """動画フレーム取得の待ち行列を現行世代／旧世代に分ける。

    queue の entry は (view, url, cache_dir, epoch, generation)、
    waiters は url → [(view, generation)]。entry 自体か待ち手の
    どちらかが現行世代なら取得は要るので残す。どちらも旧世代
    （上限変更・再描画で不要になった）分は捨て、その url を
    返す（呼び出し側が keys／waiters から消す）。
    返り値は (残す entry の列, 捨てる url の列)。
    """
    kept = []
    dropped = []
    for entry in queue:
        view, url, generation = entry[0], entry[1], entry[4]
        if is_current(view, generation) or any(
                is_current(v, g)
                for v, g in waiters.get(url, ())):
            kept.append(entry)
        else:
            dropped.append(url)
    return kept, dropped
