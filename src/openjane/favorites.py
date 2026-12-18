"""お気に入り — 板とスレッドのブックマーク。

旧 OpenJane の UFavorite.pas に対応。JSON に保存する。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Favorite:
    kind: str  # board / thread
    name: str
    board_url: str
    dat_name: str = ""  # thread のときのみ


@dataclass
class Favorites:
    items: list[Favorite] = field(default_factory=list)

    def add_board(self, name: str, board_url: str) -> None:
        fav = Favorite("board", name, board_url)
        if fav not in self.items:
            self.items.append(fav)

    def add_thread(self, title: str, board_url: str, dat_name: str) -> None:
        fav = Favorite("thread", title, board_url, dat_name)
        if fav not in self.items:
            self.items.append(fav)

    def remove(self, fav: Favorite) -> bool:
        if fav in self.items:
            self.items.remove(fav)
            return True
        return False

    def save(self, path: str | Path) -> None:
        data = [{"kind": f.kind, "name": f.name, "board_url": f.board_url,
                 "dat_name": f.dat_name} for f in self.items]
        # 書き込み途中で落ちても favorites.json を壊さない
        # （削除したお気に入りが再起動で復活する経路を断つ）
        p = Path(path)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, p)

    @classmethod
    def load(cls, path: str | Path) -> "Favorites":
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(items=[Favorite(d["kind"], d["name"], d["board_url"],
                                   d.get("dat_name", "")) for d in data])
