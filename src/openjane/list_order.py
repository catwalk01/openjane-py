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
