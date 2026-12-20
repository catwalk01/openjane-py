"""スレビュー内検索・スレ一覧絞り込みで共有する検索エンジン。

Jane Style の検索オプション相当:
- 通常検索 / 正規表現 / migemo検索（ローマ字で日本語検索）
- マルチワード（空白区切りで AND / OR）
- 全角半角一致（全半角・大文字小文字・ひらがな/カタカナの揺れを吸収）
- インクリメンタル検索は GUI 側の挙動（入力しながら即時反映）で、
  ここではオプション値の保持だけを担う

migemo は辞書を持たない簡易実装。ローマ字をかな（ひらがな/
カタカナ/半角カタカナ）の正規表現へ変換するだけで、漢字の読み
変換はできない（「kensaku」で「けんさく/ケンサク」には当たるが
「検索」には当たらない）。末尾の未完成音節（k, ky, sh 等）は
その音で始まるかな全体に当てるので、入力途中でも絞り込める。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

FIND_MODES = ("normal", "regex", "migemo")
FIND_MULTIWORD = ("and", "or")
EXTRACT_MODES = ("none", "extract", "extract_tree")


@dataclass
class FindOptions:
    mode: str = "normal"            # normal / regex / migemo
    multiword: str = "and"          # and / or
    incremental: bool = True        # 入力しながら即時検索
    width_insensitive: bool = False  # 全角半角一致


def sanitize_find_options(mode, multiword, incremental,
                          width_insensitive) -> FindOptions:
    """手編集等で壊れた設定値を既定へ寄せる。"""
    return FindOptions(
        mode=mode if mode in FIND_MODES else "normal",
        multiword=multiword if multiword in FIND_MULTIWORD else "and",
        incremental=incremental is not False,
        width_insensitive=width_insensitive is True)


def fold_kana(text: str) -> str:
    """カタカナをひらがなへ寄せる（長音符はそのまま）。"""
    return "".join(
        chr(ord(ch) - 0x60) if "ァ" <= ch <= "ヶ" else ch
        for ch in text)


def normalize_width(text: str) -> str:
    """全半角・大文字小文字・かな種別の揺れを吸収する正規化。

    正規表現＋全半角一致では対象側をこれで正規化し、パターン
    側にも fold_kana を掛ける。NFKC+casefold だけだと
    「かたかな」が「カタカナ」に当たらず、全半角一致の説明
    （ひらがな/カタカナの揺れを吸収）と食い違っていた。
    """
    return fold_kana(unicodedata.normalize("NFKC", text).casefold())


def normalize_regex_pattern(pattern: str) -> str:
    r"""正規表現の選択（|）まわりの入力揺れを吸収する。

    - 全角の「｜」を選択として扱う（日本語入力のまま打つと
      全角になり、文字そのものとして検索されて当たらない）
    - 選択の前後の空白（半角・全角・タブ）を無視する
      （「猫 | 犬」は空白込みの文字列を探しに行って当たらない。
      空白自体を選びたい場合は \s\|\s や [ ]\|[ ] と書く）
    エスケープされた \| / \｜ と文字クラス内の |・空白は
    そのまま残す。
    - 最上位の空の選択肢を落とす（「猫|」「|猫」「猫||犬」は
      空文字列にも当たる正規表現になり、抽出・一覧では全件
      一致なのにハイライトは付かない、という食い違いになる。
      入力途中の末尾の | でも猫だけを探す。演算子モードの
      OR が空のグループを落とすのと揃える）。全部空なら
      空文字列を返し、呼び出し側が理由付きエラーにする。
      グループ内の空の選択肢（(猫|) 等）は文脈次第で意味を
      持つのでそのまま残す。
    """
    out: list[str] = []
    top_pipes: list[int] = []  # 最上位の | の out 内位置
    depth = 0
    i = 0
    in_class = False
    class_first = False  # [ の直後（] が文字そのものになる位置）
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            out.append(pattern[i:i + 2])
            i += 2
            class_first = False
            continue
        if in_class:
            out.append(ch)
            if ch == "]" and not class_first:
                in_class = False
            elif ch != "^" or not class_first:
                class_first = False
            i += 1
            continue
        if ch == "[":
            in_class = True
            class_first = True
            out.append(ch)
            i += 1
            continue
        if ch in "|｜":
            # 直前に積んだ空白を取り除き、後ろの空白も読み飛ばす
            while out and out[-1] in " \t　":
                out.pop()
            if depth == 0:
                top_pipes.append(len(out))
            out.append("|")
            i += 1
            while i < len(pattern) and pattern[i] in " \t　":
                i += 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        out.append(ch)
        i += 1
    if not top_pipes:
        return "".join(out)
    segments = []
    start = 0
    for pipe in top_pipes:
        segments.append("".join(out[start:pipe]))
        start = pipe + 1
    segments.append("".join(out[start:]))
    return "|".join(segment for segment in segments if segment)


def _is_cluster_continuation(ch: str) -> bool:
    """正規化で前の文字と合成しうる文字か。

    結合文字（e+◌́→é）、半角カナの濁点（ｶﾞ→ガ）、ハングル
    字母（ᄀ+ᅡ→가）等は、1文字ずつ正規化すると全体を
    正規化した結果と食い違い、抽出（matches）では当たるのに
    ハイライト（spans）では当たらない／逆になる。
    """
    code = ord(ch)
    # よくある文字は unicodedata を引かずに即判定する
    # （1000レス分の走査で毎文字引くと再描画が重くなる）
    if code < 0x0300:
        return False
    if 0x3041 <= code <= 0x30FF:
        return code in (0x3099, 0x309A)      # 結合用濁点・半濁点
    if 0x3400 <= code <= 0x9FFF \
            or 0x1F300 <= code <= 0x1FAFF \
            or 0x20000 <= code <= 0x2FA1F:
        return False
    return (unicodedata.combining(ch) != 0
            or unicodedata.category(ch) in ("Mn", "Me")
            or code in (0xFF9E, 0xFF9F)      # 半角濁点・半濁点
            or 0x1160 <= code <= 0x11FF)     # ハングル中声・終声


def _map_normalized_spans(text: str,
                          spans: list[tuple[int, int]]
                          ) -> list[tuple[int, int]]:
    """正規化後の位置を元の文字列の位置へ戻す。

    合成しうる文字をクラスタにまとめ、クラスタ単位で正規化
    した長さだけを数える（全体正規化と同じ結果になる範囲で）。
    対応表を全文字分作らず、一致境界の位置だけを1回走査で
    変換する（1000レス分を毎再描画で処理しても重くならない
    よう、クラスタの正規化結果はキャッシュする）。
    """
    if not spans:
        return []
    # 全文字が正規化後も1文字で合成もしない通常のテキストでは
    # 位置はそのまま（distinct な文字だけ見れば判定できる）
    if all(len(normalize_width(ch)) == 1
           and not _is_cluster_continuation(ch)
           for ch in set(text)):
        return spans
    # 開始位置はその文字を含むクラスタの先頭へ、終了位置
    # （排他）は直前の文字を含むクラスタの末尾へ戻す
    wanted = sorted({pos for start, end in spans
                     for pos in (start, end - 1)})
    mapped: dict[int, tuple[int, int]] = {}
    cache: dict[str, int] = {}
    index = 0          # 元の文字列の位置
    normalized = 0     # 正規化後の位置
    for pos in wanted:
        while True:
            if index >= len(text):
                mapped[pos] = (len(text), len(text))
                break
            end = index + 1
            while end < len(text) \
                    and _is_cluster_continuation(text[end]):
                end += 1
            cluster = text[index:end]
            width = cache.get(cluster)
            if width is None:
                width = cache[cluster] = len(normalize_width(cluster))
            if normalized + width > pos:
                mapped[pos] = (index, end)
                break
            normalized += width
            index = end
    return sorted({(mapped[start][0], mapped[end - 1][1])
                   for start, end in spans})


def to_utf16_spans(text: str,
                   spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Python文字列基準の範囲をQt文書（UTF-16単位）基準へ直す。

    QTextDocument/QTextCursor の位置は UTF-16 コード単位で数える
    ので、絵文字など BMP 外の文字（Pythonでは1文字、UTF-16では
    2単位）が一致箇所より前にあると、その数だけハイライトが
    前へずれて無関係な文字列（例:「はじめ」検索で「の子供」）が
    光ってしまう。境界位置だけを1回走査で変換する。
    """
    if not spans:
        return []
    points = sorted({pos for span in spans for pos in span})
    converted: dict[int, int] = {}
    utf16 = 0
    index = 0
    for pos in points:
        while index < pos:
            utf16 += 2 if ord(text[index]) > 0xFFFF else 1
            index += 1
        converted[pos] = utf16
    return [(converted[start], converted[end]) for start, end in spans]


