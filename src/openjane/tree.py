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


def tree_rows(res_list: list[Res],
              collapsed: set[int] | None = None) -> list[dict]:
    """Jane式ツリー表示用の行情報（罫線ガイド・子数・折りたたみ）。

    各行: res, depth, guide（│/├/└ の罫線文字列）, children（直接の
    返信数）, descendants（子孫総数）, collapsed（折りたたみ中か）。
    collapsed に入ったレスの子孫は行に出さない。
    """
    collapsed = collapsed or set()
    parents = reply_parents(res_list)
    children: dict[int, list[Res]] = {}
    roots: list[Res] = []
    for res in res_list:
        parent = parents.get(res.number)
        if parent is None:
            roots.append(res)
        else:
            children.setdefault(parent, []).append(res)

    def descendants(number: int) -> int:
        return sum(1 + descendants(c.number)
                   for c in children.get(number, []))

    rows: list[dict] = []

    def walk(res: Res, prefix: str, is_last: bool, depth: int) -> None:
        if depth == 0:
            guide = ""
            child_prefix = ""
        else:
            guide = prefix + ("└─" if is_last else "├─")
            child_prefix = prefix + ("　" if is_last else "│")
        is_collapsed = res.number in collapsed
        rows.append({
            "res": res, "depth": depth, "guide": guide,
            "children": len(children.get(res.number, [])),
            "descendants": descendants(res.number),
            "collapsed": is_collapsed,
        })
        if is_collapsed:
            return
        kids = children.get(res.number, [])
        for i, child in enumerate(kids):
            walk(child, child_prefix, i == len(kids) - 1, depth + 1)

    for i, root in enumerate(roots):
        walk(root, "", i == len(roots) - 1, 0)
    # 折りたたみで隠れた子孫を「漏れ」と誤認しない
    hidden: set[int] = set()
    stack = [c.number for n in collapsed
             for c in children.get(n, [])]
    while stack:
        number = stack.pop()
        if number not in hidden:
            hidden.add(number)
            stack.extend(c.number for c in children.get(number, []))
    seen = {r["res"].number for r in rows}
    for res in res_list:
        if res.number not in seen and res.number not in hidden:
            rows.append({"res": res, "depth": 0, "guide": "",
                         "children": 0, "descendants": 0,
                         "collapsed": False})
    return rows
