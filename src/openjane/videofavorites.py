"""動画お気に入り（config/video_favorites.json）。

画像キャッシュ履歴のタグ・メモとは別物で、動画URLそのものを
プロファイルごとの config 配下へ保持する。YouTube等の外部動画も
URLとして登録でき、開くときは通常の動画ビューア経路へ渡す
（YouTubeは従来通り外部ブラウザ案内になる）。
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

FILENAME = "video_favorites.json"
MAX_ENTRIES = 5000
_KINDS = {"file", "youtube", "external"}


def _clean_url(url) -> str:
    return str(url or "").strip()[:4096]


def _clean_epoch(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    value = float(value)
    return value if math.isfinite(value) and value > 0 else 0.0


@dataclass(frozen=True)
class VideoFavorite:
    url: str
    title: str = ""
    kind: str = "external"
    added_at: float = 0.0

    @property
    def display_title(self) -> str:
        return self.title or self.url

    @property
    def kind_label(self) -> str:
        return {"file": "動画ファイル", "youtube": "YouTube"}.get(
            self.kind, "外部動画")

    @property
    def added_label(self) -> str:
        if not self.added_at:
            return "登録日時不明"
        try:
            return datetime.fromtimestamp(self.added_at).strftime(
                "%Y-%m-%d %H:%M")
        except (OverflowError, OSError, ValueError):
            return "登録日時不明"


class VideoFavoritesStore:
    """動画お気に入りの読み書き。壊れたファイルは空として扱う。"""

    def __init__(self, config_dir):
        self.path = Path(config_dir) / FILENAME if config_dir else None
        self._entries: dict[str, VideoFavorite] = {}
        self.loaded = False
        self.dirty = False
        self.load_error = ""

    def load(self) -> None:
        if self.loaded:
            return
        self.loaded = True
        if self.path is None:
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            self.load_error = str(e)
            return
        items = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return
        for item in items[:MAX_ENTRIES]:
            if not isinstance(item, dict):
                continue
            url = _clean_url(item.get("url"))
            if not url or url in self._entries:
                continue
            title = item.get("title")
            kind = item.get("kind")
            self._entries[url] = VideoFavorite(
                url=url,
                title=title.strip()[:300] if isinstance(title, str)
                else "",
                kind=kind if kind in _KINDS else "external",
                added_at=_clean_epoch(item.get("added_at")))

    def entries(self, query: str = "") -> list[VideoFavorite]:
        self.load()
        words = str(query or "").casefold().split()
        result = []
        for entry in self._entries.values():
            haystack = f"{entry.title}\n{entry.url}\n{entry.kind_label}" \
                .casefold()
            if all(word in haystack for word in words):
                result.append(entry)
        return sorted(result, key=lambda e: (-e.added_at, e.url))

    def contains(self, url: str) -> bool:
        self.load()
        return _clean_url(url) in self._entries

    def toggle(self, url: str, title: str = "",
               kind: str = "external") -> bool:
        """登録/解除して、登録済みになったかを返す。"""
        self.load()
        url = _clean_url(url)
        if not url:
            return False
        if url in self._entries:
            del self._entries[url]
            self.dirty = True
            return False
        if len(self._entries) >= MAX_ENTRIES:
            raise ValueError(
                f"動画お気に入りは{MAX_ENTRIES}件までです。"
                "不要なものを削除してください")
        self._entries[url] = VideoFavorite(
            url=url, title=str(title or "").strip()[:300],
            kind=kind if kind in _KINDS else "external",
            added_at=time.time())
        self.dirty = True
        return True

    def remove(self, urls) -> int:
        self.load()
        removed = 0
        for url in urls or []:
            if self._entries.pop(_clean_url(url), None) is not None:
                removed += 1
        if removed:
            self.dirty = True
        return removed

    def save(self) -> str:
        if self.path is None:
            return "保存先が決まっていません" if self.dirty else ""
        if not self.dirty:
            return ""
        from .paths import atomic_write_bytes
        payload = json.dumps({
            "version": 1,
            "entries": [
                {"url": e.url, "title": e.title, "kind": e.kind,
                 "added_at": e.added_at}
                for e in self.entries()],
        }, ensure_ascii=False, separators=(",", ":"))
        try:
            atomic_write_bytes(self.path, payload.encode("utf-8"))
        except OSError as e:
            return str(e)
        self.dirty = False
        return ""
