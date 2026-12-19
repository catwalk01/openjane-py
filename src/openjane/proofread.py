"""簡易校正（textlint 相当のルールを外部依存なしで実装）。

本家 textlint は Node.js 依存で辞書・ルールも網羅的だが、
ここでは書き込み欄／下書き／メモ欄の本文に対して、よくある
指摘だけを Python の正規表現と小さな辞書で拾う。
掲示板の文体（句読点を使わず改行で区切る、口語・「w」等）を
前提にし、句点がないこと自体や口語として普通の言い回しは
指摘しない。指摘は
警告のみで、投稿をブロックしない。自動修正できるものは
fix（置換文字列）を持ち、ワンクリックで直せる。

位置は Python 文字列基準の [start, end)。Qt 側で
UTF-16 へ変換してハイライト・選択する。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class ProofIssue:
    rule: str
    start: int
    end: int
    message: str
    fix: str | None = None  # 置換文字列（None は自動修正なし）

    @property
    def fixable(self) -> bool:
        return self.fix is not None


# ルール一覧（id, 設定画面に出す名前）
RULES: tuple[tuple[str, str], ...] = (
    ("typo", "誤字・表記ゆれ候補"),
    ("double_particle", "二重助詞"),
    ("ra_nuki", "ら抜き・さ入れ言葉"),
    ("brackets", "句読点・括弧の対応"),
    ("long_sentence", "長すぎる文"),
    ("mixed_width", "半角／全角の混在"),
    ("spaces", "連続空白・改行、行末空白"),
)
RULE_IDS = tuple(rule for rule, _label in RULES)
RULE_LABELS = dict(RULES)

# 長すぎる文の既定閾値（これを超えた文を指摘。文字数）。
# 掲示板の文体では100文字は厳しすぎる（143文字程度の文でも
# 警告されていた）ため200文字とし、設定で変更できる。
LONG_SENTENCE_LIMIT = 200
LONG_SENTENCE_LIMIT_MIN = 50
LONG_SENTENCE_LIMIT_MAX = 1000


def sanitize_long_sentence_limit(value) -> int:
    """長文警告の閾値を 50〜1000 文字へ寄せる。

    壊れた値（文字列・bool・NaN 等）は既定の200へ戻す。
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return LONG_SENTENCE_LIMIT
    if value != value or value in (float("inf"), float("-inf")):
        return LONG_SENTENCE_LIMIT
    return max(LONG_SENTENCE_LIMIT_MIN,
               min(LONG_SENTENCE_LIMIT_MAX, int(value)))


def sanitize_proofread_rules(value) -> dict:
    """ルール個別オン/オフを {rule_id: bool} へ寄せる。

    既定は全部オン。明示的に False のルールだけオフにする
    （手編集 config の文字列等で勝手に切れない）。
    """
    if not isinstance(value, dict):
        return {rule: True for rule in RULE_IDS}
    return {rule: value.get(rule) is not False for rule in RULE_IDS}


def enabled_rule_ids(rules) -> set:
    sanitized = sanitize_proofread_rules(rules)
    return {rule for rule, on in sanitized.items() if on}


# --- 誤字・表記ゆれ候補 ---
# (誤り, 修正候補, 説明[, 自動修正])。漢字表記をひらがなへ寄せる
# ような文体上の好み（凄い・出来る・下さい等）は掲示板では普通
# なので拾わない。文脈で正しい場合もあるため警告のみ。
_TYPO_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("ふいんき", "ふんいき", "「雰囲気」の読みは「ふんいき」です"),
    ("こんにちわ", "こんにちは", "助詞の「は」です"),
    ("こんばんわ", "こんばんは", "助詞の「は」です"),
    ("シュミレーション", "シミュレーション", "表記の誤りかもしれません"),
    ("コミニュケーション", "コミュニケーション", "表記の誤りかもしれません"),
    ("バッテリィ", "バッテリー", "表記の誤りかもしれません"),
    ("アボガド", "アボカド", "表記の誤りかもしれません"),
    ("ずらい", "づらい", "「〜づらい」の誤りかもしれません"),
    ("あいずち", "あいづち", "「相づち」の誤りかもしれません"),
    ("永遠と", "延々と", "「延々と」の誤りかもしれません"),
    ("的を得る", "的を射る", "慣用句は「的を射る」です"),
    ("役不足", "力不足", "「役不足」は役目が軽い意。"
     "力不足の意なら「力不足」です（正しい用法なら無視）", None),
)


def _check_typo(text: str) -> list[ProofIssue]:
    issues = []
    for pair in _TYPO_PAIRS:
        wrong, right, note = pair[:3]
        fix = pair[3] if len(pair) > 3 else right
        start = 0
        while True:
            index = text.find(wrong, start)
            if index < 0:
                break
            issues.append(ProofIssue(
                "typo", index, index + len(wrong),
                f"「{wrong}」→「{right}」: {note}", fix=fix))
            start = index + len(wrong)
    return issues


