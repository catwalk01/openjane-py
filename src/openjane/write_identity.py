"""書き込み名前・メール（固定ハンドル／履歴／sage）の解決。

優先順位（名前・メールそれぞれ独立）:
    下書きの指定 ＞ 板別固定（brdcustomize.ini）
    ＞ 全体固定（config.json の default_name/default_mail）
    ＞ 前回使った値（last_name/last_mail）＞ 履歴の先頭

空のまま固定・前回・下書きにしたい場合（名無し・メールなし）も
あるため、「指定されているか」を値とは別に持つ。*_set が True の
段階は、空でもその値で確定し、下位の段階へは落ちない。
*_set が False で値だけある旧形式（板別で名前だけ固定等）は、
その項目だけ採用し、空の項目は下位から補う。

ただし下書きがある場合は例外で、下書き欄に見えている名前・
メールがそのまま指定になる。空欄なら名無し・メールなしで
確定し、固定・前回値・履歴で勝手に埋めない（本文だけ書いた
下書きや、フラグの無い旧形式の下書きも同じ）。
"""

from __future__ import annotations


def normalize_name(value: str | None) -> str:
    """名前の正規化（前後の空白を落とす。非文字列は空）。"""
    return value.strip() if isinstance(value, str) else ""


def normalize_mail(value: str | None) -> str:
    """メールの正規化（前後の空白を落とし、sage は小文字へ寄せる。

    「 Sage 」のまま投稿・保存すると、sage チェックは付いているのに
    サーバ側では sage にならない／履歴と固定で表記が割れるため。
    """
    mail = normalize_name(value)
    return "sage" if mail.lower() == "sage" else mail


def is_sage(mail: str | None) -> bool:
    return normalize_mail(mail) == "sage"


def is_sage_typing_prefix(mail: str | None) -> bool:
    """sage を手入力している途中（s/sa/sag）かどうか。

    途中経過で「sage 前のメール」を上書きすると、チェックを
    外したときに元のメールでなく sag へ戻ってしまう。
    空は途中経過に含めない（欄を消した意図を残すため）。
    """
    text = normalize_name(mail).lower()
    return bool(text) and text != "sage" and "sage".startswith(text)


def truthy_flag(value) -> bool:
    """指定済みフラグの受理表記（手編集の 1/"true" 等も拾う）。"""
    if value is True:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    return isinstance(value, str) \
        and value.strip().lower() in ("1", "true", "yes", "on")


def global_fixed_set_after_settings(initial_name: str,
                                    initial_mail: str,
                                    initial_set: bool,
                                    name: str, mail: str) -> bool:
    """設定画面保存後の全体固定「指定済み」フラグ。

    値が未変更ならフラグを保持する（片側だけ空の固定や
    両方空の固定を、無関係な設定変更のOKで無言解除しない）。
    変更した場合は、両方空なら解除、片側でも入っていれば
    その組で固定（空の項目は前回値等から補わない）。
    """
    if (normalize_name(name), normalize_mail(mail)) == \
            (normalize_name(initial_name),
             normalize_mail(initial_mail)):
        return bool(initial_set)
    return bool(normalize_name(name) or normalize_mail(mail))


def _resolve_field(*stages) -> str:
    """(値, 指定済みか) の段階列から最初の確定値を返す。"""
    for value, is_set in stages:
        if is_set:
            return value
        if value:
            return value
    return ""


def resolve_identity(*, draft_name: str = "", draft_mail: str = "",
                     draft_name_set: bool = False,
                     draft_mail_set: bool = False,
                     draft_present: bool = False,
                     board_name: str = "", board_mail: str = "",
                     board_set: bool = False,
                     global_name: str = "", global_mail: str = "",
                     global_set: bool = False,
                     last_name: str = "", last_mail: str = "",
                     last_set: bool = False,
                     name_history: list[str] | None = None,
                     mail_history: list[str] | None = None,
                     ) -> tuple[str, str]:
    # 下書きがあるときは、欄に見えている値（空欄含む）が指定。
    # フラグが立っていない旧下書き・本文だけの下書きでも、
    # 空欄を固定・前回値・履歴で埋め直さない
    name = _resolve_field(
        (normalize_name(draft_name),
         draft_present or draft_name_set
         or bool(normalize_name(draft_name))),
        (normalize_name(board_name), board_set),
        (normalize_name(global_name), global_set),
        (normalize_name(last_name), last_set),
        (normalize_name((name_history or [None])[0]), False))
    mail = _resolve_field(
        (normalize_mail(draft_mail),
         draft_present or draft_mail_set
         or bool(normalize_mail(draft_mail))),
        (normalize_mail(board_mail), board_set),
        (normalize_mail(global_mail), global_set),
        (normalize_mail(last_mail), last_set),
        (normalize_mail((mail_history or [None])[0]), False))
    return name, mail


def history_items(items: list[str] | None, *preferred: str,
                  sage_canonical: bool = False) -> list[str]:
    """ドロップダウン用リスト。固定値・前回値を先頭へ寄せ重複を除く。

    sage_canonical のとき（メール欄）は「Sage」「 sage 」等を
    「sage」へ寄せて重複も除く。
    """
    normalize = normalize_mail if sage_canonical else normalize_name
    result: list[str] = []
    for value in (*preferred, *(items or [])):
        value = normalize(value)
        if value and value not in result:
            result.append(value)
    return result
