"""書き込み名前・メール（固定ハンドル／履歴／sage）の解決。

優先順位（名前・メールそれぞれ独立）:
    下書きの指定 ＞ 板別固定（brdcustomize.ini）
    ＞ 全体固定（config.json の default_name/default_mail）
    ＞ 前回使った値（last_name/last_mail）＞ 履歴の先頭
"""

from __future__ import annotations


def is_sage(mail: str | None) -> bool:
    return (mail or "").strip().lower() == "sage"


def _first(*values: str | None) -> str:
    for value in values:
        if value:
            return value
    return ""


def resolve_identity(*, draft_name: str = "", draft_mail: str = "",
                     board_name: str = "", board_mail: str = "",
                     global_name: str = "", global_mail: str = "",
                     last_name: str = "", last_mail: str = "",
                     name_history: list[str] | None = None,
                     mail_history: list[str] | None = None,
                     ) -> tuple[str, str]:
    name = _first(draft_name, board_name, global_name, last_name,
                  (name_history or [None])[0])
    mail = _first(draft_mail, board_mail, global_mail, last_mail,
                  (mail_history or [None])[0])
    return name, mail


def history_items(items: list[str] | None, *preferred: str) -> list[str]:
    """ドロップダウン用リスト。固定値・前回値を先頭へ寄せ重複を除く。"""
    result: list[str] = []
    for value in (*preferred, *(items or [])):
        value = (value or "").strip()
        if value and value not in result:
            result.append(value)
    return result
