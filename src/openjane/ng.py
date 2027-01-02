"""NG・あぼーん — レスのフィルタリング。

旧 OpenJane の NG 機能に対応。NG に当たったレスは「あぼーん」として
本文を伏せて表示する（透明あぼーん＝完全非表示も選択可）。
ルールは JSON に保存する。
"""

from __future__ import annotations

import html
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .model import Res
from .render import body_to_text

_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_ID_IN_DATE_RE = re.compile(r"(?<![A-Za-z0-9])ID:([^\s\[\](){}<>,]+)",
                            re.IGNORECASE)
_WS_RE = re.compile(r"\s+")


def clean_ng_name(name: str) -> str:
    """NGネーム用に名前を整理する。

    dat の名前欄には <b>名前</b> のようなタグが付くことがあり、
    表示（skin）側はタグを除いて出す。タグ付きのまま登録すると
    メニュー表示・NGnames.txt 書き出しにタグが残り、名無し等の
    共通名判定もすり抜け、タグ無しの同じ名前を取り逃がす。
    dat 由来の名前は実体参照が再エスケープ済みなので、
    タグ除去後に1回だけ戻してプレーンな名前へ揃える
    （ログ検索結果等のプレーン表示にもそのまま使える）。
    """
    return html.unescape(_TAG_RE.sub("", name or "")).strip()


def _collapse_ws(text: str) -> str:
    return _WS_RE.sub(" ", text or "").strip()


def normalize_ng_pattern(kind: str, pattern: str) -> str:
    """種別ごとの登録パターン正規化（重複判定・保存・書き出し共通）。"""
    pattern = (pattern or "").strip()
    if kind == "name":
        return clean_ng_name(pattern)
    if kind == "url":
        from .imagemask import normalize_url_ng_pattern
        return normalize_url_ng_pattern(pattern)
    if kind == "word":
        # 判定時は空白を潰して比べるので、空白の違いだけの
        # パターンを別物として二重登録しない
        return _collapse_ws(pattern)
    if kind == "id" and pattern[:3].lower() == "id:":
        # NGid.txt や手入力の「ID:xxxx」形式も素の ID に揃える
        return pattern[3:].strip()
    if kind == "be":
        # 「BE:662593167-2BP(2000)」形式も基礎番号だけに揃える
        text = pattern[3:].strip() \
            if pattern[:3].lower() == "be:" else pattern
        m = re.fullmatch(r"(\d{1,20})(?:-[A-Za-z0-9]+"
                         r"(?:\(\d[\d,]*\))?)?", text)
        if m:
            return m.group(1).lstrip("0") or "0"
        return text
    if kind == "ex":
        # 条件ごとの表記ゆれ（be:000123 / be:BE:123-2BP(2000) /
        # id:ID:xxxx 等）で同じ複合条件を二重登録しないよう、
        # 各条件の値を種別ごとの正規化へ通す。読めない条件は
        # そのまま残し、ng_pattern_error 側で弾く
        conds = []
        for cond in pattern.split("&"):
            cond_kind, sep, cond_pat = cond.partition(":")
            cond_kind = cond_kind.strip().lower()
            if sep and cond_kind in (
                    "name", "mail", "id", "be", "word", "url",
                    "regex", "thread"):
                conds.append(
                    f"{cond_kind}:"
                    f"{normalize_ng_pattern(cond_kind, cond_pat)}")
            else:
                conds.append(cond.strip())
        return "&".join(conds)
    return pattern


@dataclass
class NGRule:
    kind: str  # name / mail / id / be / word / url / regex / thread / ex
    pattern: str
    hits: int = 0  # あぼーん回数（NGnames2.txt 相当）

    def matches(self, res: Res) -> bool:
        return _PreparedRule(self).matches(res, {})


