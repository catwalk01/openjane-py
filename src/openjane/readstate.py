"""既読管理 — スレッドごとの既読レス数。

旧 OpenJane の idx ファイル（既読位置）に対応。JSON に保存する。
新着レスは既読数+1 以降として NewRes スキンで描画される。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ReadState:
    # key: "board_url|dat_name" → {"read": 既読数, "opened": 最終閲覧時刻}
    entries: dict[str, dict] = field(default_factory=dict)
    # 既読が変わるたびに増える版数。タブ色の板新着判定のように
    # 「材料が変わっていなければ再計算しない」側が使う
    version: int = field(default=0, repr=False, compare=False)

    @staticmethod
    def _key(board_url: str, dat_name: str) -> str:
        return f"{board_url}|{dat_name}"

    def read_count(self, board_url: str, dat_name: str) -> int:
        entry = self.entries.get(self._key(board_url, dat_name))
        return entry["read"] if entry else 0

    def unread(self, board_url: str, dat_name: str, total: int) -> int:
        return max(0, total - self.read_count(board_url, dat_name))

    def mark_read(self, board_url: str, dat_name: str, count: int) -> None:
        key = self._key(board_url, dat_name)
        prev = self.entries.get(key, {"read": 0})
        self.entries[key] = {"read": max(prev["read"], count),
                             "opened": int(time.time())}
        self.version += 1

    def clear_read(self, board_url: str, dat_name: str) -> None:
        """既読を消す（「未読として閉じる」用）。

        mark_read は巻き戻らない仕様なので、消去は専用経路で
        行う。版数も進めて、省略判定側が古い材料で止まらない
        ようにする。
        """
        self.entries.pop(self._key(board_url, dat_name), None)
        self.version += 1

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(self.entries, ensure_ascii=False, indent=2),
            encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "ReadState":
        p = Path(path)
        if not p.exists():
            return cls()
        return cls(entries=json.loads(p.read_text(encoding="utf-8")))
