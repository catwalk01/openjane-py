"""レス系ポップアップの表示件数・自動縮小（表示なしロジック）。

JaneXeno式に、サイズは設定させず、設定した最大レス数
（既定7レス）が最初から収まるようフォントと行間を自動で
縮小する。幅・高さの上限は内部の目安だけを持ち、旧設定に
残る id_popup_width / id_popup_max_height は無視する。
"""

from __future__ import annotations

import html as _html
import math
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

ID_POPUP_DEFAULT_MAX_RES = 7
ID_POPUP_MIN_MAX_RES = 1
ID_POPUP_MAX_MAX_RES = 20
# 内部の上限（設定項目ではない）。画面が小さいときは画面寸法が優先
ID_POPUP_WIDTH = 560
ID_POPUP_MAX_HEIGHT = 520
# アンカー／レス番号／レス番URL範囲もIDと同じ内部上限・件数設定を使う
RES_POPUP_WIDTH = ID_POPUP_WIDTH
RES_POPUP_MAX_HEIGHT = ID_POPUP_MAX_HEIGHT
# 自動縮小の下限。これ未満は読みにくいので縮めず、
# それでも収まらない分だけポップアップ内スクロールに落とす
ID_POPUP_MIN_FONT_SIZE = 11
ID_POPUP_MAX_FONT_SIZE = 15
# 文字ポップアップの最小幅。idealWidth や sizeHint が極端に
# 狭い値を返す経路（段ウィジェット再利用時の文書測定等）でも、
# 1文字ずつ折り返す細長い窓にしないための下限
# （2026-12-23 実機スクショ: アンカー子段が約60px幅で
# 画面いっぱいの高さになった）。画面がこれより狭い場合は
# 画面幅（cap）が優先する
TEXT_POPUP_MIN_WIDTH = 320
# 短い内容（あぼーん表示・BE取得中／失敗理由・画像の
# 「読み込み中…」等）まで最小幅320へ広げないための例外条件。
# 理想幅で測った高さ自体が小さく、最大幅時と比べても
# 大きく増えていないときだけ狭い幅を許す。測定高さが
# 小さい以上、細長い窓にはならない（2026-12-23 隣接監査）
SHORT_POPUP_MAX_HEIGHT = 192
# 短い内容でもこれ未満にはしない（1〜2文字だけの窓で
# 枠・余白に文字が埋もれないように）
SHORT_POPUP_MIN_WIDTH = 120


def text_popup_min_width(cap_width) -> int:
    """文字ポップアップの最小幅（cap が狭ければ cap まで）。"""
    try:
        cap = int(cap_width)
    except (TypeError, ValueError, OverflowError):
        cap = ID_POPUP_WIDTH
    return max(1, min(TEXT_POPUP_MIN_WIDTH, cap))