class _PreparedRule:
    """ルール側の前処理を1回だけ済ませた判定器。

    描画のたびにルール×レスで名前整理・本文テキスト化・
    空白潰し・正規化を繰り返すと、NGワード20件で
    1000レスに250ms級掛かった。パターン側はここで1回、
    レス側の材料は material 辞書でレスごとに1回だけ作る。
    判定結果は従来の NGRule.matches と同一。
    """

    __slots__ = ("kind", "pattern", "prepared", "regex", "subs",
                 "empty")

    def __init__(self, rule: NGRule):
        self.kind = rule.kind
        self.pattern = rule.pattern
        self.empty = not (rule.pattern or "").strip()
        self.prepared = ""
        self.regex = None
        self.subs = ()
        if self.empty:
            return
        if self.kind == "name":
            # 旧ルールのタグ付きパターンも、タグ有無の違う
            # 同じ名前に当てる
            self.prepared = clean_ng_name(rule.pattern)
        elif self.kind in ("id", "be"):
            self.prepared = normalize_ng_pattern(
                self.kind, rule.pattern)
        elif self.kind == "word":
            # 選択文字列は表示側で空白が潰れる（連続空白・
            # NBSP等）ので、本文側も空白を潰して比べる
            self.prepared = _collapse_ws(rule.pattern)
        elif self.kind == "regex":
            try:
                self.regex = re.compile(rule.pattern)
            except re.error:
                self.regex = None
        elif self.kind == "ex":
            subs = []
            for cond in rule.pattern.split("&"):
                kind, _, pat = cond.partition(":")
                subs.append(_PreparedRule(
                    NGRule(kind.strip(), pat.strip())))
            self.subs = tuple(subs)

    def matches(self, res: Res, material: dict) -> bool:
        if self.empty:
            return False
        kind = self.kind
        if kind == "name":
            name = material.get("name")
            if name is None:
                name = material["name"] = clean_ng_name(res.name)
            return self.prepared in name
        if kind == "mail":
            return self.pattern in res.mail
        if kind == "id":
            # 部分一致だと短いIDや接頭辞が同じ別IDまで
            # 巻き込むので完全一致。ID:???（IDなし）は対象外
            if "ident" not in material:
                m = _ID_IN_DATE_RE.search(res.date_id or "")
                ident = m.group(1).rstrip(")]}>,") if m else ""
                if not ident or set(ident) == {"?"}:
                    ident = None
                material["ident"] = ident
            ident = material["ident"]
            return ident is not None and self.prepared == ident
        if kind == "be":
            # 日付欄のBE基礎番号と完全一致。ID値の中の BE: や
            # 本文の偽装文字列は extract_be が拾わない
            if "be" not in material:
                from .skin import extract_be
                found = extract_be(res.date_id or "")
                material["be"] = (found[0].lstrip("0") or "0") \
                    if found is not None else None
            be = material["be"]
            return be is not None and self.prepared == be
        if kind == "word":
            text = material.get("body_collapsed")
            if text is None:
                text = material["body_collapsed"] = _collapse_ws(
                    self._body_text(res, material))
            return self.prepared in text
        if kind == "url":
            # NG URLはレス自体をあぼーんしない。画像表示側が
            # matches_url で判定してモザイクにする
            return False
        if kind == "regex":
            return self.regex is not None and self.regex.search(
                self._body_text(res, material)) is not None
        if kind == "thread":
            return self.pattern in res.title
        if kind == "ex":
            # NGEx: "name:xxx&word:yyy" の AND 条件
            return all(sub.matches(res, material)
                       for sub in self.subs)
        return False

    @staticmethod
    def _body_text(res: Res, material: dict) -> str:
        text = material.get("body_text")
        if text is None:
            text = material["body_text"] = body_to_text(res.body)
        return text


CHAIN_DEPTH_MAX = 10


