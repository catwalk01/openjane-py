"""高速検索クエリ。

書式:
  単語 単語        AND
  単語|単語        OR
  !単語            NOT
  "フレーズ"       フレーズ一致
  title:単語       スレッドタイトル内
  board:単語       板名・板URL内
  name:単語        レスの名前内
  id:単語          レスのID内
  ext:dat          拡張子（ログファイル検索用）
正規表現モードではクエリ全体を1つの正規表現として扱う
（空白で分割しない。| は正規表現の選択で、演算子モードの
OR とは別物。どちらも全角｜を受け付け、正規表現では
| の前後の空白を無視し、最上位の空の選択肢は落とす）。
検索語が無いクエリ（「|」「!」だけ等）は全件一致にせず
例外にする（呼び出し側が理由を表示する）。
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

from .findquery import normalize_regex_pattern


@dataclass
class Term:
    text: str
    field: str = ""       # title / board / name / id / ext / ""
    negate: bool = False


@dataclass
class Query:
    # OR グループのリスト。各グループは AND 条件のリスト
    groups: list[list[Term]] = field(default_factory=list)
    regex: re.Pattern | None = None
    # 正規表現でない通常検索でも大文字小文字を区別するか
    # （ダイアログのチェックが正規表現時だけ効く状態にしない）
    case_sensitive: bool = False

    def matches(self, fields: dict[str, str]) -> bool:
        """fields: title/board/name/id/body/ext 等のテキスト辞書。"""
        if self.regex is not None:
            return any(self.regex.search(v) for v in fields.values())
        for group in self.groups:
            if all(self._term_matches(term, fields) for term in group):
                return True
        return not self.groups

    def _term_matches(self, term: Term,
                      fields: dict[str, str]) -> bool:
        if term.field:
            haystack = fields.get(term.field, "")
        else:
            haystack = " ".join(fields.values())
        if self.case_sensitive:
            found = term.text in haystack
        else:
            found = term.text.lower() in haystack.lower()
        return not found if term.negate else found


def parse_query(text: str, regex_mode: bool = False,
                case_sensitive: bool = False) -> Query:
    text = text.strip()
    if regex_mode:
        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = normalize_regex_pattern(text)
        if text and not pattern:
            raise re.error("| の前後に検索語がありません")
        return Query(regex=re.compile(pattern, flags))
    groups: list[list[Term]] = []
    for or_part in re.split(r"[|｜]", text):
        terms: list[Term] = []
        try:
            tokens = shlex.split(or_part)
        except ValueError:
            tokens = or_part.split()
        for token in tokens:
            negate = token.startswith("!")
            if negate:
                token = token[1:]
            field_name = ""
            if ":" in token:
                head, _, rest = token.partition(":")
                if head in ("title", "board", "name", "id", "ext") and rest:
                    field_name, token = head, rest
            if token:
                terms.append(Term(text=token, field=field_name,
                                  negate=negate))
        if terms:
            groups.append(terms)
    if text and not groups:
        # 「|」「!」だけ等。空グループは全件一致の意味になる
        # ので、検索語が無いことを理由として返す
        raise ValueError("検索語がありません")
    return Query(groups=groups, case_sensitive=case_sensitive)