# --- 文字バリアント（全半角一致用パターン生成） ---------------------

_HALFWIDTH_KANA = {}
for _cp in range(0xFF61, 0xFFA0):
    _ch = chr(_cp)
    _nfkc = unicodedata.normalize("NFKC", _ch)
    if len(_nfkc) == 1 and _nfkc != _ch:
        _HALFWIDTH_KANA.setdefault(_nfkc, _ch)


def _kana_variants(ch: str) -> set[str]:
    out = {ch}
    if "ぁ" <= ch <= "ん":
        out.add(chr(ord(ch) + 0x60))
    elif "ァ" <= ch <= "ン":
        out.add(chr(ord(ch) - 0x60))
    for kana in list(out):
        half = _HALFWIDTH_KANA.get(kana)
        if half:
            out.add(half)
    return out


def char_variants(ch: str) -> set[str]:
    """全半角・大小・かな種別の揺れとして同一視する文字集合。"""
    variants = {ch}
    nfkc = unicodedata.normalize("NFKC", ch)
    if len(nfkc) == 1:
        variants.add(nfkc)
    if len(ch) == 1 and "!" <= ch <= "~":
        variants.add(chr(ord(ch) + 0xFEE0))  # 全角形
    if ch == " ":
        variants.add("　")
    elif ch == "　":
        variants.add(" ")
    for v in list(variants):
        variants.add(v.lower())
        variants.add(v.upper())
        variants |= _kana_variants(v)
    return variants


