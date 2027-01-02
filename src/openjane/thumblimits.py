"""インラインサムネイル取得上限（Qt非依存）。

表示中レス分から取るサムネイルの上限は種類ごとに別枠:
通常画像（YouTube公式サムネイル含む）／BEアイコン／
動画ファイルのフレーム取得。既定は従来値（30／60／8）で、
設定→閲覧→サムネイルで変更できる。0 はその種類を
取らない（埋め込み自体のオン／オフとは別）。
"""

from __future__ import annotations

import math
from collections import deque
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
# GIFサムネイル再生のサイズ上限（MB）。既定32MBは17.1MB級を
# 通す。以前の固定16MBでは理由も出ず静止画のままだった
DEFAULT_GIF_THUMB_MAX_MB = 32
MIN_GIF_THUMB_MAX_MB = 1
MAX_GIF_THUMB_MAX_MB = 128
# インラインサムネイルの表示サイズ（幅px）。既定320は従来値。
# 高さ上限は種類ごとの従来比（画像720／動画240）を保って追随
DEFAULT_THUMBNAIL_SIZE_PX = 320
MIN_THUMBNAIL_SIZE_PX = 64
MAX_THUMBNAIL_SIZE_PX = 1024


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


def sanitize_thumbnail_size_px(value) -> int:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return DEFAULT_THUMBNAIL_SIZE_PX
    if isinstance(value, float) and not math.isfinite(value):
        return DEFAULT_THUMBNAIL_SIZE_PX
    return max(MIN_THUMBNAIL_SIZE_PX,
               min(MAX_THUMBNAIL_SIZE_PX, int(value)))


def thumbnail_size_from_settings(settings) -> int:
    return sanitize_thumbnail_size_px(
        getattr(settings, "thumbnail_size_px",
                DEFAULT_THUMBNAIL_SIZE_PX))


def thumbnail_box(size_px, kind: str = "image") -> tuple:
    """表示サイズ（幅）から縮小先の枠 (幅, 高さ上限) を返す。

    画像・GIF・YouTubeは従来 320x720、動画フレームは
    320x240 だった比を保つ。小さい原寸は拡大しない前提で、
    呼び出し側は枠を超える場合だけ縮小する。
    """
    size = sanitize_thumbnail_size_px(size_px)
    height_ratio = 240 if kind == "video" else 720
    return size, max(1, round(size * height_ratio / 320))


def sanitize_gif_thumb_max_mb(value) -> int:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return DEFAULT_GIF_THUMB_MAX_MB
    if isinstance(value, float) and not math.isfinite(value):
        return DEFAULT_GIF_THUMB_MAX_MB
    return max(MIN_GIF_THUMB_MAX_MB,
               min(MAX_GIF_THUMB_MAX_MB, int(value)))


@dataclass(frozen=True)
class ThumbnailLimits:
    image: int = DEFAULT_IMAGE_LIMIT
    be_icon: int = DEFAULT_BE_ICON_LIMIT
    video: int = DEFAULT_VIDEO_LIMIT
    # 高速モード（メモリを多く使う設定）。取得上限件数は
    # 変えず、保持容量・同時実行・先読みだけ広げる
    fast_mode: bool = False

    @property
    def _profile(self):
        from .fastmode import FAST_PROFILE, NORMAL_PROFILE
        return FAST_PROFILE if self.fast_mode else NORMAL_PROFILE

    @property
    def video_queue(self) -> int:
        return max(MIN_VIDEO_QUEUE, self.video)

    @property
    def image_cache(self) -> int:
        return max(self._profile.image_cache_count,
                   self.image + self.be_icon)

    @property
    def image_cache_bytes(self) -> int:
        return self._profile.image_cache_bytes

    @property
    def video_cache(self) -> int:
        return max(self._profile.video_cache_count, self.video)

    @property
    def video_cache_bytes(self) -> int:
        return self._profile.video_cache_bytes

    @property
    def fetch_active(self) -> int:
        return self._profile.fetch_active


