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
    kind: str  # name / mail / id / word / regex / thread / ex
    pattern: str
    hits: int = 0  # あぼーん回数（NGnames2.txt 相当）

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
        if self.kind == "thread":
            return self.pattern in res.title
        if self.kind == "ex":
            # NGEx: "name:xxx&word:yyy" の AND 条件
            for cond in self.pattern.split("&"):
                kind, _, pat = cond.partition(":")
                if not NGRule(kind.strip(), pat.strip()).matches(res):
                    return False
            return True
        return False


@dataclass
class NGFilter:
    rules: list[NGRule] = field(default_factory=list)
    transparent: bool = False  # True: 透明あぼーん（非表示）

    def matches(self, res: Res) -> bool:
        """NGに当たるかだけを見る（ヒット数は数えない）。

        ポップアップ等、表示のたびに何度も判定する場所では
        こちらを使う。check() を使うとヒット数が水増しされる。
        """
        return any(rule.matches(res) for rule in self.rules)

    def check(self, res: Res) -> NGRule | None:
        for rule in self.rules:
            if rule.matches(res):
                rule.hits += 1
                return rule
        return None

    def is_ng_thread(self, title: str) -> bool:
        """NGThread: スレッドタイトルであぼーん。"""
        return any(r.kind == "thread" and r.pattern in title
                   for r in self.rules)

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
                "rules": [{"kind": r.kind, "pattern": r.pattern,
                           "hits": r.hits}
                          for r in self.rules]}
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                              encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "NGFilter":
        p = Path(path)
        if not p.exists():
            return cls()
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(rules=[NGRule(r["kind"], r["pattern"], r.get("hits", 0))
                          for r in data.get("rules", [])],
                   transparent=data.get("transparent", False))

    # --- Jane Style の NG*.txt 形式（1行1件）との相互運用 ---
    _JANE_FILES = {"name": "NGnames.txt", "mail": "NGaddrs.txt",
                   "word": "NGwords.txt", "id": "NGid.txt",
                   "ex": "NGEx.txt", "thread": "NGThread.txt"}

    def export_jane_txt(self, folder: str | Path) -> None:
        folder = Path(folder)
        for kind, filename in self._JANE_FILES.items():
            patterns = [r.pattern for r in self.rules if r.kind == kind]
            if patterns:
                (folder / filename).write_text(
                    "\n".join(patterns) + "\n", encoding="utf-8")

    def import_jane_txt(self, folder: str | Path) -> int:
        folder = Path(folder)
        added = 0
        for kind, filename in self._JANE_FILES.items():
            p = folder / filename
            if not p.exists():
                continue
            for line in p.read_text(encoding="utf-8",
                                    errors="replace").splitlines():
                line = line.strip()
                if line:
                    before = len(self.rules)
                    self.add(kind, line)
                    added += len(self.rules) - before
        return added
