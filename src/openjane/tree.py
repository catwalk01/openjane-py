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
    if ">" not in body and "&gt;" not in body:
        return []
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
    # 返信チェーンは1000レスまで深くなりうる。再帰だと
    # RecursionError になるので明示スタックで辿る
    stack = [(root, 0) for root in reversed(roots)]
    while stack:
        res, depth = stack.pop()
        ordered.append((res, depth))
        for child in reversed(children.get(res.number, [])):
            stack.append((child, depth + 1))
    # 循環等で漏れた分は末尾に
    seen = {r.number for r, _ in ordered}
    for res in res_list:
        if res.number not in seen:
            ordered.append((res, 0))
    return ordered


def ancestors_of(res_list: list[Res], number: int) -> list[int]:
    """レス番号の祖先（親→根の順）。無ければ空。

    アンカージャンプ先が折りたたみに隠れているとき、祖先の
    折りたたみだけ解いて見えるようにするために使う。
    """
    parents = reply_parents(res_list)
    ancestors: list[int] = []
    seen = {number}
    parent = parents.get(number)
    while parent is not None and parent not in seen:
        ancestors.append(parent)
        seen.add(parent)
        parent = parents.get(parent)
    return ancestors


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
    返信数）, descendants（子孫総数）, max_descendant（子孫の最大
    レス番号。新着が折りたたみに隠れているかの判定用。子孫なしは
    自分の番号）, collapsed（折りたたみ中か）。
    collapsed に入ったレスの子孫は行に出さない。ただし表示対象に
    子がいないレス（NG・抽出で子が欠けた等）は折りたたみ扱いに
    しない（▶も「0件を折りたたみ中」も出さず、戻す手段が無い
    状態を作らない）。
    返信チェーン1000段でも落ちないよう再帰は使わず、子孫数は
    逆順集計で O(n) にする（行ごとに数え直すと O(n^2)）。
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

    # 子は必ず親より番号が大きい（reply_parents の条件）ので、
    # 番号の降順に集計すれば子孫数・最大子孫番号が1パスで出る
    descendants: dict[int, int] = {}
    max_descendant: dict[int, int] = {}
    for res in sorted(res_list, key=lambda r: r.number, reverse=True):
        kids = children.get(res.number, [])
        descendants[res.number] = sum(
            1 + descendants[c.number] for c in kids)
        max_descendant[res.number] = max(
            [res.number] + [max_descendant[c.number] for c in kids])

    rows: list[dict] = []
    # (レス, 親までの罫線prefix, 兄弟の最後か, 深さ)
    stack = [(root, "", i == len(roots) - 1, 0)
             for i, root in reversed(list(enumerate(roots)))]
    while stack:
        res, prefix, is_last, depth = stack.pop()
        if depth == 0:
            guide = ""
            child_prefix = ""
        else:
            guide = prefix + ("└─" if is_last else "├─")
            child_prefix = prefix + ("　" if is_last else "│")
        kids = children.get(res.number, [])
        is_collapsed = res.number in collapsed and bool(kids)
        # 折りたたみ行だけ子孫番号集合を持つ（既読境界が本当に
        # 中に隠れているかの判定用。番号の範囲だけでは別枝の
        # レスを誤認する）。表示される折りたたみ行同士の部分木は
        # 重ならないので合計 O(n)
        descendant_numbers: set[int] = set()
        if is_collapsed:
            pending = [c.number for c in kids]
            while pending:
                number = pending.pop()
                if number not in descendant_numbers:
                    descendant_numbers.add(number)
                    pending.extend(
                        c.number for c in children.get(number, []))
        rows.append({
            "res": res, "depth": depth, "guide": guide,
            "children": len(kids),
            "descendants": descendants[res.number],
            "max_descendant": max_descendant[res.number],
            "descendant_numbers": descendant_numbers,
            "collapsed": is_collapsed,
        })
        if is_collapsed:
            continue
        for i in range(len(kids) - 1, -1, -1):
            stack.append((kids[i], child_prefix,
                          i == len(kids) - 1, depth + 1))
    # 折りたたみで隠れた子孫を「漏れ」と誤認しない
    hidden: set[int] = set()
    stack_numbers = [c.number for n in collapsed
                     for c in children.get(n, [])]
    while stack_numbers:
        number = stack_numbers.pop()
        if number not in hidden:
            hidden.add(number)
            stack_numbers.extend(
                c.number for c in children.get(number, []))
    seen = {r["res"].number for r in rows}
    for res in res_list:
        if res.number not in seen and res.number not in hidden:
            rows.append({"res": res, "depth": 0, "guide": "",
                         "children": 0, "descendants": 0,
                         "max_descendant": res.number,
                         "descendant_numbers": set(),
                         "collapsed": False})
    return rows


# --- 折りたたみ状態の保持 -------------------------------------------------
# 状態は (板URL, dat名, 文脈) ごとに分ける。文脈は表示の絞り込み条件
# （通常／返信ツリー起点／抽出条件／人気レス閾値）で、通常表示で
# 折りたたんだ枝が抽出・返信ツリー表示で一致レスを隠したり、
# 別スレの折りたたみで消えたりしないようにする。

PLAIN_CONTEXT = ("plain",)


def extract_collapse_context(extract_mode: str, query: str,
                             popular, find_mode: str = "normal",
                             multiword: str = "and",
                             width_insensitive: bool = False,
                             media: bool = False,
                             link: bool = False) -> tuple:
    """検索抽出中の折りたたみ文脈キー。

    検索語だけでなく検索方法（通常/正規表現/migemo・AND/OR・
    全半角一致）も入れる。同じ検索語でも方法を変えると一致レス
    の集合が変わるので、前の一致集合で畳んだ枝が新しい一致レス
    を隠さないようにする。インクリメンタルは一致集合を変えない
    ので入れない。
    """
    return ("extract", extract_mode, query, popular, find_mode,
            multiword, bool(width_insensitive), bool(media),
            bool(link))


def collapsed_for(store: dict, board_url: str, dat_name: str,
                  context: tuple) -> set[int]:
    """そのスレ・その文脈の折りたたみ集合（無ければ空集合）。"""
    return store.get((board_url, dat_name, context), set())


def toggle_collapsed(store: dict, board_url: str, dat_name: str,
                     context: tuple, number: int) -> set[int]:
    """折りたたみを切り替えて、その文脈の集合を返す。"""
    numbers = store.setdefault((board_url, dat_name, context), set())
    if number in numbers:
        numbers.discard(number)
    else:
        numbers.add(number)
    if not numbers:
        del store[(board_url, dat_name, context)]
    return numbers


def prune_collapsed(store: dict, board_url: str, dat_name: str,
                    keep_context: tuple,
                    keep_contexts=None) -> None:
    """同じスレの通常表示以外の古い文脈を捨てる。

    抽出クエリを変えるたびに文脈が増えて際限なく溜まるのを防ぎ、
    次に抽出・返信ツリーへ入ったときは展開状態から始める
    （前回の折りたたみで今回の一致レスが隠れない）。
    通常表示（PLAIN_CONTEXT）の状態は残す。
    """
    keep = {keep_context, PLAIN_CONTEXT}
    if keep_contexts:
        # 別タブ抽出タブの文脈は元タブの描画で捨てない
        keep.update(keep_contexts)
    for key in list(store):
        if key[:2] == (board_url, dat_name) \
                and key[2] not in keep:
            del store[key]