# --- 二重助詞 ---
# 「はは」（母）のように語として正しい場合があるため、
# 前に漢字・かな・カタカナがあり、文頭・句読点直後でない
# ものだけ拾う。それでも誤検出はあり得る（警告のみ）。
_DOUBLE_PARTICLES = ("はは", "がが", "をを", "にに", "へへ", "もも")


def _check_double_particle(text: str) -> list[ProofIssue]:
    issues = []
    for pair in _DOUBLE_PARTICLES:
        start = 0
        while True:
            index = text.find(pair, start)
            if index < 0:
                break
            before = text[index - 1] if index > 0 else ""
            after = text[index + 2] if index + 2 < len(text) else ""
            # 「はは」（母）「もも」（桃）等の名詞や笑い声
            # （あははは・すももももも…）は二重助詞ではない。
            # 名詞なら後ろに助詞・句読点・改行が来るか文末。
            if pair in ("はは", "もも") and (
                    before == pair[0] or after == pair[0]
                    or not after or after in "がはをにのもとへ、。！？!?\n」』）)"):
                start = index + 2
                continue
            if before and (before.isalnum()
                           or "ぁ" <= before <= "ヶ"
                           or "一" <= before <= "鿿"):
                issues.append(ProofIssue(
                    "double_particle", index, index + 2,
                    f"助詞「{pair[0]}」が重なっています",
                    fix=pair[0]))
            start = index + 2
    return issues


# --- ら抜き・さ入れ ---
# 一段動詞の語幹＋れる（ら抜き）。語幹を列挙する簡易版。
_RA_NUKI_STEMS = (
    "食べ", "見", "寝", "起き", "出", "受け", "開け", "閉め",
    "覚え", "忘れ", "教え", "考え", "答え", "変え", "増え",
    "集め", "始め", "終え", "続け", "比べ", "調べ",
    "着", "借り", "降り", "足り", "信じ", "感じ", "来",
)
_RA_NUKI_RE = re.compile(
    "(" + "|".join(map(re.escape, _RA_NUKI_STEMS)) + ")"
    r"(れる|れた|れない|れます|れました|れて|れよう|れれば)")
# さ入れ: 五段動詞の未然形（あ段）＋させ → せ
_SA_IRE_RE = re.compile(r"([かがさたなばまらわ])させ")


# ら抜き・さ入れは口語では普通の言い回しなので、掲示板の
# 口語文では指摘しない。です・ます等の丁寧／文語調の文でだけ
# 指摘する（改行・句点で区切った文単位で判定）。
_FORMAL_RE = re.compile(
    r"です|ます|でした|ました|である|ください|下さい|ございます")


def _formal_segment(text: str, index: int) -> bool:
    start = max(text.rfind(c, 0, index) for c in "。！？!?\n") + 1
    ends = [text.find(c, index) for c in "。！？!?\n"]
    ends = [e for e in ends if e >= 0]
    end = min(ends) if ends else len(text)
    return bool(_FORMAL_RE.search(text[start:end]))


def _check_ra_nuki(text: str) -> list[ProofIssue]:
    issues = []
    for match in _RA_NUKI_RE.finditer(text):
        if not _formal_segment(text, match.start()):
            continue
        stem, suffix = match.group(1), match.group(2)
        fixed = stem + "ら" + suffix
        issues.append(ProofIssue(
            "ra_nuki", match.start(), match.end(),
            f"ら抜き言葉かもしれません（「{fixed}」）",
            fix=fixed))
    for match in _SA_IRE_RE.finditer(text):
        if not _formal_segment(text, match.start()):
            continue
        fixed = match.group(1) + "せ"
        issues.append(ProofIssue(
            "ra_nuki", match.start(), match.end(),
            f"さ入れ言葉かもしれません（「{fixed}」）",
            fix=fixed))
    return issues


# --- 句読点・括弧 ---
# 丸括弧・角括弧は顔文字・AA・（笑 等で閉じない書き方が普通
# なので対象外。引用括弧の閉じ忘れだけ拾う。開きのない閉じ
# （「〜」って のように開きを省く書き方）も指摘しない。
_BRACKET_PAIRS = {"「": "」", "『": "』", "【": "】"}
_BRACKET_CLOSERS = {v: k for k, v in _BRACKET_PAIRS.items()}
# 。。。・、、、 のような3つ以上は間・省略の表現として許容し、
# ちょうど2つの重なりだけ拾う。
_PUNCT_REPEAT_RE = re.compile(r"(?<![。、])([。、])\1(?!\1)")
_PUNCT_MIX_RE = re.compile(r"([。、])([、。])")