def _char_pattern(ch: str, width_insensitive: bool) -> str:
    if not width_insensitive:
        return re.escape(ch)
    variants = char_variants(ch)
    if len(variants) == 1:
        return re.escape(ch)
    return "[" + "".join(re.escape(v) for v in sorted(variants)) + "]"


def literal_pattern(text: str, width_insensitive: bool) -> str:
    return "".join(_char_pattern(ch, width_insensitive) for ch in text)


# --- migemo（辞書なしローマ字→かな） --------------------------------

_ROWS = {
    "": "あいうえお", "k": "かきくけこ", "g": "がぎぐげご",
    "s": "さしすせそ", "z": "ざじずぜぞ", "t": "たちつてと",
    "d": "だぢづでど", "n": "なにぬねの", "h": "はひふへほ",
    "b": "ばびぶべぼ", "p": "ぱぴぷぺぽ", "m": "まみむめも",
    "y": "やいゆえよ", "r": "らりるれろ", "w": "わゐゑをを",
}
_VOWELS = "aiueo"
_ROMAJI_KANA: dict[str, str] = {}
for _onset, _row in _ROWS.items():
    for _vowel, _kana in zip(_VOWELS, _row):
        _ROMAJI_KANA[_onset + _vowel] = _kana
_ROMAJI_KANA.update({
    "shi": "し", "chi": "ち", "tsu": "つ", "fu": "ふ", "ji": "じ",
    "di": "ぢ", "du": "づ", "wo": "を", "n": "ん", "nn": "ん",
    "kya": "きゃ", "kyu": "きゅ", "kyo": "きょ",
    "gya": "ぎゃ", "gyu": "ぎゅ", "gyo": "ぎょ",
    "sha": "しゃ", "shu": "しゅ", "sho": "しょ",
    "sya": "しゃ", "syu": "しゅ", "syo": "しょ",
    "ja": "じゃ", "ju": "じゅ", "jo": "じょ",
    "jya": "じゃ", "jyu": "じゅ", "jyo": "じょ",
    "zya": "じゃ", "zyu": "じゅ", "zyo": "じょ",
    "cha": "ちゃ", "chu": "ちゅ", "cho": "ちょ",
    "tya": "ちゃ", "tyu": "ちゅ", "tyo": "ちょ",
    "cya": "ちゃ", "cyu": "ちゅ", "cyo": "ちょ",
    "nya": "にゃ", "nyu": "にゅ", "nyo": "にょ",
    "hya": "ひゃ", "hyu": "ひゅ", "hyo": "ひょ",
    "bya": "びゃ", "byu": "びゅ", "byo": "びょ",
    "pya": "ぴゃ", "pyu": "ぴゅ", "pyo": "ぴょ",
    "mya": "みゃ", "myu": "みゅ", "myo": "みょ",
    "rya": "りゃ", "ryu": "りゅ", "ryo": "りょ",
    "fa": "ふぁ", "fi": "ふぃ", "fe": "ふぇ", "fo": "ふぉ",
    "va": "ゔぁ", "vi": "ゔぃ", "vu": "ゔ", "ve": "ゔぇ", "vo": "ゔぉ",
    "wi": "うぃ", "we": "うぇ", "wa": "わ",
    "xa": "ぁ", "xi": "ぃ", "xu": "ぅ", "xe": "ぇ", "xo": "ぉ",
    "xtu": "っ", "xtsu": "っ", "xya": "ゃ", "xyu": "ゅ", "xyo": "ょ",
    "la": "ぁ", "li": "ぃ", "lu": "ぅ", "le": "ぇ", "lo": "ぉ",
    "ltu": "っ", "ltsu": "っ", "lya": "ゃ", "lyu": "ゅ", "lyo": "ょ",
})
# 訓令式・別綴りの同音
_ROMAJI_KANA.update({
    "si": "し", "ti": "ち", "tu": "つ", "hu": "ふ", "zi": "じ",
    "ca": "か", "ci": "し", "cu": "く", "ce": "せ", "co": "こ",
})


