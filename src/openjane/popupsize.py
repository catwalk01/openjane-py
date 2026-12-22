"""IDポップアップの表示件数・大きさ設定（表示なしロジック）。

既定は最大7レス・幅560px・最大高520px。従来の幅720px・
最大20レスを画面高だけで減らす方式より領域を小さくしつつ、
余白と行間を詰めて7レスを見せやすくする。設定画面と
config 読み込み、ポップアップ表示で同じ範囲・既定を使う。
"""

from __future__ import annotations

import math

ID_POPUP_DEFAULT_MAX_RES = 7
ID_POPUP_MIN_MAX_RES = 1
ID_POPUP_MAX_MAX_RES = 20
ID_POPUP_DEFAULT_WIDTH = 560
ID_POPUP_MIN_WIDTH = 320
ID_POPUP_MAX_WIDTH = 1200
ID_POPUP_DEFAULT_MAX_HEIGHT = 520
ID_POPUP_MIN_MAX_HEIGHT = 240
ID_POPUP_MAX_MAX_HEIGHT = 1200


def _sanitize(value, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and not math.isfinite(value):
        return default
    return max(low, min(high, int(value)))


def sanitize_id_popup_max_res(value) -> int:
    return _sanitize(
        value, ID_POPUP_DEFAULT_MAX_RES,
        ID_POPUP_MIN_MAX_RES, ID_POPUP_MAX_MAX_RES)


def sanitize_id_popup_width(value) -> int:
    return _sanitize(
        value, ID_POPUP_DEFAULT_WIDTH,
        ID_POPUP_MIN_WIDTH, ID_POPUP_MAX_WIDTH)


def sanitize_id_popup_max_height(value) -> int:
    return _sanitize(
        value, ID_POPUP_DEFAULT_MAX_HEIGHT,
        ID_POPUP_MIN_MAX_HEIGHT, ID_POPUP_MAX_MAX_HEIGHT)


def id_popup_settings(settings) -> tuple[int, int, int]:
    """設定オブジェクトから (最大レス数, 幅, 最大高) を得る。

    旧設定・手編集で項目が無い／壊れている場合も既定へ寄せる。
    """
    return (
        sanitize_id_popup_max_res(
            getattr(settings, "id_popup_max_res", None)),
        sanitize_id_popup_width(
            getattr(settings, "id_popup_width", None)),
        sanitize_id_popup_max_height(
            getattr(settings, "id_popup_max_height", None)),
    )


def id_popup_limit_candidates(max_res) -> list[int]:
    """高さに収まるまで試す件数（最大から1件ずつ減らす）。

    従来の 20→10→5 のような粗い刻みだと、少しはみ出した
    だけで表示件数が大きく減る。最大20件までなので1件刻みで
    試し、設定した最大高の中でできるだけ多く見せる。
    """
    return list(range(sanitize_id_popup_max_res(max_res), 0, -1))


def effective_popup_max_height(max_height, avail_height) -> int | None:
    """設定最大高と画面高の小さい方（画面不明なら設定値）。"""
    limit = sanitize_id_popup_max_height(max_height) \
        if max_height is not None else None
    if avail_height is None:
        return limit
    try:
        avail = int(avail_height)
    except (TypeError, ValueError):
        return limit
    if avail <= 0:
        return limit
    return avail if limit is None else min(limit, avail)


def choose_popup_width(cap_width, hint_width, hint_height,
                       height_at_cap, height_limit) -> int:
    """ポップアップの表示幅を選ぶ（純粋ロジック）。

    QLabel の sizeHint は折り返し幅を自分で決めるため、
    最大幅よりずっと狭い幅基準の高さになることがある。
    その高さで件数を減らすと、最大幅なら収まるのに
    1レスまで減ってしまう（2026-12-22 実機報告）。
    sizeHint の高さが高さ上限を超え、最大幅なら低くなる
    ときは最大幅で表示し、それ以外は sizeHint 幅を保つ
    （短いポップアップが無駄に広がらないように）。
    """
    try:
        cap = int(cap_width)
    except (TypeError, ValueError, OverflowError):
        cap = ID_POPUP_DEFAULT_WIDTH
    cap = max(1, cap)
    try:
        hint = int(hint_width)
    except (TypeError, ValueError, OverflowError):
        hint = cap
    if hint <= 0:
        hint = cap
    hint = min(hint, cap)
    if height_limit is None:
        return hint
    try:
        limit = int(height_limit)
        hint_h = int(hint_height)
        cap_h = int(height_at_cap)
    except (TypeError, ValueError, OverflowError):
        return hint
    if hint_h > limit and 0 < cap_h < hint_h:
        return cap
    return hint


def compact_popup_font_size(size) -> int:
    """IDポップアップ本文のフォントサイズ（px）。

    スレ欄フォントが大きい環境でも最大7レスを小さい領域へ
    収めるため上限13px。ヒント／スレ欄で小さく設定して
    いる場合はそちらを尊重し、未指定は13px。
    """
    try:
        value = int(size)
    except (TypeError, ValueError, OverflowError):
        value = 0
    if value <= 0:
        return 13
    return max(11, min(13, value))


def measure_popup_text_height(widget, text, width, font=None):
    """表示HTMLを幅 width で組んだときの高さ（測れなければ None）。

    QLabel の sizeHint / heightForWidth は、表示中ウィジェット
    の現在幅やスタイルシート余白に引きずられて、最大幅でも
    狭い幅基準の高さを返すことがある。その値で件数を減らすと
    最大7レスが収まるはずなのに減ってしまう。QTextDocument で
    直接組んで測る（ラベルの枠・余白分を上乗せする）。
    Qt が使えない環境では None（呼び出し側の従来測定へ）。
    """
    if not text:
        return None
    try:
        from PySide6.QtGui import QTextDocument
        doc = QTextDocument()
        if font is None and widget is not None:
            font = widget.font()
        if font is not None:
            doc.setDefaultFont(font)
        doc.setDocumentMargin(3)
        doc.setHtml(text)
        # 枠・文書余白（左右各3px＋border）分を引く。
        # 表示側ブラウザの文書余白3pxと揃える
        doc.setTextWidth(max(1, int(width) - 8))
        height = doc.size().height()
        if not height or height <= 0:
            return None
        return int(math.ceil(height)) + 8
    except Exception:  # noqa: BLE001 - 測定失敗は従来測定へ
        return None
