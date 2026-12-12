"""Everything式の高速検索クエリ。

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
正規表現モードではクエリ全体を1つの正規表現として扱う。
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field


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

    def matches(self, fields: dict[str, str]) -> bool:
        """fields: title/board/name/id/body/ext 等のテキスト辞書。"""
        if self.regex is not None:
            return any(self.regex.search(v) for v in fields.values())
        for group in self.groups:
            if all(self._term_matches(term, fields) for term in group):
                return True
        return not self.groups

    @staticmethod
    def _term_matches(term: Term, fields: dict[str, str]) -> bool:
        if term.field:
            haystack = fields.get(term.field, "")
        else:
            haystack = " ".join(fields.values())
        found = term.text.lower() in haystack.lower()
        return not found if term.negate else found


def parse_query(text: str, regex_mode: bool = False,
                case_sensitive: bool = False) -> Query:
    text = text.strip()
    if regex_mode:
        flags = 0 if case_sensitive else re.IGNORECASE
        return Query(regex=re.compile(text, flags))
    groups: list[list[Term]] = []
    for or_part in text.split("|"):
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
    return Query(groups=groups)
