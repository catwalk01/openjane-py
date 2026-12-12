"""Samba規制対策 — WriteWait.ini 相当。

鯖ごとの書き込み待ち時間を保持し、書き込みボタンのカウントダウンに使う。
Samba規制にかかったら、エラー文から待ち時間を拾って自動で追記・変更する。
ini 形式（Jane Style 互換）:
    [WriteWait]
    hayabusa9.5ch.io=30
"""

from __future__ import annotations

import configparser
import re
import time
from pathlib import Path
from urllib.parse import urlparse

_SAMBA_RE = re.compile(r"Samba24|書き込み規制|(\d+)\s*秒.*(?:待|規制)")


class WriteWait:
    def __init__(self, waits: dict[str, int] | None = None):
        self.waits = waits or {}
        self.last_post: dict[str, float] = {}

    @staticmethod
    def host_of(board_url: str) -> str:
        return urlparse(board_url).netloc

    def wait_seconds(self, board_url: str, adjust: int = 0) -> int:
        return max(0, self.waits.get(self.host_of(board_url), 0) + adjust)

    def remaining(self, board_url: str, adjust: int = 0) -> int:
        """あと何秒待つ必要があるか（カウントダウン表示用）。"""
        host = self.host_of(board_url)
        last = self.last_post.get(host)
        if last is None:
            return 0
        elapsed = time.time() - last
        return max(0, int(self.wait_seconds(board_url, adjust) - elapsed))

    def note_posted(self, board_url: str) -> None:
        self.last_post[self.host_of(board_url)] = time.time()

    def learn_from_error(self, board_url: str, message: str) -> int | None:
        """Samba規制エラーから待ち時間を学習して追記する。"""
        if "Samba" not in message and "規制" not in message:
            return None
        m = re.search(r"(\d+)\s*秒", message)
        seconds = int(m.group(1)) if m else 30
        host = self.host_of(board_url)
        self.waits[host] = max(self.waits.get(host, 0), seconds)
        return seconds

    def save(self, path: str | Path) -> None:
        parser = configparser.ConfigParser()
        parser["WriteWait"] = {k: str(v) for k, v in sorted(self.waits.items())}
        with Path(path).open("w", encoding="utf-8") as f:
            parser.write(f)

    @classmethod
    def load(cls, path: str | Path) -> "WriteWait":
        p = Path(path)
        if not p.exists():
            return cls()
        parser = configparser.ConfigParser()
        try:
            parser.read(p, encoding="utf-8")
        except configparser.Error:
            return cls()
        waits: dict[str, int] = {}
        if parser.has_section("WriteWait"):
            for host, value in parser.items("WriteWait"):
                try:
                    waits[host] = int(value)
                except ValueError:
                    continue
        return cls(waits)
