"""NG・あぼーん — レスのフィルタリング。

旧 OpenJane の NG 機能に対応。NG に当たったレスは「あぼーん」として
本文を伏せて表示する（透明あぼーん＝完全非表示も選択可）。
ルールは JSON に保存する。
"""

from __future__ import annotations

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
    """
    return _TAG_RE.sub("", name or "").strip()


def normalize_ng_pattern(kind: str, pattern: str) -> str:
    """種別ごとの登録パターン正規化（重複判定・保存・書き出し共通）。"""
    pattern = (pattern or "").strip()
    if kind == "name":
        return clean_ng_name(pattern)
    if kind == "id" and pattern[:3].lower() == "id:":
        # NGid.txt や手入力の「ID:xxxx」形式も素の ID に揃える
        return pattern[3:].strip()
    return pattern


def _collapse_ws(text: str) -> str:
    return _WS_RE.sub(" ", text or "").strip()


@dataclass
class NGRule:
    kind: str  # name / mail / id / word / regex / thread / ex
    pattern: str
    hits: int = 0  # あぼーん回数（NGnames2.txt 相当）

    def matches(self, res: Res) -> bool:
        if not (self.pattern or "").strip():
            return False
        if self.kind == "name":
            # 旧ルールのタグ付きパターンも、タグ有無の違う
            # 同じ名前に当てる
            return clean_ng_name(self.pattern) in clean_ng_name(res.name)
        if self.kind == "mail":
            return self.pattern in res.mail
        if self.kind == "id":
            # 部分一致だと短いIDや接頭辞が同じ別IDまで巻き込む
            # （ID:abcd が ID:abcd1234 にも当たる）ので完全一致。
            # ID:???（IDなし）は対象にしない
            m = _ID_IN_DATE_RE.search(res.date_id or "")
            if not m:
                return False
            ident = m.group(1).rstrip(")]}>,")
            if not ident or set(ident) == {"?"}:
                return False
            return normalize_ng_pattern("id", self.pattern) == ident
        if self.kind == "word":
            # 選択文字列は表示側で空白が潰れる（連続空白・NBSP等）
            # ので、本文側も空白を潰して比べる。潰さないと
            # 選択して登録した語が元のレスに当たらない
            return _collapse_ws(self.pattern) in \
                _collapse_ws(body_to_text(res.body))
        if self.kind == "regex":
            try:
                return re.search(self.pattern,
                                 body_to_text(res.body)) is not None
            except re.error:
                return False
        if self.kind == "thread":
            return self.pattern in res.title
        if self.kind == "ex":
            # NGEx: "name:xxx&word:yyy" の AND 条件
            for cond in self.pattern.split("&"):
                kind, _, pat = cond.partition(":")
                if not NGRule(kind.strip(), pat.strip()).matches(res):
                    return False
            return True
        return False


@dataclass
class NGFilter:
    rules: list[NGRule] = field(default_factory=list)
    transparent: bool = False  # True: 透明あぼーん（非表示）

    def matches(self, res: Res) -> bool:
        """NGに当たるかだけを見る（ヒット数は数えない）。

        ポップアップ等、表示のたびに何度も判定する場所では
        こちらを使う。check() を使うとヒット数が水増しされる。
        """
        return any(rule.matches(res) for rule in self.rules)

    def check(self, res: Res) -> NGRule | None:
        for rule in self.rules:
            if rule.matches(res):
                rule.hits += 1
                return rule
        return None

    def is_ng_thread(self, title: str) -> bool:
        """NGThread: スレッドタイトルであぼーん。"""
        return any(r.kind == "thread" and r.pattern in title
                   for r in self.rules)

    def apply(self, res_list: list[Res]) -> list[Res]:
        """NG レスをあぼーん化したリストを返す（元は変更しない）。

        描画のたび（全タブ再描画・重複タブ・折りたたみ判定でも）
        呼ばれるので、ここではヒット数を数えない。check() で
        数えると再描画回数ぶん水増しされて保存されてしまう。
        """
        out: list[Res] = []
        for res in res_list:
            if not self.matches(res):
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
        """追加したら True。重複（ヒット数違い含む）は追加しない。"""
        pattern = normalize_ng_pattern(kind, pattern)
        if not pattern or self.has(kind, pattern):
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
            rules.append(NGRule(
                kind, pattern,
                hits if isinstance(hits, int)
                and not isinstance(hits, bool) else 0))
        return cls(rules=rules,
                   transparent=bool(data.get("transparent", False)))

    # --- Jane Style の NG*.txt 形式（1行1件）との相互運用 ---
    _JANE_FILES = {"name": "NGnames.txt", "mail": "NGaddrs.txt",
                   "word": "NGwords.txt", "id": "NGid.txt",
                   "ex": "NGEx.txt", "thread": "NGThread.txt"}

    def export_jane_txt(self, folder: str | Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        for kind, filename in self._JANE_FILES.items():
            patterns = [normalize_ng_pattern(kind, r.pattern)
                        for r in self.rules if r.kind == kind]
            patterns = [p for p in patterns if p]
            # 0件の種別も空ファイルで上書きする。旧ファイルを
            # 残すと、削除したはずのNGが取り込みで復活する
            (folder / filename).write_text(
                "\n".join(patterns) + "\n" if patterns else "",
                encoding="utf-8")

    def import_jane_txt(self, folder: str | Path) -> int:
        folder = Path(folder)
        added = 0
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


def is_generic_ng_name(name: str) -> bool:
    """名無し等の共通名か。トリップ付きは個別扱い（False）。"""
    # <b>名無しさん</b> のようなタグ付きでもすり抜けないよう
    # タグを除いてから判定する
    text = clean_ng_name(name)
    if not text:
        return True
    if "◆" in text or "★" in text:
        return False
    compact = re.sub(r"\s+", "", text)
    return compact.startswith(_GENERIC_NAME_PREFIXES) \
        or "名無し" in compact or "名なし" in compact


def normalize_ng_word(selected: str) -> tuple[str, str]:
    """選択文字列を NGワード用に整理する。(pattern, error) を返す。

    前後空白を除去し、改行を含む選択は最初の非空行だけ使う
    （NGwords.txt は1行1件のため）。長すぎる選択は error。
    """
    text = (selected or "").replace("\u2029", "\n") \
        .replace("\u2028", "\n").replace("\u00a0", " ")
    lines = [line.strip() for line in text.splitlines()
             if line.strip()]
    if not lines:
        return "", "選択が空白のみ"
    pattern = lines[0]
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