def _check_brackets(text: str) -> list[ProofIssue]:
    issues = []
    stack: list[tuple[str, int]] = []
    for index, char in enumerate(text):
        if char in _BRACKET_PAIRS:
            stack.append((char, index))
        elif char in _BRACKET_CLOSERS:
            # 対応する開きがあればそこまで閉じる（入れ子の
            # 順序違いは掲示板ではよくあるので指摘しない）。
            # 開きがなければ開き省略として無視する。
            for depth in range(len(stack) - 1, -1, -1):
                if stack[depth][0] == _BRACKET_CLOSERS[char]:
                    del stack[depth:]
                    break
    for char, index in stack:
        issues.append(ProofIssue(
            "brackets", index, index + 1,
            f"「{char}」に対応する「{_BRACKET_PAIRS[char]}」"
            "がありません"))
    for match in _PUNCT_REPEAT_RE.finditer(text):
        issues.append(ProofIssue(
            "brackets", match.start(), match.end(),
            f"「{match.group(1)}」が重なっています",
            fix=match.group(1)))
    for match in _PUNCT_MIX_RE.finditer(text):
        if match.group(1) != match.group(2):
            issues.append(ProofIssue(
                "brackets", match.start(), match.end(),
                "句読点が連続しています", fix=match.group(1)))
    return issues


# --- 長すぎる文 ---
# 文の区切りは句点等に加えて改行も含める（掲示板では改行で
# 文を区切る書き方が普通で、行をまたいで数えると長く見える）。
# 「、」は文の区切りではないので分割しないが、読点の多さ自体は
# 指摘しない（句読点なし文体でも読点だけ使う書き方は普通）。
# 句点がないこと自体も指摘しない。文字数は空白を除いて数える
# （マスクしたアンカー・URL の空白で水増しされない）。
_SENTENCE_END_RE = re.compile(r"[。！？!?…\n]")


def _check_long_sentence(text: str,
                         limit: int = LONG_SENTENCE_LIMIT
                         ) -> list[ProofIssue]:
    limit = sanitize_long_sentence_limit(limit)
    issues = []
    start = 0
    bounds = [match.end() for match in _SENTENCE_END_RE.finditer(text)]
    bounds.append(len(text))
    for end in bounds:
        sentence = text[start:end]
        # 文末の句点等は文字数に入れない
        length = len(re.sub(r"\s", "", sentence).rstrip("。！？!?…"))
        if length > limit:
            issues.append(ProofIssue(
                "long_sentence", start, end,
                f"文が長すぎます（{length}文字、"
                f"目安{limit}文字以下）。"
                "改行や句点で区切ることを検討してください"))
        start = end
    return issues


# --- 半角／全角の混在 ---
_HALFWIDTH_KANA_RE = re.compile(r"[｡-ﾟ]+")
_FULLWIDTH_ALNUM_RE = re.compile(r"[Ａ-Ｚａ-ｚ０-９]+")


def _check_mixed_width(text: str) -> list[ProofIssue]:
    issues = []
    for match in _HALFWIDTH_KANA_RE.finditer(text):
        fixed = unicodedata.normalize("NFKC", match.group(0))
        issues.append(ProofIssue(
            "mixed_width", match.start(), match.end(),
            "半角カタカナが混ざっています", fix=fixed))
    for match in _FULLWIDTH_ALNUM_RE.finditer(text):
        if set(match.group(0)) <= {"ｗ", "Ｗ"}:
            continue  # ｗｗｗ は笑い表現として普通
        fixed = unicodedata.normalize("NFKC", match.group(0))
        issues.append(ProofIssue(
            "mixed_width", match.start(), match.end(),
            "全角英数字が混ざっています", fix=fixed))
    return issues


# --- 空白・改行 ---
# 空白2つや空行2つは間を空ける表現として許容する
_SPACE_RUN_RE = re.compile(r"[ 　\t]{3,}")
_TRAILING_SPACE_RE = re.compile(r"[ 　\t]+(?=\n|$)")
_BLANK_LINES_RE = re.compile(r"\n{4,}")
_SPACE_BEFORE_PUNCT_RE = re.compile(r"[ 　]+(?=[。、！？])")


def _check_spaces(text: str) -> list[ProofIssue]:
    issues = []
    for match in _SPACE_RUN_RE.finditer(text):
        # 行頭の字下げ（AA等）は対象外
        line_start = text.rfind("\n", 0, match.start()) + 1
        if line_start == match.start():
            continue
        issues.append(ProofIssue(
            "spaces", match.start(), match.end(),
            "空白が連続しています", fix=" "))
    for match in _TRAILING_SPACE_RE.finditer(text):
        if match.start() == 0 or text[match.start() - 1] == "\n":
            continue  # 空行の空白は連続空白側で拾う
        issues.append(ProofIssue(
            "spaces", match.start(), match.end(),
            "行末に空白があります", fix=""))
    for match in _BLANK_LINES_RE.finditer(text):
        issues.append(ProofIssue(
            "spaces", match.start(), match.end(),
            "空行が多すぎます", fix="\n\n\n"))
    for match in _SPACE_BEFORE_PUNCT_RE.finditer(text):
        issues.append(ProofIssue(
            "spaces", match.start(), match.end(),
            "句読点の前に空白があります", fix=""))
    return issues


