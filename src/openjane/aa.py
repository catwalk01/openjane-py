"""AA入力支援 — AAList.txt 相当。

書式: 空行区切りで1つのAA。先頭行が [タイトル] なら見出しになる。
    [やる夫]
    　　 ∧＿∧
    　　（　´∀｀）

    [モナー]
    ...
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class AAEntry:
    title: str
    body: str


def load_aa_list(path: str | Path) -> list[AAEntry]:
    p = Path(path)
    if not p.exists():
        return []
    text = p.read_text(encoding="utf-8", errors="replace")
    entries: list[AAEntry] = []
    for block in text.split("\n\n"):
        block = block.strip("\n")
        if not block.strip():
            continue
        lines = block.split("\n")
        if lines[0].startswith("[") and lines[0].endswith("]"):
            title = lines[0][1:-1]
            body = "\n".join(lines[1:])
        else:
            title = lines[0][:20]
            body = block
        entries.append(AAEntry(title=title, body=body))
    return entries
