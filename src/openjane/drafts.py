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
    # 空のまま下書きで指定（名無し・メールなし）か、未指定で
    # 書き込み画面の固定・前回値へ委ねるかを区別する
    name_set: bool = False
    mail_set: bool = False
    message: str = ""
    board_url: str = ""
    board_name: str = ""
    dat_name: str = ""
    thread_title: str = ""
    updated: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        # 壊れた drafts.json（数値・null 等）で画面が落ちないよう寄せる
        from .write_identity import normalize_mail, normalize_name
        for field_name in ("kind", "subject", "message", "board_url",
                           "board_name", "dat_name", "thread_title"):
            value = getattr(self, field_name)
            setattr(self, field_name,
                    value if isinstance(value, str) else "")
        if self.kind not in ("thread", "reply"):
            self.kind = "reply"
        self.name = normalize_name(self.name)
        self.mail = normalize_mail(self.mail)
        # 旧形式（フラグなし）で値があれば指定済みとみなす
        self.name_set = self.name_set is True or bool(self.name)
        self.mail_set = self.mail_set is True or bool(self.mail)
        if not isinstance(self.updated, (int, float)) \
                or isinstance(self.updated, bool):
            self.updated = time.time()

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
            except ValueError:
                data = []
            # 壊れた1件や未知キーで全下書きを失わないよう、件ごとに読む
            fields = set(Draft.__dataclass_fields__)
            for entry in data if isinstance(data, list) else []:
                if not isinstance(entry, dict):
                    continue
                try:
                    self.drafts.append(Draft(
                        **{k: v for k, v in entry.items() if k in fields}))
                except TypeError:
                    continue

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 自動保存の途中で落ちても既存の下書きが壊れないよう置換で書く
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(
            json.dumps([asdict(d) for d in self.drafts],
                       ensure_ascii=False, indent=1),
            encoding="utf-8")
        tmp.replace(self.path)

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
