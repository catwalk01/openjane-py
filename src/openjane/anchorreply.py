"""レス番号右クリック「>>N へレス」のアンカー挿入（純粋ロジック）。

Qt に依存しない。既存の下書き本文を上書きせず、>>N を
先頭へ足す／既に入っていれば二重に入れないための判定と、
宛先スレに一致する既存レス下書きの検索をここに集める。
"""

from __future__ import annotations


def anchor_line(number: int) -> str:
    return f">>{int(number)}"


def has_anchor(message: str | None, number: int) -> bool:
    """本文に >>N だけの行が既にあるか（前後空白は許容）。"""
    target = anchor_line(number)
    return any(line.strip() == target
               for line in (message or "").splitlines())


def prepend_anchor(message: str | None,
                   number: int) -> tuple[str, bool]:
    """本文先頭へ >>N と改行を足す。戻り値は (本文, 足したか)。

    既に >>N の行がある場合は二重に入れずそのまま返す
    （右クリックを繰り返してもアンカーが増殖しない）。
    既存本文は消さず、アンカーの後ろにそのまま残す。
    """
    text = message or ""
    if has_anchor(text, number):
        return text, False
    if not text.strip():
        return anchor_line(number) + "\n", True
    return anchor_line(number) + "\n" + text.lstrip("\n"), True


def insert_anchor_at(message: str | None, number: int,
                     position: int) -> tuple[str, int, bool]:
    """カーソル位置へ >>N を挿入する（メモ欄で開いている場合）。

    戻り値は (本文, 挿入後のカーソル位置, 足したか)。
    行の途中なら前後に改行を補い、アンカーだけの行にする。
    既に >>N の行があれば足さず、位置もそのまま返す。
    """
    text = message or ""
    if has_anchor(text, number):
        return text, max(0, min(position, len(text))), False
    pos = max(0, min(position, len(text)))
    before, after = text[:pos], text[pos:]
    insertion = anchor_line(number) + "\n"
    if before and not before.endswith("\n"):
        insertion = "\n" + insertion
    if after.startswith("\n"):
        # 直後の改行と重ねて空行を作らない
        after = after[1:]
    return before + insertion + after, pos + len(insertion), True


def draft_matches_thread(draft, board_url: str | None,
                         dat_name: str | None) -> bool:
    """レス下書きの宛先がそのスレと一致するか。

    板URLは http/https・末尾スラッシュ違いを同一視する
    （誤爆防止の thread_key と同じ判定）。宛先未指定や
    スレ立て下書きは一致しない（別宛先の下書きへ
    アンカーを混ぜないため）。
    """
    if getattr(draft, "kind", None) != "reply":
        return False
    draft_dat = (getattr(draft, "dat_name", "") or "").strip()
    if draft_dat.endswith(".dat"):
        draft_dat = draft_dat[:-4]
    target_dat = (dat_name or "").strip()
    if target_dat.endswith(".dat"):
        target_dat = target_dat[:-4]
    draft_board = getattr(draft, "board_url", "") or ""
    # 宛先欄にスレURL・index.html付きが保存されていても
    # 板URLへ寄せて比べる（投稿先解決と同じ扱い。寄せないと
    # 同じスレ宛ての下書きを見落として新規を作ってしまう）
    from .urlinput import parse_url_input
    parsed = parse_url_input(draft_board)
    if parsed.kind == "thread":
        if draft_dat and draft_dat != parsed.dat_name:
            return False
        draft_dat = draft_dat or parsed.dat_name
        draft_board = parsed.board_url
    elif parsed.kind == "board":
        draft_board = parsed.board_url
    if not draft_dat or not target_dat:
        return False
    from .postguard import thread_key
    return thread_key(draft_board, draft_dat) \
        == thread_key(board_url, target_dat)


def find_reply_draft(drafts, board_url: str | None,
                     dat_name: str | None):
    """宛先スレに一致する既存レス下書き（無ければ None）。"""
    return next(
        (d for d in drafts or ()
         if draft_matches_thread(d, board_url, dat_name)), None)
