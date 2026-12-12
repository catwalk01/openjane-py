"""NG・あぼーん — レスのフィルタリング。

旧 OpenJane の NG 機能に対応。NG に当たったレスは「あぼーん」として
本文を伏せて表示する（透明あぼーん＝完全非表示も選択可）。
ルールは JSON に保存する。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .model import Res
from .render import body_to_text


@dataclass
class NGRule:
    kind: str  # name / mail / id / word / regex
    pattern: str

    def matches(self, res: Res) -> bool:
        if self.kind == "name":
            return self.pattern in res.name
        if self.kind == "mail":
            return self.pattern in res.mail
        if self.kind == "id":
            return self.pattern in res.date_id
        if self.kind == "word":
            return self.pattern in body_to_text(res.body)
        if self.kind == "regex":
            try:
                return re.search(self.pattern,
                                 body_to_text(res.body)) is not None
            except re.error:
                return False
        return False


@dataclass
class NGFilter:
    rules: list[NGRule] = field(default_factory=list)
    transparent: bool = False  # True: 透明あぼーん（非表示）

    def check(self, res: Res) -> NGRule | None:
        for rule in self.rules:
            if rule.matches(res):
                return rule
        return None

    def apply(self, res_list: list[Res]) -> list[Res]:
        """NG レスをあぼーん化したリストを返す（元は変更しない）。"""
        out: list[Res] = []
        for res in res_list:
            if self.check(res) is None:
                out.append(res)
            elif self.transparent:
                continue
            else:
                out.append(Res(number=res.number, name="あぼーん",
                               mail="あぼーん", date_id="あぼーん",
                               body="あぼーん", title=res.title))
        return out

    def add(self, kind: str, pattern: str) -> None:
        if pattern and NGRule(kind, pattern) not in self.rules:
            self.rules.append(NGRule(kind, pattern))

    def save(self, path: str | Path) -> None:
        data = {"transparent": self.transparent,
                "rules": [{"kind": r.kind, "pattern": r.pattern}
                          for r in self.rules]}
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "NGFilter":
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(rules=[NGRule(r["kind"], r["pattern"])
                          for r in data.get("rules", [])],
                   transparent=data.get("transparent", False))
