"""高速モード（メモリを多く使って読み込みを早くする設定）。

既定オフ。オンではデコード済みサムネイル・本文HTMLを
多めにメモリ保持し、先読み範囲と同時取得数を広げて、
タブ復帰・スクロール時の再デコード／再描画を減らす。
サーバーへの取得量そのもの（1スレあたりの上限件数）は
変えず、同時実行だけ 16→24 件に上げる。

メモリの目安: 画像サムネイル保持は最大約512MB、
動画フレーム保持は最大約128MB（どちらもバイト上限で
頭打ち）、本文HTMLは数十MB程度。合計で最大約700MB
ほど追加で使うことがある。オフに戻すと保持分は
従来容量まで古い順に捨てられる。
"""

from __future__ import annotations

from dataclasses import dataclass

_MB = 1024 * 1024


@dataclass(frozen=True)
class FastModeProfile:
    enabled: bool = False
    # 本文HTMLキャッシュ件数
    body_html_cache: int = 4000
    # デコード済み画像サムネイル保持（件数とバイト上限。
    # byte_limit=0 はバイト上限なし＝従来通り件数のみ）
    image_cache_count: int = 180
    image_cache_bytes: int = 0
    # 動画フレーム保持
    video_cache_count: int = 60
    video_cache_bytes: int = 0
    # 画像サムネイル取得の同時実行上限
    fetch_active: int = 16
    # 先読み範囲（画面何個分まで前後を取るか）
    viewport_margin_screens: float = 1.0
    # 位置が測れない表示での中心レス前後半径
    centered_radius: int = 30


NORMAL_PROFILE = FastModeProfile()
FAST_PROFILE = FastModeProfile(
    enabled=True,
    body_html_cache=12000,
    image_cache_count=1200,
    image_cache_bytes=512 * _MB,
    video_cache_count=240,
    video_cache_bytes=128 * _MB,
    fetch_active=24,
    viewport_margin_screens=3.0,
    centered_radius=90,
)

# 設定画面・仕様で示すメモリ目安（上の上限の合計）
FAST_MODE_MEMORY_NOTE = (
    "メモリを最大で約700MBほど多く使うことがあります"
    "（画像サムネイル保持 約512MB＋動画フレーム保持 "
    "約128MB＋本文HTML 数十MBが上限の目安）")


def fast_mode_enabled(settings) -> bool:
    """明示的に True のときだけオン（壊れた値は既定オフ）。"""
    return getattr(settings, "fast_mode", False) is True


def profile_from_settings(settings) -> FastModeProfile:
    return FAST_PROFILE if fast_mode_enabled(settings) \
        else NORMAL_PROFILE


def pixmap_bytes(pixmap) -> int:
    """QPixmap の概算バイト数（幅×高さ×4）。

    Qtオブジェクトでなくても width()/height() があれば
    数えられる。取れなければ 0（バイト上限では捨てない）。
    """
    try:
        width = int(pixmap.width())
        height = int(pixmap.height())
    except (AttributeError, TypeError, ValueError):
        return 0
    if width <= 0 or height <= 0:
        return 0
    return width * height * 4