def sanitize_chain_depth(value) -> int:
    """連鎖の深さを 0（無制限）〜10 へ寄せる。壊れた値は0。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return max(0, min(CHAIN_DEPTH_MAX, value))


@dataclass
class NGFilter:
    rules: list[NGRule] = field(default_factory=list)
    transparent: bool = False  # True: 透明あぼーん（非表示）
    # 連鎖NG（連鎖あぼーん）: NGレスへ >>N で返信したレスも
    # あぼーんする。depth 1=直接の返信だけ、0=無制限
    chain_enabled: bool = True
    chain_depth: int = 0

    def ng_numbers(self, res_list: list[Res],
                   exempt_numbers=None) -> set[int]:
        """直接NG＋連鎖NGで伏せるレス番号の集合。

        重要レス（exempt）は直接NGでも連鎖でも伏せず、連鎖も
        そこで止まる（表示されているレスへの返信まで巻き込ま
        ない）。アンカーは存在する過去レスへのものだけ数え、
        自分自身・未来・存在しない番号・巨大範囲の暴走は
        tree.anchor_targets の数え方に揃える。複数のアンカー先
        のうち1つでも連鎖対象なら対象になる。
        """
        exempt = set(exempt_numbers or ())
        prepared = [_PreparedRule(rule) for rule in self.rules]
        direct = set()
        for res in res_list:
            if res.number in exempt:
                continue
            material: dict = {}
            if any(p.matches(res, material) for p in prepared):
                direct.add(res.number)
        if not self.chain_enabled or not direct:
            return direct
        depth = sanitize_chain_depth(self.chain_depth)
        from .tree import anchor_targets
        numbers = {res.number for res in res_list}
        # 返信先 → 返信したレス番号（重複アンカーは1回）
        replies: dict[int, list[int]] = {}
        for res in res_list:
            if res.number in exempt or res.number in direct:
                continue
            for target in set(anchor_targets(res.body)):
                if target in numbers and target < res.number:
                    replies.setdefault(target, []).append(res.number)
        chained = set(direct)
        frontier = set(direct)
        level = 0
        while frontier and (depth == 0 or level < depth):
            level += 1
            nxt = set()
            for target in frontier:
                for number in replies.get(target, ()):
                    if number not in chained:
                        nxt.add(number)
            chained |= nxt
            frontier = nxt
        return chained

    def matches(self, res: Res) -> bool:
        """NGに当たるかだけを見る（ヒット数は数えない）。

        ポップアップ等、表示のたびに何度も判定する場所では
        こちらを使う。check() を使うとヒット数が水増しされる。
        """
        material: dict = {}
        return any(_PreparedRule(rule).matches(res, material)
                   for rule in self.rules)

    def matches_url(self, url: str) -> bool:
        """NG URLに当たる画像URLか（ヒット数は数えない）。"""
        from .imagemask import url_ng_matches
        return any(r.kind == "url"
                   and url_ng_matches(r.pattern, url)
                   for r in self.rules)

    def check(self, res: Res) -> NGRule | None:
        material: dict = {}
        for rule in self.rules:
            if _PreparedRule(rule).matches(res, material):
                rule.hits += 1
                return rule
        return None

    def is_ng_thread(self, title: str) -> bool:
        """NGThread: スレッドタイトルであぼーん。"""
        return any(r.kind == "thread" and r.pattern in title
                   for r in self.rules)

    def apply(self, res_list: list[Res],
              exempt_numbers=None) -> list[Res]:
        """NG レスをあぼーん化したリストを返す（元は変更しない）。

        描画のたび（全タブ再描画・重複タブ・折りたたみ判定でも）
        呼ばれるので、ここではヒット数を数えない。check() で
        数えると再描画回数ぶん水増しされて保存されてしまう。
        exempt_numbers（重要レス）は NG に当たっても伏せない
        （Jane の重要レスはあぼーん対象外）。
        """
        exempt = set(exempt_numbers or ())
        # 連鎖判定はスレ全体の返信関係が要るので先に集合を作る
        ng = self.ng_numbers(res_list, exempt)
        out: list[Res] = []
        for res in res_list:
            if res.number not in ng:
                out.append(res)
            elif self.transparent:
                continue
            else:
                out.append(Res(number=res.number, name="あぼーん",
                               mail="あぼーん", date_id="あぼーん",
                               body="あぼーん", title=res.title))
        return out

    def has(self, kind: str, pattern: str) -> bool:
        pattern = normalize_ng_pattern(kind, pattern)
        return any(r.kind == kind
                   and normalize_ng_pattern(kind, r.pattern) == pattern
                   for r in self.rules)

    def add(self, kind: str, pattern: str) -> bool:
        """追加したら True。重複（ヒット数違い含む）は追加しない。

        絶対に当たらないパターン（ID:???・壊れた正規表現等）も
        追加しない。取り込み（NG*.txt）で無効行を拾わないため
        ここでも弾き、理由表示が要る入口は ng_pattern_error を
        先に見る。
        """
        pattern = normalize_ng_pattern(kind, pattern)
        if not pattern or ng_pattern_error(kind, pattern) \
                or self.has(kind, pattern):
            return False
        self.rules.append(NGRule(kind, pattern))
        return True

    def save(self, path: str | Path) -> None:
        data = {"transparent": self.transparent,
                "rules": [{"kind": r.kind, "pattern": r.pattern,
                           "hits": r.hits}
                          for r in self.rules]}
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        # 書き込み途中の失敗・クラッシュで本体が切り詰められた
        # JSON にならないよう、一時ファイルへ書いてから置き換える
        tmp = Path(f"{p}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        os.replace(tmp, p)

    @classmethod
    def load(cls, path: str | Path) -> "NGFilter":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            # 壊れた ng.json で起動自体が落ちないようにする
            # （readstate 等の読み込みと同じ作法）
            return cls()
        if not isinstance(data, dict):
            return cls()
        rules = []
        for r in data.get("rules", []) or []:
            if not isinstance(r, dict):
                continue
            kind, pattern = r.get("kind"), r.get("pattern")
            if not isinstance(kind, str) \
                    or not isinstance(pattern, str) \
                    or not pattern.strip():
                continue
            hits = r.get("hits", 0)
            # 手編集等で重複したルールは1件に寄せる（NG管理で
            # 1件消すと同パターンが全部消える混乱を避ける）
            normalized = normalize_ng_pattern(kind, pattern)
            if any(existing.kind == kind
                   and normalize_ng_pattern(
                       kind, existing.pattern) == normalized
                   for existing in rules):
                continue
            rules.append(NGRule(
                kind, pattern,
                hits if isinstance(hits, int)
                and not isinstance(hits, bool) else 0))
        return cls(rules=rules,
                   transparent=bool(data.get("transparent", False)))

    # --- Jane Style の NG*.txt 形式（1行1件）との相互運用 ---
    _JANE_FILES = {"name": "NGnames.txt", "mail": "NGaddrs.txt",
                   "word": "NGwords.txt", "id": "NGid.txt",
                   "ex": "NGEx.txt", "thread": "NGThread.txt",
                   "url": "NGurls.txt", "be": "NGbe.txt"}

    def export_jane_txt(self, folder: str | Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        # 先に全ファイル分を一時ファイルへ書き切ってから置き換える。
        # 途中で失敗しても一部だけ新しい内容にならないようにする
        staged: list[tuple[Path, Path]] = []
        try:
            for kind, filename in self._JANE_FILES.items():
                patterns = [normalize_ng_pattern(kind, r.pattern)
                            for r in self.rules if r.kind == kind]
                patterns = [p for p in patterns
                            if p and "\n" not in p and "\r" not in p]
                # 0件の種別も空ファイルで上書きする。旧ファイルを
                # 残すと、削除したはずのNGが取り込みで復活する
                tmp = folder / f"{filename}.tmp"
                tmp.write_text(
                    "\n".join(patterns) + "\n" if patterns else "",
                    encoding="utf-8")
                staged.append((tmp, folder / filename))
            for tmp, target in staged:
                os.replace(tmp, target)
        except OSError:
            for tmp, _target in staged:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def import_jane_txt(self, folder: str | Path) -> int:
        folder = Path(folder)
        # 先に全ファイルを読んでから反映する。途中で読めない
        # ファイルがあると、部分取り込みだけが残ってNG管理を
        # 閉じたときに保存されてしまうため
        pending: list[tuple[str, str]] = []
        for kind, filename in self._JANE_FILES.items():
            p = folder / filename
            if not p.exists():
                continue
            raw = p.read_bytes()
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                # Jane 由来の NG*.txt は Shift_JIS のことがある
                text = raw.decode("cp932", errors="replace")
            for line in text.splitlines():
                line = line.strip()
                if line:
                    pending.append((kind, line))
        added = 0
        for kind, line in pending:
            before = len(self.rules)
            self.add(kind, line)
            added += len(self.rules) - before
        return added


NG_WORD_MAX = 100

# 名無し等の共通名（登録すると多くのレスが消える）
_GENERIC_NAME_PREFIXES = (
    "名無し", "名なし", "以下、名無し", "以下、名なし",
    "名無しさん", "名なしさん", "774", "あぼーん",
)
# 板の既定名の実例。NGネームは部分一致なので、この一部
# （「名」「無し」「転載禁止」「さん」等）を登録しても
# 共通名のレス全部に当たる。実例の部分文字列は確認対象にする
_GENERIC_NAME_EXAMPLES = (
    "名無しさん@転載禁止",
    "名無しさん＠お腹いっぱい。",
    "以下、名無しにかわりましてVIPがお送りします",
    "風吹けば名無し",
    "774@転載禁止",
)


def is_generic_ng_name(name: str) -> bool:
    """名無し等の共通名か。トリップ付きは個別扱い（False）。

    NGネーム判定は部分一致（NGRule.matches）なので、共通名
    そのものでなくても、その部分文字列や2文字以下の短い名前は
    多くの名前に当たる。禁止ではなく確認対象として True にする。
    """
    # <b>名無しさん</b> のようなタグ付きでもすり抜けないよう
    # タグを除いてから判定する
    text = clean_ng_name(name)
    if not text:
        return True
    if "◆" in text:
        return False  # トリップ付きは個別扱い
    compact = re.sub(r"[\s・･]+", "", text)
    lowered = compact.lower()
    if "名無し" in compact or "名なし" in compact \
            or compact.startswith(_GENERIC_NAME_PREFIXES) \
            or lowered.startswith(("anonymous", "nanashi")) \
            or compact.startswith("デフォルト"):
        # ★付きでも共通名そのものなら確認対象（キャップ名の
        # 個別性より、既定名のすり抜け防止を優先する）
        return True
    if "★" in text:
        return False
    if len(compact) <= 2:
        return True
    return any(compact in example
               for example in _GENERIC_NAME_EXAMPLES)


def ng_pattern_broad(kind: str, pattern: str) -> bool:
    """広範囲に当たるため登録前に確認すべきパターンか。

    NGワード・NGメール・NGThread は部分一致なので、1〜2文字や
    「sage」のような共通文字列はほぼ全レス／全スレに当たる。
    正規表現は空文字列に一致するもの（.* 等）が該当する。
    名前は is_generic_ng_name が別途見る。
    """
    pattern = normalize_ng_pattern(kind, pattern)
    if not pattern:
        return False
    if kind == "url":
        from .imagemask import url_ng_pattern_broad
        return url_ng_pattern_broad(pattern)
    if kind in ("word", "mail", "thread"):
        compact = re.sub(r"\s+", "", pattern)
        if len(compact) <= 2:
            return True
        return kind == "mail" and compact.lower() == "sage"
    if kind == "regex":
        try:
            return re.search(pattern, "") is not None
        except re.error:
            return False
    return False


def ng_pattern_error(kind: str, pattern: str) -> str:
    """絶対に当たらない NG パターンなら理由、問題なければ空文字。

    右クリック経路は対象が実在するので通常ここに来ないが、
    NG追加ダイアログ・NG管理の手入力や NG*.txt 取り込みでは
    「ID:???」「壊れた正規表現」等を登録できてしまい、
    「追加しました」と出るのに永遠に当たらない。
    """
    if "\n" in (pattern or "") or "\r" in (pattern or ""):
        # NG*.txt は1行1件。改行入りは書き出しで別ルールに割れる
        # （word 正規化で空白に潰れる前に見る）
        return "改行を含むパターンは登録できません"
    pattern = normalize_ng_pattern(kind, pattern)
    if not pattern:
        return "対象が空です"
    if kind == "id":
        if set(pattern) == {"?"}:
            return "IDなし（ID:???）は登録できません"
        # 実在レス由来のIDは文字種で弾かない（外部板等で想定外の
        # 文字を含むことがある）。空白と [何回目/総数] の括弧だけ
        # は、IDそのものではあり得ないので弾く
        if any(c.isspace() for c in pattern) \
                or "[" in pattern or "]" in pattern \
                or not any(c.isalnum() for c in pattern):
            return "IDとして読めない文字列です"
    elif kind == "be":
        if not pattern.isdigit() or len(pattern) > 20:
            return "BE基礎番号（数字）として読めない文字列です"
    elif kind == "url":
        from .imagemask import url_ng_pattern_error
        return url_ng_pattern_error(pattern)
    elif kind == "regex":
        try:
            re.compile(pattern)
        except re.error as e:
            return f"正規表現が壊れています（{e}）"
    elif kind == "ex":
        for cond in pattern.split("&"):
            cond_kind, sep, cond_pat = cond.partition(":")
            if not sep or cond_kind.strip() not in (
                    "name", "mail", "id", "be", "word", "url",
                    "regex", "thread") or not cond_pat.strip():
                return "NGEx の条件が読めません"
            error = ng_pattern_error(
                cond_kind.strip(), cond_pat.strip())
            if error:
                return error
    return ""


def normalize_ng_word(selected: str) -> tuple[str, str]:
    """選択文字列を NGワード用に整理する。(pattern, error) を返す。

    前後空白を除去し、改行を含む選択は最初の非空行だけ使う
    （NGwords.txt は1行1件のため）。長すぎる選択は error。
    """
    text = (selected or "").replace("\u2029", "\n") \
        .replace("\u2028", "\n").replace("\u00a0", " ") \
        .replace("\ufffc", "")  # インライン画像等の置換文字
    lines = [line.strip() for line in text.splitlines()
             if line.strip()]
    if not lines:
        return "", "選択が空白のみ"
    pattern = _collapse_ws(lines[0])
    if pattern == "あぼーん":
        # あぼーん表示の選択は元の本文を指していない。登録すると
        # 本文に「あぼーん」を含む無関係なレスが消える
        return "", "あぼーん表示は登録できません"
    if len(pattern) > NG_WORD_MAX:
        return "", f"選択が長すぎます（{NG_WORD_MAX}文字まで）"
    return pattern, ""


# ID 本体は英数字と +/._-= 程度。「ID:abcd1234です」「「ID:abcd1234」」
# のような選択で後ろの日本語・句読点まで ID に含めないよう、
# ID に使われる文字だけを取る
_ID_SELECTION_RE = re.compile(
    r"(?<![A-Za-z0-9])ID:([A-Za-z0-9+/._=-]+)", re.IGNORECASE)
_ID_NONE_RE = re.compile(r"(?<![A-Za-z0-9])ID:\?+", re.IGNORECASE)
_BARE_ID_RE = re.compile(r"^[A-Za-z0-9+/._=-]{6,32}$")


def ng_id_from_selection(selected: str) -> tuple[str, str]:
    """選択文字列から NGID を取り出す。(ident, error) を返す。

    「ID:xxxx」形式（[1/2] 等が続いても可）と、IDらしい
    文字列だけの選択を受ける。ID:??? は IDなしとして error。
    IDらしくない選択は ("", "")（項目自体を出さない）。
    """
    text = (selected or "").strip()
    m = _ID_SELECTION_RE.search(text)
    if m and any(c.isalnum() for c in m.group(1)):
        # 直後にID文字でないASCII記号が続く場合（ID:abcd!efg）は
        # 切り詰めた別IDを登録しかねないので項目を無効化する。
        # 日本語・括弧・句読点が続く通常の選択はそのまま受ける
        rest = text[m.end():]
        if len(rest) > 1 and rest[0].isascii() \
                and not rest[0].isspace() \
                and rest[0] not in "[](){}<>,\"'" \
                and rest[1].isascii() and rest[1].isalnum():
            return "", "IDとして読めません"
        # 文末の「ID:abcd1234.」のピリオドは ID の一部ではない
        return m.group(1).rstrip("."), ""
    if _ID_NONE_RE.search(text):
        return "", "IDなし（ID:???）"
    # 素の文字列は、英字だけの通常ワード（password 等）や
    # 日付（2026/12/18）・数字だけを ID と誤認しないよう、
    # 英字と数字の両方を含むものだけ受ける（ID: 付きの選択や
    # レス番・ID右クリックはこの制限を受けない）
    if _BARE_ID_RE.match(text) \
            and any(c.isalpha() for c in text) \
            and any(c.isdigit() for c in text):
        return text, ""
    return "", ""


def ng_be_from_selection(selected: str) -> tuple[str, str]:
    """選択文字列からBE基礎番号を取り出す。(number, error)。

    「BE:662593167-2BP(2000)」形式を受ける。素の数字だけは
    レス番等と区別できないので受けない。BEらしくない選択は
    ("", "")（項目自体を出さない）。

    判定は日付欄のBE抽出（skin.extract_be）と共通にする。
    選択専用の緩い正規表現だと、ID値の中の BE:番号
    （ID:abc/BE:123）や壊れた接尾辞（BE:123-2BP(2000)abc）の
    途中までを拾い、別人の基礎番号を登録しかねない。
    """
    from .skin import extract_be
    found = extract_be(selected or "")
    if found:
        return found[0].lstrip("0") or "0", ""
    if re.search(r"(?<![A-Za-z0-9_:])BE:", selected or "",
                 re.IGNORECASE):
        return "", "BE基礎番号として読めません"
    return "", ""