def thumbnail_fetch_allowed(settings, trigger: str) -> bool:
    """取得タイミング設定で新規取得してよいか。

    trigger は "render"（レス描画時）か "hover"
    （マウスオーバー時）。全体の自動取得がオフならどちらも
    取得しない。旧設定・手編集の壊れた値は既定オンへ寄せる
    （明示的に False のときだけオフ）。クリックで開く取得は
    自動取得ではないのでここでは止めない。
    """
    if getattr(settings, "thumbnail_auto_fetch", True) is False:
        return False
    field = {
        "render": "thumbnail_fetch_on_render",
        "hover": "thumbnail_fetch_on_hover",
    }.get(trigger)
    if field is None:
        return False
    return getattr(settings, field, True) is not False


def thumbnail_manual_fetch_enabled(settings) -> bool:
    """□クリックでサムネイルだけ手動取得してよいか。

    既定オン。自動取得がオンでも、描画時取得だけオフなら
    □が出る。明示的に False のときだけオフで、壊れた値は
    既定オンへ寄せる。
    """
    return getattr(settings, "thumbnail_manual_fetch",
                   True) is not False


def viewport_res_indices(positions, scroll, viewport_height,
                         margin=None) -> list[int]:
    """画面内（前後 margin 込み）にあるレスの表示順index。

    positions は表示順の (レス番号, Y座標)。レスは次のレスが
    始まるまで続くものとして、画面上端より上で始まっていても
    本文が画面へ掛かるレスを含める。margin 省略時は画面1つ分
    だけ先読みする。スレ全体を描画しただけで全レス分の
    サムネイルを取りに行かないための判定。
    """
    if not positions or viewport_height is None:
        return []
    try:
        height = float(viewport_height)
        top = float(scroll)
    except (TypeError, ValueError, OverflowError):
        return []
    if height <= 0:
        return []
    if margin is None:
        margin = height
    try:
        margin = max(0.0, float(margin))
    except (TypeError, ValueError, OverflowError):
        margin = height
    low = top - margin
    high = top + height + margin
    indices = []
    for index, (_number, y) in enumerate(positions):
        try:
            start = float(y)
        except (TypeError, ValueError, OverflowError):
            continue
        if start > high:
            break
        next_y = None
        if index + 1 < len(positions):
            try:
                next_y = float(positions[index + 1][1])
            except (TypeError, ValueError, OverflowError):
                next_y = None
        if next_y is None or next_y > low:
            indices.append(index)
    return indices


def centered_res_indices(count, center_index, radius=30) -> list[int]:
    """位置が測れない表示で、中心レスの前後だけを対象にする。"""
    try:
        count = max(0, int(count))
        center = int(center_index)
        radius = max(0, int(radius))
    except (TypeError, ValueError, OverflowError):
        return []
    if count == 0:
        return []
    center = min(max(center, 0), count - 1)
    return list(range(max(0, center - radius),
                      min(count, center + radius + 1)))


def limits_from_settings(settings) -> ThumbnailLimits:
    """設定オブジェクト（旧版・手編集含む）から安全な上限を得る。"""
    from .fastmode import fast_mode_enabled
    return ThumbnailLimits(
        fast_mode=fast_mode_enabled(settings),
        image=sanitize_image_limit(
            getattr(settings, "thumbnail_image_limit",
                    DEFAULT_IMAGE_LIMIT)),
        be_icon=sanitize_be_icon_limit(
            getattr(settings, "thumbnail_be_icon_limit",
                    DEFAULT_BE_ICON_LIMIT)),
        video=sanitize_video_limit(
            getattr(settings, "thumbnail_video_limit",
                    DEFAULT_VIDEO_LIMIT)))


