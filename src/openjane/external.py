"""外部板の登録 — bbsmenu に載っていない板を手動で追加する。

旧 OpenJane の外部板登録に対応。JSON に保存し、板ツリーの
「外部板」カテゴリに表示する。したらば・まちBBS等の
2ch互換掲示板もここに登録できる。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .model import Board


def normalize_url(url: str) -> str:
    url = url.strip()
    if url and not url.endswith("/"):
        url += "/"
    return url


@dataclass
class ExternalBoards:
    boards: list[Board] = field(default_factory=list)

    def add(self, name: str, url: str) -> Board | None:
        url = normalize_url(url)
        if not name.strip() or not url.startswith(("http://", "https://")):
            return None
        for board in self.boards:
            if board.url == url:
                board.name = name.strip()
                return board
        board = Board(name=name.strip(), url=url, category="外部板")
        self.boards.append(board)
        return board

    def remove(self, url: str) -> None:
        url = normalize_url(url)
        self.boards = [b for b in self.boards if b.url != url]

    def save(self, path: str | Path) -> None:
        data = [{"name": b.name, "url": b.url} for b in self.boards]
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "ExternalBoards":
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(boards=[Board(name=d["name"], url=normalize_url(d["url"]),
                                 category="外部板") for d in data])