def _kana_pattern(kana: str) -> str:
    """かな文字列を、ひらがな/カタカナ/半角カタカナ両対応にする。"""
    return "".join(_char_pattern(ch, True) for ch in kana)


def _prefix_kana_pattern(prefix: str) -> str | None:
    """未完成音節（k, ky, sh 等）で始まるかな全体のパターン。"""
    kana = {v for k, v in _ROMAJI_KANA.items()
            if k.startswith(prefix) and len(k) > len(prefix)}
    if not kana:
        return None
    parts = sorted((_kana_pattern(k) for k in kana),
                   key=len, reverse=True)
    return "(?:" + "|".join(parts) + ")"


def migemo_term_pattern(term: str, width_insensitive: bool) -> str:
    """1語分の migemo 正規表現（かな形とローマ字そのものの両方）。"""
    lower = term.lower()
    parts: list[str] = []
    i = 0
    while i < len(lower):
        ch = lower[i]
        if not ("a" <= ch <= "z"):
            # 日本語・数字・記号はそのまま（かな種別は吸収する）
            parts.append(_char_pattern(term[i], True)
                         if _kana_variants(term[i]) != {term[i]}
                         else _char_pattern(term[i],
                                            width_insensitive))
            i += 1
            continue
        rest = lower[i:]
        # 促音: 同じ子音の連続（kk, ssh 等）。nn は「ん」として扱う
        if (len(rest) >= 2 and rest[0] == rest[1]
                and rest[0] not in "aiueon"):
            parts.append(_kana_pattern("っ"))
            i += 1
            continue
        if rest.startswith("tch"):
            parts.append(_kana_pattern("っ"))
            i += 1
            continue
        matched = None
        for length in (4, 3, 2, 1):
            cand = rest[:length]
            if cand in _ROMAJI_KANA:
                # 「n」単独は、後ろに母音/y が続くなら な行の一部
                if cand == "n" and len(rest) > 1 \
                        and rest[1] in "aiueoy":
                    continue
                matched = cand
                break
        if matched is not None:
            kana = _ROMAJI_KANA[matched]
            # 長音: ou/oo → おう/おー、ei → えい/えー の揺れ
            tail = rest[len(matched):]
            if matched.endswith("o") and tail[:1] in ("u", "o"):
                parts.append("(?:" + _kana_pattern(kana + "う")
                             + "|" + _kana_pattern(kana + "ー") + ")")
                i += len(matched) + 1
                continue
            if matched.endswith("e") and tail[:1] == "i":
                parts.append("(?:" + _kana_pattern(kana + "い")
                             + "|" + _kana_pattern(kana + "ー") + ")")
                i += len(matched) + 1
                continue
            parts.append(_kana_pattern(kana))
            i += len(matched)
            continue
        # 未完成音節（末尾の k, ky, sh 等）: その音で始まるかな全体
        prefix = _prefix_kana_pattern(rest)
        if prefix is not None and all("a" <= c <= "z" for c in rest):
            parts.append(prefix)
            i = len(lower)
            continue
        parts.append(_char_pattern(term[i], width_insensitive))
        i += 1
    kana_form = "".join(parts)
    literal = literal_pattern(term, width_insensitive)
    if kana_form == literal:
        return kana_form
    return f"(?:{kana_form}|{literal})"


