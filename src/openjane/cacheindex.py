"""画像キャッシュ履歴の索引（純粋ロジック、Qtなし）。

VwCache の実体は ``sha256(URL).vch`` という名前の生データで、
ファイル名からは元のURLも取得日時も分からない。そこで取得時に
URL・取得日時・サイズ・種類を ``config/image_cache_index.json``
へ記録し、キャッシュビューワーで一覧・絞り込み・タグ付け・
メモ書きができるようにする。索引はプロファイルごとの config
配下に置くので、プロファイル分離にそのまま追随する。

索引が無い頃に溜まった旧キャッシュも、ファイルの更新日時と
サイズだけで一覧には出す（URLは「不明」）。タグ・メモは
ダイジェスト（ファイル名）をキーに付くので、旧キャッシュにも
付けられる。キャッシュファイルを消してもタグ・メモは索引に
残り、同じURLを取り直すと戻る（履歴としての扱い）。
キャッシュビューワーから消した分だけタグ・メモも一緒に消す。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

INDEX_FILENAME = "image_cache_index.json"

KIND_LABELS = {
    "image": "画像",
    "be": "BEアイコン",
    "youtube": "YouTubeサムネイル",
    "video_frame": "動画フレーム",
    "unknown": "不明（旧キャッシュ）",
}

# 索引が際限なく育たないための上限。ファイルが無くタグ・メモも
# 無い古い記録から落とす（タグ・メモ付きは上限を超えても残す）
MAX_INDEX_ENTRIES = 20000

_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")
_TAG_SPLIT_RE = re.compile(r"[,、\s]+")


def digest_for_key(key: str) -> str:
    """キャッシュキー（URL等）から VwCache のファイル名ダイジェスト。"""
    return hashlib.sha256(str(key).encode()).hexdigest()


def classify_kind(url: str, key: str = "") -> str:
    """URLからキャッシュの種類を判定する。"""
    key = key or url or ""
    if key.endswith("#video-thumb"):
        return "video_frame"
    text = (url or "").strip().lower()
    if text.startswith("sssp://") or "/ico/" in text and \
            "5ch" in text:
        return "be"
    if "i.ytimg.com" in text or "img.youtube.com" in text:
        return "youtube"
    return "image" if text else "unknown"


def parse_tags(text) -> tuple[str, ...]:
    """タグ入力（カンマ・空白区切り）を重複なしのタプルへ。"""
    if isinstance(text, (list, tuple)):
        parts = [str(t) for t in text]
    else:
        parts = _TAG_SPLIT_RE.split(str(text or ""))
    tags: list[str] = []
    for part in parts:
        tag = part.strip().strip("#")
        if tag and tag not in tags:
            tags.append(tag[:64])
    return tuple(tags[:32])


def format_size(size) -> str:
    try:
        value = float(size)
    except (TypeError, ValueError):
        value = 0.0
    if not math.isfinite(value) or value < 0:
        value = 0.0
    for unit, limit in (("GB", 1024 ** 3), ("MB", 1024 ** 2),
                        ("KB", 1024)):
        if value >= limit:
            return f"{value / limit:.1f}{unit}"
    return f"{int(value)}B"


def format_datetime(epoch) -> str:
    try:
        value = float(epoch)
    except (TypeError, ValueError):
        return "不明"
    if not math.isfinite(value) or value <= 0:
        return "不明"
    try:
        return datetime.fromtimestamp(value).strftime(
            "%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return "不明"


def _clean_epoch(value, fallback=0.0) -> float:
    if isinstance(value, bool) or \
            not isinstance(value, (int, float)) or \
            (isinstance(value, float) and not math.isfinite(value)):
        return fallback
    return max(0.0, float(value))


def _clean_size(value, fallback=0) -> int:
    if isinstance(value, bool) or \
            not isinstance(value, (int, float)) or \
            (isinstance(value, float) and not math.isfinite(value)):
        return fallback
    return max(0, int(value))


@dataclass
class CacheEntry:
    """キャッシュ1件（一覧・絞り込み・詳細表示の単位）。"""

    digest: str
    path: Path
    url: str = ""
    fetched_at: float = 0.0
    size: int = 0
    kind: str = "unknown"
    tags: tuple[str, ...] = ()
    memo: str = ""

    @property
    def title(self) -> str:
        if self.url:
            name = self.url.split("?")[0].rstrip("/") \
                .rsplit("/", 1)[-1]
            return name or self.url
        return f"URL不明 {self.digest[:8]}…"

    @property
    def kind_label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


class CacheIndexStore:
    """config/image_cache_index.json の読み書き。

    GUIスレッドからだけ使う想定（記録は取得完了コールバック、
    保存はデバウンスしてまとめる）。壊れた索引は空として扱い、
    次の保存で作り直す（キャッシュ実体には触らない）。
    """

    def __init__(self, config_dir):
        self.path = Path(config_dir) / INDEX_FILENAME \
            if config_dir else None
        self.entries: dict[str, dict] = {}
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
            raw = json.loads(
                self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError,
                json.JSONDecodeError) as e:
            self.load_error = str(e)
            return
        items = raw.get("entries") if isinstance(raw, dict) \
            else None
        if not isinstance(items, dict):
            return
        for digest, item in items.items():
            if not isinstance(digest, str) or \
                    not _DIGEST_RE.match(digest) or \
                    not isinstance(item, dict):
                continue
            url = item.get("url")
            kind = item.get("kind")
            memo = item.get("memo")
            self.entries[digest] = {
                "url": url if isinstance(url, str) else "",
                "fetched_at": _clean_epoch(item.get("fetched_at")),
                "size": _clean_size(item.get("size")),
                "kind": kind if kind in KIND_LABELS else "unknown",
                "tags": list(parse_tags(item.get("tags"))),
                "memo": memo[:4000] if isinstance(memo, str)
                else "",
            }

    def record(self, key: str, url: str = "", size: int = 0,
               kind: str = "", fetched_at=None) -> str:
        """キャッシュ保存を記録する。タグ・メモは保持する。"""
        if not key:
            return ""
        self.load()
        digest = digest_for_key(key)
        item = self.entries.get(digest) or {
            "url": "", "fetched_at": 0.0, "size": 0,
            "kind": "unknown", "tags": [], "memo": ""}
        if url:
            item["url"] = str(url)
        item["size"] = _clean_size(size, item.get("size", 0))
        item["fetched_at"] = _clean_epoch(
            fetched_at if fetched_at is not None else time.time(),
            item.get("fetched_at", 0.0))
        resolved = kind if kind in KIND_LABELS else \
            classify_kind(item["url"], key)
        if resolved != "unknown":
            item["kind"] = resolved
        self.entries[digest] = item
        self.dirty = True
        return digest

    def set_tags_memo(self, digest: str, tags, memo: str,
                      entry: CacheEntry | None = None) -> bool:
        """タグ・メモを付ける（旧キャッシュにも付けられる）。"""
        if not digest or not _DIGEST_RE.match(digest):
            return False
        self.load()
        item = self.entries.get(digest)
        if item is None:
            item = {
                "url": entry.url if entry else "",
                "fetched_at": entry.fetched_at if entry else 0.0,
                "size": entry.size if entry else 0,
                "kind": entry.kind if entry else "unknown",
                "tags": [], "memo": ""}
        item["tags"] = list(parse_tags(tags))
        item["memo"] = str(memo or "")[:4000]
        self.entries[digest] = item
        self.dirty = True
        return True

    def remove(self, digests) -> int:
        self.load()
        removed = 0
        for digest in digests or []:
            if self.entries.pop(digest, None) is not None:
                removed += 1
        if removed:
            self.dirty = True
        return removed

    def clear_all(self) -> int:
        """索引を全部消す（まっさら化でキャッシュごと消すとき）。"""
        self.load()
        removed = len(self.entries)
        self.entries = {}
        if removed:
            self.dirty = True
        return removed

    def all_tags(self) -> list[str]:
        self.load()
        tags: set[str] = set()
        for item in self.entries.values():
            tags.update(item.get("tags") or [])
        return sorted(tags)

    def prune(self, present_digests) -> int:
        """上限超過分を、ファイル無し・タグ/メモ無しの古い順に落とす。"""
        excess = len(self.entries) - MAX_INDEX_ENTRIES
        if excess <= 0:
            return 0
        present = set(present_digests or ())
        candidates = sorted(
            (item.get("fetched_at", 0.0), digest)
            for digest, item in self.entries.items()
            if digest not in present
            and not item.get("tags") and not item.get("memo"))
        removed = 0
        for _at, digest in candidates[:excess]:
            del self.entries[digest]
            removed += 1
        if removed:
            self.dirty = True
        return removed

    def save(self) -> str:
        """索引を保存する。戻り値はエラー文（成功なら空）。"""
        if self.path is None or not self.dirty:
            return ""
        from .paths import atomic_write_bytes
        payload = json.dumps(
            {"version": 1, "entries": self.entries},
            ensure_ascii=False, separators=(",", ":"))
        try:
            atomic_write_bytes(
                self.path, payload.encode("utf-8"))
        except OSError as e:
            return str(e)
        self.dirty = False
        return ""


def scan_cache_files(cache_dir) -> list[tuple[str, Path, float, int]]:
    """VwCache 内の .vch を (ダイジェスト, パス, 更新日時, サイズ) で列挙。

    ワーカースレッド用。本文は読まず stat だけ（件数が多くても
    一覧の材料だけ集める）。フォルダが無ければ空。
    """
    found: list[tuple[str, Path, float, int]] = []
    if cache_dir is None:
        return found
    folder = Path(cache_dir)
    try:
        with os.scandir(folder) as it:
            for entry in it:
                name = entry.name
                if not name.endswith(".vch"):
                    continue
                digest = name[:-4]
                if not _DIGEST_RE.match(digest):
                    continue
                try:
                    if not entry.is_file():
                        continue
                    stat = entry.stat()
                except OSError:
                    continue
                if stat.st_size <= 0:
                    continue
                found.append((digest, folder / name,
                              float(stat.st_mtime),
                              int(stat.st_size)))
    except OSError:
        return []
    return found


def merge_entries(scanned, index_entries: dict) -> list[CacheEntry]:
    """走査結果と索引を合わせて一覧の材料にする。

    取得日時は索引の記録を優先し、無ければファイル更新日時。
    サイズは実ファイル側を正とする（索引とずれても実体優先）。
    """
    entries: list[CacheEntry] = []
    for digest, path, mtime, size in scanned or []:
        item = (index_entries or {}).get(digest) or {}
        entries.append(CacheEntry(
            digest=digest, path=Path(path),
            url=item.get("url") or "",
            fetched_at=_clean_epoch(
                item.get("fetched_at"), mtime) or mtime,
            size=size,
            kind=item.get("kind") if item.get("kind")
            in KIND_LABELS else "unknown",
            tags=parse_tags(item.get("tags")),
            memo=item.get("memo") or ""))
    return entries


SORT_ORDERS = (
    "date_desc", "date_asc", "size_desc", "size_asc", "url",
)


def filter_entries(entries, *, query: str = "", tag: str = "",
                   kind: str = "", date_from=None, date_to=None,
                   size_min: int = 0, size_max: int = 0,
                   sort: str = "date_desc") -> list[CacheEntry]:
    """検索語・タグ・種類・取得日時・サイズで絞り込んで並べる。"""
    words = [w.casefold() for w in str(query or "").split()
             if w.strip()]
    wanted_tag = str(tag or "").strip().strip("#")
    result: list[CacheEntry] = []
    for entry in entries or []:
        if kind and entry.kind != kind:
            continue
        if wanted_tag and wanted_tag not in entry.tags:
            continue
        if date_from is not None and entry.fetched_at < date_from:
            continue
        if date_to is not None and entry.fetched_at > date_to:
            continue
        if size_min and entry.size < size_min:
            continue
        if size_max and entry.size > size_max:
            continue
        if words:
            haystack = " ".join((
                entry.url, entry.title, entry.memo,
                " ".join(entry.tags), entry.digest[:12],
            )).casefold()
            if not all(word in haystack for word in words):
                continue
        result.append(entry)
    if sort == "date_asc":
        result.sort(key=lambda e: (e.fetched_at, e.digest))
    elif sort == "size_desc":
        result.sort(key=lambda e: (-e.size, -e.fetched_at,
                                   e.digest))
    elif sort == "size_asc":
        result.sort(key=lambda e: (e.size, -e.fetched_at,
                                   e.digest))
    elif sort == "url":
        result.sort(key=lambda e: (e.url.casefold() or "\uffff",
                                   e.digest))
    else:  # date_desc（既定）
        result.sort(key=lambda e: (-e.fetched_at, e.digest))
    return result
