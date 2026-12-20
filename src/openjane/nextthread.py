"""次スレ／前スレ候補検索の純粋ロジック。

同じ板の subject.txt から、スレタイの類似度で次スレ（前スレ）
候補を選ぶ。Jane Style / Xeno の「次スレ候補検索」相当。

スレタイは連番表記が揺れる（その2／part3／★4／第5スレ／
【6】／末尾の数字 等）ので、正規化で連番を取り出して
本体同士を比べ、連番の前後関係を加点・減点に使う。
★等の装飾、空白、括弧、全半角・大小の違いは吸収する。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

# 漢数字（その二・第参話 等）。十の位まで簡易対応
_KANJI_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
                 "六": 6, "七": 7, "八": 8, "九": 9}
_NUM = r"(?:\d+|[一二三四五六七八九十]+)"

# 連番表記。先に当たったものを連番として取り除く。
# 末尾の裸の数字は、年号や「1000」等の意味ある数字と
# 区別できないので、1〜3桁で末尾にある場合だけ連番扱い
# （取り除くのは類似度計算用で、表示タイトルは変えない）。
_PART_PATTERNS = [
    re.compile(rf"part\s*({_NUM})", re.IGNORECASE),
    re.compile(rf"その\s*({_NUM})"),
    re.compile(rf"第\s*({_NUM})\s*(?:スレ|部|話|回|章|弾)?"),
    re.compile(rf"({_NUM})\s*(?:スレ目|スレ|部|話|回|章|弾)"),
    re.compile(rf"[★☆#＃]\s*({_NUM})"),
    re.compile(rf"[\[【(（]\s*({_NUM})\s*[\]】)）]"),
    re.compile(rf"[-ー~〜]\s*({_NUM})\s*$"),
    # 数字境界が無いと「2025」の末尾3桁を連番25と誤認する
    re.compile(r"(?<!\d)(\d{1,3})\s*$"),
]

# 装飾・区切りとして落とす文字（括弧の中身は残す）
_DROP_RE = re.compile(
    r"[\s　★☆※◆◇■□▲△▼▽●○◎◯・･:：;；,，.。!！?？~〜\-ー_=+"
    r"/\\|｜()（）\[\]【】{}｛｝<>＜＞「」『』\"'’‘“”`]+")

# 本体に残ると連番の名残になる語
_PART_WORDS_RE = re.compile(r"(?:part|その|第|スレ目)$", re.IGNORECASE)


def _to_int(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    # 漢数字: 十 / 十一 / 二十 / 二十三 まで
    if "十" in text:
        tens, _, ones = text.partition("十")
        value = (_KANJI_DIGITS.get(tens, 1) if tens else 1) * 10
        if ones:
            if ones not in _KANJI_DIGITS:
                return None
            value += _KANJI_DIGITS[ones]
        return value
    if len(text) == 1 and text in _KANJI_DIGITS:
        return _KANJI_DIGITS[text]
    return None


@dataclass(frozen=True)
class NormalizedTitle:
    base: str          # 連番・装飾を除いた本体
    part: int | None   # 連番（無ければ None＝1本目扱い）


def normalize_title(title: str) -> NormalizedTitle:
    """スレタイを (本体, 連番) に正規化する。"""
    text = unicodedata.normalize("NFKC", title or "").strip()
    part: int | None = None
    for pattern in _PART_PATTERNS:
        match = pattern.search(text)
        if match:
            value = _to_int(match.group(1))
            if value is not None and 1 <= value <= 9999:
                part = value
                text = text[:match.start()] + " " + text[match.end():]
                break
    # 「その12 ★3」のような二重表記の残りも本体から落とす
    # （連番として採用するのは最初に当たったものだけ）
    for _ in range(3):
        for pattern in _PART_PATTERNS[:6]:
            match = pattern.search(text)
            if match and _to_int(match.group(1)) is not None:
                text = (text[:match.start()] + " "
                        + text[match.end():])
                break
        else:
            break
    base = _DROP_RE.sub("", text.lower())
    base = _PART_WORDS_RE.sub("", base)
    return NormalizedTitle(base=base, part=part)


def _bigrams(text: str) -> set[str]:
    return {text[i:i + 2] for i in range(len(text) - 1)}


def title_similarity(a: str, b: str) -> float:
    """正規化済み本体同士の類似度 0.0〜1.0。"""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a, b).ratio()
    grams_a, grams_b = _bigrams(a), _bigrams(b)
    if grams_a and grams_b:
        dice = 2 * len(grams_a & grams_b) / (len(grams_a) + len(grams_b))
    else:
        dice = 0.0
    score = max(ratio, dice)
    # 一方が他方を含む（副題が付いた次スレ等）は強く評価する。
    # ただし短すぎる本体の偶然の包含は拾わない
    shorter, longer = sorted((a, b), key=len)
    if len(shorter) >= 4 and shorter in longer:
        score = max(score, 0.85 + 0.15 * len(shorter) / len(longer))
    return score


@dataclass(frozen=True)
class Candidate:
    dat_name: str
    title: str
    res_count: int
    score: float        # 0.0〜1.0（連番の前後関係込み）
    part: int | None


def _part_adjustment(source_part: int | None,
                     cand_part: int | None,
                     direction: str) -> float | None:
    """連番の前後関係による加点。方向に反する場合は None（除外）。

    連番なしは1本目として扱う。次スレなら連番が大きい候補、
    前スレなら小さい候補だけを残し、ちょうど隣（+1／-1）を
    最も強く評価する。どちらにも連番が無い場合は中立
    （同名スレの立て直し。dat の前後で方向を決める）。
    """
    src = source_part if source_part is not None else 1
    cand = cand_part if cand_part is not None else 1
    if source_part is None and cand_part is None:
        return 0.0
    diff = cand - src
    if direction == "next":
        if diff <= 0:
            return None
        return 0.08 if diff == 1 else 0.03
    if diff >= 0:
        return None
    return 0.08 if diff == -1 else 0.03


def find_candidates(source_title: str, source_dat: str, entries,
                    direction: str = "next",
                    limit: int = 20) -> list[Candidate]:
    """subject の entries から次／前スレ候補を類似度順に返す。

    direction は "next"（次スレ）か "prev"（前スレ）。
    dat（作成時刻キー）の前後でも方向を絞るので、DAT落ちで
    subject に自分が無くても検索できる。自分自身は除く。
    """
    if direction not in ("next", "prev"):
        raise ValueError(f"unknown direction: {direction}")
    source = normalize_title(source_title)
    if not source.base:
        return []
    try:
        source_key = int(source_dat)
    except (TypeError, ValueError):
        source_key = None
    # 短い本体は偶然一致しやすいので閾値を上げる
    threshold = 0.55 if len(source.base) >= 6 else 0.75
    scored: list[tuple[float, Candidate]] = []
    for entry in entries:
        if entry.dat_name == source_dat:
            continue
        if source_key is not None:
            try:
                key = int(entry.dat_name)
            except (TypeError, ValueError):
                continue
            if direction == "next" and key < source_key:
                continue
            if direction == "prev" and key > source_key:
                continue
        cand = normalize_title(entry.title)
        if not cand.base:
            continue
        adjust = _part_adjustment(source.part, cand.part, direction)
        if adjust is None:
            continue
        similarity = title_similarity(source.base, cand.base)
        if similarity < threshold:
            continue
        # 表示用スコアは1.0で頭打ちにするが、並び順は
        # 連番の隣（+1／-1）加点込みの生スコアで決める
        # （その13とその14が両方100%表示でも13が先に来る）
        raw = similarity + adjust
        scored.append((raw, Candidate(
            dat_name=entry.dat_name, title=entry.title,
            res_count=entry.res_count, score=min(1.0, raw),
            part=cand.part)))
    # 同点なら、次スレは早い方（直後の立て直し）、
    # 前スレは遅い方（直前のもの）を先にする
    def sort_key(item):
        raw, c = item
        try:
            key = int(c.dat_name)
        except ValueError:
            key = 0
        return (-raw, key if direction == "next" else -key)

    scored.sort(key=sort_key)
    return [c for _raw, c in scored[:limit]]


def blocked_reason(thread) -> str:
    """次／前スレ検索できない理由（できるなら空文字）。

    DAT落ち（dat_dropped）や取得失敗でも、板URL・キー・
    タイトルがあれば subject から探せるので止めない。
    ログ検索結果（local://）は元の板が分からないため不可。
    """
    if thread is None:
        return "開いているスレッドはありません"
    board_url = getattr(thread, "board_url", "") or ""
    if not board_url or board_url.startswith("local://"):
        return ("このスレの板が分からないため検索できません"
                "（ログ検索結果など。元の板から開き直してください）")
    if not getattr(thread, "dat_name", ""):
        return "スレのキーが無いため検索できません"
    return ""
