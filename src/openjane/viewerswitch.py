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


def viewer_kind_label(kind) -> str:
    return "動画ビューア" if kind == "video" else "画像ビューア"


def switch_button_label(target_kind) -> str:
    """ビューア内の切り替えボタン文言（行き先を名乗る）。"""
    return f"{viewer_kind_label(target_kind)}へ"


def switch_button_state(target_kind, has_pages: bool,
                        has_handler: bool = True):
    """切り替えボタンの (有効か, ツールチップ)。

    開いていない方へは押せない代わりに、理由と開き方を
    ツールチップで出す（無言で効かないボタンにしない）。
    """
    label = viewer_kind_label(target_kind)
    if not has_handler:
        return False, "切り替え先のビューアがありません"
    if not has_pages:
        media = "動画" if target_kind == "video" else "画像"
        return False, (f"{label}は開いていません"
                       f"（{media}を開くと切り替えられます）")
    return True, f"開いている{label}へ切り替える"
