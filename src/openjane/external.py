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
        if not name.strip():
            return None
        # アドレスバーと同じ判別に統一する。スレURLを貼られたら
        # その板を登録し（スレURLのまま登録すると subject.txt を
        # read.cgi の下へ取りに行って開けない）、index.html／
        # subject.txt 付き・スキーム無しも板URLへ正規化する。
        # 開けない入力は登録しない。判別で external になる深い
        # パスの板（a/b/c/board/ 等）は、ここではユーザーが板と
        # 明示して入れる画面なので従来通りそのまま登録する。
        from .urlinput import parse_url_input
        target = parse_url_input(url)
        if target.kind in ("board", "thread"):
            url = target.board_url
        elif target.kind == "external":
            url = normalize_url(url.strip())
        else:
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
        # 書き込み途中で落ちても既存登録を壊さない
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(p)

    @classmethod
    def load(cls, path: str | Path) -> "ExternalBoards":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return cls()
        if not isinstance(data, list):
            return cls()
        boards = []
        for d in data:
            if isinstance(d, dict) \
                    and isinstance(d.get("name"), str) \
                    and isinstance(d.get("url"), str) and d["url"]:
                boards.append(Board(
                    name=d["name"], url=normalize_url(d["url"]),
                    category="外部板"))
        return cls(boards=boards)