def short_popup_width(cap_width, ideal_width, height_at_ideal,
                      height_at_cap, height_limit):
    """短い内容だけ最小幅を下回ってよい幅（無ければ None）。

    理想幅（sizeHint 幅）で測った高さが小さく、最大幅時の
    高さ＋許容差にも収まり、高さ上限も超えないときだけ
    理想幅（下限 SHORT_POPUP_MIN_WIDTH）を返す。理想幅の
    測定が壊れて極小でも、その幅での高さが大きければ
    例外にはならないので細長化は再発しない。
    """
    try:
        cap = int(cap_width)
        ideal = int(ideal_width)
        ideal_height = int(height_at_ideal)
    except (TypeError, ValueError, OverflowError):
        return None
    cap = max(1, cap)
    if ideal <= 0 or ideal >= text_popup_min_width(cap):
        return None
    if ideal_height <= 0 \
            or ideal_height > SHORT_POPUP_MAX_HEIGHT:
        return None
    target = popup_height_target(height_at_cap, height_limit)
    if target is not None and ideal_height > target:
        return None
    try:
        limit = int(height_limit) \
            if height_limit is not None else None
    except (TypeError, ValueError, OverflowError):
        limit = None
    if limit is not None and ideal_height > limit:
        return None
    width = max(ideal, min(SHORT_POPUP_MIN_WIDTH, cap))
    if ideal_height > width * 3:
        return None
    return width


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
    sizeHint の高さが、最大幅時の高さ＋許容差（高さ上限に
    収まる場合は上限）を超え、最大幅なら低くなるときは
    最大幅で表示し、それ以外は sizeHint 幅を保つ（短い
    ポップアップが無駄に広がらず、画面高に収まる範囲でも
    縦長にならないように）。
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
    try:
        hint_h = int(hint_height)
        cap_h = int(height_at_cap)
    except (TypeError, ValueError, OverflowError):
        # 高さを測れていないときは短い内容の例外を当てず、
        # 最小幅を下回らない側へ倒す
        return max(text_popup_min_width(cap), hint)
    # 短い内容（読み込み中・短い失敗理由等）は最小幅320へ
    # 無駄に広げない。高さが小さい測定のときだけ許す
    short = short_popup_width(
        cap, hint, hint_h, cap_h, height_limit)
    if short is not None:
        return short
    # sizeHint が極端に狭くても最小幅を下回らない
    hint = max(text_popup_min_width(cap), hint)
    target = popup_height_target(cap_h, height_limit)
    if target is not None and hint_h > target \
            and 0 < cap_h < hint_h:
        return cap
    return hint


def popup_width_candidates(cap_width, ideal_width) -> list[int]:
    """文書ポップアップで測る幅候補（狭い順、最後は最大幅）。

    QTextDocument.idealWidth() は最長行基準のため、短い行が
    多いレス（行区切りの本文・AA等）では最大幅よりずっと
    狭くなる。その幅で表示するとヘッダー・本文が再折り返し
    して縦長になる（2026-12-23 実機報告、多重アンカーで
    たまに縦長）。理想幅から最大幅まで段階的に測り直し、
    高さが大きく増えない幅を選ぶための候補を返す。
    """
    try:
        cap = int(cap_width)
    except (TypeError, ValueError, OverflowError):
        cap = ID_POPUP_WIDTH
    cap = max(1, cap)
    try:
        ideal = int(ideal_width)
    except (TypeError, ValueError, OverflowError):
        ideal = cap
    if ideal <= 0:
        ideal = cap
    # 理想幅が極端に狭い測定でも最小幅から測り始める
    ideal = max(text_popup_min_width(cap), min(ideal, cap))
    # 理想幅の倍数も候補に入れる。最大幅の割合だけだと
    # 理想幅200→最大幅560で次が336まで飛び、260程度で
    # 収まる内容まで無駄に広がる
    widths = {ideal, cap}
    for ratio in (0.6, 0.75, 0.9):
        widths.add(int(cap * ratio))
    for factor in (1.4, 2.0):
        widths.add(int(ideal * factor))
    return sorted(w for w in widths if ideal <= w <= cap)