# --- 検索マッチャ ----------------------------------------------------


def split_terms(query: str) -> list[str]:
    """マルチワード分割。空白（全角含む）区切り、"…" はフレーズ。"""
    terms: list[str] = []
    buf: list[str] = []
    quoted = False
    for ch in query.strip():
        if ch == '"':
            quoted = not quoted
            continue
        if not quoted and ch in " \t　":
            if buf:
                terms.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        terms.append("".join(buf))
    return terms


class FindMatcher:
    """コンパイル済み検索条件。error があれば使えない（理由表示用）。"""

    def __init__(self, query: str, options: FindOptions):
        self.query = query.strip()
        self.options = options
        self.error = ""
        self.terms: list[str] = []
        self.patterns: list[re.Pattern] = []
        if not self.query:
            return
        if options.mode == "regex":
            self.terms = [self.query]
            # マルチワード分割はしない（クエリ全体が1パターン）。
            # | の前後の空白と全角｜だけ入力揺れとして吸収する
            pattern = normalize_regex_pattern(self.query)
            if not pattern:
                # 「|」「｜」だけ。空パターンは全件一致になって
                # しまうので、理由を出して使えない扱いにする
                self.error = ("正規表現が不正です: "
                              "| の前後に検索語がありません")
                return
            if options.width_insensitive:
                # 全角で書かれたパターンを半角へ寄せる。\W 等の
                # 意味が変わる casefold はパターン側には掛けない。
                # かな種別は対象側の正規化（normalize_width）と
                # 揃えてひらがなへ寄せる
                pattern = fold_kana(
                    unicodedata.normalize("NFKC", pattern))
            try:
                self.patterns = [re.compile(pattern, re.IGNORECASE)]
            except re.error as exc:
                self.error = f"正規表現が不正です: {exc}"
            return
        self.terms = split_terms(self.query)
        for term in self.terms:
            if options.mode == "migemo":
                pattern = migemo_term_pattern(
                    term, options.width_insensitive)
            else:
                pattern = literal_pattern(
                    term, options.width_insensitive)
            try:
                self.patterns.append(
                    re.compile(pattern, re.IGNORECASE))
            except re.error as exc:  # 念のため（生成パターンは通常安全）
                self.error = f"検索条件を作れません: {exc}"
                self.patterns = []
                return

    @property
    def usable(self) -> bool:
        return bool(self.patterns) and not self.error

    def _target(self, text: str) -> str:
        # 正規表現＋全半角一致のときだけ対象側も正規化する。
        # 通常/migemo はパターン側で揺れを吸収するので元のまま
        # （ハイライト位置が元の文字列とずれない）
        if self.options.mode == "regex" \
                and self.options.width_insensitive:
            return normalize_width(text)
        return text

    def matches(self, text: str) -> bool:
        if not self.usable:
            return False
        target = self._target(text)
        hits = [bool(p.search(target)) for p in self.patterns]
        if self.options.mode == "regex" \
                or self.options.multiword == "or":
            return any(hits)
        return all(hits)

    def spans(self, text: str, cap: int = 500) -> list[tuple[int, int]]:
        """ハイライト用の一致範囲（元の文字列基準、重複除去済み）。

        cap は文書順で先頭 cap 件まで。マルチワードで語ごとに
        打ち切ると、後ろの語の一致だけで cap が埋まって文書
        先頭側の一致がハイライトから漏れるため、語ごとに
        先頭 cap 件を集めてから文書順に切り詰める（全体の
        先頭 cap 件は各語の先頭 cap 件に必ず含まれる）。
        ゼロ幅一致は光らせようがなく次/前でも同じ場所へ
        戻り続けるため含めない。
        """
        if not self.usable or cap <= 0:
            return []
        normalized = self.options.mode == "regex" \
            and self.options.width_insensitive
        target = normalize_width(text) if normalized else text
        found: set[tuple[int, int]] = set()
        for pattern in self.patterns:
            taken = 0
            for m in pattern.finditer(target):
                if m.end() <= m.start():
                    continue
                found.add((m.start(), m.end()))
                taken += 1
                if taken >= cap:
                    break
        spans = sorted(found)[:cap]
        if normalized:
            # 正規化で文字数が変わる（ß→ss、ﬁ→fi、ｶﾞ→ガ等）と
            # 正規化後の位置のままではハイライトがずれるので、
            # 元の文字列の位置へ戻す
            spans = _map_normalized_spans(text, spans)
        return spans


