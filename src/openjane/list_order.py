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
    current = []
    past = []
    for t in threads:
        (past if getattr(t, "past_log", False)
         else current).append(t)
    # DB経由の過去ログは日付降順で来る。19万件を毎回
    # ソートし直さないよう、既に降順ならそのまま使う
    keys = [past_log_date_key(t.dat_name) for t in past]
    if any(a < b for a, b in zip(keys, keys[1:])):
        past = [t for _k, t in sorted(
            zip(keys, past), key=lambda pair: pair[0],
            reverse=True)]
    return current + past


# 一覧へ実際にセルを作る行数の上限。過去ログ19万件を
# QTableWidget へ全行詰めると 19万×12列のセル生成・行色・
# 絞り込みの全行走査で数十秒固まる（実機報告）。表示は
# 現行スレ全部＋過去ログの新しい順にこの上限までとし、
# 全件はメモリに保持して絞り込み検索の対象にする。
DISPLAY_ROW_LIMIT = 3000


def limit_for_display(threads, limit: int = DISPLAY_ROW_LIMIT):
    """current_then_past 済み一覧を表示上限まで切り取る。

    現行スレは全部残し、過去ログは新しい順に上限の残り枠
    まで。過去ログが無い一覧（ログ一覧等）は先頭から上限
    まで。切り取った分は絞り込みで全件から検索できる。
    """
    if len(threads) <= limit:
        return list(threads)
    # current_then_past 済み（現行→過去ログ新しい順）なら
    # 先頭 limit 件がそのまま「現行全部＋過去ログ最新分」
    return list(threads[:limit])


def display_limit_note(total: int, shown: int) -> str:
    """表示上限で切り取ったときの理由表示（空なら切り取り無し）。"""
    if total <= shown:
        return ""
    return (f"表示は{shown}件まで（全{total}件。"
            "絞り込みで全件から検索できます）")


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
