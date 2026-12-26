"""スレ一覧の並び順の純粋ロジック（GUIなしでテスト可能）。"""

from __future__ import annotations


def has_fetched_unread(read: int, res_count: int) -> bool:
    """取得済み（既読あり）で新着（未読）があるか。

    未取得（read=0）は全レス未読でも「新着あり」に数えない。
    既存の unread 計算（read があるときだけ res-read）と同じ判定。
    """
    return bool(read) and res_count > read


def unread_first_order(flags: list[bool]) -> list[int]:
    """新着ありを上位へ寄せる安定分割の行順を返す。

    現在の並び（番号/勢い等のソート結果）を各グループ内で
    そのまま保つので、ソートは副キーとして効き続ける。
    降順ソートでも新着ありが上に来る（分割は方向に依らない）。
    """
    return ([i for i, flag in enumerate(flags) if flag]
            + [i for i, flag in enumerate(flags) if not flag])


def past_log_date_key(dat_name) -> int:
    """過去ログの日付順キー（スレキー＝作成時刻）。"""
    name = str(dat_name or "")
    return int(name) if name.isdigit() else 0


def current_then_past(threads):
    """現行スレ（元の順）の下に過去ログ（日付の新しい順）を付ける。

    Jane式: dat落ち過去ログは現行一覧のソートへ混ぜず、
    現行スレの下へそのまま付け、日付順に並べる。
    """
    current = [t for t in threads
               if not getattr(t, "past_log", False)]
    past = [t for t in threads if getattr(t, "past_log", False)]
    past.sort(key=lambda t: past_log_date_key(t.dat_name),
              reverse=True)
    return current + past


def list_row_order(past_flags, unread_flags, date_keys,
                   unread_first: bool) -> list[int]:
    """一覧行の最終順: 現行（必要なら新着上位）→過去ログ日付順。

    現行スレのソート結果は現行グループ内で保ち、過去ログは
    どの列でソートしても現行の下で日付の新しい順に固定する。
    """
    current = [i for i, past in enumerate(past_flags) if not past]
    if unread_first:
        current = ([i for i in current if unread_flags[i]]
                   + [i for i in current if not unread_flags[i]])
    past = [i for i, flag in enumerate(past_flags) if flag]
    past.sort(key=lambda i: date_keys[i], reverse=True)
    return current + past
