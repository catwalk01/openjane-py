"""IDポップアップの表示件数・自動縮小（表示なしロジック）。

JaneXeno式に、サイズは設定させず、設定した最大レス数
（既定7レス）が最初から収まるようフォントと行間を自動で
縮小する。幅・高さの上限は内部の目安だけを持ち、旧設定に
残る id_popup_width / id_popup_max_height は無視する。
"""

from __future__ import annotations

import math

ID_POPUP_DEFAULT_MAX_RES = 7
ID_POPUP_MIN_MAX_RES = 1
ID_POPUP_MAX_MAX_RES = 20
# 内部の上限（設定項目ではない）。画面が小さいときは画面寸法が優先
ID_POPUP_WIDTH = 560
ID_POPUP_MAX_HEIGHT = 520
# 自動縮小の下限。これ未満は読みにくいので縮めず、
# それでも収まらない分だけポップアップ内スクロールに落とす
ID_POPUP_MIN_FONT_SIZE = 11
ID_POPUP_MAX_FONT_SIZE = 15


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


def id_popup_max_res(settings) -> int:
    """設定オブジェクトから最大表示レス数だけを得る。

    旧設定の幅・最大高さは読まない（無害に無視する）。
    項目が無い／壊れている場合も既定へ寄せる。
    """
    return sanitize_id_popup_max_res(
        getattr(settings, "id_popup_max_res", None))


def id_popup_limit_candidates(max_res) -> list[int]:
    """高さに収まるまで試す件数（最大から1件ずつ減らす）。

    従来の 20→10→5 のような粗い刻みだと、少しはみ出した
    だけで表示件数が大きく減る。最大20件までなので1件刻みで
    試し、設定した最大高の中でできるだけ多く見せる。
    """
    return list(range(sanitize_id_popup_max_res(max_res), 0, -1))


def effective_popup_max_height(max_height, avail_height) -> int | None:
    """設定最大高と画面高の小さい方（画面不明なら設定値）。"""
    try:
        limit = int(max_height) if max_height is not None else None
    except (TypeError, ValueError, OverflowError):
        limit = None
    if limit is not None and limit <= 0:
        limit = None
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
        cap = ID_POPUP_WIDTH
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
    """IDポップアップ本文フォントの開始サイズ（px）。

    スレ欄フォントが大きい環境でも最大7レスを収めるため
    上限15px。ヒント／スレ欄で小さく設定している場合は
    そちらを尊重し（下限11px）、未指定は15px。
    """
    try:
        value = int(size)
    except (TypeError, ValueError, OverflowError):
        value = 0
    if value <= 0:
        return ID_POPUP_MAX_FONT_SIZE
    return max(ID_POPUP_MIN_FONT_SIZE,
               min(ID_POPUP_MAX_FONT_SIZE, value))


def compact_font_candidates(size) -> list[int]:
    """自動縮小で試すフォントサイズ（開始サイズから下限まで）。

    1px刻みで測り、最初に収まった大きさで止めるので、
    必要以上に小さくならない。
    """
    base = compact_popup_font_size(size)
    return list(range(base, ID_POPUP_MIN_FONT_SIZE - 1, -1))


def choose_compact_font_size(measurements, height_limit):
    """測定結果 [(フォントサイズ, 高さ), ...] から選ぶ。

    高さ上限に収まる最初の（＝最も大きい）サイズを返し、
    どれも収まらなければ最小サイズを返す（残りはスクロール）。
    測定できない（高さ None）候補は、縮める根拠が無いので
    その候補で止める。候補が無ければ None。
    """
    chosen = None
    for font_size, height in measurements:
        chosen = font_size
        if height is None or height_limit is None:
            return font_size
        try:
            if int(height) <= int(height_limit):
                return font_size
        except (TypeError, ValueError, OverflowError):
            return font_size
    return chosen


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