def compile_find(query: str, options: FindOptions) -> FindMatcher:
    return FindMatcher(query, options)


# --- 抽出 ------------------------------------------------------------

def extract_tab_title(title: str, state) -> str:
    """別タブ抽出タブのタブ表示名（抽出中と分かる形）。"""
    if not state:
        return title
    label = "抽出＋返信ツリー" if state[0] == "extract_tree" \
        else "抽出"
    return f"[{label}: {state[1]}] {title}"



def extract_numbers(res_list, matched: set[int],
                    tree: bool) -> set[int]:
    """抽出表示するレス番号集合。

    tree=False: 一致レスだけ。
    tree=True: 一致レス＋返信先の祖先（文脈）＋返信の子孫。
    """
    numbers = {r.number for r in res_list}
    keep = set(matched) & numbers
    if not tree or not keep:
        return keep
    from .tree import reply_parents
    parents = reply_parents(res_list)
    children: dict[int, list[int]] = {}
    for number, parent in parents.items():
        children.setdefault(parent, []).append(number)
    # 祖先を辿る
    for number in list(keep):
        parent = parents.get(number)
        while parent is not None and parent not in keep:
            keep.add(parent)
            parent = parents.get(parent)
    # 子孫を辿る
    stack = list(matched & numbers)
    while stack:
        number = stack.pop()
        for child in children.get(number, []):
            if child not in keep:
                keep.add(child)
                stack.append(child)
    return keep
