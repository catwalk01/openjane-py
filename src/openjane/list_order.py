"""スレ一覧の並び順の純粋ロジック（GUIなしでテスト可能）。"""

from __future__ import annotations


def has_fetched_unread(read: int, res_count: int) -> bool:
    """取得済み（既読あり）で新着（未読）があるか。

    未取得（read=0）は全レス未読でも「新着あり」に数えない。
    既存の unread 計算（read があるときだけ res-read）と同じ判定。
    """
    return bool(read) and res_count > read


def should_fetch_unread_tab(*, enabled: bool, read: int,
                            total: int, terminal: bool = False,
                            refreshing: bool = False,
                            restoring: bool = False,
                            fetchable: bool = True) -> bool:
    """未読タブ選択で新着取得するか。

    未読はタブ色・一覧の「新着あり」と同じ材料（既読があり、
    既知レス数が既読を上回る）で見る。未取得（read=0）は
    遅延タブ表示時の通常読み込みに任せ、ここでは取りに行か
    ない。終端（DAT落ち・1000レス読み込み済み）・取得中・
    起動時復元中・取得先の無いタブでは無駄取得しない。
    """
    return bool(enabled) and fetchable and not terminal \
        and not refreshing and not restoring \
        and has_fetched_unread(read, total)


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
    # 既に「現行→過去ログ日付降順」ならそのまま返す
    # （DB経由の過去ログはこの形。判定はC実装寄りにして
    # 19万件のPythonループを避ける）
    from operator import attrgetter
    first_past = next(
        (i for i, t in enumerate(threads)
         if getattr(t, "past_log", False)), len(threads))
    if all(map(attrgetter("past_log"), threads[first_past:])):
        names = list(map(attrgetter("dat_name"),
                         threads[first_past:]))
        if all(map(str.isdigit, names)) \
                and len(set(map(len, names))) <= 1 \
                and names == sorted(names, reverse=True):
            return list(threads)
    current = []
    past = []
    for t in threads:
        (past if getattr(t, "past_log", False)
         else current).append(t)
    # 降順判定は int 化せず文字列のまま行う（数字列は
    # 桁数が大きいほど大きく、同桁は辞書順で数値順になる）
    names = [str(t.dat_name or "") for t in past]
    descending = True
    for a, b in zip(names, names[1:]):
        if a.isdigit() and b.isdigit():
            if len(a) < len(b) or (len(a) == len(b) and a < b):
                descending = False
                break
        elif past_log_date_key(a) < past_log_date_key(b):
            descending = False
            break
    if not descending:
        past = sorted(
            past, key=lambda t: past_log_date_key(t.dat_name),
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
    # DB経由・current_then_past済みの過去ログは日付降順。
    # 19万件を毎回ソートし直さないよう、降順ならそのまま使う
    keys = [date_keys[i] for i in past]
    if any(a < b for a, b in zip(keys, keys[1:])):
        past.sort(key=lambda i: date_keys[i], reverse=True)
    return current + past


# 板のソート（Janeの設定画面の「板のソート」に相当）。
# 板を開く／スレ一覧を更新したときの並びを決める。既定は
# 番号順。keep はタイトル・since・勢い等のカラムソートを
# 更新後も維持する。値は (列番号, 降順か)。keep は並べ直さない
BOARD_SORT_CHOICES = (
    ("number", "番号順へ並べ直す（既定）", 0, False),
    ("momentum", "勢い順へ並べ直す", 6, True),
    ("since", "since順（新しい順）へ並べ直す", 5, True),
    ("title", "タイトル順へ並べ直す", 1, False),
    ("keep", "カラムソートを維持する", None, False),
)


def sanitize_board_sort(value) -> str:
    """板のソート設定を寄せる。壊れた値は既定の番号順。"""
    for key, _label, _col, _desc in BOARD_SORT_CHOICES:
        if value == key:
            return key
    return "number"


def board_sort_target(value):
    """(列番号, 降順か)。維持（keep）なら None。"""
    key = sanitize_board_sort(value)
    for choice, _label, column, descending in BOARD_SORT_CHOICES:
        if choice == key:
            return None if column is None else (column, descending)
    return (0, False)
