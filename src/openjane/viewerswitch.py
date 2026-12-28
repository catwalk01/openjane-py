"""画像／動画ビューア切り替えの純粋ロジック。"""

from __future__ import annotations

VIEWER_KINDS = ("last", "image", "video")


def sanitize_viewer_default_kind(value) -> str:
    return value if value in VIEWER_KINDS else "last"


def choose_viewer_kind(default_kind, last_kind,
                       has_image: bool, has_video: bool):
    """Ctrl+I で出す方。指定側が空なら開いている方へ寄せる。"""
    default_kind = sanitize_viewer_default_kind(default_kind)
    wanted = last_kind if default_kind == "last" else default_kind
    available = {"image": bool(has_image), "video": bool(has_video)}
    if wanted in available and available[wanted]:
        return wanted
    for kind in ("image", "video"):
        if available[kind]:
            return kind
    return None


def other_viewer_kind(kind):
    return "video" if kind == "image" else "image"
