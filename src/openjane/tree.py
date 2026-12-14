"""レスのアウトライン/ツリー表示 — アンカー >>N から返信関係を作る。"""

from __future__ import annotations

import re

from .model import Res

_ANCHOR = re.compile(r">>(\d+)")


def reply_parents(res_list: list[Res]) -> dict[int, int]:
    """レス番号 → 返信先レス番号（最初の有効なアンカー）。"""
    numbers = {r.number for r in res_list}
    parents: dict[int, int] = {}
    for res in res_list:
        for m in _ANCHOR.finditer(res.body):
            target = int(m.group(1))
            if target in numbers and target < res.number:
                parents[res.number] = target
                break
    return parents


def tree_order(res_list: list[Res]) -> list[tuple[Res, int]]:
    """ツリー順（親→子を深さ優先）に並べ替え、(レス, 深さ) を返す。"""
    parents = reply_parents(res_list)
    children: dict[int, list[Res]] = {}
    roots: list[Res] = []
    by_number = {r.number: r for r in res_list}
    for res in res_list:
        parent = parents.get(res.number)
        if parent is None:
            roots.append(res)
        else:
            children.setdefault(parent, []).append(res)
    ordered: list[tuple[Res, int]] = []

    def walk(res: Res, depth: int) -> None:
        ordered.append((res, depth))
        for child in children.get(res.number, []):
            walk(child, depth + 1)

    for root in roots:
        walk(root, 0)
    # 循環等で漏れた分は末尾に
    seen = {r.number for r, _ in ordered}
    for res in res_list:
        if res.number not in seen:
            ordered.append((res, 0))
    return ordered


def anchor_counts(res_list: list[Res]) -> dict[int, int]:
    """レス番号 → アンカーされた回数。"""
    counts: dict[int, int] = {}
    for res in res_list:
        for m in _ANCHOR.finditer(res.body):
            target = int(m.group(1))
            if target != res.number:
                counts[target] = counts.get(target, 0) + 1
    return counts