def _select_with_quota(urls, quota, cached, forced):
    """上限枠で選ぶ。キャッシュ済みは枠を消費しない。

    上限は「1回の表示で新たに取得する件数」。先頭分が
    キャッシュ済みでも枠を食うと、後方の未取得分が何度
    再描画・再取得しても上限表示のまま取りに行けない
    （ログを削除して開き直しても先頭分で枠が埋まる）。
    キャッシュ済みを表示しつつ未取得を上限まで進めることで、
    再描画のたびに次の分が取得される。quota=0 はその種類を
    出さない設定なのでキャッシュ済みも出さない。forced
    （ユーザーが明示的にキャッシュ削除した分）は上限・0を
    超えて必ず選ぶ。
    """
    selected = []
    fetched = 0
    for url in urls:
        if url in forced:
            selected.append(url)
        elif quota <= 0:
            continue
        elif url in cached:
            selected.append(url)
        elif fetched < quota:
            fetched += 1
            selected.append(url)
    return selected


def select_thumbnails(icons, urls, limits: ThumbnailLimits,
                      cached=(), forced=()):
    """BEアイコン優先で、種類ごとの上限まで取得対象を選ぶ。

    cached はキャッシュ済みURL集合（枠を消費しない）、
    forced は明示削除で取り直すURL集合（上限を超えて選ぶ）。
    """
    cached = set(cached)
    forced = set(forced)
    return (_select_with_quota(icons, limits.be_icon,
                               cached, forced)
            + _select_with_quota(urls, limits.image,
                                 cached, forced))


def select_video_thumbnails(urls, limit, cached=(), forced=()):
    """動画サムネイルの取得対象（画像側と同じ枠の数え方）。"""
    return _select_with_quota(
        list(urls), limit, set(cached), set(forced))


# 明示削除で取り直す分を覚える上限（セッション中だけ。
# 際限なく溜めると上限設定が形骸化するため古い分から捨てる）
MAX_FORCED_THUMBNAILS = 2000


def remember_forced_thumbnails(forced: dict, urls,
                               cap: int = MAX_FORCED_THUMBNAILS):
    """forced（順序付き辞書）へ urls を足し、上限で古い分を捨てる。"""
    for url in urls:
        if url:
            forced.pop(url, None)
            forced[url] = True
    while len(forced) > cap:
        forced.pop(next(iter(forced)))
    return forced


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
        self._waiting: deque = deque()

    def __len__(self) -> int:
        return len(self._waiting)

    def enqueue(self, entry) -> None:
        self._waiting.append(entry)

    def prune(self, is_current) -> int:
        """旧世代の待ち分を捨てる。捨てた件数を返す。"""
        kept = deque(e for e in self._waiting if is_current(e))
        dropped = len(self._waiting) - len(kept)
        self._waiting = kept
        return dropped

    def pump(self, is_current) -> list:
        """今開始してよい entry を順に返す（active に数える）。

        枠が空いている分だけ先頭から判定する。従来は
        enqueue のたびに待ち行列全件を prune していたため、
        上限を上げた環境では投入が二乗オーダーになっていた。
        枠が無い間の旧世代分は、枠が空いた時点で先頭から
        捨てるので開始はされない。
        """
        start = []
        while self._waiting and self.active < self.max_active:
            entry = self._waiting.popleft()
            if not is_current(entry):
                continue
            self.active += 1
            start.append(entry)
        return start

    def finish(self, is_current) -> list:
        """1件終わったので次に開始してよい entry を返す。"""
        self.active = max(0, self.active - 1)
        return self.pump(is_current)


def partition_video_queue(queue, waiters, is_current):
    """動画フレーム取得の待ち行列を現行世代／旧世代に分ける。

    queue の entry は (view, url, cache_dir, epoch, generation, ...)、
    waiters は url → [(view, generation, ...)]。entry 自体か待ち手の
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
                is_current(w[0], w[1])
                for w in waiters.get(url, ())):
            kept.append(entry)
        else:
            dropped.append(url)
    return kept, dropped
