"""メモ欄（下書きパネル）— Jane Style のメモ欄風の下部パネル。

設定でオンにすると、下書きをダイアログではなくステータスバー
直上からせり上がるドックで開ける。スレを見ながら書けて、
閉じても内容は自動保存済みの下書きとして残る。

下書き編集そのものはダイアログ版と共通の DraftEditorWidget
（draft_editor.py。自動保存・名前/メール履歴・sage 同期・
投稿先の固定）。このモジュールは純粋ロジック
（サニタイズ・ステータスバークリックの振り分け）だけを持ち、
config.py から読んでも Qt を引き込まない。
"""

from __future__ import annotations

import math

MEMO_KINDS = ("reply", "thread", "memo")
MEMO_KIND_LABELS = {"reply": "レス下書き",
                    "thread": "スレ立て下書き",
                    "memo": "メモ欄"}
DEFAULT_MEMO_PANEL_HEIGHT = 260
MIN_MEMO_PANEL_HEIGHT = 140
MAX_MEMO_PANEL_HEIGHT = 800
DEFAULT_MEMO_LIST_WIDTH = 260
MIN_MEMO_LIST_WIDTH = 140
MAX_MEMO_LIST_WIDTH = 600


def memo_tab_title(message: str) -> str:
    """メモ本文から切り離し窓のタブ名を作る（最初の空でない行）。"""
    for line in (message or "").splitlines():
        text = " ".join(line.split())
        if text:
            return text[:24] + ("…" if len(text) > 24 else "")
    return "(空のメモ)"


def sanitize_memo_kind(value) -> str:
    """下書きの種類を reply/thread/memo へ寄せる。"""
    return value if value in MEMO_KINDS else "reply"


def _sanitize_dimension(value, default, low, high) -> int:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or (isinstance(value, float)
                and not math.isfinite(value)):
        return default
    if value <= low:
        return low
    if value >= high:
        return high
    return max(low, min(high, int(value)))


def sanitize_memo_panel_height(value) -> int:
    """メモ欄の高さ（px）を安全な範囲へ寄せる。"""
    return _sanitize_dimension(
        value, DEFAULT_MEMO_PANEL_HEIGHT,
        MIN_MEMO_PANEL_HEIGHT, MAX_MEMO_PANEL_HEIGHT)


def sanitize_memo_list_width(value) -> int:
    """メモ欄の下書き一覧の幅（px）を安全な範囲へ寄せる。"""
    return _sanitize_dimension(
        value, DEFAULT_MEMO_LIST_WIDTH,
        MIN_MEMO_LIST_WIDTH, MAX_MEMO_LIST_WIDTH)


def status_bar_action(panel_enabled: bool, button: str,
                      ctrl: bool = False,
                      shift: bool = False) -> str | None:
    """ステータスバークリックの振り分けを決める。

    戻り値: "write"（書き込み画面）/ "reply" / "thread"
    （その種類の下書きを開く）/ "toggle"（メモ欄の開閉）/ None。
    メモ欄オン時は素の左クリックがメモ欄の開閉になり、
    Shift+左クリック=レス下書き、Ctrl+右クリック=スレ立て
    下書きは従来の割り当てどおりパネルで開く。オフ時は従来通り
    素の左クリックで書き込み画面が開く。
    """
    if button == "right" and ctrl:
        return "thread"
    if button != "left":
        return None
    if shift:
        return "reply"
    if ctrl:
        return None
    return "toggle" if panel_enabled else "write"


