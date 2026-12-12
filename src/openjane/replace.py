"""文字列置換 — ReplaceStr.txt 相当。

書式（1行1件、タブ区切り）:
    置換前<TAB>置換後
    正規表現<TAB>置換後<TAB>rx     ← 3列目 rx で正規表現
レス表示時に本文へ適用する。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ReplaceRule:
    before: str
    after: str
    regex: bool = False


@dataclass
class Replacer:
    rules: list[ReplaceRule] = field(default_factory=list)

    def apply(self, text: str) -> str:
        for rule in self.rules:
            if rule.regex:
                try:
                    text = re.sub(rule.before, rule.after, text)
                except re.error:
                    continue
            else:
                text = text.replace(rule.before, rule.after)
        return text

    @classmethod
    def load(cls, path: str | Path) -> "Replacer":
        p = Path(path)
        if not p.exists():
            return cls()
        rules: list[ReplaceRule] = []
        for line in p.read_text(encoding="utf-8",
                                errors="replace").splitlines():
            if not line.strip() or line.startswith("//"):
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                rules.append(ReplaceRule(
                    before=parts[0], after=parts[1],
                    regex=len(parts) >= 3 and parts[2].strip() == "rx"))
        return cls(rules=rules)
