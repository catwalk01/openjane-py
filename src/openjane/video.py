"""動画URLの判定（純粋ロジック、Qt非依存）。

対象:
- 動画ファイル直リンク（.mp4 / .webm / .mov / .m4v / .ogv）
- YouTube（watch / shorts / live / embed / youtu.be）

YouTube は内部再生しない（QtWebEngine は exe 環境で
ネイティブクラッシュした経緯があり使わない。動画ストリームの
抽出は規約に触れるのでしない）。サムネイル表示＋内部
プレイヤー画面から外部ブラウザで開く形にする。
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, quote, unquote, urlparse

VIDEO_EXTS = (".mp4", ".webm", ".mov", ".m4v", ".ogv")

_YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com",
    "music.youtube.com", "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
_YOUTUBE_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")
# 本文から動画URLを抜く用（render の _URL_RE と同じ境界）
_URL_RE = re.compile(r"(?:https?|sssp)://[^\s<>\"]+",
                     re.IGNORECASE)

# 再生速度の選択肢（0.5〜2倍）
PLAYBACK_RATES = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)


def youtube_video_id(url: str) -> str:
    """YouTube URL から動画IDを取る（違えば空文字）。"""
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https"):
        return ""
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    candidate = ""
    if host in _YOUTUBE_SHORT_HOSTS:
        candidate = path.lstrip("/").split("/")[0]
    elif host in _YOUTUBE_HOSTS:
        if path == "/watch":
            values = parse_qs(parsed.query).get("v") or [""]
            candidate = values[0]
        else:
            for prefix in ("/shorts/", "/live/", "/embed/", "/v/"):
                if path.startswith(prefix):
                    candidate = path[len(prefix):].split("/")[0]
                    break
    return candidate if _VIDEO_ID_RE.match(candidate or "") else ""


def is_video_file_url(url: str) -> bool:
    """動画ファイル直リンクかどうか（クエリ付き可）。"""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    return (parsed.path or "").lower().endswith(VIDEO_EXTS)


def classify_video_url(url: str) -> tuple[str, str]:
    """("file"|"youtube"|"", 動画ID) を返す。"""
    video_id = youtube_video_id(url)
    if video_id:
        return ("youtube", video_id)
    if is_video_file_url(url):
        return ("file", "")
    return ("", "")


def is_video_url(url: str) -> bool:
    return bool(classify_video_url(url)[0])


def youtube_thumbnail_url(video_id: str) -> str:
    """YouTube 公式のサムネイル画像URL。"""
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def is_youtube_thumbnail_url(url: str) -> bool:
    return url.startswith("https://i.ytimg.com/vi/") \
        and url.endswith("/hqdefault.jpg")


def video_thumbnail_resource(url: str) -> str:
    """動画ファイルのフレームサムネイルを文書へ埋める資源キー。

    実URLを src にすると QTextBrowser が動画自体を画像として
    読もうとするので、専用スキームのキーにして取得済み
    ピクスマップを addResource で当てる。
    """
    return "ojvideo-thumb:" + quote(url, safe="")


def video_urls(body: str) -> list[str]:
    """本文中の動画URL（ファイル直リンク＋YouTube）を抜き出す。

    画像側（render.image_urls）と同じ前処理: タグ内のURLは
    拾わず、末尾の文中の句読点（movie.mp4。等）は外す。
    sssp:// は表示側と同じく https:// に読み替える
    （表示ではサムネイル枠が出るのに抽出・取得から漏れない）。
    """
    from .render import (body_url_text, https_url,
                         split_url_trailing_punct)
    urls = []
    for token in _URL_RE.findall(body_url_text(body)):
        core, _suffix = split_url_trailing_punct(token)
        core = https_url(core)
        if is_video_url(core):
            urls.append(core)
    return urls


def video_title(url: str, limit: int = 40) -> str:
    """タブ・プレースホルダ表示名。"""
    kind, video_id = classify_video_url(url)
    if kind == "youtube":
        return f"YouTube {video_id}"
    name = unquote(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1])
    name = name or url
    return name if len(name) <= limit else name[:limit - 1] + "…"


def save_filename(url: str) -> str:
    """保存ダイアログの初期ファイル名（パス区切り等は落とす）。"""
    name = unquote(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1])
    name = re.sub(r'[\\/:*?"<>|]', "_", name).strip()
    if not name or "." not in name:
        name = (name or "video") + ".mp4"
    return name


def format_time(ms: int) -> str:
    """ミリ秒を m:ss（1時間以上は h:mm:ss）にする。"""
    try:
        total = max(0, int(ms)) // 1000
    except (TypeError, ValueError):
        total = 0
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def sanitize_rate(value) -> float:
    """再生速度を 0.5〜2.0 の選択肢へ寄せる。"""
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return 1.0
    return min(PLAYBACK_RATES,
               key=lambda choice: abs(choice - rate))


def sanitize_repeat(value) -> bool:
    """リピート設定。明示的な True のときだけオン
    （手編集の文字列等で勝手にオンにならない）。"""
    return value is True


def should_repeat_on_end(repeat, *, is_current: bool,
                         is_visible: bool) -> bool:
    """再生終了で頭へ戻してよいか。

    見ていないタブ・隠れたドック／窓で勝手に再生を
    再開して音を出さないよう、表示中のタブだけに限る。
    """
    return bool(repeat and is_current and is_visible)


def sanitize_volume(value) -> float:
    """音量を 0.0〜1.0 へ寄せる（壊れた値は 0.8）。"""
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return 0.8
    return max(0.0, min(1.0, float(value)))
