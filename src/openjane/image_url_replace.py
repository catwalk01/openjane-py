"""ImageViewURLReplace.dat — ビューアへ送るURLの補正。

書式（1行1件、タブ区切り）:
    検索文字列[tab]補正文字列[tab]リファラ文字列[tab]
    動作制御パラメータ[tab]抽出文字列

検索文字列は正規表現。補正・リファラ・抽出文字列では
$0/$&（マッチ全体）、$1〜（検索文字列の括弧）、
$EXTRACT/$EXTRACT1〜（抽出文字列の括弧）を使える。
補正文字列を省略した行にマッチしたリンクは開かず、
理由を表示する（ブラクラ抑止等の既存 dat の使い方）。

動作制御パラメータ:
    $EXTRACACHE  キャッシュがあればビューア、無ければ
                 3列目で置換したURLを外部ブラウザで開く。
                 ビューアはサーバーへアクセスしない。
                 全て開く系では画像として扱う。
    $VIEWER      拡張子によらずビューアで開く。
                 全て開く系でも画像として扱う。
    $VIEWNOIMAGE 拡張子によらずビューアで開くが、全て
                 開く系では実際の拡張子で判断する。
    $FLASH       FLASHとして扱う（現代環境では再生せず
                 外部ブラウザへ渡す）。全て開く系では
                 非画像のビューアファイル。
    $BREAK       この行で置換を終え、以降の行を見ない。
    $NOBREAK     <$BREAK> 既定でも以降の行を続ける。
    $NOEXTCTRL   拡張子に影響しない行として、サムネイル
                 認識・全て開く系の判定ではスキップして
                 高速化する（開く／取得時は適用する）。
    $EXTCTRL     $NOEXTCTRL の逆（既定）。
    $EXTRACT     3列目（リファラ文字列）のURLを取得し、
                 5列目の正規表現で本文からURL等を抽出して
                 補正文字列の $EXTRACTn に入れる。

先頭（最初のルールより前）の行に <$NOEXTCTRL> /
<$EXACTMODE> / <$BREAK> を書くと既定値を変えられる。
<$EXACTMODE> は $NOEXTCTRL のスキップを無効にする。

複数のサーバーにマッチし得る正規表現（ホストが固定
されていないもの）にはリファラを送らない。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import urljoin, urlparse

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
              ".avif")
_PARAMS = {
    "EXTRACACHE", "VIEWER", "BREAK", "VIEWNOIMAGE",
    "NOEXTCTRL", "EXTCTRL", "FLASH", "NOBREAK", "EXTRACT",
}
_PARAM_RE = re.compile(r"\$([A-Z]+)")
_REF_RE = re.compile(
    r"\$(?:EXTRACT(\d*)|&|(\d+)|\{([^}]+)\}|\$)")
_COMMENT_PREFIXES = ("//", ";", ">")
# 巨大dat・破滅的正規表現で描画（GUIスレッド）が固まらない
# ようの上限。既存datは通常数百〜数千行に収まる
_MAX_DAT_BYTES = 4 * 1024 * 1024
_MAX_RULES = 10000


def _has_nested_quantifier(pattern: str) -> bool:
    """(a+)+ のような入れ子量指定子（破滅的バックトラック）か。

    括弧グループの中に + / * / {m,} があり、そのグループ
    自体にも量指定子が付く形を検出する。文字クラスと
    エスケープは読み飛ばす保守的な判定。
    """
    stack: list[bool] = []  # 各グループ内に量指定子があるか
    i = 0
    text = pattern or ""
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "[":
            end = text.find("]", i + 1)
            i = len(text) if end < 0 else end + 1
            continue
        if ch == "(":
            stack.append(False)
        elif ch == ")":
            inner = stack.pop() if stack else False
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if inner and nxt and nxt in "+*":
                return True
            if inner and nxt == "{":
                close = text.find("}", i + 2)
                if close > 0 and "," in text[i + 2:close]:
                    return True
            if stack and inner:
                stack[-1] = True
        elif ch in "+*":
            if stack:
                stack[-1] = True
        elif ch == "{" and stack:
            close = text.find("}", i + 1)
            if close > 0 and "," in text[i + 1:close]:
                stack[-1] = True
        i += 1
    return False


def _is_image_path(url: str) -> bool:
    try:
        path = urlparse(url or "").path or ""
    except ValueError:
        return False
    return path.lower().endswith(IMAGE_EXTS)


def _normalize_url(url: str) -> str:
    """スキームとホストだけ小文字化する（パスは保持）。"""
    text = (url or "").strip()
    match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*://)([^/?#]*)(.*)$",
                     text, re.DOTALL)
    if not match:
        return text
    authority = match.group(2)
    if "@" in authority:
        # userinfo（パスワード含む）の大小は変えない
        userinfo, _, hostport = authority.rpartition("@")
        authority = userinfo + "@" + hostport.lower()
    else:
        authority = authority.lower()
    return match.group(1).lower() + authority + match.group(3)


def _expand(template: str, match: re.Match | None,
            extract_match: re.Match | None = None) -> str:
    """$1 / $& / $EXTRACT1 等を展開する。範囲外は空文字。"""
    def group_of(m: re.Match | None, key) -> str:
        if m is None:
            return ""
        try:
            value = m.group(key)
        except (IndexError, re.error):
            return ""
        return value or ""

    def repl(m: re.Match) -> str:
        token = m.group(0)
        if token == "$$":
            return "$"
        if token == "$&":
            return group_of(match, 0)
        if m.group(1) is not None or token.startswith("$EXTRACT"):
            digits = m.group(1) or ""
            if digits:
                return group_of(extract_match, int(digits))
            # $EXTRACT は括弧が1つだけなら $EXTRACT1 の省略。
            # 括弧が複数あっても先頭を指す既存 dat が多い。
            if extract_match is not None \
                    and extract_match.re.groups >= 1:
                return group_of(extract_match, 1)
            return group_of(extract_match, 0)
        if m.group(2) is not None:
            return group_of(match, int(m.group(2)))
        if m.group(3) is not None:
            name = m.group(3)
            return group_of(match, int(name) if name.isdigit()
                            else name)
        return token

    return _REF_RE.sub(repl, template or "")


def _single_server_host(pattern: str) -> str:
    """正規表現が単一ホストに固定されていればそのホスト。

    固定されていない（複数サーバーに当たり得る）場合は
    空文字を返し、リファラを送らない判断に使う。
    """
    text = (pattern or "").strip()
    # 最上位の選択肢（a|b）があると別ホストにも当たり得る
    depth = 0
    escaped = False
    in_class = False
    for pos, ch in enumerate(text):
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif not in_class and ch == "(":
            depth += 1
        elif not in_class and ch == ")":
            depth = max(0, depth - 1)
        elif not in_class and ch == "|" and depth == 0:
            return ""
        elif not in_class and ch == "|" and depth == 1 \
                and "://" in text[pos:pos + 40]:
            # (http://a/…|http://b/…) の形も別ホストに当たる
            return ""
    if text.startswith("^"):
        text = text[1:]
    # (http://host/...) のように括弧で始まる形も受ける
    text = text.lstrip("(")
    if text.startswith("^"):
        text = text[1:]
    match = re.match(
        r"(?:https\?|https|http)://([^/?#]+)", text,
        re.IGNORECASE)
    if not match:
        return ""
    host = match.group(1)
    # ポート指定の :数字 はホストの一部として許す
    host = re.sub(r":\d+$", "", host)
    unescaped = host.replace("\\.", ".").replace("\\-", "-")
    if not re.fullmatch(r"[A-Za-z0-9.-]+", unescaped):
        return ""
    if "." not in unescaped and unescaped != "localhost":
        return ""
    return unescaped.lower()


def _literal_host_prefilter(pattern: str) -> str:
    """高速化用のホスト候補（一致しなければ確実に不一致）。

    ^https?://literal-host/ の形だけを対象にする保守的な
    判定で、それ以外は空文字（スキップしない）。
    """
    text = (pattern or "").strip()
    if not text.startswith("^"):
        return ""
    return _single_server_host(text)


@dataclass
class ExtractStep:
    """$EXTRACT: ページ取得後に抽出して補正を続ける。"""
    page_url: str
    pattern_template: str
    replacement_template: str
    referer_template: str
    match: re.Match = field(repr=False, compare=False)
    next_rule_index: int = 0
    line_no: int = 0


@dataclass
class ImageTarget:
    """補正結果。url が取得・表示先、original_url が元リンク。"""
    original_url: str
    url: str
    referer: str = ""
    matched: bool = False
    blocked: bool = False
    reason: str = ""
    viewer: bool = False
    view_no_image: bool = False
    extracache: bool = False
    flash: bool = False
    external_url: str = ""
    extract: ExtractStep | None = None
    # $EXTRACT 経由で確定したか（元URLキャッシュキーの要否）
    via_extract: bool = False
    rule_lines: tuple[int, ...] = ()
    # 続きのルール適用で引き継ぐ状態
    _explicit_referer: str = field(default="", repr=False)
    _referer_suppressed: bool = field(default=False, repr=False)

    @property
    def is_image(self) -> bool:
        return _is_image_path(self.url)

    @property
    def needs_extract(self) -> bool:
        return self.extract is not None

    def opens_in_viewer(self) -> bool:
        return not self.blocked and (
            self.viewer or self.view_no_image or self.extracache
            or self.flash or self.is_image or self.needs_extract)

    def all_open_kind(self) -> str:
        """全て開く系での扱い: image / viewer_file / none。"""
        if self.blocked:
            return "none"
        if self.flash:
            return "viewer_file"
        if self.extracache or self.viewer or self.needs_extract:
            return "image"
        if self.view_no_image:
            return "image" if self.is_image else "none"
        return "image" if self.is_image else "none"

    def thumbnail_kind(self) -> str:
        """サムネイル埋め込みの扱い。"""
        if self.blocked:
            return "blocked"
        if self.flash:
            return "flash"
        if self.all_open_kind() == "image" or self.needs_extract:
            return "image"
        return "none"


@dataclass
class _Rule:
    pattern: str
    replacement: str | None
    referer_template: str
    params: frozenset
    extract_pattern: str
    line_no: int
    regex: re.Pattern = field(repr=False, compare=False)
    noextctrl: bool = False
    break_after: bool = False
    host_prefilter: str = ""
    single_host: str = ""


def _decode_dat(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace")


class ImageURLReplacer:
    """ImageViewURLReplace.dat のルール集合。"""

    def __init__(self, rules=(), errors=(), *,
                 exact_mode: bool = False, source: str = "",
                 version: str = ""):
        self.rules = list(rules)
        self.errors = list(errors)
        self.exact_mode = exact_mode
        self.source = source
        self.version = version or hashlib.sha256(
            "\n".join(r.pattern for r in self.rules)
            .encode("utf-8", "replace")).hexdigest()
        self._cache: dict[tuple[str, str], ImageTarget] = {}

    def __bool__(self) -> bool:
        return bool(self.rules)

    @classmethod
    def parse(cls, text: str, source: str = "") \
            -> "ImageURLReplacer":
        rules: list[_Rule] = []
        errors: list[str] = []
        default_noextctrl = False
        default_break = False
        exact_mode = False
        seen_rule = False
        for line_no, raw_line in enumerate(
                (text or "").splitlines(), start=1):
            line = raw_line.rstrip("\r\n")
            if not line.strip():
                continue
            stripped = line.lstrip()
            if stripped.startswith(_COMMENT_PREFIXES):
                continue
            if not seen_rule and stripped.startswith("<"):
                tokens = re.findall(r"<\$([A-Z]+)>", stripped)
                if tokens and re.fullmatch(
                        r"(?:<\$[A-Z]+>)+", stripped.strip()):
                    for token in tokens:
                        if token == "NOEXTCTRL":
                            default_noextctrl = True
                        elif token == "EXACTMODE":
                            exact_mode = True
                        elif token == "BREAK":
                            default_break = True
                        else:
                            errors.append(
                                f"{line_no}行目: 未知の既定値"
                                f" <${token}> を無視しました")
                    continue
            seen_rule = True
            parts = line.split("\t")
            pattern = parts[0].strip()
            if not pattern:
                errors.append(
                    f"{line_no}行目: 検索文字列が空のため"
                    "スキップしました")
                continue
            replacement = parts[1] if len(parts) >= 2 else None
            if replacement is not None and replacement == "":
                replacement = None  # 省略 = 開かない
            referer_template = parts[2] if len(parts) >= 3 else ""
            param_text = parts[3] if len(parts) >= 4 else ""
            extract_pattern = "\t".join(parts[4:]) \
                if len(parts) >= 5 else ""
            params: set[str] = set()
            noextctrl = default_noextctrl
            break_after = default_break
            for token in _PARAM_RE.findall(param_text or ""):
                if token not in _PARAMS:
                    errors.append(
                        f"{line_no}行目: 未知のパラメータ"
                        f" ${token} を無視しました")
                    continue
                params.add(token)
                if token == "NOEXTCTRL":
                    noextctrl = True
                elif token == "EXTCTRL":
                    noextctrl = False
                elif token == "BREAK":
                    break_after = True
                elif token == "NOBREAK":
                    break_after = False
            if params & {"VIEWER", "EXTRACACHE", "VIEWNOIMAGE"}:
                # 仕様: これらでは $NOEXTCTRL は無視される
                noextctrl = False
            if "EXTRACT" in params and not extract_pattern:
                errors.append(
                    f"{line_no}行目: $EXTRACT ですが抽出文字列"
                    "（5列目）が無いためスキップしました")
                continue
            if len(rules) >= _MAX_RULES:
                errors.append(
                    f"{line_no}行目以降: ルール数が上限"
                    f"（{_MAX_RULES}件）を超えたため"
                    "読み込みを打ち切りました")
                break
            if _has_nested_quantifier(pattern) or (
                    extract_pattern
                    and _has_nested_quantifier(extract_pattern)):
                errors.append(
                    f"{line_no}行目: 入れ子の量指定子"
                    "（(a+)+ のような形）は描画が固まる"
                    "おそれがあるためスキップしました")
                continue
            try:
                # Delphi式の名前付きグループ (?<name>...) も受ける
                regex = re.compile(re.sub(
                    r"\(\?<([A-Za-z_]\w*)>", r"(?P<\1>",
                    pattern))
            except re.error as e:
                errors.append(
                    f"{line_no}行目: 正規表現が不正なため"
                    f"スキップしました: {e}")
                continue
            rules.append(_Rule(
                pattern=pattern,
                replacement=replacement,
                referer_template=referer_template,
                params=frozenset(params),
                extract_pattern=extract_pattern,
                line_no=line_no,
                regex=regex,
                noextctrl=noextctrl,
                break_after=break_after,
                host_prefilter=_literal_host_prefilter(pattern),
                single_host=_single_server_host(pattern)))
        version = hashlib.sha256(
            (text or "").encode("utf-8", "replace")).hexdigest()
        return cls(rules, errors, exact_mode=exact_mode,
                   source=source, version=version)

    @classmethod
    def load(cls, path: str | Path) -> "ImageURLReplacer":
        p = Path(path)
        try:
            if p.stat().st_size > _MAX_DAT_BYTES:
                return cls(errors=[
                    "ImageViewURLReplace.dat が大きすぎるため"
                    f"読み込みませんでした（上限"
                    f"{_MAX_DAT_BYTES // (1024 * 1024)}MB）"],
                    source=str(p))
            raw = p.read_bytes()
        except FileNotFoundError:
            return cls(source=str(p))
        except OSError as e:
            return cls(errors=[
                f"ImageViewURLReplace.dat を読めませんでした: {e}"],
                source=str(p))
        return cls.parse(_decode_dat(raw), source=str(p))

    # --- 補正 -----------------------------------------------------

    def resolve(self, url: str, purpose: str = "open") \
            -> ImageTarget:
        """URLを補正する。

        purpose="classify" はサムネイル認識・全て開く系の
        判定用で、$NOEXTCTRL の行をスキップする
        （<$EXACTMODE> のときはスキップしない）。
        purpose="open" は実際に開く／取得するとき用で
        全行を適用する。
        """
        original = (url or "").strip()
        key = (original, purpose)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        target = ImageTarget(original_url=original, url=original)
        if original.lower().startswith(("http://", "https://")):
            target = self._apply_rules(
                target, _normalize_url(original), 0, purpose)
        if len(self._cache) > 4000:
            self._cache.clear()
        self._cache[key] = target
        return target

    def _apply_rules(self, target: ImageTarget, current: str,
                     start_index: int, purpose: str) -> ImageTarget:
        skip_noextctrl = purpose == "classify" \
            and not self.exact_mode
        current_host: str | None = None
        for index in range(start_index, len(self.rules)):
            rule = self.rules[index]
            if skip_noextctrl and rule.noextctrl \
                    and rule.replacement is not None:
                # 開かない行（補正省略）は判定時も効かせる
                continue
            if rule.host_prefilter:
                if current_host is None:
                    try:
                        current_host = (
                            urlparse(current).hostname
                            or "").lower()
                    except ValueError:
                        current_host = ""
                if current_host != rule.host_prefilter:
                    continue
            match = rule.regex.search(current)
            if match is None:
                continue
            target = replace(
                target, matched=True,
                rule_lines=target.rule_lines + (rule.line_no,))
            if rule.replacement is None:
                return replace(
                    target, url=current, blocked=True,
                    reason=("ImageViewURLReplace.dat の"
                            f"{rule.line_no}行目にマッチしたため"
                            "開きません（補正文字列が省略されて"
                            "います）"),
                    extract=None)
            params = rule.params
            if "EXTRACACHE" in params:
                target = replace(target, extracache=True,
                                 viewer=False)
            elif "VIEWER" in params:
                target = replace(target, viewer=True)
            if "VIEWNOIMAGE" in params:
                target = replace(target, view_no_image=True)
            if "FLASH" in params:
                target = replace(target, flash=True)
            # リファラ: 明示があればそれ、無ければ補正後URLと
            # 同じもの。複数サーバーに当たり得る行では送らない
            if not rule.single_host or match.start() > 0:
                # 複数サーバーに当たり得る行と、他ホストURLの
                # クエリ内等への部分一致ではリファラを送らない
                target = replace(
                    target, _explicit_referer="",
                    _referer_suppressed=True)
            elif rule.referer_template:
                target = replace(
                    target,
                    _explicit_referer=_expand(
                        rule.referer_template, match),
                    _referer_suppressed=False)
            if "EXTRACT" in params:
                page_url = _expand(
                    rule.referer_template or "$&", match)
                if not page_url.lower().startswith(
                        ("http://", "https://")):
                    return replace(
                        target, url=current, blocked=True,
                        reason=("ImageViewURLReplace.dat の"
                                f"{rule.line_no}行目の抽出元URLが"
                                "http(s)ではないため開きません: "
                                f"{page_url}"),
                        extract=None)
                if "EXTRACACHE" in params:
                    external = page_url
                    target = replace(
                        target, external_url=external)
                step = ExtractStep(
                    page_url=page_url,
                    pattern_template=rule.extract_pattern,
                    replacement_template=rule.replacement,
                    referer_template=rule.referer_template,
                    match=match,
                    next_rule_index=index + 1
                    if not rule.break_after else len(self.rules),
                    line_no=rule.line_no)
                return replace(target, url=current, extract=step,
                               referer=self._final_referer(
                                   target, current))
            new_url = self._substitute(
                current, match, rule.replacement)
            if "EXTRACACHE" in params:
                # 3列目はキャッシュが無いときに外部ブラウザで
                # 開くURL（通常のリファラの位置）
                external = _expand(
                    rule.referer_template, match) \
                    if rule.referer_template else new_url
                if not external.lower().startswith(
                        ("http://", "https://")):
                    external = new_url
                target = replace(target, external_url=external)
            new_current = _normalize_url(new_url)
            if not rule.referer_template:
                # 連鎖で別ホストへ移ったら、前の行の明示
                # リファラを新しいホストへ送らない
                try:
                    old_host = (urlparse(current).hostname
                                or "").lower()
                    new_host = (urlparse(new_current).hostname
                                or "").lower()
                except ValueError:
                    old_host = new_host = ""
                if old_host and new_host and old_host != new_host:
                    target = replace(
                        target, _explicit_referer="",
                        _referer_suppressed=False)
            current = new_current
            current_host = None
            target = replace(target, url=current)
            if rule.break_after:
                break
        if target.matched and not current.lower().startswith(
                ("http://", "https://")):
            # 「おまんちん」のような非URLへの置換は開かない
            return replace(
                target, url=current, blocked=True,
                reason=("ImageViewURLReplace.dat で補正した"
                        "結果がURLではないため開きません: "
                        f"{current}"),
                extract=None)
        return replace(target, url=current,
                       referer=self._final_referer(target, current))

    @staticmethod
    def _final_referer(target: ImageTarget, current: str) -> str:
        if target._referer_suppressed:
            return ""
        if target._explicit_referer:
            return target._explicit_referer
        # マッチした行でリファラ省略時は補正後URLと同一
        return current if target.matched else ""

    @staticmethod
    def _substitute(current: str, match: re.Match,
                    template: str,
                    extract_match: re.Match | None = None) -> str:
        """補正文字列を当てる。

        テンプレートがURL全体の形（スキーム付き、または
        $EXTRACT 参照を含む）なら全体を置き換え、そうで
        なければマッチした部分だけを置き換える
        （\\.html$ → .jpg のような書き方に対応）。
        """
        expanded = _expand(template, match, extract_match)
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", expanded) \
                or "$EXTRACT" in template \
                or expanded == match.group(0):
            return expanded
        return current[:match.start()] + expanded \
            + current[match.end():]

    def apply_extract(self, target: ImageTarget, page_text: str,
                      purpose: str = "open") -> ImageTarget:
        """$EXTRACT の抽出結果を当てて補正を続ける。"""
        step = target.extract
        if step is None:
            return target
        pattern = _expand(step.pattern_template, step.match)
        if _has_nested_quantifier(pattern):
            return replace(
                target, extract=None, blocked=True,
                reason=(f"ImageViewURLReplace.dat の"
                        f"{step.line_no}行目の抽出正規表現に"
                        "入れ子の量指定子があるため開きません"))
        try:
            regex = re.compile(pattern, re.IGNORECASE | re.DOTALL)
        except re.error as e:
            return replace(
                target, extract=None, blocked=True,
                reason=(f"ImageViewURLReplace.dat の"
                        f"{step.line_no}行目の抽出正規表現が"
                        f"不正です: {e}"))
        match = regex.search(page_text or "")
        if match is None:
            return replace(
                target, extract=None, blocked=True,
                reason=(f"ImageViewURLReplace.dat の"
                        f"{step.line_no}行目で抽出できません"
                        "でした（ページ内に一致がありません）"))
        new_url = self._substitute(
            target.url, step.match, step.replacement_template,
            extract_match=match)
        if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", new_url):
            # 相対・プロトコル相対の抽出結果は抽出元基準で解決
            new_url = urljoin(step.page_url, new_url)
        # 抽出元ページがリファラになる（明示リファラが
        # 抽出ページそのものの場合を含む）
        continued = replace(
            target, extract=None, via_extract=True,
            url=_normalize_url(new_url),
            _explicit_referer=step.page_url
            if not target._referer_suppressed else "",
            _referer_suppressed=target._referer_suppressed)
        return self._apply_rules(
            continued, continued.url, step.next_rule_index,
            purpose)


def decode_page_text(body: bytes) -> str:
    """抽出対象ページの本文を文字列化する（charset推定）。"""
    head = (body or b"")[:4096].decode("ascii", errors="ignore")
    match = re.search(
        r"charset=[\"']?\s*([A-Za-z0-9._-]+)", head, re.IGNORECASE)
    encodings = []
    if match:
        encodings.append(match.group(1))
    encodings += ["utf-8", "cp932"]
    for encoding in encodings:
        try:
            return (body or b"").decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return (body or b"").decode("cp932", errors="replace")


def fetch_target_image(target: ImageTarget, cache_dir,
                       proxy: str, fetch_fn, cache_path_fn,
                       replacer: ImageURLReplacer | None = None,
                       allow_cache_write: bool = True):
    """補正済みターゲットの画像を取得する（ワーカースレッド用）。

    戻り値は (FetchResult, キャッシュから読んだか, 最終ターゲット)。
    $EXTRACACHE ではサーバーへ一切アクセスせず、キャッシュが
    無ければ理由付きで失敗を返す。$EXTRACT では抽出元ページを
    取得してから画像を取得する（最大3段）。
    キャッシュは補正後URLと元URLの両方で引けるよう保存する。
    """
    from .net import FetchResult

    def read_cache(url: str) -> bytes:
        if cache_dir is None or not url:
            return b""
        try:
            return cache_path_fn(cache_dir, url).read_bytes()
        except OSError:
            return b""

    def write_cache(url: str, body: bytes) -> None:
        if cache_dir is None or not body or not allow_cache_write:
            return
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path_fn(cache_dir, url).write_bytes(body)
        except OSError:
            pass

    current = target
    for _ in range(4):
        if current.blocked:
            return (FetchResult(status=0, body=b"",
                                error=current.reason),
                    False, current)
        if current.needs_extract:
            # 抽出結果が変わり得るので、元URLのキャッシュが
            # あればページ取得自体を省く
            body = read_cache(current.original_url)
            if body:
                return FetchResult(status=200, body=body), True, \
                    current
            if current.extracache:
                return (FetchResult(
                    status=0, body=b"",
                    error="キャッシュがありません"
                    "（$EXTRACACHE のためサーバーへは"
                    "アクセスしません）"), False, current)
            step = current.extract
            page = fetch_fn(step.page_url, proxy=proxy)
            if page.status != 200:
                return (FetchResult(
                    status=page.status, body=b"",
                    error=page.error or
                    f"抽出元ページを取得できませんでした"
                    f"（{step.page_url}）"), False, current)
            if replacer is None:
                return (FetchResult(
                    status=0, body=b"",
                    error="$EXTRACT を処理できませんでした"),
                    False, current)
            current = replacer.apply_extract(
                current, decode_page_text(page.body))
            continue
        body = read_cache(current.url)
        if not body and (current.extracache
                         or current.via_extract):
            # 元URLキーで引くのは $EXTRACACHE（旧キャッシュ
            # 互換）と $EXTRACT 経由だけ。通常補正で元URLを
            # 引くと別ルールの直リンクと衝突する
            body = read_cache(current.original_url)
        if body:
            return FetchResult(status=200, body=body), True, current
        if current.extracache:
            return (FetchResult(
                status=0, body=b"",
                error="キャッシュがありません"
                "（$EXTRACACHE のためサーバーへは"
                "アクセスしません）"), False, current)
        if current.flash:
            return (FetchResult(
                status=0, body=b"",
                error="FLASHはビューアで再生できません"),
                False, current)
        result = fetch_fn(current.url, proxy=proxy,
                          referer=current.referer)
        if result.status == 200 and result.body:
            write_cache(current.url, result.body)
            if current.via_extract \
                    and current.original_url != current.url:
                write_cache(current.original_url, result.body)
        return result, False, current
    return (FetchResult(status=0, body=b"",
                        error="$EXTRACT の段数が多すぎます"),
            False, current)
