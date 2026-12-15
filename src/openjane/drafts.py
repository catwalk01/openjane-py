"""下書き — スレ立て/レスの下書きリスト（自動保存）。"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Draft:
    kind: str = "reply"          # "thread"（スレ立て）/ "reply"（レス）
    subject: str = ""
    name: str = ""
    mail: str = ""
    message: str = ""
    board_url: str = ""
    board_name: str = ""
    dat_name: str = ""
    thread_title: str = ""
    updated: float = field(default_factory=time.time)

    @property
    def label(self) -> str:
        head = self.subject or self.thread_title or "(無題)"
        body = self.message.replace("\n", " ")[:30]
        return f"[{self.board_name}] {head} {body}".strip()


class DraftStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.drafts: list[Draft] = []
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.drafts = [Draft(**d) for d in data]
            except (ValueError, TypeError):
                self.drafts = []

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps([asdict(d) for d in self.drafts],
                       ensure_ascii=False, indent=1),
            encoding="utf-8")

    def add(self, draft: Draft) -> Draft:
        self.drafts.insert(0, draft)
        self.save()
        return draft

    def update(self, draft: Draft) -> None:
        draft.updated = time.time()
        self.save()

    def remove(self, draft: Draft) -> None:
        if draft in self.drafts:
            self.drafts.remove(draft)
            self.save()

    def of_kind(self, kind: str) -> list[Draft]:
        return [d for d in self.drafts if d.kind == kind]
