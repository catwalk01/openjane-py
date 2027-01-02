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
    # 描画時は全URLに呼ばれる。大半はYouTubeではないので
    # ホスト名の部分文字列が無いものは urlparse せず落とす
    lowered = (url or "").lower()
    if "youtube" not in lowered and "youtu.be" not in lowered:
        return ""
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
    # is_image_url と同じく文字列判定（urlparse を避ける。
    # ホストだけの https://a.mp4 はパスが無いので対象外）
    scheme, sep, rest = (url or "").partition("://")
    if not sep or scheme.lower() not in ("http", "https"):
        return False
    path = rest.split("?", 1)[0].split("#", 1)[0]
    slash = path.find("/")
    if slash < 0:
        return False
    return path[slash:].lower().endswith(VIDEO_EXTS)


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
    from .render import _body_url_tokens, https_url
    urls = []
    for core in _body_url_tokens(body):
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


# --- A-B区間 -------------------------------------------------------

# 区間として認める最小の長さ（これ未満は誤操作として弾く）
AB_MIN_MS = 100


def normalize_ab(a, b, duration: int = 0):
    """A/B点（ミリ秒）を検証して (a, b) か None を返す。

    どちらか未設定・逆転・短すぎる区間は None。duration が
    分かれば範囲内へ寄せる。
    """
    if a is None or b is None:
        return None
    try:
        a, b = int(a), int(b)
    except (TypeError, ValueError):
        return None
    a = max(0, a)
    b = max(0, b)
    if duration and duration > 0:
        a = min(a, int(duration))
        b = min(b, int(duration))
    if b - a < AB_MIN_MS:
        return None
    return (a, b)


def ab_loop_target(position: int, a, b, *, enabled: bool,
                   is_current: bool, is_visible: bool):
    """A-Bリピートで戻る先（A点）。戻さないときは None。

    全体リピートより優先する（B点が終端でもA点へ戻る）。
    見ていないタブ・隠れた窓では再生を再開しない。
    """
    if not enabled or not is_current or not is_visible:
        return None
    ab = normalize_ab(a, b)
    if ab is None:
        return None
    return ab[0] if position >= ab[1] else None


# --- GIF切り出し ---------------------------------------------------

GIF_FPS_CHOICES = (5, 10, 15, 20)
# 0 = 原寸（ただし GIF_MAX_WIDTH で頭打ち。巨大GIF防止）
GIF_WIDTH_CHOICES = (0, 320, 480, 640, 800)
GIF_MAX_WIDTH = 800
GIF_MAX_FRAMES = 300
GIF_MAX_SECONDS = 60


def sanitize_gif_fps(value) -> int:
    try:
        fps = int(value)
    except (TypeError, ValueError):
        return 10
    return min(GIF_FPS_CHOICES, key=lambda c: abs(c - fps))


def sanitize_gif_width(value) -> int:
    try:
        width = int(value)
    except (TypeError, ValueError):
        return 480
    return min(GIF_WIDTH_CHOICES, key=lambda c: abs(c - width))


def gif_frame_timestamps(a: int, b: int, fps: int) -> list[int]:
    """区間 [a, b) を fps で刻んだフレーム時刻（ミリ秒）。"""
    fps = sanitize_gif_fps(fps)
    if b <= a:
        return []
    step = 1000.0 / fps
    count = int((b - a) / step)
    return [int(a + i * step) for i in range(max(1, count))]


def gif_export_problem(a: int, b: int, fps: int) -> str:
    """切り出せない理由（空文字なら可）。"""
    if b - a < AB_MIN_MS:
        return "区間が短すぎます（A点とB点を設定してください）"
    if b - a > GIF_MAX_SECONDS * 1000:
        return (f"区間が長すぎます（{GIF_MAX_SECONDS}秒まで。"
                "A-B区間を短くしてください）")
    frames = len(gif_frame_timestamps(a, b, fps))
    if frames > GIF_MAX_FRAMES:
        return (f"フレーム数が多すぎます（{frames}枚、上限"
                f"{GIF_MAX_FRAMES}枚。fpsを下げるか区間を"
                "短くしてください）")
    return ""


def scaled_gif_size(width: int, height: int,
                    target_width: int) -> tuple[int, int]:
    """GIFの出力サイズ（拡大はしない、偶数へ寄せる）。"""
    if width <= 0 or height <= 0:
        return (0, 0)
    limit = target_width if target_width > 0 else GIF_MAX_WIDTH
    # 縦長動画で高さが無制限に伸び、フレーム保持でメモリを
    # 食い潰さないよう高さにも同じ上限を掛ける
    scale = min(1.0, limit / width, GIF_MAX_WIDTH / height)
    out_w = max(1, round(width * scale))
    out_h = max(1, round(height * scale))
    return (max(2, out_w - out_w % 2), max(2, out_h - out_h % 2))


def gif_filename(url: str, a: int, b: int) -> str:
    """GIF保存ダイアログの初期ファイル名。"""
    base = save_filename(url).rsplit(".", 1)[0] or "video"
    return f"{base}_{format_time(a).replace(':', '-')}" \
        f"_{format_time(b).replace(':', '-')}.gif"
