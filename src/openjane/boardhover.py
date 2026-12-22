"""板一覧の左端ホバー自動開閉（判定だけの純粋ロジック）。

板一覧（左ペイン）が閉じているとき、メイン窓の左端へ
マウスを寄せると一時的に開き、離れると閉じる。縦バーが
左にあるときは縦バーのボタンと競合しないよう、開く帯を
縦バーの右隣（コンテンツの左端）へずらす。ピン留め
（固定表示）中は自動で閉じない。

実際のドック表示・カーソル取得は boardhoverops が行う。
"""

from __future__ import annotations

from dataclasses import dataclass

# 左端の開く帯の幅px。通過しただけで開かないよう遅延も入れる
EDGE_TRIGGER_WIDTH = 6
OPEN_DELAY_SECONDS = 0.25
CLOSE_DELAY_SECONDS = 0.45
# 開いた板一覧から少しはみ出してもすぐ閉じない猶予px
KEEP_MARGIN = 6
# カーソル位置を調べる間隔ms（子ウィジェット上でも拾えるよう
# イベントでなくポーリングにする）
POLL_INTERVAL_MS = 50


def sanitize_edge_hover(value: object) -> bool:
    """左端ホバーは既定オン。明示的に False のときだけオフ。"""
    return value is not False


def sanitize_board_pinned(value: object) -> bool:
    """ピン留めは明示的に True のときだけオン。"""
    return value is True


def trigger_zone(vertical_right_edge: int | None) -> tuple[int, int]:
    """開く帯の [開始x, 終了x) をメイン窓座標で返す。

    縦バーが左で見えているときはその右端から、そうでなければ
    窓の左端から。縦バーのボタン上では開かない。
    """
    start = 0
    if isinstance(vertical_right_edge, int) \
            and not isinstance(vertical_right_edge, bool) \
            and vertical_right_edge > 0:
        start = vertical_right_edge
    return start, start + EDGE_TRIGGER_WIDTH


def cursor_in_trigger(x: int, y: int, window_height: int,
                      zone: tuple[int, int]) -> bool:
    """カーソルが開く帯の中か（窓の上下範囲内だけ）。"""
    return zone[0] <= x < zone[1] and 0 <= y < window_height


def cursor_in_keep_zone(x: int, y: int,
                        board_rect: tuple[int, int, int, int] | None,
                        margin: int = KEEP_MARGIN) -> bool:
    """カーソルが開いた板一覧（＋猶予）の上か。

    board_rect は (x, y, width, height)。取れなければ False。
    """
    if board_rect is None:
        return False
    bx, by, bw, bh = board_rect
    if bw <= 0 or bh <= 0:
        return False
    return (bx - margin <= x < bx + bw + margin
            and by - margin <= y < by + bh + margin)


@dataclass(frozen=True)
class HoverDecision:
    """1回のポーリングの結果。

    action は "show" / "hide" / "none"。auto_opened は
    「ホバーで一時的に開いた板一覧か」で、離れたら閉じる
    対象かどうかを表す。
    """

    action: str
    auto_opened: bool
    trigger_since: float | None
    leave_since: float | None


def decide_hover(*, now: float, enabled: bool, pinned: bool,
                 auto_opened: bool, board_visible: bool,
                 eligible: bool, in_trigger: bool, in_keep: bool,
                 blocked_open: bool, blocked_close: bool,
                 trigger_since: float | None,
                 leave_since: float | None) -> HoverDecision:
    """開く／閉じる／何もしないを決める。

    eligible は「左ドックに結合していて自動開閉の対象か」
    （分離中・左以外へ移した板一覧は対象外）。
    blocked_open はモーダル・ポップアップ・ドラッグ中・
    窓が非アクティブ等で今は開いてはいけない状態、
    blocked_close は板一覧内にフォーカスがある・右クリック
    メニューが開いている・ドラッグ中等で今は閉じては
    いけない状態。
    """
    if pinned:
        # 固定表示中は自動で閉じない。一時表示の印も落とす
        return HoverDecision("none", False, None, None)
    if not eligible:
        # 分離・移動した板一覧を勝手に閉じたり引き戻したりしない
        return HoverDecision("none", False, None, None)
    if not board_visible:
        if enabled and in_trigger and not blocked_open:
            since = trigger_since if trigger_since is not None else now
            if now - since >= OPEN_DELAY_SECONDS:
                return HoverDecision("show", True, None, None)
            return HoverDecision("none", False, since, None)
        return HoverDecision("none", False, None, None)
    # 板一覧が見えている
    if not auto_opened:
        # 配置・手動・ピンで開いたものは自動で閉じない
        return HoverDecision("none", False, None, None)
    if in_keep or in_trigger:
        return HoverDecision("none", True, None, None)
    if blocked_close:
        # 閉じるまでの猶予は、塞がりが解けてから数え直す
        return HoverDecision("none", True, None, None)
    # 設定をオフにした直後でも、一時表示は離れたら閉じる
    # （開いたまま取り残さない）
    since = leave_since if leave_since is not None else now
    if now - since >= CLOSE_DELAY_SECONDS:
        return HoverDecision("hide", False, None, None)
    return HoverDecision("none", True, None, since)
