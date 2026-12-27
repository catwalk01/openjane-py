"""レス/ID/画像ポップアップと画像ビューア・サムネイル（MainWindowミックスイン）。

ポップアップは Jane のように重ねられる。スレ表示のリンク
ホバーで1段目、その中の >>N / ID / 画像・動画リンクのホバーで
子ポップアップを重ねる（最大 MAX_POPUP_DEPTH 段、同じ対象への
循環は開かない）。親から子へマウスを移す途中で閉じないよう、
閉じる判定は猶予タイマー＋カーソル位置で行う。
"""

from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QPixmap

from .asyncutil import _fail_reason, run_async
from .dialogs import ImageViewerDialog, ImageViewerWidget, ThreadView
from .image_viewer import (clamp_geometry,
                           delete_image_cache_files,
                           image_cache_path)
from .model import Thread
from .net import FetchResult, fetch
from .popup_chain import (MAX_POPUP_DEPTH, POPUP_CLOSE_GRACE_MS,
                          internal_res_number, is_image_popup_url,
                          levels_to_close, popup_ancestor_allows,
                          popup_copy_text, popup_plain_text,
                          popup_res_segments)
from .popup_widget import HoverPopupBrowser, HoverPopupLabel
from .render import (be_icon_urls, body_to_html, image_urls,
                     is_be_icon_https_url, selected_image_urls,
                     selected_media_urls)
from .video import (classify_video_url, is_video_url,
                    is_youtube_thumbnail_url,
                    video_thumbnail_resource, video_urls,
                    youtube_thumbnail_url)
from .skin import (Skin, clamp_popup_pos, count_ids, id_ordinals,
                   id_popup_html)
from .thumblimits import thumbnail_fetch_allowed


def _make_measure_doc(widget, doc, text):
    """測定用文書と「新しい文書で測れたか」を返す。

    段ウィジェット再利用時は前回表示の狭いビューポート幅が
    表示文書のレイアウトに残り、最大幅で測っても狭い幅基準の
    高さが返って目標が緩み、極小幅の細長い窓になる経路が
    あった（2026-12-23 実機スクショ、アンカー子段が約60px
    幅で画面いっぱいの高さ。原因は推定）。測定は表示文書に
    ぶら下がらない新しい文書で組み、フォント・余白・
    スタイル・スキンのローカル画像は表示文書から引き継ぐ。
    作れなければ表示文書で測る（その場合は短い内容の
    最小幅例外を当てない）。
    """
    if not text:
        return doc, False
    try:
        from PySide6.QtGui import QTextDocument

        from .popupsize import prime_measure_document
        fresh = QTextDocument()
        prime_measure_document(fresh, text, source_doc=doc)
        fresh.setHtml(text)
        return fresh, True
    except Exception:  # noqa: BLE001 - 従来測定へ
        return doc, False


