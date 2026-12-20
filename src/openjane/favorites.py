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

    def existing(self, favs: list[Favorite]) -> list[Favorite]:
        """favs のうち実在する分を、重複も件数分だけ返す。

        favorites.json に同一項目が重複して入っている場合、
        両方の行を選択して削除したら両方消えるべきで、
        等値で潰すと1件残って「削除したのに復活した」ように
        見える。逆に実在しない分は対象にしない。
        """
        remaining = list(self.items)
        targets: list[Favorite] = []
        for fav in favs:
            if fav in remaining:
                remaining.remove(fav)
                targets.append(fav)
        return targets

    def remove_many(self, favs: list[Favorite]) -> list[Favorite]:
        """existing() の分だけ取り除き、実際に消えた分を返す。"""
        targets = self.existing(favs)
        for fav in targets:
            self.items.remove(fav)
        return targets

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
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            # 壊れた favorites.json で起動できなくならない。
            # 読める分だけ拾うのではなく空で始める（上書きは
            # 次の保存時まで起きない）
            return cls()
        if not isinstance(data, list):
            return cls()
        items = []
        for d in data:
            if not isinstance(d, dict):
                continue
            kind, name, board_url = (d.get("kind"), d.get("name"),
                                     d.get("board_url"))
            dat_name = d.get("dat_name", "")
            if kind not in ("board", "thread") \
                    or not isinstance(name, str) \
                    or not isinstance(board_url, str) \
                    or not isinstance(dat_name, str):
                continue
            items.append(Favorite(kind, name, board_url, dat_name))
        return cls(items=items)
