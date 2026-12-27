"""画像URLのNG判定とモザイク表示（表示経路共通）。

NG URLはレス本文そのものをあぼーんせず、該当する画像・
動画サムネイルだけをモザイクにするための種別。パターンは
ドメイン（example.com）、ドメイン＋パス
（example.com/images/）、完全なURL、* を含むワイルドカード
を受ける。スキームとホストの大文字小文字、既定ポートの
違いでは取り逃がさない。
"""

from __future__ import annotations

import fnmatch
from urllib.parse import unquote, urlparse


def _split_url(value: str):
    text = (value or "").strip().strip("<>\"'")
    if not text:
        return None
    # スキームなしの example.com/path もURLとして読む
    candidate = text if "://" in text else "//" + text
    try:
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return None
    if not host or any(c.isspace() for c in host):
        return None
    scheme = (parsed.scheme or "").lower()
    if port and not ((scheme == "http" and port == 80)
                     or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = unquote(parsed.path or "")
    query = unquote(parsed.query or "")
    return host, path, query


def normalize_url_ng_pattern(pattern: str) -> str:
    """NG URLパターンを保存・重複判定用の形へ寄せる。"""
    text = (pattern or "").strip().strip("<>\"'")
    if not text or any(c.isspace() for c in text):
        return text
    # ワイルドカードは利用者の意図を保つ。スキームだけ外し、
    # ホスト部分（最初の / より前）を小文字化する
    if "*" in text or "?" in text:
        text = text.split("://", 1)[-1]
        head, sep, rest = text.partition("/")
        return head.lower() + (sep + rest if sep else "")
    split = _split_url(text)
    if split is None:
        return text.lower()
    host, path, query = split
    result = host + path
    if query:
        result += "?" + query
    # ドメインだけの指定は末尾スラッシュの有無で別物にしない
    if path in ("", "/") and not query:
        result = host
    return result


def url_ng_pattern_error(pattern: str) -> str:
    text = (pattern or "").strip()
    if not text:
        return "対象が空です"
    if any(c.isspace() for c in text):
        return "空白を含むURLパターンは登録できません"
    normalized = normalize_url_ng_pattern(text)
    host = normalized.split("/", 1)[0].split("?", 1)[0]
    # *.example.com は受けるが、* や *.com のような
    # ほぼ全画像に当たる指定は登録させない
    bare = host.removeprefix("*.")
    if bare in ("", "*", ".") or "." not in bare:
        return "ドメインを含むURLパターンを指定してください"
    if bare.rsplit(".", 1)[-1] in ("", "*"):
        return "ドメインを含むURLパターンを指定してください"
    return ""


def url_ng_pattern_broad(pattern: str) -> bool:
    """登録前に確認すべき広いパターンか（人気ドメイン等）。"""
    normalized = normalize_url_ng_pattern(pattern)
    host = normalized.split("/", 1)[0].split("?", 1)[0]
    if "/" not in normalized and "?" not in normalized:
        # ドメイン全体は、そのサイトの画像全部に当たる
        return True
    return host.startswith("*.")


def url_ng_matches(pattern: str, url: str) -> bool:
    """NG URLパターンが画像URLに当たるか。"""
    normalized = normalize_url_ng_pattern(pattern)
    if not normalized or url_ng_pattern_error(normalized):
        return False
    split = _split_url(url or "")
    if split is None:
        return False
    host, path, query = split
    candidate = host + path + (("?" + query) if query else "")
    if "*" in normalized or "?" in normalized:
        return fnmatch.fnmatchcase(candidate, normalized) or \
            fnmatch.fnmatchcase(host, normalized)
    if "/" not in normalized and "?" not in normalized:
        # ドメイン指定はサブドメインにも当てる
        return host == normalized or host.endswith("." + normalized)
    # パス指定は前方一致。完全URL指定もクエリ違いを
    # 取り逃がさないよう、クエリなし指定はパスまでで比べる
    if "?" in normalized:
        return candidate == normalized or \
            candidate.startswith(normalized + "&")
    return candidate == normalized or \
        candidate.startswith(normalized.rstrip("/") + "/") or \
        candidate.startswith(normalized + "?")


def url_ng_patterns_from_url(url: str) -> tuple[str, str]:
    """右クリック登録用の (このURL, このドメイン) パターン。"""
    split = _split_url(url or "")
    if split is None:
        return "", ""
    host, path, query = split
    exact = host + path + (("?" + query) if query else "")
    return exact, host


def image_mosaic_needed(settings, ng_filter, urls,
                        revealed=()) -> bool:
    """設定とNG URLから、この画像をモザイクにするか。

    revealed（クリックで解除済みURL集合）に含まれる分は
    セッション中だけ素通しする。BEアイコンは呼び出し側で
    除外する（小さい識別アイコンまで伏せない）。
    """
    candidates = [u for u in (urls or []) if isinstance(u, str) and u]
    if not candidates:
        return False
    revealed_set = set(revealed or ())
    if any(u in revealed_set for u in candidates):
        return False
    if getattr(settings, "image_mosaic_all", False) is True:
        return True
    if getattr(settings, "image_mosaic_ng_url", True) is False:
        return False
    matches = getattr(ng_filter, "matches_url", None)
    if matches is None:
        return False
    return any(matches(u) for u in candidates)


def mosaic_pixmap(pixmap, block: int = 18):
    """ピクスマップへモザイクを掛けた複製を返す。

    一度小さくして最近傍で戻すだけなので、元画像・キャッシュ
    ファイルには触らない。小さい画像でも最低限読めなくなる
    よう、縮小先は長辺24px以下に寄せる。
    """
    if pixmap is None or pixmap.isNull():
        return pixmap
    from PySide6.QtCore import Qt
    width, height = pixmap.width(), pixmap.height()
    if width <= 1 or height <= 1:
        return pixmap
    block = max(4, int(block))
    small_w = max(1, min(width // block, 24))
    small_h = max(1, min(height // block, 24))
    # 縦横比を大きく崩さない（小さい方も最低1px）
    if width >= height:
        small_h = max(1, round(small_w * height / width))
    else:
        small_w = max(1, round(small_h * width / height))
    small = pixmap.scaled(
        small_w, small_h,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation)
    return small.scaled(
        width, height,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.FastTransformation)