class PopupOpsMixin:
    # --- 重ねポップアップの段管理 -----------------------------------

    def _popup_stack_list(self) -> list:
        stack = getattr(self, "_popup_stack", None)
        if stack is None:
            stack = self._popup_stack = []
        return stack

    def _wire_popup_widget(self, widget, level: int) -> None:
        """段ごとのホバー・クリック・出入りを配線する（1回だけ）。"""
        if getattr(widget, "_popup_wired_level", None) == level:
            return
        widget._popup_wired_level = level
        widget.linkHovered.connect(
            lambda url, lv=level, w=widget:
            self._popup_link_hovered_widget(w, lv, url))
        widget.linkActivated.connect(
            lambda url, lv=level: self._popup_link_clicked(lv, url))
        widget.on_plain_click = \
            lambda lv=level: self._popup_plain_clicked(lv)
        widget.on_enter = lambda lv=level: self._popup_entered(lv)
        widget.on_leave = lambda lv=level: self._popup_left(lv)
        widget.on_context_menu = \
            lambda pos, lv=level, w=widget: \
            self._popup_context_menu(lv, w, pos)
        widget.on_select_end = self._schedule_popup_close

    def _popup_widget(self, level: int, kind: str):
        """level 段目のポップアップウィジェット（段ごとに再利用）。"""
        if level == 0:
            widget = self.image_popup if kind == "image" else self.popup
            # 1段目のもう一方（文字/画像）が残っていたら消す
            other = self.popup if kind == "image" else self.image_popup
            other.hide()
        else:
            # 文字段（ブラウザ）と画像段（ラベル）は別々に
            # 再利用する（同じ段で文字→画像へ切り替わっても
            # 前の表示・選択・ホバー状態を引きずらない）
            pool = getattr(self, "_popup_pool", None)
            if pool is None:
                pool = self._popup_pool = {}
            widget = pool.get((level, kind))
            if widget is None:
                widget = pool[(level, kind)] = (
                    HoverPopupLabel(self) if kind == "image"
                    else HoverPopupBrowser(self))
                widget.hide()
        self._wire_popup_widget(widget, level)
        return widget

    def _set_popup_entry(self, level: int, widget, thread, key,
                         kind: str, url: str = "") -> None:
        stack = self._popup_stack_list()
        timer = getattr(self, "_popup_close_timer", None)
        if timer is not None:
            timer.stop()
        self._close_popups_from(level + 1)
        # 非同期画像取得の世代照合用。閉じて同じURLを開き直した
        # ときに古い取得結果が新しい表示へ当たらないようにする
        generation = getattr(self, "_popup_generation", 0) + 1
        self._popup_generation = generation
        entry = {"widget": widget, "thread": thread, "key": key,
                 "kind": kind, "url": url,
                 "generation": generation}
        if level < len(stack):
            stack[level] = entry
        else:
            stack.append(entry)
        if level == 0:
            self._popup_hover_key = key
            self._popup_image_url = url if kind == "image" else ""
        return entry

    def _close_popups_from(self, level: int) -> None:
        stack = self._popup_stack_list()
        for entry in stack[level:]:
            entry["widget"].hide()
            # 選択ドラッグ中に閉じると release が届かず
            # _popup_selecting が残り、次回表示で猶予クローズも
            # 子ポップアップも効かなくなる。閉じるときに落とす
            entry["widget"]._popup_selecting = False
            entry["widget"]._popup_drag_selected = False
        del stack[level:]
        if level == 0:
            self._popup_hover_key = None
            self._popup_image_url = ""

    def close_popups(self) -> None:
        """全段のポップアップを閉じる（NG登録時・クリック後等）。

        タブ切替・再描画など初期化途中の経路からも呼ばれるので、
        ポップアップ生成前でも落ちないようにする。
        """
        timer = getattr(self, "_popup_close_timer", None)
        if timer is not None:
            timer.stop()
        self._close_popups_from(0)
        # 段管理の外で表示された分（旧経路）も残さない
        for name in ("popup", "image_popup"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.hide()

    def _close_popups_for_thread(self, thread) -> None:
        """そのスレのポップアップが出ていれば全段閉じる。

        スレ更新・抽出切替・フォント/スキン再適用で本文が
        描き直されると、ホバー元アンカーの位置も内容も変わる。
        古いポップアップを残すと更新前の ID 件数や、消えた
        アンカーの内容を見せ続けてしまう。
        """
        if any(entry.get("thread") is thread
               for entry in self._popup_stack_list()):
            self.close_popups()

    @staticmethod
    def _fit_popup_widget(widget, cap_width, height_limit,
                          text=None,
                          prefer_cap_width: bool = False) -> int:
        """ポップアップの幅・高さを決めて本来の高さを返す。

        QLabel の adjustSize（sizeHint）は折り返し幅を自分で
        決めるため、最大幅より狭い幅基準の高さになりやすい。
        その高さで ID／被アンカーの件数を減らすと、最大幅
        なら収まるのに1レスまで減ってしまう（2026-12-22
        実機報告）。heightForWidth(最大幅) でも測り、高さ
        上限を超えるときは最大幅で表示する。短い内容は
        sizeHint 幅のまま（無駄に広げない）。
        """
        from .popupsize import choose_popup_width
        pixmap = getattr(widget, "pixmap", None)
        if callable(pixmap) and pixmap() is not None \
                and not pixmap().isNull():
            # 画像ラベルは padding6px＋border1px（左右・上下
            # とも14）。小さい画面では adjustSize 任せだと
            # maximumWidth で切れるか画面外へはみ出すので、
            # 元画像（_popup_pixmap_base）から上限内へ縮める。
            # 大きい画面へ移った収め直しで戻せるよう元を残す
            base = getattr(widget, "_popup_pixmap_base", None) \
                or pixmap()
            inset = 14
            max_w = max(1, int(cap_width) - inset)
            max_h = None if height_limit is None else max(
                1, int(height_limit) - inset)
            if base.width() > max_w or (
                    max_h is not None and base.height() > max_h):
                scaled = base.scaled(
                    max_w, max_h if max_h is not None
                    else base.height(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
            else:
                scaled = base
            if scaled is not pixmap():
                widget.setPixmap(scaled)
            widget.setMinimumSize(0, 0)
            widget.resize(scaled.width() + inset,
                          scaled.height() + inset)
            return scaled.height() + inset
        document = getattr(widget, "document", None)
        if callable(document):
            # 文字ポップアップ（QTextBrowser）は文書の実寸で
            # 決める。QLabel の sizeHint 基準だと狭い幅の高さで
            # 窓だけ大きくなり中身の下に空きが残った
            import math as _math
            doc = document()
            measure_doc, fresh_measured = _make_measure_doc(
                widget, doc, text)
            margin = doc.documentMargin()
            frame = 2 * widget.frameWidth()
            # スタイルシートの border 左右1px も引く
            # （frameWidth は NoFrame だと0で、枠分だけ実表示が
            # 測定より狭くなり最長行が折り返して末尾が切れた）。
            # measure_popup_text_height の inset=8 と揃える
            pad = frame + 2 * margin + 2
            cap = max(1, int(cap_width))

            def measure_at(width, extra=0):
                measure_doc.setTextWidth(
                    max(1, width - pad - extra))
                return int(_math.ceil(
                    measure_doc.size().height())) \
                    + int(_math.ceil(pad))

            height_at_cap = measure_at(cap)
            ideal = int(_math.ceil(measure_doc.idealWidth())) \
                + int(_math.ceil(pad))
            # idealWidth は最長行基準。短い行が多いレスでは
            # 狭くなりすぎ、その幅で再折り返しして縦長になる
            # （2026-12-23 実機報告、多重アンカーでたまに）。
            # 理想幅から最大幅まで段階的に測り、高さが大きく
            # 増えない最も狭い幅を選ぶ。IDポップアップ
            # （prefer_cap_width）は自動縮小の測定が最大幅
            # 基準なので、狭めてスクロール化させない
            from .popupsize import (choose_measured_popup_width,
                                    popup_height_target,
                                    popup_width_candidates)
            if prefer_cap_width or ideal <= 0 or ideal >= cap:
                width, desired = cap, height_at_cap
            else:
                target = popup_height_target(
                    height_at_cap, height_limit)
                measurements = []
                for candidate in popup_width_candidates(
                        cap, ideal):
                    height = height_at_cap if candidate == cap \
                        else measure_at(candidate)
                    measurements.append((candidate, height))
                    if target is None or height <= target:
                        # 目標に収まったらそれ以上広げない
                        break
                width, desired = choose_measured_popup_width(
                    measurements, height_at_cap, height_limit)
            from .popupsize import (short_popup_width,
                                    text_popup_min_width)
            min_width = text_popup_min_width(cap)
            if width < min_width:
                # 測定結果がどうであれ最小幅を下回らない
                width = min_width
                desired = measure_at(width)
            if fresh_measured and not prefer_cap_width \
                    and ideal < min_width:
                # あぼーん・BE取得中／短い失敗理由等の短い
                # 内容まで最小幅320へ広げない。理想幅で測った
                # 高さ自体が小さいときだけ狭く保つ（測定が
                # 表示文書フォールバックのときは当てない）
                short = short_popup_width(
                    cap, ideal, measure_at(ideal),
                    height_at_cap, height_limit)
                if short is not None:
                    width = short
                    desired = measure_at(width)
            if width < cap and (
                    (height_limit is not None
                     and desired > height_limit)
                    or desired > width * 3):
                # スクロールする／極端に縦長なのに狭い幅のまま
                # 出さない。最大幅で低くなるなら最大幅にする
                # （候補測定を途中で打ち切った場合の最終ガード）
                cap_height = measure_at(cap)
                if cap_height < desired:
                    width, desired = cap, cap_height
            if height_limit is not None \
                    and desired > height_limit:
                # スクロールバーが出る分だけ本文幅が狭くなり
                # 折り返しが増えるので、先に差し引いて測り直す
                # （窓幅自体は狭めない）
                bar = widget.verticalScrollBar()
                bar_w = bar.sizeHint().width() if bar else 16
                desired = measure_at(width, bar_w)
            # 表示文書の幅を選んだ幅へ合わせ直す（測定用文書と
            # 別なので、前回表示の狭い幅が残らないようにする）
            doc.setTextWidth(max(1, width - pad))
            shown = desired if height_limit is None \
                else min(desired, height_limit)
            # 最小幅を窓自体にも当て、表示後の polish や
            # adjustSize で極小幅へ縮まないようにする。
            # 短い内容の例外で選んだ幅より大きい最小幅を
            # 当てると窓が最小幅へ戻ってしまうので、選んだ
            # 幅を上限にする
            widget.setMinimumSize(min(min_width, width), 0)
            widget.resize(width, max(1, shown))
            return desired
        hint = widget.sizeHint()
        hint_width = hint.width()
        hint_height = hint.height()
        height_at_cap = hint_height
        height_for_width = getattr(widget, "heightForWidth", None)
        has_hfw = getattr(widget, "hasHeightForWidth", None)
        if callable(height_for_width) and callable(has_hfw) \
                and has_hfw():
            measured = height_for_width(cap_width)
            if measured and measured > 0:
                height_at_cap = measured
        # 文書で直接測れたらそちらを正にする（QLabel 測定が
        # 狭い幅基準のまま返る経路で件数を減らさないため）
        from .popupsize import measure_popup_text_height
        # ラベル段は padding6px＋border1px で inset=14
        # （文字ブラウザの8で測ると実表示が狭く末尾が切れる）
        doc_at_cap = measure_popup_text_height(
            widget, text, cap_width, inset=14)
        if doc_at_cap is not None:
            height_at_cap = doc_at_cap
            if hint_width and hint_width < cap_width:
                doc_at_hint = measure_popup_text_height(
                    widget, text, hint_width, inset=14)
                if doc_at_hint is not None:
                    hint_height = doc_at_hint
            else:
                hint_height = doc_at_cap
        width = choose_popup_width(
            cap_width, hint_width, hint_height,
            height_at_cap, height_limit)
        desired = hint_height
        if width == cap_width:
            # 最大幅で測った高さが正（heightForWidth の再測定が
            # 0 を返しても、狭い幅基準の高い値で件数を減らさない）
            desired = height_at_cap
        elif width != hint_width:
            # 最小幅へ広げた／短い内容の下限へ寄せた幅では、
            # 狭い幅基準の hint_height のままだと窓の下に
            # 空きが残る。選んだ幅で測り直す（文書測定を正に
            # し、heightForWidth が0を返す経路でも空きを
            # 残さない）
            doc_at_width = measure_popup_text_height(
                widget, text, width, inset=14)
            if doc_at_width is not None:
                desired = doc_at_width
            elif callable(height_for_width):
                measured = height_for_width(width)
                if measured and measured > 0:
                    desired = measured
        if width < cap_width and height_at_cap < desired and (
                (height_limit is not None
                 and desired > height_limit)
                or desired > width * 3):
            # ラベル段も、スクロール／極端な縦長になる狭い幅
            # より最大幅を優先する（文書段と同じ最終ガード）
            width, desired = cap_width, height_at_cap
        shown = desired if height_limit is None \
            else min(desired, height_limit)
        from .popupsize import text_popup_min_width
        set_minimum = getattr(widget, "setMinimumSize", None)
        if callable(set_minimum):
            # 短い内容の例外で選んだ幅より大きい最小幅を
            # 当てると窓が最小幅320へ戻ってしまう
            set_minimum(min(text_popup_min_width(cap_width),
                            int(width)), 0)
        widget.resize(max(1, min(int(width), int(cap_width))),
                      max(1, shown))
        return desired

    def _popup_avail_for(self, widget):
        """そのポップアップがある画面の表示可能領域。

        収め直しはカーソル画面基準だと、設定画面等でカーソルが
        別モニタにあるときポップアップがそちらへ飛ぶ。
        """
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication
        center = QPoint(widget.x() + widget.width() // 2,
                        widget.y() + widget.height() // 2)
        screen = QGuiApplication.screenAt(center) \
            or QGuiApplication.screenAt(QCursor.pos()) \
            or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else None

    def _refit_popup_widget(self, widget) -> None:
        """フォント再適用後に表示中ポップアップを収め直す。

        setFont だけではトップレベル窓の大きさは変わらず、
        大きくした分だけ文字が切れる。位置はカーソルへ
        飛ばさず、今の位置を画面内へ寄せるだけにする。
        """
        if widget is None or not widget.isVisible():
            return
        # 画面はポップアップ自身の位置で決める（カーソル画面
        # 基準だと別モニタへ飛ぶ）。旧経路・テスト用に
        # _popup_avail しか無いホストではそちらへ落とす
        avail_for = getattr(self, "_popup_avail_for", None)
        avail = avail_for(widget) if callable(avail_for) \
            else self._popup_avail()
        # 最大幅・最大高は表示時に意図した上限
        # （_popup_cap_width / _popup_cap_height）を正にする。
        # maximumWidth/Height は小さい画面で表示したときの
        # クランプ値が残り、大きい画面へ移っても狭いままになる
        cap = getattr(widget, "_popup_cap_width", None)
        if not cap or cap >= 16777215:
            cap = widget.maximumWidth()
        if avail is not None:
            cap = min(cap, avail.width())
        if cap >= 16777215:
            cap = widget.width()
        # 高さ上限は表示時に決めた上限と画面高の小さい方。
        # 意図した上限が無い（None=画面高まで）場合は画面高。
        # 控えが無い旧経路では maximumHeight を使う
        if hasattr(widget, "_popup_cap_height"):
            limits = []
            if widget._popup_cap_height:
                limits.append(widget._popup_cap_height)
            if avail is not None and avail.height() > 0:
                limits.append(avail.height())
            height_limit = min(limits) if limits else None
        else:
            limits = []
            if widget.maximumHeight() < 16777215:
                limits.append(widget.maximumHeight())
            if avail is not None and avail.height() > 0:
                limits.append(avail.height())
            height_limit = min(limits) if limits else None
        # resize が前回のクランプ値で頭打ちにならないよう、
        # 今回の上限へ当て直す。前回の最小幅（文字段の下限）が
        # 今回の上限より大きいと競合するので先に外す
        # （_fit_popup_widget が今回の下限を当て直す）
        set_minimum = getattr(widget, "setMinimumSize", None)
        if callable(set_minimum):
            set_minimum(0, 0)
        set_max_w = getattr(widget, "setMaximumWidth", None)
        if callable(set_max_w):
            set_max_w(max(1, int(cap)))
        set_max_h = getattr(widget, "setMaximumHeight", None)
        if callable(set_max_h):
            set_max_h(height_limit if height_limit is not None
                      else 16777215)
        widget._popup_desired_height = self._fit_popup_widget(
            widget, max(1, cap), height_limit,
            text=widget.text() if hasattr(widget, "text") else None,
            prefer_cap_width=bool(getattr(
                widget, "_popup_prefer_cap_width", False)))
        if avail is None:
            return
        x = max(avail.x(),
                min(widget.x(), avail.x() + avail.width()
                    - widget.width()))
        y = max(avail.y(),
                min(widget.y(), avail.y() + avail.height()
                    - widget.height()))
        widget.move(x, y)

    def _schedule_popup_close(self) -> None:
        """猶予後にカーソル位置で閉じる段を決める。

        親から子へ移る途中・リンクからポップアップへ移る途中で
        閉じないための猶予。満了時にカーソルが入っている段は
        残し、それより深い段だけ閉じる。どこにも無ければ全段。
        """
        stack = self._popup_stack_list()
        if not stack:
            return
        if getattr(self, "_popup_menu_open", False):
            # 右クリックメニュー表示中。メニューへマウスが
            # 移った leave でポップアップを閉じない
            return
        if any(getattr(e["widget"], "_popup_selecting", False)
               for e in stack):
            # 本文を選択ドラッグ中。外へはみ出しても閉じず、
            # 離したとき（on_select_end）に判定を再開する
            return
        timer = getattr(self, "_popup_close_timer", None)
        if timer is None:
            timer = self._popup_close_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._popup_close_timeout)
        if timer.isActive():
            # リンク外を移動し続けるたびに猶予を延ばすと、
            # 離れたポップアップがマウスを止めるまで残る。
            # ポップアップ近傍（親→子へ移る途中）でだけ延ばす
            pos = QCursor.pos()
            near = False
            for entry in stack:
                widget = entry["widget"]
                if not widget.isVisible():
                    continue
                geo = widget.geometry()
                if geo.x() - 96 <= pos.x() \
                        < geo.x() + geo.width() + 96 \
                        and geo.y() - 96 <= pos.y() \
                        < geo.y() + geo.height() + 96:
                    near = True
                    break
            if not near:
                return
        timer.start(POPUP_CLOSE_GRACE_MS)

    def _popup_close_timeout(self) -> None:
        stack = self._popup_stack_list()
        geometries = []
        for entry in stack:
            widget = entry["widget"]
            if widget.isVisible():
                geo = widget.geometry()
                geometries.append(
                    (geo.x(), geo.y(), geo.width(), geo.height()))
            else:
                geometries.append(None)
        pos = QCursor.pos()
        close_from = levels_to_close(
            geometries, (pos.x(), pos.y()))
        if 0 < close_from < len(stack):
            # 親の中に居て子段が開いている。子へ移る途中
            # （子段の近傍）なら閉じずに判定を延ばす。子段が
            # 親リンクを覆って linkHovered("") が来た直後に
            # 子段が消える経路を防ぐ。遠くへ離れたら閉じる
            geo = geometries[close_from]
            if geo is not None and \
                    geo[0] - 96 <= pos.x() < geo[0] + geo[2] + 96 \
                    and geo[1] - 96 <= pos.y() \
                    < geo[1] + geo[3] + 96:
                timer = getattr(self, "_popup_close_timer", None)
                if timer is not None:
                    timer.start(POPUP_CLOSE_GRACE_MS)
                    return
        self._close_popups_from(close_from)

    def _popup_entered(self, level: int) -> None:
        timer = getattr(self, "_popup_close_timer", None)
        if timer is not None:
            timer.stop()
        # 親へ戻ったら、子は猶予後に閉じる（子へ入り直せば
        # enter で取り消される）
        if len(self._popup_stack_list()) > level + 1:
            self._schedule_popup_close()

    def _popup_left(self, level: int) -> None:
        self._schedule_popup_close()

    def _popup_entry_thread(self, level: int):
        stack = self._popup_stack_list()
        if 0 <= level < len(stack):
            return stack[level]["thread"]
        return None

    # --- 各種ポップアップ表示 ---------------------------------------

    def show_res_popup(self, number: int, thread=None) -> None:
        """数字キー（Ctrl+数字）のレスポップアップ。

        PopupRes.html テンプレートで描く。NGは伏せる。
        thread はキー入力元ビューのスレ（分離・分割・重複タブで
        current_thread と食い違う場合に備える）。
        """
        if thread is None:
            thread = self.current_thread
        if thread is None:
            return
        key = (id(thread), f"reskey:{number}", len(thread.res_list))
        if self._show_res_popup_at(thread, number, 0, key):
            # 同じキーを再表示したら古い失効タイマーで閉じない
            generation = self._popup_stack_list()[0].get(
                "generation")
            QTimer.singleShot(
                4000, lambda k=key, g=generation:
                self._expire_res_popup(k, g))

    def _expire_res_popup(self, key, generation=None) -> None:
        stack = self._popup_stack_list()
        if not stack or stack[0]["key"] != key \
                or stack[0].get("generation") != generation:
            return
        if getattr(self, "_popup_menu_open", False) or any(
                getattr(e["widget"], "_popup_selecting", False)
                for e in stack):
            # 右クリックメニュー表示中・選択ドラッグ中は
            # 失効タイマーでも閉じない（猶予クローズと揃える）。
            # 終わった後の判定用に張り直す
            QTimer.singleShot(
                4000, lambda k=key, g=generation:
                self._expire_res_popup(k, g))
            return
        # 中を見ている間は閉じない（子ポップアップ含む）
        pos = QCursor.pos()
        geometries = []
        for entry in stack:
            geo = entry["widget"].geometry()
            geometries.append(
                (geo.x(), geo.y(), geo.width(), geo.height()))
        if levels_to_close(geometries, (pos.x(), pos.y())) == 0:
            self.close_popups()
        else:
            QTimer.singleShot(
                4000, lambda k=key, g=generation:
                self._expire_res_popup(k, g))

    def _popup_body_html(self, body: str) -> str:
        """ポップアップ用本文HTML（ReplaceStr は本表示と揃える）。

        本表示だけ ReplaceStr を効かせると、伏せた語や書き換えた
        URLがポップアップ（子段含む）で元のまま漏れる。
        サムネイルは埋め込まずリンクだけ残す。
        """
        cached = getattr(self, "_body_html_cached", None)
        if cached is not None:
            return cached(body, embed_images=False)
        return body_to_html(
            body, link_color=self.settings.link_color,
            anchor_link_color=self.settings.anchor_link_color)

    def _popup_font(self, widget):
        """ポップアップの実効フォント（ヒント優先、無ければスレ欄）。"""
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication

        from .colors import area_style, thread_view_font
        hint = area_style(self.settings.area_styles, "hint")
        family, size = thread_view_font(
            self.settings.area_styles, self.settings.font_size)
        if hint["font_family"]:
            family = hint["font_family"]
        if hint["font_size"]:
            size = hint["font_size"]
        app = QApplication.instance()
        font = QFont(app.font()) if app is not None \
            else QFont(widget.font())
        if family:
            font.setFamily(family)
        if size:
            font.setPixelSize(size)
        from .colors import smooth_text_font
        font = smooth_text_font(font)
        return font, family, size, hint

    def _show_res_popup_at(self, thread: Thread, number: int,
                           level: int, key) -> bool:
        res = next((r for r in thread.res_list
                    if r.number == number), None)
        if res is None:
            self._close_popups_from(level)
            return False
        skin = self._skin_for_thread(thread)
        my_posts, replies, marked = \
            self._res_mark_numbers(thread)
        if self._is_ng_res(thread, res):
            from .skin import aboon_label
            text = skin.popup_wrap(aboon_label(
                number, my_post=number in my_posts,
                reply=number in replies,
                marked=number in marked))
        else:
            text = skin.render_popup(
                res, self._popup_body_html(res.body),
                id_color_rules=self._id_color_rules(),
                id_counts=count_ids(thread.res_list),
                id_ordinals=id_ordinals(thread.res_list),
                my_post=res.number in my_posts,
                reply=res.number in replies,
                marked=res.number in marked,
                **self._res_color_kwargs(thread))
        self._show_popup(text, 560, skin=skin, level=level,
                         thread=thread, key=key)
        return True

    @staticmethod
    def _id_ordinals(thread: Thread) -> dict[int, int]:
        """レス番号 → そのIDの何回目の書き込みか。"""
        return id_ordinals(thread.res_list)

    def _popup_avail(self):
        """カーソルのある画面の表示可能領域（取れなければ None）。"""
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.screenAt(QCursor.pos()) \
            or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else None

    def _move_popup_on_screen(self, widget) -> None:
        avail = self._popup_avail()
        cursor = QCursor.pos()
        if avail is not None:
            x, y = clamp_popup_pos(
                cursor.x(), cursor.y(),
                widget.width(), widget.height(),
                avail.x(), avail.y(), avail.width(), avail.height())
            widget.move(x, y)
        else:
            widget.move(cursor.x() + 12, cursor.y() + 16)

    def _show_popup(self, text: str, max_width: int,
                    skin: Skin | None = None, level: int = 0,
                    thread=None, key=None,
                    keep_position: bool = False,
                    max_height: int | None = None,
                    compact: bool = False,
                    compact_font_size: int | None = None):
        """ポップアップを画面内に収めて表示する。

        最大幅・最大高は表示のたびに設定し直す（IDポップ
        アップの上限がアンカーポップアップに残らないように）。
        compact_font_size は自動縮小で決めた本文サイズ。
        compact はIDポップアップ用の余白を詰めた表示。スキンに背景色・
        基本文字色（attrib.ini）があればラベル自体にも付け、
        暗い背景スキンで白地に白文字等にならないようにする
        （本文側の popup_wrap と二重に効いても問題ない）。
        色が無いスキンではスタイルシートを外して既定に戻す。
        level 段目に表示し、それより深い段は閉じる。
        keep_position は表示中ポップアップの中身差し替え用
        （BEプロフィール取得完了等）。カーソル位置へ飛ばさず、
        現在位置基準で画面内へ寄せ直すだけにする。
        """
        from .colors import qss_rules, strip_skin_font_attrs
        widget = self._popup_widget(level, "text")
        was_visible = widget.isVisible()
        widget._popup_hover_url = ""
        # フォントはヒント指定が無ければスレビューの実効フォント
        # （種類・サイズ）に合わせる。表示のたびに当てるので、
        # 設定変更後も古いフォントが残らない
        font, family, size, hint = self._popup_font(widget)
        if compact:
            # IDポップアップは自動縮小で決めたサイズ（未指定
            # なら上限15px）で描く。HTML側の compact CSS と
            # ウィジェットフォントを揃えないと測定とずれる。
            # 呼び出し側の値も同じ上下限へ寄せ、CSS側だけ
            # クランプされて測定・表示がずれる経路を塞ぐ
            from .popupsize import compact_popup_font_size
            font.setPixelSize(compact_popup_font_size(
                compact_font_size
                if compact_font_size is not None else size))
        # 表示中のフォント再適用（設定保存・テーマ切替）で
        # 自動縮小したサイズが通常サイズへ戻ってスクロールに
        # ならないよう、段ごとに控える（次回ホバーで再計算）
        widget._popup_compact_font_size = \
            font.pixelSize() if compact else None
        # IDポップアップは最大幅基準で自動縮小を測っているので、
        # 表示・収め直しのどちらでも幅を狭めない
        widget._popup_prefer_cap_width = bool(compact)
        # 収め直し用に意図した上限を控える（maximumWidth/Height
        # は小さい画面のクランプ値が残るため正にしない）
        widget._popup_cap_width = max(1, int(max_width))
        widget._popup_cap_height = max_height
        widget._popup_pixmap_base = None
        if hint["background"] or hint["font_color"]:
            rules = qss_rules({**hint, "font_family": "",
                               "font_size": 0})
            rules.append("border:1px solid #888888")
            rules.append(
                "padding:3px 5px" if compact else "padding:6px")
            widget.setStyleSheet(";".join(rules) + ";")
        else:
            # フレームレス窓なので、スキン色が無くても境界が
            # 分かるよう枠と余白だけ付ける（背景はテーマ任せ）
            padding = "3px 5px" if compact else "6px"
            widget.setStyleSheet(
                (skin.popup_stylesheet(compact=compact)
                 if skin else "")
                or f"border:1px solid #888888;padding:{padding};")
        if hasattr(widget, "document"):
            import re as _re
            widget.setStyleSheet(_re.sub(
                r"padding\s*:[^;]+;?", "",
                widget.styleSheet()))
        # QSS 適用の polish で setFont 済みのサイズが既定へ
        # 戻る経路に備え、フォントは QSS の後で当てる
        # （タブバー・領域 QSS と同じ順序。adjustSize より前）
        widget.setFont(font)
        # PopupRes.html の <font face=/size=> はラベルの setFont を
        # 上書きするので、設定フォントが優先されるよう外す
        # （color 等は残す）
        text = strip_skin_font_attrs(
            text, strip_family=bool(family),
            # compact は自動縮小サイズを優先するので、スキンの
            # <font size=> が残ると縮小が効かなくなる
            strip_size=bool(size) or compact)
        widget.clear()
        widget.setWordWrap(True)
        avail = self._popup_avail()
        # 狭い画面では固定最大幅（720等）のまま右が切れる
        cap_width = max(1, min(max_width, avail.width())) \
            if avail is not None else max(1, max_width)
        # 前回表示の最小幅（文字段の下限）と競合しないよう
        # 上限を当てる前に外す（_fit が当て直す）
        widget.setMinimumSize(0, 0)
        widget.setMaximumWidth(cap_width)
        # 先に最大高を外して本来の高さを測る。最大高を当てた
        # ままだと測定が画面高で頭打ちになり、ID等の件数削減
        # ループが「収まっている」と誤判定して末尾が切れた
        # ままになる。測定は _fit_popup_widget で最大幅基準
        # でも行う（sizeHint の狭い幅基準だと1レスまで
        # 減ってしまうため）
        widget.setMaximumHeight(16777215)
        widget.setText(text)
        from .popupsize import effective_popup_max_height
        height_limit = effective_popup_max_height(
            max_height, avail.height() if avail is not None else None)
        widget._popup_desired_height = self._fit_popup_widget(
            widget, cap_width, height_limit, text=text,
            prefer_cap_width=bool(compact))
        if height_limit is not None:
            widget.setMaximumHeight(height_limit)
        entry = self._set_popup_entry(
            level, widget, thread, key, "text")
        # 右クリック「本文をコピー」用。表示済みHTMLから作る
        # のでNGあぼーん・ReplaceStrで伏せた内容は漏れない
        entry["plain_text"] = popup_plain_text(text)
        widget._popup_plain_text = entry["plain_text"]
        # 「このレスを全部選択」用に、表示済みHTMLの境界
        # マーカーからレスごとの選択範囲を控える（NG・
        # ReplaceStrで伏せた内容は表示HTMLに無いので漏れない。
        # 画像ポップアップ等マーカー無しは空になる）
        entry["res_segments"] = popup_res_segments(
            text, entry["plain_text"])
        widget._popup_res_segments = entry["res_segments"]
        if keep_position and was_visible:
            self._refit_popup_widget(widget)
        else:
            self._move_popup_on_screen(widget)
        widget.show()
        widget.raise_()
        return widget

    def show_id_popup(self, thread: Thread, ident: str,
                      level: int = 0, key=None) -> bool:
        """IDホバーでそのIDのレス一覧をポップアップする。

        各レスはそのスレのスキン（板別含む）の PopupRes.html で
        描く。NGは伏せる。サイズは設定させず（JaneXeno式）、
        件数は設定最大（既定7レス）を必ず入れ、最初から収まる
        ようフォントと行間を下限11pxまで自動縮小する。下限でも
        収まらない分だけポップアップ内スクロールに落とす。
        測定は表示前に候補サイズごとに行い、表示は1回だけ
        （途中経過を表示するとホバー・猶予クローズと干渉して
        子段が開かなくなる）。子段でも同じ経路で縮小する。
        """
        skin = self._skin_for_thread(thread)
        from .colors import strip_skin_font_attrs
        from .popupsize import (ID_POPUP_MAX_HEIGHT, ID_POPUP_WIDTH,
                                choose_compact_font_size,
                                compact_font_candidates,
                                effective_popup_max_height,
                                id_popup_max_res,
                                measure_popup_text_height)
        max_res = id_popup_max_res(getattr(self, "settings", None))
        widget = self._popup_widget(level, "text")
        font, family, size, _hint = self._popup_font(widget)
        my_posts, replies, marked = self._res_mark_numbers(thread)
        kwargs = self._res_color_kwargs(thread)
        # 本文HTMLは候補ごとに作り直さない（ReplaceStr 等の
        # 判定も候補で変わらない）
        body_cache: dict[str, str] = {}

        def body_html(body: str) -> str:
            if body not in body_cache:
                body_cache[body] = self._popup_body_html(body)
            return body_cache[body]

        def make_text(font_size: int):
            candidate_kwargs = dict(kwargs)
            date_size = candidate_kwargs.get("date_font_size") or 0
            if date_size > font_size:
                # 日時・ID欄だけ大きいままだと縮小しても
                # 収まらないので、このポップアップ内では
                # 本文サイズを上限にする
                candidate_kwargs["date_font_size"] = font_size
            return id_popup_html(
                thread.res_list, ident,
                self._id_color_rules(),
                is_ng=lambda r: self._is_ng_res(thread, r),
                my_post_numbers=my_posts, reply_numbers=replies,
                marked_numbers=marked,
                limit=max_res, skin=skin, compact=True,
                compact_font_size=font_size,
                anchor_link_color=self.settings.anchor_link_color,
                body_html_of=body_html,
                **candidate_kwargs)

        avail = self._popup_avail()
        cap_width = max(1, min(ID_POPUP_WIDTH, avail.width())) \
            if avail is not None else ID_POPUP_WIDTH
        height_limit = effective_popup_max_height(
            ID_POPUP_MAX_HEIGHT,
            avail.height() if avail is not None else None)
        texts: dict[int, str] = {}

        def measurements():
            for font_size in compact_font_candidates(size):
                text = make_text(font_size)
                if text is None:
                    return
                texts[font_size] = text
                from PySide6.QtGui import QFont
                measure_font = QFont(font)
                measure_font.setPixelSize(font_size)
                measured = measure_popup_text_height(
                    widget,
                    strip_skin_font_attrs(
                        text, strip_family=bool(family),
                        strip_size=True),
                    cap_width, font=measure_font)
                yield font_size, measured

        chosen_size = choose_compact_font_size(
            measurements(), height_limit)
        if chosen_size is None or chosen_size not in texts:
            self._close_popups_from(level)
            return False
        self._show_popup(
            texts[chosen_size], ID_POPUP_WIDTH, skin=skin,
            level=level, thread=thread, key=key,
            max_height=ID_POPUP_MAX_HEIGHT, compact=True,
            compact_font_size=chosen_size)
        return True

    def show_refs_popup(self, thread: Thread, number: int,
                        announce: bool = False,
                        level: int = 0, key=None) -> bool:
        """被アンカーされたレス番号のアンカー元をポップアップする。

        ホバーと左クリック共通。NGは伏せる。件数は表示前に
        文書で測って画面に収まる分を選び、表示は1回だけ
        （途中経過を表示するとホバー・猶予クローズと干渉する）。
        アンカー元が無ければポップアップは出さず、左クリック時
        （announce）だけ理由をステータスバーに出す。
        """
        from .tree import anchor_sources
        source_numbers = anchor_sources(thread.res_list).get(number, [])
        if not source_numbers:
            self._close_popups_from(level)
            if announce:
                self.statusBar().showMessage(
                    f">>{number} へのアンカーはありません")
            return False
        by_number = {r.number: r for r in thread.res_list}
        skin = self._skin_for_thread(thread)
        avail = self._popup_avail()
        widget = self._popup_widget(level, "text")
        font, family, size, _hint = self._popup_font(widget)
        from .colors import strip_skin_font_attrs
        from .popupsize import measure_popup_text_height
        my_posts, replies, marked = self._res_mark_numbers(thread)
        chosen = None
        for limit in (20, 16, 13, 10, 8, 6, 5, 4, 3, 2, 1):
            parts = [f"<b>&gt;&gt;{number} へのアンカー元 "
                     f"({len(source_numbers)}件)</b>"]
            for src_number in source_numbers[:limit]:
                res = by_number[src_number]
                if self._is_ng_res(thread, res):
                    from .skin import aboon_label
                    parts.append(aboon_label(
                        res.number,
                        my_post=res.number in my_posts,
                        reply=res.number in replies,
                        marked=res.number in marked))
                    continue
                parts.append(skin.render_popup_res(
                    res, self._popup_body_html(res.body),
                    id_color_rules=self._id_color_rules(),
                    id_counts=count_ids(thread.res_list),
                    id_ordinals=id_ordinals(thread.res_list),
                    my_post=res.number in my_posts,
                    reply=res.number in replies,
                    marked=res.number in marked,
                    **self._res_color_kwargs(thread)))
            if len(source_numbers) > limit:
                parts.append(
                    f"…他 {len(source_numbers) - limit} 件")
            chosen = skin.popup_wrap("<br>".join(parts))
            if avail is None or limit == 1:
                break
            measured = measure_popup_text_height(
                widget,
                strip_skin_font_attrs(
                    chosen, strip_family=bool(family),
                    strip_size=bool(size)),
                min(720, avail.width()), font=font)
            if measured is None or measured <= avail.height():
                break
        self._show_popup(
            chosen, 720, skin=skin, level=level,
            thread=thread, key=key)
        return True

    # --- ホバー（スレ表示から1段目、ポップアップ内から子段） --------

    def on_link_hovered(self, thread: Thread, url) -> None:
        """アンカー >>N はレス、IDはそのIDのレス一覧、
        画像・動画リンクはサムネイルをポップアップ表示。"""
        url_text = url.toString() if hasattr(url, "toString") else str(url)
        self._hover_link(thread, url_text, 0)

    def _popup_link_hovered_widget(self, widget, level: int,
                                   url_text: str) -> None:
        if getattr(widget, "_popup_selecting", False):
            # 選択ドラッグ中にリンクを横切っても子段を開かず、
            # 右クリック対象リンクも古いまま残さない
            widget._popup_hover_url = ""
            return
        # 右クリックメニューの対象リンクとして覚える
        widget._popup_hover_url = url_text or ""
        self._popup_link_hovered(level, url_text)

    def _popup_context_menu(self, level: int, widget,
                            global_pos) -> None:
        """ポップアップ内右クリック: スレビューと同様のメニュー。

        >>Nへレス・返信ツリー・NG追加（レス番／ID／選択ワード）、
        コピー（選択範囲／本文全体）、すべて選択、リンクの
        URLコピー・開く、スレタイ／スレURLコピー、閉じる。
        右クリック自体ではポップアップを閉じない（メニューを
        最前面にして覆われないようにし、閉じた後はカーソル
        位置で通常の猶予クローズ判定に戻す）。重ねポップ
        アップの各段でも同じ。
        """
        stack = self._popup_stack_list()
        if not 0 <= level < len(stack) \
                or stack[level]["widget"] is not widget:
            return
        entry = stack[level]
        thread = entry.get("thread")
        anchor = getattr(widget, "_popup_hover_url", "") or ""
        selected = ""
        if hasattr(widget, "selectedText"):
            # QLabel の段落区切りは U+2029/U+2028 で返る。
            # コピー・NGワードのどちらでも普通の改行に揃える
            selected = (widget.selectedText() or "").replace(
                "\u2029", "\n").replace("\u2028", "\n")
        # 選択ドラッグ誤爆防止の目印は左クリック用。右クリック
        # メニューから明示的に「リンクを開く」を選んだ場合は
        # 効かせない（無言で何も起きなくなっていた）
        widget._popup_drag_selected = False
        plain = entry.get("plain_text") or getattr(
            widget, "_popup_plain_text", "") or ""
        copy_text = getattr(self, "_copy_text", None)
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        # addAction の lambda は先頭に _checked=False を置く。
        # QAction.triggered(bool) が先頭の既定値引数（捕捉値）を
        # False で上書きするため（PySide6で実測）
        # 最前面ポップアップにメニューが覆われないよう、
        # メニュー側も最前面にする（ポップアップは閉じない）
        menu.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, True)
        added = False
        ng_items = getattr(self, "_ng_menu_items", None)
        if thread is not None and ng_items is not None:
            added = ng_items(menu, widget, thread, anchor,
                             selected)
        if added:
            menu.addSeparator()
        # ポップアップ本文上（レス番号・アンカー以外）の
        # 右クリックでも、そのポップアップに表示されている
        # レスを全部選択できるようにする。複数レス表示
        # （ID・被アンカー元等）では番号を選ぶサブメニュー。
        # レス番号上では _ng_menu_items 側で出したので重ねない
        from .popup_chain import internal_res_number as _irn
        if not anchor.startswith("resnum:") and _irn(anchor) is None:
            segments = entry.get("res_segments") or getattr(
                widget, "_popup_res_segments", None) or {}
            numbers = sorted(segments)
            select_res = getattr(self, "_select_res_in_view", None)
            if numbers and select_res is not None:
                if len(numbers) == 1:
                    number = numbers[0]
                    menu.addAction(
                        f">>{number} このレスを全部選択",
                        lambda _checked=False, w=widget, n=number:
                        select_res(w, n))
                else:
                    sub = menu.addMenu("このレスを全部選択")
                    sub.setWindowFlag(
                        Qt.WindowType.WindowStaysOnTopHint, True)
                    for number in numbers:
                        sub.addAction(
                            f">>{number} このレスを全部選択",
                            lambda _checked=False, w=widget,
                            n=number: select_res(w, n))
                menu.addSeparator()
        if copy_text is not None and (selected or plain):
            if selected:
                menu.addAction(
                    "コピー(&C)",
                    lambda _checked=False, t=selected: copy_text(t))
            if plain and plain != selected:
                menu.addAction(
                    "本文をコピー",
                    lambda _checked=False, t=popup_copy_text("", plain):
                    copy_text(t))
            if plain:
                # ポップアップ全体の選択。レス単位はレス番号
                # 右クリックの「このレスを全部選択」が担当。
                # 部分選択中でも全体へ広げられるよう常に出す
                # （コピー・選択画像見開きの前段）。plain は
                # 空白行圧縮済みでラベル実テキストより短い
                # ことがある。HTML長を上限に渡して末尾まで
                # 選択する（Qt側で実長に丸められる）。
                # ポップアップはフォーカスを奪わない設計の
                # まま、メニューからだけ選択する
                menu.addAction(
                    "すべて選択",
                    lambda _checked=False, w=widget:
                    w.setSelection(0, len(w.text())))
            menu.addSeparator()
        if selected:
            self._add_selected_images_menu_item(menu, selected)
            menu.addSeparator()
        # リンク上: URLコピーとクリック相当の「開く」
        link_url = anchor if anchor.lower().startswith(
            ("http://", "https://", "mailto:")) else ""
        if anchor.startswith("be:"):
            from .beprofile import be_profile_url, valid_be_number
            be_number = valid_be_number(anchor[3:])
            link_url = be_profile_url(be_number) if be_number else ""
        if not link_url and entry.get("kind") == "image":
            # 画像ポップアップ自体は表示／クリック先URLが対象
            link_url = entry.get("click_url") \
                or entry.get("url") or ""
        if link_url and copy_text is not None:
            menu.addAction(
                "URLをコピー",
                lambda _checked=False, u=link_url: copy_text(u))
            if anchor:
                menu.addAction(
                    "リンクを開く",
                    lambda _checked=False, lv=level, u=anchor:
                    self._popup_link_clicked(lv, u))
            elif entry.get("kind") == "image":
                menu.addAction(
                    "画像／動画を開く",
                    lambda _checked=False, lv=level:
                    self._popup_plain_clicked(lv))
            # 画像ポップアップではクリック先（YouTube動画URL等）
            # ではなく表示している画像URLのキャッシュが対象
            cache_url = entry.get("url") \
                if entry.get("kind") == "image" else link_url
            if cache_url and cache_url.lower().startswith(
                    ("http://", "https://")) and (
                    entry.get("kind") == "image"
                    or selected_media_urls(
                        cache_url,
                        classifier=self.image_classifier)):
                menu.addAction(
                    "この画像のキャッシュを削除",
                    lambda _checked=False, u=cache_url:
                    self.delete_image_cache_urls([u]))
            add_ng = getattr(
                self, "_add_image_ng_menu_items", None)
            if add_ng is not None:
                add_ng(menu, cache_url or link_url)
            menu.addSeparator()
        if thread is not None and copy_text is not None:
            copy_menu = menu.addMenu("コピー(&L)")
            copy_menu.setWindowFlag(
                Qt.WindowType.WindowStaysOnTopHint, True)
            copy_menu.addAction(
                "スレタイをコピー",
                lambda _checked=False, t=thread: copy_text(t.title))
            copy_thread_url = getattr(
                self, "_copy_thread_url", None)
            if copy_thread_url is not None:
                copy_menu.addAction(
                    "スレURLをコピー",
                    lambda _checked=False, t=thread: copy_thread_url(t))
            menu.addSeparator()
        if thread is not None:
            # 外部コマンド（command.dat）。レス番上では + も出す
            from .popup_chain import internal_res_number
            number = ""
            if anchor.startswith("resnum:"):
                number = anchor[7:]
            else:
                found = internal_res_number(anchor)
                number = str(found) if found is not None else ""
            command_context = self._command_context(
                thread=thread, text=selected, link=link_url,
                number=number)
            if self._add_command_submenu(
                    menu,
                    ("thread", "resnum") if number else "thread",
                    command_context):
                menu.addSeparator()
        menu.addAction("ポップアップを閉じる", self.close_popups)
        # メニュー表示中は猶予クローズで消えないように止める
        timer = getattr(self, "_popup_close_timer", None)
        if timer is not None:
            timer.stop()
        self._popup_menu_open = True
        try:
            self.customize_context_menu(menu, "context.popup")
            menu.exec(global_pos)
        finally:
            self._popup_menu_open = False
        # NG登録・リンクを開く等で閉じた場合はそのまま。
        # 残っていればカーソル位置判定で通常通り閉じる段を
        # 決める（ポップアップ上に戻れば残る）
        if self._popup_stack_list():
            self._schedule_popup_close()

    def _popup_link_hovered(self, level: int, url_text: str) -> None:
        """ポップアップ内のリンクホバーで子ポップアップを重ねる。"""
        if not url_text:
            # リンクから外れただけ。親の中に居る間は親を残し、
            # 子は猶予タイマー（カーソル位置判定）で閉じる
            self._schedule_popup_close()
            return
        thread = self._popup_entry_thread(level)
        if thread is None:
            return
        self._hover_link(thread, url_text, level + 1)

    def _hover_link(self, thread: Thread, url_text: str,
                    level: int) -> None:
        if not url_text:
            # スレ表示でリンクから外れた。ポップアップへ移る
            # 途中かもしれないので即閉じず猶予で判定する
            self._schedule_popup_close()
            return
        if level >= MAX_POPUP_DEPTH:
            return
        key = (id(thread), url_text, len(thread.res_list))
        # レス番付きスレURLは元スレに依らないキーにする
        # （A→B→A の循環を祖先判定で止めるため）
        from .resurlops import parse_res_url, res_url_key
        res_target = parse_res_url(url_text)
        if res_target is not None:
            key = res_url_key(res_target)
        stack = self._popup_stack_list()
        if level < len(stack) and stack[level]["key"] == key \
                and stack[level]["widget"].isVisible():
            # mouseMove / linkHovered のたびに作り直さない
            # （IDポップアップは設定最大レス分の再生成になる）
            timer = getattr(self, "_popup_close_timer", None)
            if timer is not None:
                timer.stop()
            # 親リンクへ戻ったら子段は閉じ、古いホバー対象も
            # 消す（残すと子が古い位置に残り、素の面の右クリック
            # で別レスのNGメニューが出る）
            self._close_popups_from(level + 1)
            stack[level]["widget"]._popup_hover_url = ""
            # 同じリンクが離れた場所にもある場合、ポップアップが
            # 1か所目の位置に残らないようカーソル側へ寄せ直す
            widget = stack[level]["widget"]
            pos = QCursor.pos()
            geo = widget.geometry()
            if not (geo.x() - 96 <= pos.x()
                    < geo.x() + geo.width() + 96
                    and geo.y() - 96 <= pos.y()
                    < geo.y() + geo.height() + 96):
                self._move_popup_on_screen(widget)
                widget.raise_()
            return
        chain_keys = [entry["key"] for entry in stack]
        if not popup_ancestor_allows(chain_keys, key, level):
            return  # 循環（同じ対象が祖先に既にある）
        if is_be_icon_https_url(url_text):
            # BEアイコンは補正対象外（sssp:// と同じ扱い）
            self.show_image_popup(
                url_text, level=level, key=key, thread=thread,
                cached_only=self._thumbnail_hover_cached_only())
            return
        if url_text.lower().startswith(("http://", "https://")):
            target = self.resolve_image_target(url_text, "open")
            if target.matched:
                if target.blocked or target.flash or (
                        target.extracache and not
                        self._image_target_cached(target)):
                    # 開かない／FLASH／キャッシュ無しは理由だけ
                    # 出す（ホバーでサーバーへ取りに行かない）
                    reason = target.reason if target.blocked else (
                        "FLASHはビューアで再生できません"
                        "（クリックで外部ブラウザ）"
                        if target.flash else
                        "キャッシュがありません"
                        "（クリックで外部ブラウザ）")
                    skin = self._skin_for_thread(thread)
                    self._show_popup(
                        skin.popup_wrap(
                            f"{html.escape(reason)}<br>"
                            f'<a href="{html.escape(url_text, quote=True)}">'
                            f"{html.escape(url_text)}</a>"),
                        560, skin=skin, level=level,
                        thread=thread, key=key)
                elif target.opens_in_viewer():
                    self.show_image_popup(
                        url_text, level=level, key=key,
                        thread=thread, target=target,
                        cached_only=
                        self._thumbnail_hover_cached_only())
                elif level == 0:
                    self._schedule_popup_close()
                else:
                    self._close_popups_from(level)
                return
        if res_target is not None:
            # レス番付きスレURL: そのレスをポップアップ
            # （取得済みログ優先、未取得は設定で先読み）
            self.show_res_url_popup(
                thread, res_target, level, key, url_text)
            return
        if is_video_url(url_text):
            kind, video_id = classify_video_url(url_text)
            if kind == "youtube":
                # 公式サムネイルだけ取る（再生・抽出はしない）
                self.show_image_popup(
                    youtube_thumbnail_url(video_id),
                    level=level, key=key, thread=thread,
                    click_url=url_text,
                    cached_only=
                    self._thumbnail_hover_cached_only())
            else:
                # 動画ファイル自体はホバーで取得・再生しない
                skin = self._skin_for_thread(thread)
                self._show_popup(
                    skin.popup_wrap(
                        "動画（クリックで再生）<br>"
                        f'<a href="{html.escape(url_text, quote=True)}">'
                        f"{html.escape(url_text)}</a>"),
                    560, skin=skin, level=level,
                    thread=thread, key=key)
            return
        if is_image_popup_url(url_text, ThreadView.IMAGE_EXTS):
            self.show_image_popup(
                url_text, level=level, key=key, thread=thread,
                cached_only=self._thumbnail_hover_cached_only())
            return
        if url_text.startswith("resnum:"):
            # レス番号ホバー: アンカー元ポップアップ
            # （被アンカー無しなら何も出さない）
            try:
                number = int(url_text[7:])
            except ValueError:
                self._close_popups_from(level)
                return
            # show_refs_popup 内部のValueErrorまで無言で
            # 飲まない（無反応の原因が見えなくなる）
            self.show_refs_popup(thread, number,
                                 level=level, key=key)
            return
        if url_text.startswith("id:"):
            self.show_id_popup(thread, url_text[3:],
                               level=level, key=key)
            return
        if url_text.startswith("be:"):
            # BEリンク: BEの中身（プロフィール）をポップアップ
            self.show_be_popup(thread, url_text[3:], level, key)
            return
        number = internal_res_number(url_text)
        if number is not None:
            self._show_res_popup_at(thread, number, level, key)
            return
        # 外部リンク等はポップアップ対象外。この段に開いていた
        # 子ポップアップだけ閉じ、親は残す（1段目なら猶予で閉じる）
        if level == 0:
            self._schedule_popup_close()
        else:
            self._close_popups_from(level)

    # --- ポップアップ内リンクのクリック ------------------------------

    def _popup_child_blocked_reason(self, key, level: int) -> str:
        """子段を開けない理由（開けるなら空文字）。"""
        if level >= MAX_POPUP_DEPTH:
            return (f"ポップアップは最大{MAX_POPUP_DEPTH}段までです")
        chain = [e["key"] for e in self._popup_stack_list()]
        if not popup_ancestor_allows(chain, key, level):
            return "同じ対象のポップアップは重ねられません"
        return ""

    def _popup_link_clicked(self, level: int, url_text: str) -> None:
        stack = self._popup_stack_list()
        if not 0 <= level < len(stack) \
                or not stack[level]["widget"].isVisible():
            return  # 閉じた直後の遅延クリックで開き直さない
        if getattr(stack[level]["widget"],
                   "_popup_drag_selected", False):
            # 本文の選択ドラッグがリンク上で終わっただけ。
            # ジャンプ／外部ブラウザへ誤爆させない
            return
        thread = self._popup_entry_thread(level)
        if url_text.startswith("resnum:"):
            if thread is not None:
                try:
                    number = int(url_text[7:])
                except ValueError:
                    return
                key = (id(thread), url_text, len(thread.res_list))
                reason = self._popup_child_blocked_reason(
                    key, level + 1)
                if reason:
                    self.statusBar().showMessage(reason)
                else:
                    self.show_refs_popup(
                        thread, number, announce=True,
                        level=level + 1, key=key)
            return
        if url_text.startswith("id:"):
            if thread is not None:
                key = (id(thread), url_text, len(thread.res_list))
                reason = self._popup_child_blocked_reason(
                    key, level + 1)
                if reason:
                    self.statusBar().showMessage(reason)
                else:
                    self.show_id_popup(thread, url_text[3:],
                                       level=level + 1, key=key)
            return
        if url_text.startswith("be:"):
            from .beprofile import be_profile_url, valid_be_number
            number = valid_be_number(url_text[3:])
            if number:
                self.close_popups()
                self.open_external(be_profile_url(number))
            return
        number = internal_res_number(url_text)
        if number is not None:
            view = None
            for tab_thread, tab_view in list(
                    getattr(self, "tabs", {}).values()):
                if tab_thread is thread:
                    view = tab_view
                    break
            self.close_popups()
            if view is None:
                # view=None で飛ぶと現在表示中の別スレへ
                # フォールバックして無関係なレスへ飛んでしまう
                self.statusBar().showMessage(
                    "対象スレのタブが閉じているため"
                    "ジャンプできません")
                return
            # 分割・重複・分離でもジャンプ先ビューを前面化する
            group = self._group_of(view) \
                if hasattr(self, "_group_of") else None
            if group is not None:
                group.setCurrentWidget(view)
                self.active_group = group
            else:
                for window in list(
                        getattr(self, "detached_windows", [])):
                    if getattr(window, "view", None) is view:
                        window.show()
                        window.raise_()
                        window.activateWindow()
                        break
            self.on_res_key(f"jump:{number}", thread=thread,
                            view=view)
            return
        if url_text.lower().startswith(("http://", "https://")):
            self.close_popups()
            if self.open_link_url(url_text):
                return
        if is_image_popup_url(url_text, ThreadView.IMAGE_EXTS):
            self.close_popups()
            self.open_image_viewer(url_text)
            return
        lowered = url_text.lower()
        if lowered.startswith(("http://", "https://")):
            self.close_popups()
            if self.ensure_commands().run_url_exec(url_text):
                return
            if self.open_thread_link(url_text):
                return
            if is_video_url(url_text):
                self.open_video_player(url_text)
            else:
                self.open_external(url_text)
        elif lowered.startswith("mailto:"):
            self.close_popups()
            self.open_external(url_text)

    def _popup_plain_clicked(self, level: int) -> None:
        """画像ポップアップ自体のクリックでビューア／再生を開く。"""
        stack = self._popup_stack_list()
        if not 0 <= level < len(stack):
            return
        entry = stack[level]
        if entry["kind"] != "image" or not entry["url"]:
            return
        click_url = entry.get("click_url") or entry["url"]
        if self._reveal_image_mosaic(entry["url"], click_url):
            # ホバー表示もその場で素通しへ差し替える
            widget = entry.get("widget")
            base = getattr(widget, "_popup_pixmap_base", None)
            if widget is not None and base is not None:
                widget.setPixmap(base)
                widget.adjustSize()
                self._refit_popup_widget(widget)
            return
        self.close_popups()
        if self.open_link_url(click_url):
            return
        if is_video_url(click_url):
            if not self.ensure_commands().run_url_exec(click_url):
                self.open_video_player(click_url)
        else:
            self.open_image_viewer(click_url)

    # --- 画像ポップアップ（段対応） ----------------------------------

    def _thumbnail_hover_cached_only(self) -> bool:
        return not thumbnail_fetch_allowed(
            getattr(self, "settings", None), "hover")

    def show_image_popup(self, url: str, level: int = 0, key=None,
                         thread=None, click_url: str = "",
                         target=None,
                         cached_only: bool = False) -> None:
        """画像リンクのホバーでポップアップビューアを表示する。

        click_url は YouTube サムネイル用で、表示する画像URLと
        クリック先（動画URL）が違う場合に使う。
        cached_only はマウスオーバー自動取得オフ時で、
        キャッシュ済みだけ表示し、無ければ理由を出して
        サーバーへ取りに行かない（$CHOTTO 等の明示操作は
        従来通り取得する）。
        """
        stack = self._popup_stack_list()
        if level < len(stack) and stack[level]["kind"] == "image" \
                and stack[level]["url"] == url \
                and stack[level]["widget"].isVisible():
            # 同じ画像でも参照スレ・クリック先は最新へ更新する
            # （YouTubeサムネイル直貼りと動画リンクで同じURLに
            # なる場合に古いクリック先が残らないように）
            entry = stack[level]
            entry["thread"] = thread
            entry["key"] = key
            entry["target"] = target
            if click_url:
                entry["click_url"] = click_url
            else:
                entry.pop("click_url", None)
            timer = getattr(self, "_popup_close_timer", None)
            if timer is not None:
                timer.stop()
            self._close_popups_from(level + 1)
            entry["widget"]._popup_hover_url = ""
            entry["widget"].raise_()
            return
        widget = self._popup_widget(level, "image")
        widget._popup_hover_url = ""
        widget._popup_plain_text = ""
        widget._popup_res_segments = {}
        # 文字段の上限・prefer・元画像が残らないよう毎回戻す
        widget._popup_prefer_cap_width = False
        widget._popup_compact_font_size = None
        widget._popup_cap_width = 560
        widget._popup_cap_height = None
        widget._popup_pixmap_base = None
        widget.clear()
        from .theme import image_popup_style
        widget.setStyleSheet(image_popup_style(
            getattr(self.settings, "theme", "light")))
        # 文字段の再利用でも失敗文・読み込み中が旧フォント・
        # 旧最大幅のままにならないよう毎回当てる
        font, _family, _size, _hint = self._popup_font(widget)
        widget.setFont(font)
        widget.setWordWrap(True)
        avail = self._popup_avail()
        cap_width = min(560, avail.width()) \
            if avail is not None else 560
        # 前回表示の最小幅（文字段の下限）と競合しないよう
        # 上限を当てる前に外す（_fit が当て直す）
        widget.setMinimumSize(0, 0)
        widget.setMaximumWidth(cap_width)
        widget.setMaximumHeight(
            avail.height() if avail is not None else 16777215)
        widget.setText("読み込み中…")
        # 大きいフォント・小さい画面で adjustSize のまま
        # 切れないよう、失敗文と同じ測定で収める
        self._fit_popup_widget(
            widget, cap_width,
            avail.height() if avail is not None else None,
            text="読み込み中…")
        entry = self._set_popup_entry(level, widget, thread, key,
                                      "image", url)
        entry["target"] = target
        if click_url:
            entry["click_url"] = click_url
        generation = entry["generation"]
        self._move_popup_on_screen(widget)
        widget.show()
        widget.raise_()
        cache_dir = self._image_cache_dir()
        if cached_only:
            cached = False
            if target is not None and hasattr(
                    self, "_image_target_cached"):
                cached = self._image_target_cached(target)
            elif cache_dir is not None:
                try:
                    path = image_cache_path(cache_dir, url)
                    cached = path.exists() \
                        and path.stat().st_size > 0
                except OSError:
                    cached = False
            if not cached:
                widget._popup_pixmap_base = None
                widget.setText(
                    "サムネイル自動取得がオフのため"
                    "取得しません（クリックで開けます）")
                self._refit_popup_widget(widget)
                widget.show()
                widget.raise_()
                return
        proxy = self.settings.proxy_url
        epoch = getattr(self, "_log_clean_epoch", 0)
        cache_counter = self._image_cache_counter()
        run_async(
            self,
            lambda: self.fetch_image_target(target, cache_dir, proxy)
            if target is not None else
            self._fetch_image_cached(url, cache_dir, proxy),
            lambda r: self._on_popup_image(
                url, r, cache_dir, widget, level, generation,
                epoch=epoch, cache_counter=cache_counter,
                cached_only=cached_only),
            on_error=lambda m: self._on_popup_image_error(
                url, m, widget, level, generation))

    def _on_popup_image_error(self, url: str, message: str,
                              widget, level: int,
                              generation) -> None:
        stack = self._popup_stack_list()
        if level >= len(stack) \
                or stack[level]["widget"] is not widget \
                or stack[level]["url"] != url \
                or stack[level].get("generation") != generation:
            return
        widget._popup_pixmap_base = None
        widget.setText(f"取得に失敗（{message}）")
        self._refit_popup_widget(widget)

    @staticmethod
    def _popup_offset():
        from PySide6.QtCore import QPoint
        return QPoint(16, 16)

    def _on_popup_image(self, url: str, packed,
                        cache_dir=None, widget=None,
                        level: int = 0, generation=None,
                        epoch: int | None = None,
                        cache_counter: int | None = None,
                        cached_only: bool = False) -> None:
        stack = self._popup_stack_list()
        if widget is None:
            widget = self.image_popup
        if level >= len(stack) \
                or stack[level]["widget"] is not widget \
                or stack[level]["url"] != url \
                or (generation is not None and stack[level].get(
                    "generation") != generation):
            return  # 既に別のリンクへ移動済み／閉じられている
        result, from_cache = packed[:2]
        final = packed[2] if len(packed) > 2 else None
        if cache_counter is not None:
            # 取得中にキャッシュ削除された旧結果は、保存も
            # 表示もしない（閉じたポップアップへ古い画像を
            # 戻して次回ホバーで残さない）
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {}) or {}
            keys = [url]
            if final is not None:
                keys.extend((final.url, final.original_url))
            if any(deleted_at.get(key, 0) > cache_counter
                   for key in keys if key):
                return
        if final is not None and result.status == 200:
            self._remember_image_cache_final(url, final.url)
            self._remember_image_cache_final(
                final.original_url, final.url)
        decode_url = final.url if final is not None else url
        pixmap = self.decode_image(decode_url, result.body) \
            if result.status == 200 else None
        if pixmap is None:
            if from_cache and result.status == 200 \
                    and not cached_only:
                # 壊れたキャッシュは捨てて取り直す（1回だけ。
                # 自動取得オフ時は取り直さず失敗理由を出す。
                # $EXTRACACHE は取り直しでもサーバーへ行かない）
                self._discard_image_cache(url, cache_dir)
                if final is not None:
                    self._discard_image_cache(final.url, cache_dir)
                proxy = self.settings.proxy_url
                run_async(
                    self,
                    lambda: self.fetch_image_target(
                        final, None, proxy)
                    if final is not None else
                    self._fetch_image_cached(url, None, proxy),
                    lambda r: self._on_popup_image(
                        url, r, cache_dir, widget, level,
                        generation, epoch=epoch,
                        cache_counter=self._image_cache_counter()),
                    on_error=lambda m: self._on_popup_image_error(
                        url, m, widget, level, generation))
                return
            reason = _fail_reason(result) \
                if result.status != 200 else "画像として読めません"
            widget._popup_pixmap_base = None
            widget.setText(f"取得に失敗（{reason}）")
        else:
            if not from_cache and cache_dir is not None \
                    and self._image_cache_dir() == cache_dir:
                # 取得中にキャッシュを無効化・移動していたら
                # 旧フォルダへ書き戻さない。補正後URLと元URLの
                # 両方で引けるようにする
                if final is not None and final.url != url:
                    self._save_image_cache(
                        final.url, result.body, cache_dir,
                        epoch=epoch, cache_counter=cache_counter)
                    # 元URLキーへ書くのは $EXTRACT の
                    # ページ取得省略用だけ。通常の補正で両方へ
                    # 書くと別ルールの直リンクと衝突する
                    if getattr(final, "via_extract", False):
                        self._save_image_cache(
                            url, result.body, cache_dir,
                            epoch=epoch,
                            cache_counter=cache_counter)
                else:
                    self._save_image_cache(
                        url, result.body, cache_dir, epoch=epoch,
                        cache_counter=cache_counter)
            scaled = pixmap.scaled(
                480, 360, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            if is_youtube_thumbnail_url(url):
                from .videoops import draw_play_badge
                scaled = draw_play_badge(scaled)
            # 小さい画面で縮めても、大きい画面の収め直しで
            # 戻せるよう縮小前の元を控える
            widget._popup_pixmap_base = scaled
            click_url = ""
            stack_entry = stack[level] if level < len(stack) else {}
            click_url = stack_entry.get("click_url") or ""
            display = self._mosaic_pixmap_for(
                url, scaled, click_url,
                final.url if final is not None else "",
                final.original_url if final is not None else "")
            widget.setPixmap(display)
        # 読み込み中の小さい箱にカーソルが入っていても、拡大後に
        # 画面外へはみ出さないよう現在位置基準で寄せ直す
        # （カーソル位置へ飛ばすと出入り判定と競合する）
        widget.adjustSize()
        self._refit_popup_widget(widget)
        widget.show()
        widget.raise_()

    def decode_image(self, url: str, body: bytes) -> QPixmap | None:
        """Qtで読めなければSusieプラグインでデコードする。"""
        pixmap = QPixmap()
        if pixmap.loadFromData(body):
            return pixmap
        filename = url.split("?")[0].rsplit("/", 1)[-1]
        bmp = self.susie.decode(filename, body)
        if bmp and pixmap.loadFromData(bmp):
            return pixmap
        return None

    def _ensure_image_viewer(self) -> ImageViewerWidget:
        """タブ式ビューアを1つだけ保持する（設定は config に保存）。"""
        if self._image_viewer is None:
            self._image_viewer = ImageViewerWidget(
                self,
                cache_dir=self._image_cache_dir(),
                proxy=self.settings.proxy_url,
                decode=lambda u, body: self.decode_image(u, body),
                open_external=self.open_external,
                two_page=self.settings.image_two_page,
                right_to_left=self.settings.image_right_to_left,
                fit=self.settings.image_fit,
                on_settings_changed=self._save_image_viewer_settings,
                replacer_provider=self.ensure_image_replacer,
                tab_wheel_provider=self.tab_wheel_provider,
                delete_cache_handler=self.delete_image_cache_urls,
                mosaic_provider=lambda urls:
                self._image_mosaic_needed(*urls),
                mosaic_revealed=self._image_mosaic_revealed(),
                ng_url_handler=lambda pattern:
                self._add_ng_rule("url", pattern))
        else:
            # 設定でキャッシュ先・プロキシを変えた後も旧い
            # フォルダへ読み書きしない
            self._image_viewer.cache_dir = self._image_cache_dir()
            self._image_viewer.proxy = self.settings.proxy_url
            self._image_viewer._delete_cache_handler = \
                self.delete_image_cache_urls
            self._image_viewer._mosaic_provider = \
                lambda urls: self._image_mosaic_needed(*urls)
            self._image_viewer._mosaic_revealed = \
                self._image_mosaic_revealed()
            self._image_viewer._ng_url_handler = \
                lambda pattern: self._add_ng_rule("url", pattern)
        return self._image_viewer

    def _save_image_viewer_settings(self, two_page: bool,
                                    right_to_left: bool,
                                    fit: bool) -> None:
        self.settings.image_two_page = two_page
        self.settings.image_right_to_left = right_to_left
        self.settings.image_fit = fit
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            # 表示には反映済み。保存失敗で見開き切替自体を
            # 例外で止めない。一括オープンの成功表示に消され
            # ないよう呼び出し側へも残す
            self._image_settings_save_error = str(e)
            self.statusBar().showMessage(
                f"画像ビューア設定を保存できませんでした: {e}")

    # 選択からまとめて開く上限（全選択で数百タブ作らない）
    SELECTED_IMAGES_MAX = 100

    def _add_selected_images_menu_item(self, menu, selected: str) -> None:
        """右クリックメニューへ選択画像の一括オープンを足す。"""
        urls = selected_image_urls(
            selected, classifier=self.image_classifier)
        if not urls:
            act = menu.addAction(
                "選択した画像を見開きで開く（画像URLなし）")
            act.setEnabled(False)
        elif len(urls) == 1:
            menu.addAction(
                # 見開き設定が既にオンなら次のタブと並ぶため
                # 「単画面」とは名乗らない（設定は変えない）
                "選択した画像を開く（1件）",
                lambda _checked=False, t=selected:
                self.open_selected_images_spread(t))
        else:
            menu.addAction(
                f"選択した画像を見開きで開く（{len(urls)}件）",
                lambda _checked=False, t=selected:
                self.open_selected_images_spread(t))
        media_urls = selected_media_urls(
            selected, classifier=self.image_classifier)
        if media_urls:
            menu.addAction(
                "選択した画像のキャッシュを削除"
                f"（{len(media_urls)}件）",
                lambda _checked=False, t=selected:
                self.delete_selected_image_cache(t))
        else:
            act = menu.addAction(
                "選択した画像のキャッシュを削除（画像URLなし）")
            act.setEnabled(False)

    def _image_cache_counter(self) -> int:
        return getattr(self, "_image_cache_delete_counter", 0)

    def delete_selected_image_cache(self, selected: str) -> None:
        """選択テキスト中の画像URLのキャッシュを削除する。"""
        if not (selected or "").strip():
            self.statusBar().showMessage(
                "画像URLを含む範囲が選択されていません")
            return
        urls = selected_media_urls(
            selected, classifier=self.image_classifier)
        if not urls:
            self.statusBar().showMessage(
                "選択範囲に画像URLがありません"
                "（画像・動画直リンク、YouTubeと "
                "ImageViewURLReplace.dat で画像扱いになる"
                "URLが対象）")
            return
        self.delete_image_cache_urls(urls)

    def _remember_image_cache_final(self, original, final) -> None:
        """$EXTRACT 等で確定した最終URLを元URLと対応付けて覚える。

        削除時に元URLから最終URLは引き直せない（抽出元ページの
        再取得が要る）ため、取得完了時に覚えた分も一緒に消す。
        覚えていない最終キーは、元URLキーを消せば次回抽出後に
        最終キー側の旧キャッシュが当たってしまうので重要。
        """
        if not original or not final or original == final:
            return
        finals = getattr(self, "_image_cache_final_urls", None)
        if finals is None:
            finals = self._image_cache_final_urls = {}
        finals.setdefault(original, set()).add(final)

    def _forced_thumbnail_urls(self) -> dict:
        forced = getattr(self, "_thumb_force_urls", None)
        if forced is None:
            forced = self._thumb_force_urls = {}
        return forced

    def delete_image_cache_urls(
            self, urls, announce: bool = True,
            force_refetch: bool = True,
            rerender: bool = True) -> dict:
        """指定画像URLの VwCache を削除し、再取得できる状態へ。

        補正後URL・元URLの両キー、サムネイルのファイル／
        デコード済み／GIF再生・保持本文／文書リソース、
        ビューア保持画像まで一緒に捨てる。補正後・抽出最終
        URLから消した場合も、元URLキーで保持している
        サムネイルまで辿って消す。取得中の旧結果が
        完了時に書き戻さないよう削除世代も進める。ファイル
        キャッシュ無効時もメモリ上の保持分は捨てる。
        force_refetch では対象を「上限を超えて取り直す分」に
        覚える。全選択してキャッシュ削除したのに上限表示の
        まま取り直せない、を防ぐため（ログ削除に伴う削除
        ではタブ自体が閉じるので覚えない）。
        戻り値は件数の辞書（呼び出し側の最終表示用）。
        """
        targets: list[str] = []
        for url in urls or []:
            if isinstance(url, str) and url.strip() \
                    and url.strip() not in targets:
                targets.append(url.strip())
        if not targets:
            if announce:
                self.statusBar().showMessage(
                    "キャッシュを削除する画像URLがありません")
            return {"deleted": 0, "targets": 0, "missing": 0}
        cache_dir = self._image_cache_dir()
        # 元URL→キャッシュキー候補（補正後・元・抽出最終・
        # 動画サムネイル）と $EXTRACACHE 判定。サムネイルは
        # スレ本文の元URLキーで保持されるため、ビューア／
        # ポップアップの補正後・最終URLから消すときは逆向き
        # （最終→元）にも辿らないとサムネイルだけ残る
        variants: dict[str, list[str]] = {}
        extracache = 0
        finals = getattr(self, "_image_cache_final_urls", {}) or {}
        reverse_finals: dict[str, set[str]] = {}
        for original, final_urls in finals.items():
            for final in final_urls or ():
                reverse_finals.setdefault(final, set()).add(
                    original)

        def expand(keys):
            """キー集合を補正・抽出・動画サムネイル分まで広げる。"""
            expanded = list(dict.fromkeys(
                key for key in keys if key))
            seen = set(expanded)
            is_extracache = False
            changed = True
            while changed:
                changed = False
                for key in list(expanded):
                    candidates = []
                    try:
                        target = self.resolve_image_target(
                            key, "open")
                    except Exception:  # noqa: BLE001
                        target = None
                    if target is not None:
                        candidates.extend(
                            (target.url, target.original_url))
                        if target.extracache:
                            is_extracache = True
                    candidates.extend(finals.get(key, ()))
                    candidates.extend(
                        reverse_finals.get(key, ()))
                    # 動画URLが対象なら動画サムネイル／YouTube
                    # サムネイルのキーも同じ対象として消す
                    kind, video_id = classify_video_url(key)
                    if kind == "youtube" and video_id:
                        candidates.append(
                            youtube_thumbnail_url(video_id))
                    elif kind == "file":
                        candidates.append(key + "#video-thumb")
                    for candidate in candidates:
                        if candidate and candidate not in seen:
                            seen.add(candidate)
                            expanded.append(candidate)
                            changed = True
            return expanded, is_extracache

        for url in targets:
            keys, is_extracache = expand([url])
            if is_extracache:
                extracache += 1
            variants[url] = keys
        # ビューアで開いている分は、抽出で確定した最終URLも
        # そのページから拾って一緒に消す。拾ったキーから
        # 元URL側へも改めて広げる
        viewer = getattr(self, "_image_viewer", None)
        if viewer is not None:
            for page in getattr(viewer, "pages", []) or []:
                page_keys = {getattr(page, "url", ""),
                             getattr(page, "fetch_url", ""),
                             getattr(page, "key", "")}
                for url, keys in list(variants.items()):
                    if page_keys & set(keys):
                        variants[url] = expand(
                            keys + [key for key in page_keys
                                    if key])[0]
        all_keys = list(dict.fromkeys(
            key for keys in variants.values() for key in keys))
        if cache_dir is None:
            deleted_keys, errors = set(), []
        else:
            deleted_keys, _missing_keys, errors = \
                delete_image_cache_files(cache_dir, all_keys)
        deleted = sum(1 for keys in variants.values()
                      if any(k in deleted_keys for k in keys))
        missing = len(targets) - deleted
        # 取得中分が完了時に書き戻さないよう世代を刻む
        counter = self._image_cache_counter() + 1
        self._image_cache_delete_counter = counter
        deleted_at = getattr(
            self, "_image_cache_deleted_at", None)
        if deleted_at is None:
            deleted_at = self._image_cache_deleted_at = {}
        for key in all_keys:
            deleted_at[key] = counter
        # メモリ上のデコード済みサムネイルも捨てる
        for attr in ("_thumb_pixmap_cache",
                     "_video_pixmap_cache"):
            thumbs = getattr(self, attr, None)
            if thumbs is not None:
                for key in all_keys:
                    thumbs.discard(key)
        # 60ms溜めて表示待ちのサムネイルも捨てる（残すと
        # 削除直後の flush で古いピクスマップが文書へ戻る。
        # 動画フレームは専用資源キーで溜まる）
        resource_keys = set(all_keys) | {
            video_thumbnail_resource(key) for key in all_keys}
        pending = getattr(self, "_pending_thumbnails", None)
        if pending:
            for entry in list(pending.values()):
                if len(entry) > 1 and isinstance(entry[1], dict):
                    for key in resource_keys:
                        entry[1].pop(key, None)
        if rerender:
            # 文書リソースは setHtml 後も残るため、再描画だけ
            # では取り直し完了まで古いサムネイルが見え続ける。
            # 表示中・非表示を問わず対象分だけ空へ戻す
            tab_views = list(
                getattr(self, "tabs", {}).values())
            if tab_views:
                from PySide6.QtGui import QTextDocument
            seen_views = set()
            for _thread, view in tab_views:
                if id(view) in seen_views:
                    continue
                seen_views.add(id(view))
                try:
                    document = view.document()
                    for key in resource_keys:
                        document.addResource(
                            QTextDocument.ResourceType
                            .ImageResource,
                            QUrl(key), QPixmap())
                    document.markContentsDirty(
                        0, document.characterCount())
                except (AttributeError, RuntimeError):
                    continue
        # ビューア保持画像を捨てて表示分を取り直す
        # （ビューアが無ければ作らない）
        if viewer is not None:
            viewer.cache_dir = cache_dir
            viewer.forget_pages(all_keys)
        # GIFサムネイル再生・保持本文も一緒に捨てる
        _gif_player = getattr(self, "_gif_thumb_player", None)
        if _gif_player is not None:
            _gif_player.forget_urls(all_keys)
        # YouTube サムネイル取得中の動画ページも世代で捨てる
        player = getattr(self, "_video_player", None)
        forget_thumb = getattr(
            player, "forget_youtube_thumbs", None)
        if forget_thumb is not None:
            forget_thumb(all_keys)
        if force_refetch:
            from .thumblimits import remember_forced_thumbnails
            forced = self._forced_thumbnail_urls()
            # 対象だけでなく元URL・補正後・YouTubeサムネイル
            # URLまで覚える。補正後URLから消したときに元URL
            # キーのサムネイルが上限で取り直せない、を防ぐ
            remember_forced_thumbnails(forced, [
                key for key in all_keys
                if not key.endswith("#video-thumb")])
        # ポップアップの古い画像が残らないよう閉じ、
        # スレ表示のサムネイルは再描画で取り直す
        close_popups = getattr(self, "close_popups", None)
        if close_popups is not None:
            close_popups()
        if rerender:
            rerender_all = getattr(
                self, "_rerender_all_tabs", None)
            if rerender_all is not None:
                rerender_all()
        notes = ""
        if cache_dir is None:
            notes += ("（画像キャッシュが無効のためファイルは"
                      "対象外、保持中の画像だけ捨てました）")
        elif missing:
            notes += f"（キャッシュが無かった{missing}件）"
        if extracache:
            notes += (f"（$EXTRACACHE の{extracache}件は"
                      "サーバーへアクセスしないため"
                      "再取得できません）")
        if errors:
            notes += "（削除失敗: " + "／".join(errors[:3]) + "）"
        if announce:
            self.statusBar().showMessage(
                "画像・サムネイルキャッシュを削除しました: "
                f"{deleted}件（対象{len(targets)}件）{notes}")
        return {"deleted": deleted, "targets": len(targets),
                "missing": missing, "notes": notes}

    def open_selected_images_spread(self, selected: str) -> None:
        """選択テキスト中の画像URLをまとめて見開きで開く。

        0件は理由表示、1件は見開き設定を変えずに開く
        （設定がオンなら次のタブと見開き表示になる）。2件以上は見開きにし、右開き／左開きは
        既存設定を使う。既に開いている分は重複タブを作らず
        選択順に寄せる。
        """
        if not (selected or "").strip():
            self.statusBar().showMessage(
                "画像URLを含む範囲が選択されていません")
            return
        urls = selected_image_urls(
            selected, classifier=self.image_classifier)
        if not urls:
            self.statusBar().showMessage(
                "選択範囲に画像URLがありません"
                "（画像直リンクと ImageViewURLReplace.dat で"
                "画像扱いになるURLが対象）")
            return
        total = len(urls)
        urls = urls[:self.SELECTED_IMAGES_MAX]
        capped = len(urls)
        # 開く判定でブロック／FLASH／キャッシュ無しを除く
        targets = []
        skipped = 0
        for url in urls:
            target = self.resolve_image_target(url, "open")
            if target.blocked or target.flash or (
                    target.extracache and not
                    self._image_target_cached(target)):
                skipped += 1
                continue
            targets.append(target)
        if not targets:
            self.statusBar().showMessage(
                "選択した画像は開けませんでした"
                "（ImageViewURLReplace.dat の指定による）")
            return
        urls = targets
        # 最前面ポップアップがビューア窓／ドックを覆わないよう閉じる
        close_popups = getattr(self, "close_popups", None)
        if close_popups is not None:
            close_popups()
        self._image_settings_save_error = ""
        if len(urls) == 1:
            self._open_image_viewer_urls(urls)
            self.statusBar().showMessage(
                "画像URLが1件のため見開き設定は変えずに開きました")
            return
        _current, added, existing = self._open_image_viewer_urls(
            urls, two_page=True)
        direction = "右開き" if self.settings.image_right_to_left \
            else "左開き"
        note = f"（既に開いていた{existing}件はそのまま）" \
            if existing else ""
        if skipped:
            note += f"（開けない{skipped}件は除きました）"
        if total > capped:
            note += (f"（上限{self.SELECTED_IMAGES_MAX}件まで、"
                     f"残り{total - capped}件は開いていません）")
        save_error = getattr(
            self, "_image_settings_save_error", "")
        if save_error:
            note += f"（見開き設定を保存できませんでした: {save_error}）"
        self.statusBar().showMessage(
            f"選択した画像{len(urls)}件を見開き（{direction}）"
            f"で開きました{note}")

    def open_image_viewer(self, url: str) -> None:
        """画像をタブで開く。ビューアドック表示中はドックに、
        そうでなければビューア窓にタブ追加する。"""
        self._open_image_viewer_urls([url])

    def _open_image_viewer_urls(self, urls, *, two_page=None):
        """複数画像をドック／窓のビューアでまとめて開く。"""
        viewer = self._ensure_image_viewer()
        if self.viewer_dock.isVisible():
            # 窓へ移した後も dock.widget() が古い参照を返すことが
            # あるので、実際の親で判定して付け直す
            if viewer.parent() is not self.viewer_dock:
                # 動画プレイヤーがドックにいれば一時停止して
                # 退避してから付け替える（裏で鳴らさない）
                self._park_viewer_dock_widget(keep=viewer)
                self.viewer_dock.setWidget(viewer)
                viewer.show()  # 退避時の hide() を残さない
            # ビューア窓からドックへ移したら空の窓を残さない
            # （最大化・最前面・全画面のままだと本体を覆う）
            if self._image_dialog is not None:
                self._image_dialog.hide()
            result = viewer.open_images(urls, two_page=two_page)
            viewer.setFocus()
            return result
        if self._image_dialog is None:
            self._image_dialog = ImageViewerDialog(
                self, viewer=viewer)
            dialog = self._image_dialog
            from PySide6.QtGui import QGuiApplication
            screens = [(scr.availableGeometry().x(),
                        scr.availableGeometry().y(),
                        scr.availableGeometry().width(),
                        scr.availableGeometry().height())
                       for scr in QGuiApplication.screens()]
            geometry = clamp_geometry(
                self.settings.image_viewer_geometry, screens)
            if geometry is not None:
                dialog.setGeometry(*geometry)
            dialog._saved_geometry_values = \
                list(self.settings.image_viewer_geometry or [])
            dialog._shown_geometry_values = \
                list(geometry) if geometry is not None else None
            if self.settings.image_viewer_always_on_top:
                dialog.set_always_on_top(True)

            def save_geometry(values):
                self.settings.image_viewer_geometry = values
                try:
                    self.settings.save(self.config_dir / "config.json")
                except OSError as e:
                    self.statusBar().showMessage(
                        "画像ビューアの位置・サイズを"
                        f"保存できませんでした: {e}")

            def save_top(on):
                self.settings.image_viewer_always_on_top = on
                try:
                    self.settings.save(self.config_dir / "config.json")
                except OSError as e:
                    self.statusBar().showMessage(
                        "画像ビューアの最前面設定を"
                        f"保存できませんでした: {e}")

            dialog._on_geometry_changed = save_geometry
            dialog._on_always_on_top_changed = save_top
        elif viewer.parent() is not self._image_dialog:
            # ドックへ移した後でも窓へ付け直す（同じオブジェクト
            # なので identity 判定では移し替えを検出できない）
            self._image_dialog.viewer = viewer
            self._image_dialog.layout().addWidget(viewer)
            viewer.show()  # 退避時の hide() を残さない
        return self._image_dialog.open_images(
            urls, two_page=two_page)

    def _image_cache_dir(self) -> Path | None:
        """VwCache フォルダ（設定で無効なら None）。"""
        if not self.settings.image_cache:
            return None
        if self.settings.image_cache_path:
            # 明示設定は尊重。相対パスは作業フォルダではなく
            # exe直下基準
            from .paths import resolve_configured_path
            return resolve_configured_path(
                self.settings.image_cache_path,
                getattr(self, "app_dir", None))
        return self.log_dir / "VwCache"

    @staticmethod
    def _fetch_image_cached(url: str, cache_dir: Path | None,
                            proxy: str):
        """VwCache にあればそれを、無ければ取得する（ワーカースレッド用）。

        ファイルとネットワークだけ触り、GUI には触らない。
        戻り値は (FetchResult, キャッシュから読んだか)。
        """
        if cache_dir is not None:
            try:
                body = image_cache_path(cache_dir, url).read_bytes()
            except OSError:
                body = b""
            if body:
                return FetchResult(status=200, body=body), True
        return fetch(url, proxy=proxy), False

    def _save_image_cache(self, url: str, body: bytes,
                          cache_dir: Path | None,
                          epoch: int | None = None,
                          cache_counter: int | None = None) -> None:
        if cache_dir is None or not body:
            return
        if cache_counter is not None:
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {})
            if deleted_at.get(url, 0) > cache_counter:
                return  # 取得中に削除された分を書き戻さない
        if epoch is not None and epoch != getattr(
                self, "_log_clean_epoch", 0):
            return  # 一括削除前に始めた取得でキャッシュを戻さない
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            image_cache_path(cache_dir, url).write_bytes(body)
        except OSError as e:
            self.statusBar().showMessage(
                f"画像キャッシュを保存できません: {e}")

    @staticmethod
    def _discard_image_cache(url: str,
                             cache_dir: Path | None) -> None:
        if cache_dir is None:
            return
        try:
            image_cache_path(cache_dir, url).unlink(missing_ok=True)
        except OSError:
            pass

    def _image_mosaic_revealed(self) -> set:
        revealed = getattr(self, "_mosaic_revealed_urls", None)
        if revealed is None:
            revealed = self._mosaic_revealed_urls = set()
        return revealed

    def _image_mosaic_needed(self, *urls) -> bool:
        candidates = [u for u in urls
                      if isinstance(u, str) and u
                      and not is_be_icon_https_url(u)]
        if not candidates:
            return False
        from .imagemask import image_mosaic_needed
        return image_mosaic_needed(
            getattr(self, "settings", None),
            getattr(self, "ng_filter", None), candidates,
            revealed=self._image_mosaic_revealed())

    def _mosaic_pixmap_for(self, url, pixmap, *extra_urls):
        if pixmap is None or not self._image_mosaic_needed(
                url, *extra_urls):
            return pixmap
        from .imagemask import mosaic_pixmap
        return mosaic_pixmap(pixmap)

    def _reveal_image_mosaic(self, *urls) -> bool:
        """モザイク中なら解除して True（開く操作を1回消費）。"""
        candidates = [u for u in urls
                      if isinstance(u, str) and u]
        if not candidates or not self._image_mosaic_needed(
                *candidates):
            return False
        self._image_mosaic_revealed().update(candidates)
        rerender = getattr(self, "_rerender_all_tabs", None)
        if rerender is not None:
            rerender()
        viewer = getattr(self, "_image_viewer", None)
        if viewer is not None:
            viewer._refresh()
        self.statusBar().showMessage(
            "モザイクを解除しました（もう一度クリックで開きます）")
        return True

    def _ng_url_patterns(self):
        return tuple(sorted(
            r.pattern for r in getattr(
                getattr(self, "ng_filter", None), "rules", [])
            if r.kind == "url"))

    def _sync_ng_url_rules(self, previous) -> None:
        if previous == self._ng_url_patterns():
            return
        # NG管理で追加／削除／取り込みしたら解除済みを持ち越さず、
        # 開いているビューアにも即反映する
        self._image_mosaic_revealed().clear()
        for attr in ("_image_viewer", "_image_dialog"):
            viewer = getattr(self, attr, None)
            inner = getattr(viewer, "viewer", viewer)
            refresh = getattr(inner, "_refresh", None)
            if refresh is not None:
                refresh()

    def _mosaic_settings_tuple(self):
        return (getattr(self.settings, "image_mosaic_all", False),
                getattr(self.settings, "image_mosaic_ng_url", True))

    def _sync_image_mosaic_settings(self, previous) -> None:
        if previous != self._mosaic_settings_tuple():
            self._image_mosaic_revealed().clear()
            close = getattr(self, "close_popups", None)
            if close is not None:
                close()  # 表示中ホバー画像を旧判定で残さない

    def _gif_thumbnails_enabled(self) -> bool:
        return bool(getattr(self.settings, "embed_images", True)
                    and getattr(self.settings,
                                "animate_gif_thumbnails", False)
                    is True)

    def _gif_thumbnail_player(self, create: bool = False):
        player = getattr(self, "_gif_thumb_player", None)
        if player is None and create:
            from .gifthumb import GifThumbnailPlayer
            player = self._gif_thumb_player = GifThumbnailPlayer(
                self,
                is_view_alive=lambda v: any(
                    view is v for _t, view in list(
                        getattr(self, "tabs", {}).values())))
        if player is not None:
            # 設定のサイズ上限を毎回同期する（設定OK後の再描画・
            # 取得完了のどちらから来ても新しい上限で判定する）
            from .thumblimits import sanitize_gif_thumb_max_mb
            player.set_max_bytes(sanitize_gif_thumb_max_mb(
                getattr(self.settings, "gif_thumbnail_max_mb",
                        32)) * 1024 * 1024)
        return player

    def _register_gif_thumbnail(self, view, url, body, pixmap,
                                generation) -> None:
        if not self._gif_thumbnails_enabled():
            return
        if not self._thumbnail_generation_current(view, generation):
            return  # 再描画・上限変更前の旧世代結果は当てない
        if is_be_icon_https_url(url) or \
                is_youtube_thumbnail_url(url):
            return  # BEアイコン・YouTubeは静止画のまま
        if self._image_mosaic_needed(url):
            return  # アニメGIFのフレームでモザイクをすり抜けない
        player = self._gif_thumbnail_player(create=True)
        if not player.register(view, url, body, pixmap, generation):
            # 上限超えで静止画のままになる分は理由を一度だけ出す
            # （理由なしの静止画は「設定が効いていない」に見える）
            reason = player.take_static_reason(url, body)
            if reason:
                self.statusBar().showMessage(reason)

    def _cached_gif_body(self, url, cache_dir):
        """再描画時にGIF本文を取り戻す（保持分→キャッシュファイル）。"""
        player = self._gif_thumbnail_player(create=True)
        body = player.body_for(url)
        if body is not None:
            return body
        # 知らないURLのキャッシュファイルを全部読まない。
        # GIFらしいURLか、過去にGIFと分かった分だけ読む
        if not player.is_known_gif(url) and \
                ".gif" not in url.lower().split("?")[0]:
            return None
        if cache_dir is None:
            return None
        try:
            path = image_cache_path(cache_dir, url)
            if not path.exists() or \
                    path.stat().st_size > player.max_bytes:
                return None
            return path.read_bytes()
        except OSError:
            return None

    def _load_inline_thumbnails(self, view, thread: Thread,
                                visible_res=None) -> None:
        """画像・動画サムネイルと BE アイコンを非同期取得する。

        スレ全体を描画しただけで全レス分を取りに行かない。
        ここでは表示対象レス（NG・抽出で隠れた分を除く）の
        候補だけを記録し、実際の取得は画面内＋前後1画面分
        （_load_thumbnail_window）だけ行う。スクロール・表示・
        リサイズで画面内へ入った分をその都度取得する。
        種類ごとの上限は1回の可視範囲取得で新たに取る件数。
        visible_res はレス番号ではなく表示用レス実体で渡すこと
        （非透明あぼーんは番号が表示側に残るため、元レスを
        番号で引くとあぼーん化したレスの画像を取りに行って
        しまう）。本文は ReplaceStr 適用後で見る。
        """
        # 再描画・上限変更のたびに世代を進める。旧世代の
        # 非同期結果が後から届いて、新しい上限を超えた分まで
        # 表示してしまわないため（キャッシュ保存は続ける）
        generation = self._next_thumbnail_generation(view)
        _gif_player = self._gif_thumbnail_player(
            create=self._gif_thumbnails_enabled())
        if _gif_player is not None:
            _gif_player.begin_view(
                view, generation, self._gif_thumbnails_enabled())
        records = []
        replacer = getattr(self, "replacer", None)
        for res in (thread.res_list if visible_res is None
                    else visible_res):
            body = replacer.apply(res.body) \
                if replacer is not None else res.body
            record = {
                "number": getattr(res, "number", None),
                "icons": list(dict.fromkeys(be_icon_urls(body))),
                "urls": [],
                "videos": [],
                "generated": set(),
                "direct": set(),
            }
            seen = set(record["icons"])
            for url in image_urls(
                    body, classifier=self.image_classifier):
                record["direct"].add(url)
                if url not in seen:
                    seen.add(url)
                    record["urls"].append(url)
            for url in video_urls(body):
                if url in seen:
                    continue
                seen.add(url)
                if self.image_classifier(url).matched:
                    continue
                kind, video_id = classify_video_url(url)
                if kind == "youtube":
                    thumb = youtube_thumbnail_url(video_id)
                    record["generated"].add(thumb)
                    if thumb not in seen:
                        seen.add(thumb)
                        record["urls"].append(thumb)
                elif kind == "file":
                    record["videos"].append(url)
            records.append(record)
        context = {
            "generation": generation,
            "records": records,
            "windowed": set(),
            "attempted": set(),
            "attempted_videos": set(),
        }
        try:
            view._thumbnail_context = context
            view.on_viewport_changed = \
                lambda v=view: self._load_thumbnail_window(v)
        except (AttributeError, RuntimeError):
            pass
        self._load_thumbnail_window(view)

    def _thumbnail_window_indices(self, view, records) -> list:
        """画面内＋前後1画面分のレスindex。非表示なら空。"""
        from .thumblimits import (centered_res_indices,
                                  viewport_res_indices)
        try:
            if not view.isVisible():
                return []
            viewport = view.viewport()
            height = viewport.height() if viewport else 0
        except (AttributeError, RuntimeError):
            height = 0
        if height <= 0:
            return []
        scroll = 0
        try:
            scroll = view.verticalScrollBar().value()
        except (AttributeError, RuntimeError):
            pass
        positions = []
        anchor_positions = getattr(
            view, "_res_anchor_positions", None)
        if callable(anchor_positions):
            try:
                # 先読み分（画面1つ分下）までで走査を打ち切る
                positions = anchor_positions(
                    upto_y=scroll + height * 2)
            except (AttributeError, RuntimeError, TypeError):
                positions = []
        if positions:
            by_number = {}
            for index, record in enumerate(records):
                by_number.setdefault(record["number"], index)
            # アンカー位置は表示順。records側のindexへ写して
            # から可視判定する（ツリー表示でも順序が保たれる）
            mapped = [(number, y) for number, y in positions
                      if number in by_number]
            chosen = viewport_res_indices(mapped, scroll, height)
            indices = [by_number[mapped[i][0]] for i in chosen]
            if indices:
                # 画面中心に近いレスから上限枠を使う
                center = scroll + height / 2
                y_by_index = {by_number[n]: y for n, y in mapped}
                indices.sort(
                    key=lambda i: abs(y_by_index[i] - center))
                return indices
        # スキンにレス番号アンカーが無い等で位置が測れない
        # 場合は、見ていた位置（無ければ先頭／末尾固定なら
        # 末尾）の前後だけに絞る。全件取得には戻さない
        center_index = 0
        pending = getattr(view, "_pending_scroll_anchor", None)
        snapshot = getattr(view, "_scroll_snapshot", None)
        anchor = pending or snapshot
        if getattr(view, "_pinned_latest", False) or \
                getattr(anchor, "bottom", False):
            center_index = len(records) - 1
        elif getattr(anchor, "number", None) is not None:
            for index, record in enumerate(records):
                if record["number"] == anchor.number:
                    center_index = index
                    break
        return centered_res_indices(len(records), center_index)

    def _load_thumbnail_window(self, view) -> None:
        """画面内へ入ったレス分だけサムネイルを取得・表示する。"""
        context = getattr(view, "_thumbnail_context", None)
        if not context:
            return
        generation = context["generation"]
        if not self._thumbnail_generation_current(view, generation):
            return
        records = context["records"]
        indices = [i for i in
                   self._thumbnail_window_indices(view, records)
                   if i not in context["windowed"]]
        if not indices:
            return
        context["windowed"].update(indices)
        icons: list[str] = []
        urls: list[str] = []
        videos: list[str] = []
        generated_thumbs: set[str] = set()
        direct_urls: set[str] = set()
        seen: set[str] = set()
        for index in indices:
            record = records[index]
            generated_thumbs.update(record["generated"])
            direct_urls.update(record["direct"])
            for url in record["icons"]:
                if url not in seen:
                    seen.add(url)
                    icons.append(url)
            for url in record["urls"]:
                if url not in seen:
                    seen.add(url)
                    urls.append(url)
            for url in record["videos"]:
                if url not in seen:
                    seen.add(url)
                    videos.append(url)
        attempted = context["attempted"]
        icons = [u for u in icons if u not in attempted]
        urls = [u for u in urls if u not in attempted]
        videos = [u for u in videos
                  if u not in context["attempted_videos"]]
        context["attempted_videos"].update(videos)
        fetch_allowed = thumbnail_fetch_allowed(
            getattr(self, "settings", None), "render")
        if videos:
            self._load_video_thumbnails(
                view, videos, generation=generation,
                fetch_allowed=fetch_allowed)
        cache_dir = self._image_cache_dir()
        proxy = self.settings.proxy_url
        epoch = getattr(self, "_log_clean_epoch", 0)
        icon_set = set(icons)
        from .thumblimits import (limits_from_settings,
                                  select_thumbnails)
        limits = limits_from_settings(self.settings)
        # キャッシュ済みは上限枠を消費しない。明示削除した分
        # （forced）は画面内へ入ったときに上限を超えて取り直す
        pixmap_cache = self._thumbnail_pixmap_cache()
        cached = set()
        for url in icons + urls:
            if url in pixmap_cache:
                cached.add(url)
            elif cache_dir is not None:
                try:
                    path = image_cache_path(cache_dir, url)
                    if path.exists() and path.stat().st_size > 0:
                        cached.add(url)
                except OSError:
                    pass
        forced = set(self._forced_thumbnail_urls())
        selected = select_thumbnails(
            icons, urls, limits, cached=cached,
            forced=forced if fetch_allowed else ())
        if not fetch_allowed:
            selected = [u for u in selected if u in cached]
            if limits.image > 0:
                for url in urls:
                    if url not in cached:
                        attempted.add(url)
                        self._queue_thumbnail(
                            view, url,
                            self._thumbnail_failure_pixmap(
                                "自動取得オフ"),
                            generation=generation, mosaic=False)
        for url in selected:
            attempted.add(url)
            pixmap = self._thumbnail_pixmap_cache().get(url)
            if pixmap is not None:
                self._queue_thumbnail(
                    view, url, pixmap, generation=generation)
                if url not in icon_set:
                    self._register_gif_thumbnail(
                        view, url,
                        self._cached_gif_body(url, cache_dir)
                        if self._gif_thumbnails_enabled() else None,
                        pixmap, generation)
                continue
            target = None if url in icon_set or (
                url in generated_thumbs
                and url not in direct_urls) else \
                self.resolve_image_target(url, "open")
            self._enqueue_thumbnail_fetch(
                view, url, target, cache_dir, cache_dir, proxy,
                epoch, generation)

    def _thumb_resized(
            self, previous) -> None:
        from .thumblimits import (
            sanitize_thumbnail_size_px,
            thumbnail_size_from_settings)
        if sanitize_thumbnail_size_px(previous) == \
                thumbnail_size_from_settings(self.settings):
            return
        """表示サイズ変更時に旧サイズの保持分を捨てる。

        旧サイズで縮小済みのピクスマップが残ると再描画しても
        表示サイズが変わらない。メモリキャッシュと表示待ち・
        GIF再生entryを捨て、再描画でファイルキャッシュ／
        再取得から新サイズで作り直す（GIF本文保持は残すため
        clear_all ではなく再生entryだけ捨てる）。
        """
        for attr in ("_thumb_pixmap_cache",
                     "_video_pixmap_cache"):
            cache = getattr(self, attr, None)
            if cache is not None:
                cache.clear()
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is not None:
            pending.clear()
        gif_player = getattr(self, "_gif_thumb_player", None)
        if gif_player is not None:
            gif_player.stop_all()
            for _thread, view in list(
                    getattr(self, "tabs", {}).values()):
                gif_player.discard_view(view)

    def _thumbnail_pixmap_cache(self):
        cache = getattr(self, "_thumb_pixmap_cache", None)
        from .thumblimits import limits_from_settings
        capacity = limits_from_settings(self.settings).image_cache
        if cache is None:
            from .perfcache import BoundedCache
            cache = self._thumb_pixmap_cache = \
                BoundedCache(capacity)
        elif cache.limit != capacity:
            # 上限設定の変更へ追随（下げたら古い分から捨てる）
            cache.resize(capacity)
        return cache

    def _thumbnail_fetch_queue(self):
        queue = getattr(self, "_thumb_fetch_queue", None)
        if queue is None:
            from .thumblimits import ThumbnailFetchQueue
            queue = self._thumb_fetch_queue = \
                ThumbnailFetchQueue()
        return queue

    def _thumbnail_fetch_current(self, entry) -> bool:
        """待ち行列の entry がまだ要る取得か。

        旧世代（再描画・上限変更前）と閉じたタブ分は開始
        しない（上限を0／小さくした直後に旧世代分を取り
        続けて待ち行列を占めない）。待ちの間にキャッシュ
        削除された分も開始しない（開始時点で新しい取得と
        みなすと、削除したはずのサムネイルを勝手に取り直して
        キャッシュへ戻す。削除後の再描画で並べ直した分は
        削除世代以降の刻みで開始できる）。
        """
        view, generation = entry[0], entry[7]
        # 待ちの間に自動取得をオフにしたら開始しない
        # （thumbnail_fetch_allowed と同じ判定。抽出テストでも
        # 動くよう設定属性を直接見る）
        _settings = getattr(self, "settings", None)
        if getattr(_settings, "embed_images", True) is False \
                or getattr(_settings, "thumbnail_auto_fetch",
                           True) is False or getattr(
                    _settings, "thumbnail_fetch_on_render",
                    True) is False:
            return False
        if not self._thumbnail_generation_current(
                view, generation):
            return False
        if len(entry) > 8 and entry[8] is not None:
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {}) or {}
            keys = [entry[1]]
            target = entry[2]
            if target is not None:
                keys.extend((getattr(target, "url", ""),
                             getattr(target,
                                     "original_url", "")))
            if any(deleted_at.get(key, 0) > entry[8]
                   for key in keys if key):
                return False
        tabs = getattr(self, "tabs", None)
        return tabs is None or any(
            v is view for _t, v in list(tabs.values()))

    def _enqueue_thumbnail_fetch(self, view, url, target,
                                 save_cache_dir, fetch_cache_dir,
                                 proxy, epoch, generation) -> None:
        # 削除世代は並べた時点で刻む（待ちの間の削除を
        # 開始時に無かったことにしないため）
        self._thumbnail_fetch_queue().enqueue((
            view, url, target, save_cache_dir, fetch_cache_dir,
            proxy, epoch, generation,
            self._image_cache_counter()))
        self._pump_thumbnail_fetches()

    def _pump_thumbnail_fetches(self) -> None:
        self._start_thumbnail_fetches(
            self._thumbnail_fetch_queue().pump(
                self._thumbnail_fetch_current))

    def _start_thumbnail_fetches(self, entries) -> None:
        queue = self._thumbnail_fetch_queue()
        entries = list(entries)
        while entries:
            entry = entries.pop(0)
            try:
                self._start_thumbnail_fetch(entry)
            except Exception:  # noqa: BLE001
                # 開始できなかった分で同時実行枠を漏らさない
                entries.extend(queue.finish(
                    self._thumbnail_fetch_current))

    def _start_thumbnail_fetch(self, entry) -> None:
        (_view, url, target, _save_dir, fetch_cache_dir, proxy,
         _epoch, _generation) = entry[:8]
        if len(entry) <= 8:
            entry = entry[:8] + (self._image_cache_counter(),)
        run_async(
            self,
            lambda u=url, t=target, d=fetch_cache_dir, p=proxy:
            self.fetch_image_target(t, d, p)
            if t is not None else
            self._fetch_image_cached(u, d, p),
            lambda r, e=entry: self._finish_thumbnail_fetch(e, r),
            on_error=lambda m, e=entry:
            self._fail_thumbnail_fetch(e, m))

    def _finish_thumbnail_fetch(self, entry, packed) -> None:
        view, url = entry[0], entry[1]
        save_cache_dir, epoch, generation = \
            entry[3], entry[6], entry[7]
        cache_counter = entry[8] if len(entry) > 8 else None
        try:
            self._on_thumbnail(
                view, url, packed, save_cache_dir, epoch=epoch,
                generation=generation,
                cache_counter=cache_counter)
        finally:
            # 壊れたキャッシュの取り直しを _on_thumbnail が
            # 待ち行列へ入れた場合も、ここで枠が空いて進む
            self._start_thumbnail_fetches(
                self._thumbnail_fetch_queue().finish(
                    self._thumbnail_fetch_current))

    def _fail_thumbnail_fetch(self, entry, message) -> None:
        try:
            self.statusBar().showMessage(f"エラー: {message}")
        finally:
            self._start_thumbnail_fetches(
                self._thumbnail_fetch_queue().finish(
                    self._thumbnail_fetch_current))

    def _next_thumbnail_generation(self, view) -> int:
        generations = getattr(self, "_thumb_generations", None)
        if generations is None:
            generations = self._thumb_generations = {}
        entry = generations.get(id(view))
        generation = entry[1] + 1 if entry is not None \
            and entry[0] is view else 1
        generations[id(view)] = (view, generation)
        # 旧世代の溜め込みが新しい文書へ当たらないよう捨てる
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is not None:
            pending.pop(id(view), None)
        return generation

    def _thumbnail_generation_current(self, view,
                                      generation) -> bool:
        if generation is None:
            return True
        entry = getattr(self, "_thumb_generations", {}).get(
            id(view))
        return entry is not None and entry[0] is view \
            and entry[1] == generation

    def _queue_thumbnail(self, view, url: str, pixmap,
                         generation=None, mosaic: bool = True) -> None:
        """サムネイル表示を少し溜めてまとめて当てる。

        1枚ごとに文書全体を markContentsDirty して位置を
        戻すと、上限分だけ全再レイアウトが走り固まる。
        60ms 溜めて、位置保持も再レイアウトも1回で済ませる。
        旧世代（再描画・上限変更前）の結果は当てない。
        """
        if not self._thumbnail_generation_current(
                view, generation):
            return
        if mosaic and pixmap is not None:
            # 動画フレームは専用資源キーなので元URLへ戻して判定。
            # プレースホルダは mosaic=False で理由文を残す
            target_url = url
            if url.startswith("ojvideo-thumb:"):
                from urllib.parse import unquote
                target_url = unquote(url[len("ojvideo-thumb:"):])
            pixmap = self._mosaic_pixmap_for(target_url, pixmap)
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is None:
            pending = self._pending_thumbnails = {}
        entry = pending.get(id(view))
        if entry is None:
            entry = pending[id(view)] = [view, {}]
            QTimer.singleShot(
                60, lambda vid=id(view): self._flush_thumbnails(vid))
        entry[1][url] = pixmap

    def _flush_thumbnails(self, view_id: int) -> None:
        pending = getattr(self, "_pending_thumbnails", None) or {}
        entry = pending.pop(view_id, None)
        if entry is None:
            return
        view, pixmaps = entry
        # 溜め込み中にタブを閉じていたら、孤児ビューへ
        # サムネイルとスクロール復元を当てない
        tabs = getattr(self, "tabs", None)
        if tabs is not None and not any(
                v is view for _t, v in list(tabs.values())):
            return
        from PySide6.QtGui import QTextDocument
        try:
            # 画像が入ると上側の高さが増えて見ていたレスが
            # 下へずれるので、レス番号基準で位置を保持する
            anchor = view.capture_scroll_anchor() \
                if hasattr(view, "capture_scroll_anchor") else None
            document = view.document()
            for url, pixmap in pixmaps.items():
                document.addResource(
                    QTextDocument.ResourceType.ImageResource,
                    QUrl(url), pixmap)
            document.markContentsDirty(0, document.characterCount())
            if anchor is not None:
                # 理由表示・抽出0件の文書に古いサムネイルが
                # 届いても、保留中の位置を消さない
                view.restore_scroll_anchor(
                    anchor, defer_if_no_anchor=True)
        except RuntimeError:
            pass  # ビューが既に閉じられている

    @staticmethod
    def _thumbnail_failure_pixmap(reason: str,
                                  label: str = "画像") -> QPixmap:
        """取得失敗を理由付きで見せるプレースホルダ画像。"""
        from PySide6.QtGui import QColor, QPainter
        text = f"{label}取得失敗（{reason}）"
        if len(text) > 28:
            text = text[:27] + "…"
        pixmap = QPixmap(240, 28)
        pixmap.fill(QColor("#eeeeee"))
        painter = QPainter(pixmap)
        painter.setPen(QColor("#888888"))
        painter.drawRect(0, 0, pixmap.width() - 1,
                         pixmap.height() - 1)
        painter.setPen(QColor("#333333"))
        painter.drawText(6, 19, text)
        painter.end()
        return pixmap

    def _on_thumbnail(self, view, url: str, packed,
                      cache_dir: Path | None = None,
                      epoch: int | None = None,
                      generation=None,
                      cache_counter: int | None = None) -> None:
        result, from_cache = packed[:2]
        final = packed[2] if len(packed) > 2 else None
        if final is not None and result.status == 200:
            self._remember_image_cache_final(url, final.url)
            self._remember_image_cache_final(
                final.original_url, final.url)
        if cache_counter is not None:
            # 取得中に削除された分は、ファイルだけでなく
            # デコード済みメモリへも戻さない（戻すと再描画で
            # 削除したはずの画像が再取得なしに復活する）。
            # 壊れたキャッシュの取り直しも始めない
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {}) or {}
            keys = [url]
            if final is not None:
                keys += [final.url, final.original_url]
            if any(deleted_at.get(key, 0) > cache_counter
                   for key in keys if key):
                return

        def show(pixmap, mosaic=True) -> None:
            self._queue_thumbnail(
                view, url, pixmap, generation=generation,
                mosaic=mosaic)

        if result.status != 200:
            reason = _fail_reason(result)
            label = "動画サムネイル" \
                if is_youtube_thumbnail_url(url) else "画像"
            show(self._thumbnail_failure_pixmap(reason, label),
                 mosaic=False)
            self.statusBar().showMessage(
                f"{label}を取得できません（{reason}）: {url}")
            return
        pixmap = self.decode_image(
            final.url if final is not None else url, result.body)
        if pixmap is None:
            if from_cache:
                # 壊れたキャッシュは捨てて取り直す（1回だけ。
                # 取り直し側は from_cache=False なのでループしない。
                # $EXTRACACHE は取り直しでもサーバーへ行かない）
                self._discard_image_cache(url, cache_dir)
                if final is not None:
                    self._discard_image_cache(final.url, cache_dir)
                proxy = self.settings.proxy_url
                # 取り直しも同時実行の枠内（壊れたキャッシュが
                # 多いときに枠外で一斉取得しない）。取得側は
                # キャッシュ無し、保存先は元の cache_dir
                self._enqueue_thumbnail_fetch(
                    view, url, final, cache_dir, None, proxy,
                    epoch, generation)
                return
            show(self._thumbnail_failure_pixmap(
                "画像として読めません"), mosaic=False)
            self.statusBar().showMessage(
                f"画像として読めませんでした: {url}")
            return
        if not from_cache:
            if final is not None and final.url != url:
                self._save_image_cache(
                    final.url, result.body, cache_dir, epoch=epoch,
                    cache_counter=cache_counter)
                if getattr(final, "via_extract", False):
                    self._save_image_cache(
                        url, result.body, cache_dir, epoch=epoch,
                        cache_counter=cache_counter)
            else:
                self._save_image_cache(
                    url, result.body, cache_dir, epoch=epoch,
                    cache_counter=cache_counter)
        from .thumblimits import (thumbnail_box,
                                  thumbnail_size_from_settings)
        box_w, box_h = thumbnail_box(
            thumbnail_size_from_settings(self.settings))
        if pixmap.width() > box_w or pixmap.height() > box_h:
            # 縦長画像を表示幅のまま保持するとキャッシュで
            # メモリが膨らむので、高さも従来比で頭打ちにする
            # （縦横比は保つ。小さい原寸は拡大しない）
            pixmap = pixmap.scaled(
                box_w, box_h, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        if is_youtube_thumbnail_url(url):
            # クリックで再生できることが分かるよう▶を重ねる
            from .videoops import draw_play_badge
            pixmap = draw_play_badge(pixmap)
        self._thumbnail_pixmap_cache().put(url, pixmap)
        show(pixmap)
        # GIF本文は設定オフでも候補分だけ保持し、後からオンへ
        # 変えた再描画でキャッシュ読み直しなしに再生できるように
        if not is_be_icon_https_url(url) and \
                not is_youtube_thumbnail_url(url):
            player = self._gif_thumbnail_player(create=True)
            player.remember_body(url, result.body)
            self._register_gif_thumbnail(
                view, url, result.body, pixmap, generation)