def popup_height_target(height_at_cap, height_limit) -> int | None:
    """狭い幅を許す高さの上限（最大幅時の高さ＋許容差）。

    最大幅なら高さ上限に収まるのに、狭い幅では上限を超えて
    スクロールになる幅は選ばない（ID自動縮小・被アンカー
    件数選択が最大幅基準の測定とずれるため）。最大幅でも
    上限を超える場合は、最大幅時の高さから大きく増える
    縦長だけを避ける。
    """
    try:
        cap_height = int(height_at_cap)
    except (TypeError, ValueError, OverflowError):
        return None
    if cap_height <= 0:
        return None
    target = cap_height + max(28, (cap_height + 4) // 5)
    try:
        limit = int(height_limit) \
            if height_limit is not None else None
    except (TypeError, ValueError, OverflowError):
        limit = None
    if limit is not None and cap_height <= limit:
        target = min(target, limit)
    elif limit is not None and cap_height > limit:
        # 最大幅でもスクロールする内容で狭い幅を許しすぎると、
        # 表示高は上限で同じなのに見える量だけ減る細長窓に
        # なる。AA等で高さがほぼ増えない狭さは許し、増える
        # 分は1割までに絞る
        target = cap_height + max(28, (cap_height + 9) // 10)
    return target


def choose_measured_popup_width(measurements, height_at_cap,
                                height_limit):
    """測定結果 [(幅, 高さ), ...]（狭い順）から表示幅・高さを選ぶ。

    高さ目標に収まる最初の（＝最も狭い）幅を返し、どれも
    収まらなければ最後（最大幅）を返す。測定が無ければ None。
    """
    chosen = None
    target = popup_height_target(height_at_cap, height_limit)
    for index, (width, height) in enumerate(measurements):
        chosen = (width, height)
        if target is None:
            return chosen
        try:
            if int(height) <= target:
                # 高さ上限を超えてスクロールするのに、広げれば
                # 低くなる候補がある場合は狭い幅を選ばない。
                # 最大幅時の測定が膨らんで目標が緩んだ経路でも
                # 細長い窓にしないための最終ガード
                try:
                    limit = int(height_limit) \
                        if height_limit is not None else None
                except (TypeError, ValueError, OverflowError):
                    limit = None
                if limit is not None and int(height) > limit:
                    wider = [
                        (w, h) for w, h in measurements[index + 1:]
                        if _height_value(h) is not None
                        and _height_value(h) < int(height)]
                    if wider:
                        return min(
                            wider,
                            key=lambda item: (_height_value(item[1]),
                                              item[0]))
                return chosen
        except (TypeError, ValueError, OverflowError):
            return chosen
    return chosen


def _height_value(height):
    try:
        return int(height)
    except (TypeError, ValueError, OverflowError):
        return None


def compact_popup_font_size(size) -> int:
    """レス系ポップアップ本文フォントの開始サイズ（px）。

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


_IMG_SRC_RE = re.compile(
    r"<img\b[^>]*?\bsrc\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
    re.IGNORECASE)
_LINK_HREF_RE = re.compile(
    r"<link\b[^>]*?\bhref\s*=\s*(?:\"([^\"]*)\"|'([^']*)'"
    r"|([^\s>]+))", re.IGNORECASE)


def _local_file_path(src: str):
    """file URI をローカルパスへ（file 以外・壊れていれば None）。"""
    try:
        parsed = urlparse(src)
    except ValueError:
        return None
    if parsed.scheme.lower() != "file":
        return None
    path = unquote(parsed.path or "")
    # file:///C:/... の先頭スラッシュは Windows パスではない
    if re.match(r"^/[A-Za-z]:/", path):
        path = path[1:]
    return path or None


def local_file_resources(html_text) -> list:
    """HTML中のローカル画像・CSS参照 [(種別, src, パス), ...]。

    表示側 QTextBrowser は file URI のスキン画像・CSS を
    読み込むが、測定用の素の QTextDocument は読み込まない。
    そのままだと <SKINPATH/> 画像入りの PopupRes 等で
    測定だけ小さくなり、窓が中身より小さくなる。
    相対パスは表示側でも基準が定まらないため対象外。
    """
    found = []
    seen = set()
    for kind, pattern in (("image", _IMG_SRC_RE),
                          ("stylesheet", _LINK_HREF_RE)):
        for match in pattern.finditer(html_text or ""):
            src = _html.unescape(
                next(g for g in match.groups() if g is not None))
            path = _local_file_path(src.strip())
            if path is None:
                continue
            if kind == "stylesheet" \
                    and not path.lower().endswith(".css"):
                continue
            if (kind, src) in seen:
                continue
            seen.add((kind, src))
            found.append((kind, src, path))
    return found


def prime_measure_document(measure_doc, text, source_doc=None,
                           font=None):
    """測定用文書を表示文書と同じ素性へ揃える（setHtml 前）。

    フォント（明示指定＞表示文書の defaultFont）・文書余白・
    基準URL・defaultStyleSheet を表示文書から引き継ぎ、
    ローカル画像は addResource で、ローカルCSSは
    defaultStyleSheet へ足して、表示と測定がずれないように
    する。読めないものは黙って飛ばす（測定失敗で表示自体を
    止めない）。
    """
    chosen_font = font
    if chosen_font is None and source_doc is not None:
        getter = getattr(source_doc, "defaultFont", None)
        if callable(getter):
            try:
                chosen_font = getter()
            except Exception:  # noqa: BLE001
                chosen_font = None
    if chosen_font is not None:
        try:
            measure_doc.setDefaultFont(chosen_font)
        except Exception:  # noqa: BLE001
            pass
    css = ""
    if source_doc is not None:
        for getter_name, setter_name in (
                ("documentMargin", "setDocumentMargin"),
                ("baseUrl", "setBaseUrl")):
            getter = getattr(source_doc, getter_name, None)
            setter = getattr(measure_doc, setter_name, None)
            if callable(getter) and callable(setter):
                try:
                    setter(getter())
                except Exception:  # noqa: BLE001
                    pass
        getter = getattr(source_doc, "defaultStyleSheet", None)
        if callable(getter):
            try:
                css = getter() or ""
            except Exception:  # noqa: BLE001
                css = ""
    resources = local_file_resources(text)
    for kind, _src, path in resources:
        if kind != "stylesheet":
            continue
        try:
            raw = Path(path).read_bytes()[:262144]
        except OSError:
            continue
        for encoding in ("utf-8", "cp932"):
            try:
                css += "\n" + raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            css += "\n" + raw.decode("utf-8", errors="replace")
    if css:
        try:
            measure_doc.setDefaultStyleSheet(css)
        except Exception:  # noqa: BLE001
            pass
    images = [(src, path) for kind, src, path in resources
              if kind == "image"]
    if images:
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QPixmap, QTextDocument
        except Exception:  # noqa: BLE001 - Qt 無し環境では飛ばす
            return measure_doc
        for src, path in images:
            try:
                if Path(path).stat().st_size > 16 * 1024 * 1024:
                    continue
                pixmap = QPixmap(path)
                if pixmap.isNull():
                    continue
                measure_doc.addResource(
                    QTextDocument.ResourceType.ImageResource,
                    QUrl(src), pixmap)
            except Exception:  # noqa: BLE001
                continue
    return measure_doc


def measure_popup_text_height(widget, text, width, font=None,
                              inset: int = 8):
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
        doc.setDocumentMargin(3)
        # 表示文書がある段（文字ポップアップ）では素性を
        # 引き継ぎ、スキンのローカル画像・CSSでも測定が
        # 表示より小さくならないようにする。余白は inset の
        # 前提（3px）と揃えるため prime の後に戻す
        source_doc = None
        document = getattr(widget, "document", None)
        if callable(document):
            source_doc = document()
        prime_measure_document(
            doc, text, source_doc=source_doc, font=font)
        doc.setDocumentMargin(3)
        doc.setHtml(text)
        # 枠・余白分を引く。文字ブラウザは文書余白左右各3px
        # ＋border左右1pxで8、画像ラベルはpadding左右各6px
        # ＋borderで14（呼び出し側が inset で渡す）。揃えないと
        # 測定より実表示が狭く、折り返し増で末尾が切れる
        inset = max(0, int(inset))
        doc.setTextWidth(max(1, int(width) - inset))
        height = doc.size().height()
        if not height or height <= 0:
            return None
        return int(math.ceil(height)) + inset
    except Exception:  # noqa: BLE001 - 測定失敗は従来測定へ
        return None
