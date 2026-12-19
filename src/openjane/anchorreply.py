"""レス番号右クリック「>>N へレス」のアンカー挿入（純粋ロジック）。

Qt に依存しない。既存の下書き本文を上書きせず、>>N を
先頭へ足す／既に入っていれば二重に入れないための判定と、
宛先スレに一致する既存レス下書きの検索をここに集める。
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

# 本文中のアンカー参照。表示側（render/tree）と同じく >>N と
# 範囲 >>N-M を拾う。全角 ＞＞Ｎ や「>> N」は表示側でも
# アンカーにならないので、入っている扱いにしない
_ANCHOR_TOKEN_RE = re.compile(r">>(\d+)(?:-(\d+))?")
# 範囲の展開上限（tree.anchor_targets と同じ。>>1-1000 の
# ような巨大範囲は開始番号だけを参照とみなす）
_MAX_RANGE = 100
# 1000レス到達で書き込み不可になるのは5chのスレ上限。
# 外部板は上限が違うことがあるので一律に止めない
_RES_LIMIT = 1000


def anchor_line(number: int) -> str:
    return f">>{int(number)}"


def _token_targets(match) -> range:
    start = int(match.group(1))
    if match.group(2) is None:
        return range(start, start + 1)
    end = int(match.group(2))
    if start <= end <= start + _MAX_RANGE:
        return range(start, end + 1)
    return range(start, start + 1)


def has_anchor(message: str | None, number: int) -> bool:
    """本文に >>N への参照が既にあるか。

    行頭で単独の行だけでなく、文中（「>>5です」等）や範囲
    アンカー（>>3-7 の中の5）・先行ゼロ（>>05）も参照済みと
    みなす。足し直すとアンカーが二重になるため。>>55 は5への
    参照ではない。
    """
    return any(int(number) in _token_targets(match)
               for match in _ANCHOR_TOKEN_RE.finditer(message or ""))


def find_anchor_line_end(message: str | None,
                         number: int) -> int | None:
    """最初に見つかった >>N 参照の行末位置（Python文字列基準）。

    カーソルをアンカーの行の直後へ置くための位置。参照が
    無ければ None。行末の改行も含めた次の行頭を返す
    （最終行なら本文末尾）。
    """
    text = message or ""
    for match in _ANCHOR_TOKEN_RE.finditer(text):
        if int(number) not in _token_targets(match):
            continue
        newline = text.find("\n", match.end())
        return len(text) if newline < 0 else newline + 1
    return None


def prepend_anchor(message: str | None,
                   number: int) -> tuple[str, bool]:
    """本文先頭へ >>N と改行を足す。戻り値は (本文, 足したか)。

    既に >>N への参照がある場合は二重に入れずそのまま返す
    （右クリックを繰り返してもアンカーが増殖しない）。
    既存本文は消さず、アンカーの後ろにそのまま残す。
    """
    text = message or ""
    if has_anchor(text, number):
        return text, False
    if not text.strip():
        return anchor_line(number) + "\n", True
    return anchor_line(number) + "\n" + text.lstrip("\r\n"), True


def insert_anchor_at(message: str | None, number: int,
                     position: int) -> tuple[str, int, bool, int]:
    """カーソル位置へ >>N を挿入する（メモ欄で開いている場合）。

    戻り値は (本文, 挿入後のカーソル位置, 足したか,
    実際に挿入した位置)。位置はすべて Python 文字列基準。
    行の途中なら前後に改行を補い、アンカーだけの行にする。
    既に >>N への参照があれば足さず、位置もそのまま返す。
    カーソルが既存アンカー（>>3 等）の途中にある場合は、
    そのアンカーを割らないよう行末へ寄せてから入れる。
    """
    text = message or ""
    pos = max(0, min(position, len(text)))
    if has_anchor(text, number):
        return text, pos, False, pos
    for match in _ANCHOR_TOKEN_RE.finditer(text):
        if match.start() < pos < match.end():
            newline = text.find("\n", match.end())
            pos = len(text) if newline < 0 else newline
            break
    before, after = text[:pos], text[pos:]
    insertion = anchor_line(number) + "\n"
    if before and not before.endswith("\n"):
        insertion = "\n" + insertion
    if after.startswith("\r\n"):
        # 直後の改行と重ねて空行を作らない
        after = after[2:]
    elif after.startswith("\n"):
        after = after[1:]
    return before + insertion + after, pos + len(insertion), True, pos


def text_replacement(old: str, new: str) -> tuple[int, int, str]:
    """old を new にする最小の置換範囲（開始, 終了, 置換文字列）。

    GUI側で setPlainText すると undo 履歴と選択範囲が消える
    ため、差分だけを QTextCursor.insertText で当てるための
    純粋ロジック。位置は Python 文字列基準。
    """
    prefix = 0
    limit = min(len(old), len(new))
    while prefix < limit and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while suffix < limit - prefix \
            and old[len(old) - 1 - suffix] == new[len(new) - 1 - suffix]:
        suffix += 1
    return (prefix, len(old) - suffix,
            new[prefix:len(new) - suffix])


def python_to_utf16_index(text: str, position: int) -> int:
    """Python文字列基準の位置を Qt（UTF-16単位）基準へ直す。

    QTextCursor の位置は UTF-16 コード単位で数えるので、
    絵文字など BMP 外の文字が前にあると Python 基準のまま
    渡した位置がその分だけ前へずれる。
    """
    pos = max(0, min(position, len(text)))
    return sum(2 if ord(ch) > 0xFFFF else 1 for ch in text[:pos])


def utf16_to_python_index(text: str, position: int) -> int:
    """Qt（UTF-16単位）基準の位置を Python文字列基準へ直す。

    サロゲートペアの途中を指していた場合は、その文字の後ろへ
    寄せる（絵文字を割ってアンカーを入れないため）。
    """
    target = max(0, position)
    utf16 = 0
    for index, ch in enumerate(text):
        width = 2 if ord(ch) > 0xFFFF else 1
        if utf16 + width > target:
            return index + 1 if width == 2 and target > utf16 else index
        utf16 += width
    return len(text)


def reply_blocked_reason(thread, number: int | None = None) -> str:
    """そのスレへレスできない理由（書けるなら空文字列）。

    ログ検索結果（local://）・DAT落ち・5chの1000レス到達を
    メニューと実行側で同じ判定にする。宛先不明の下書き等は
    ここでは扱わない（投稿先解決側の理由表示に委ねる）。
    """
    if number is not None:
        try:
            if int(number) <= 0:
                return "レス番号が分かりません"
        except (TypeError, ValueError):
            return "レス番号が分かりません"
    if thread is None:
        return "このスレには書き込めません"
    board_url = getattr(thread, "board_url", "") or ""
    if not board_url or board_url.startswith("local://"):
        return "このスレには書き込めません"
    if getattr(thread, "dat_dropped", False) \
            or "DAT落ち" in (getattr(thread, "notice", "") or ""):
        return "DAT落ちのため書き込めません"
    total = max(getattr(thread, "res_count", 0) or 0,
                len(getattr(thread, "res_list", None) or ()))
    if total >= _RES_LIMIT:
        host = urlsplit(
            board_url if "://" in board_url
            else f"//{board_url}").hostname or ""
        if host == "5ch.io" or host.endswith(".5ch.io"):
            return "1000レス到達のため書き込めません"
    return ""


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
