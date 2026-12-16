"""レスのアウトライン/ツリー表示 — アンカー >>N から返信関係を作る。

dat 本文中のアンカーは通常 ``&gt;&gt;1`` と実体参照で入っている
（リンク化された形では ``<a href="...">&gt;&gt;1</a>``）。
生の ``>>1`` だけを見ると実datでは1件も拾えないので、両方に対応する。
範囲アンカー ``>>1-3`` も展開する。
"""

from __future__ import annotations

import re

from .model import Res

# &gt;&gt;1 / >>1 / &gt;&gt;1-3 / >>1-3
_ANCHOR = re.compile(r"(?:&gt;|>){2}(\d+)(?:-(\d+))?")
_MAX_RANGE = 100  # >>1-1000 のような巨大範囲で全レスを膨らませない


def anchor_targets(body: str) -> list[int]:
    """本文中のアンカー先レス番号を出現順に返す（範囲は展開）。"""
    targets: list[int] = []
    for m in _ANCHOR.finditer(body):
        start = int(m.group(1))
        if m.group(2) is None:
            targets.append(start)
            continue
        end = int(m.group(2))
        if start <= end <= start + _MAX_RANGE:
            targets.extend(range(start, end + 1))
        else:
            targets.append(start)
    return targets


def reply_parents(res_list: list[Res]) -> dict[int, int]:
    """レス番号 → 返信先レス番号（最初の有効なアンカー）。"""
    numbers = {r.number for r in res_list}
    parents: dict[int, int] = {}
    for res in res_list:
        for target in anchor_targets(res.body):
            if target in numbers and target < res.number:
                parents[res.number] = target
                break
    return parents


def tree_order(res_list: list[Res]) -> list[tuple[Res, int]]:
    """ツリー順（親→子を深さ優先）に並べ替え、(レス, 深さ) を返す。"""
    parents = reply_parents(res_list)
    children: dict[int, list[Res]] = {}
    roots: list[Res] = []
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
    """レス番号 → アンカーしたレスの数。

    同じレスが同じ相手に何度アンカーしても1回と数える
    （「3レスからアンカーがついた」という閾値の意味に合わせる）。
    存在しない番号・自分自身・未来のレスへのアンカーは数えない。
    """
    numbers = {r.number for r in res_list}
    counts: dict[int, int] = {}
    for res in res_list:
        for target in set(anchor_targets(res.body)):
            if target in numbers and target < res.number:
                counts[target] = counts.get(target, 0) + 1
    return counts


def anchor_sources(res_list: list[Res]) -> dict[int, list[int]]:
    """レス番号 → そのレスへアンカーしたレス番号の一覧（昇順）。

    anchor_counts と同じ数え方（同じレスの重複アンカーは1回、
    存在しない番号・自分自身・未来へのアンカーは除く）。
    """
    numbers = {r.number for r in res_list}
    sources: dict[int, list[int]] = {}
    for res in res_list:
        for target in set(anchor_targets(res.body)):
            if target in numbers and target < res.number:
                sources.setdefault(target, []).append(res.number)
    return sources
