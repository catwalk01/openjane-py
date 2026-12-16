"""セッション・履歴 — session.dat / name.dat / mail.dat / kakikomi.txt /
SearchHistory.txt / RecentlyClosed・Read・Wrote.dat 相当。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import save_with_backup


@dataclass
class Session:
    """終了時に開いていた板とスレッドタブ。"""

    board_url: str = ""
    board_name: str = ""
    tabs: list[dict] = field(default_factory=list)  # {board_url, dat_name, title}
    active_tab: int = 0

    def save(self, path: str | Path) -> None:
        save_with_backup(path, json.dumps(
            {"board_url": self.board_url, "board_name": self.board_name,
             "tabs": self.tabs, "active_tab": self.active_tab},
            ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: str | Path) -> "Session":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return cls()
        return cls(board_url=data.get("board_url", ""),
                   board_name=data.get("board_name", ""),
                   tabs=data.get("tabs", []),
                   active_tab=data.get("active_tab", 0))


class TextList:
    """1行1件のテキストリスト（name.dat / mail.dat / SearchHistory.txt）。"""

    def __init__(self, items: list[str] | None = None, limit: int = 50):
        self.items = items or []
        self.limit = limit

    def add(self, value: str) -> None:
        value = value.strip()
        if not value:
            return
        if value in self.items:
            self.items.remove(value)
        self.items.insert(0, value)
        del self.items[self.limit:]

    def save(self, path: str | Path) -> None:
        Path(path).write_text("\n".join(self.items) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path, limit: int = 50) -> "TextList":
        p = Path(path)
        if not p.exists():
            return cls(limit=limit)
        # Jane由来の name.dat/mail.dat は Shift_JIS のことがある
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = p.read_text(encoding="cp932", errors="replace")
        items: list[str] = []
        for line in text.splitlines():
            line = line.strip()
            if line and line not in items:
                items.append(line)
        return cls(items=items[:limit], limit=limit)


@dataclass
class RecentEntry:
    board_url: str
    dat_name: str
    title: str
    when: int = 0


class RecentList:
    """最近閉じた／読んだ／書いたスレッド（Recently*.dat 相当）。"""

    def __init__(self, entries: list[RecentEntry] | None = None,
                 limit: int = 100):
        self.entries = entries or []
        self.limit = limit

    def add(self, board_url: str, dat_name: str, title: str) -> None:
        self.entries = [e for e in self.entries
                        if not (e.board_url == board_url
                                and e.dat_name == dat_name)]
        self.entries.insert(0, RecentEntry(board_url, dat_name, title,
                                           int(time.time())))
        del self.entries[self.limit:]

    def save(self, path: str | Path) -> None:
        data = [{"board_url": e.board_url, "dat_name": e.dat_name,
                 "title": e.title, "when": e.when} for e in self.entries]
        save_with_backup(path, json.dumps(data, ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: str | Path, limit: int = 100) -> "RecentList":
        p = Path(path)
        if not p.exists():
            return cls(limit=limit)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return cls(limit=limit)
        return cls(entries=[RecentEntry(d["board_url"], d["dat_name"],
                                        d["title"], d.get("when", 0))
                            for d in data], limit=limit)


def append_kakikomi(path: str | Path, board_url: str, dat_name: str,
                    title: str, name: str, mail: str, message: str) -> None:
    """書き込み履歴を kakikomi.txt に追記する。"""
    stamp = time.strftime("%Y/%m/%d %H:%M:%S")
    entry = (f"[{stamp}] {title} ({board_url}{dat_name})\n"
             f"名前: {name} メール: {mail}\n{message}\n"
             f"{'-' * 40}\n")
    with Path(path).open("a", encoding="utf-8") as f:
        f.write(entry)