_CHECKERS = {
    "typo": _check_typo,
    "double_particle": _check_double_particle,
    "ra_nuki": _check_ra_nuki,
    "brackets": _check_brackets,
    "long_sentence": _check_long_sentence,
    "mixed_width": _check_mixed_width,
    "spaces": _check_spaces,
}

# URL は ASCII の URL 文字だけで止める。\S+ だと空白なしで
# 続く日本語（「https://example.comを見て」等）まで飲み込み、
# その先の誤字等が全部マスクされて検出漏れになる。
# 「https://example.com/」の閉じ括弧もマスクしない
_ANCHOR_OR_URL_RE = re.compile(
    r">>\d+(?:-\d+)?"
    r"|(?:https?|sssp)://"
    r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%"
    r"Ａ-Ｚａ-ｚ０-９｡-ﾟ]+")


def _mask_anchors_and_urls(text: str) -> str:
    """アンカー・URL を同じ長さの空白へ置き換える。

    URL 内の連続記号や英数字を校正対象にしないため。
    改行は残して文の区切りを保つ。
    """
    chars = list(text)
    for match in _ANCHOR_OR_URL_RE.finditer(text):
        for index in range(match.start(), match.end()):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


def lint(text: str, rules=None,
         long_sentence_limit: int = LONG_SENTENCE_LIMIT
         ) -> list[ProofIssue]:
    """本文を校正し、位置順の指摘一覧を返す。

    rules は {rule_id: bool}（None は全部オン）。
    long_sentence_limit は長すぎる文の閾値（文字数）。
    重なる指摘は先に始まる方（同位置なら長い方）を残す。
    >>N アンカー・URL は誤検出を避けるため対象外にする。
    """
    if not isinstance(text, str) or not text:
        return []
    enabled = enabled_rule_ids(rules)
    masked = _mask_anchors_and_urls(text)
    issues: list[ProofIssue] = []
    for rule in RULE_IDS:
        if rule not in enabled:
            continue
        if rule == "long_sentence":
            issues.extend(_check_long_sentence(
                masked, long_sentence_limit))
        else:
            issues.extend(_CHECKERS[rule](masked))
    # マスクで潰した範囲に掛かる指摘は捨てる（位置は元のまま）。
    # 長すぎる文だけは文全体が対象で、URL・アンカーを含む文でも
    # 指摘自体は有効（文字数はマスク後の空白を除いて数えている）
    issues = [issue for issue in issues
              if issue.rule == "long_sentence"
              or text[issue.start:issue.end]
              == masked[issue.start:issue.end]]
    issues.sort(key=lambda i: (i.start, -(i.end - i.start)))
    result: list[ProofIssue] = []
    last_end = -1
    for issue in issues:
        if issue.rule == "long_sentence":
            # 長すぎる文は文全体が範囲なので、重なり除去に
            # 入れると文内の誤字・空白等の指摘が全部潰れる。
            # 長文警告と文内の指摘は両方出す
            result.append(issue)
            continue
        if issue.start < last_end:
            continue
        result.append(issue)
        last_end = issue.end
    result.sort(key=lambda i: (i.start, -(i.end - i.start)))
    return result


def apply_fix(text: str, issue: ProofIssue) -> str:
    """指摘の自動修正を当てた本文を返す（修正なしはそのまま）。"""
    if issue.fix is None:
        return text
    if not 0 <= issue.start <= issue.end <= len(text):
        return text  # 範囲外の指摘で本文を切り貼りしない
    return text[:issue.start] + issue.fix + text[issue.end:]


def apply_all_fixes(text: str, rules=None,
                    long_sentence_limit: int = LONG_SENTENCE_LIMIT
                    ) -> tuple[str, int]:
    """修正可能な指摘を後ろから全部当て、(本文, 件数) を返す。"""
    total = 0
    # 重なって後回しになった指摘（連続空白＋句読点前の空白等）
    # も拾えるよう、直せるものが無くなるまで繰り返す
    for _ in range(5):
        issues = [issue for issue in lint(
            text, rules, long_sentence_limit) if issue.fixable]
        if not issues:
            break
        for issue in reversed(issues):
            text = apply_fix(text, issue)
        total += len(issues)
    return text, total
