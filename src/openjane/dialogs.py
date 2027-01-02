"""ダイアログ群（検索/スレ表示/画像/NG/分離窓/下書き）。

設定/書き込み/ジェスチャ編集は各モジュールへ分割し、
ここから再エクスポートする。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from .asyncutil import run_async
from .dialogutil import (guard_wheel_focus,
                         make_dialog_resizable,
                         resize_dialog_clamped)
from .ng import NGFilter
from .scroll_anchor import (ScrollAnchor, centered_scroll_value,
                            desired_scroll_anchor_value,
                            is_at_bottom, pick_scroll_anchor,
                            resolve_scroll_anchor,
                            scroll_anchor_reached,
                            scrollbar_range_broken)
from .scrollspeed import (apply_wheel_scroll,
                          is_default_vertical_wheel,
                          sanitize_wheel_scroll_multiplier)
from .skin import resolve_skin_resource

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"

# 分割したダイアログの再エクスポート（互換用）
from .gesture_dialog import GestureCanvas, GestureDialog
from .image_viewer import ImageViewerDialog, ImageViewerWidget
from .search_dialog import SearchDialog
from .settings_dialog import SettingsDialog
from .write_dialog import WriteDialog

__all__ = ["DetachedThreadWindow", "DraftDialog",
           "ExternalBoardDialog", "GestureCanvas", "GestureDialog",
           "ImageViewerDialog", "ImageViewerWidget",
           "NGDialog", "NGManagerDialog",
           "SearchDialog", "SettingsDialog", "ThreadView",
           "WriteDialog", "set_window_on_top"]


class ThreadView(QTextBrowser):
    """スレッド表示。QTextBrowserでスキンHTMLを描画する。

    QtWebEngine(Chromium)はexe環境でネイティブクラッシュするため使わない。
    """

    IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".gif", ".webp")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.setMouseTracking(True)
        # スクロールバーは必要時のみ表示（既定だが明示する。
        # 範囲が壊れたときの自己修復でポリシーを当て直す基準）
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._healing_scroll_range = False
        # スクロールバー上のホイールを wheelEvent へ回している最中か。
        # QAbstractScrollArea::wheelEvent はホイールをスクロールバーへ
        # sendEvent し直すため、倍率1.0等で既定処理へ落ちると
        # eventFilter→wheelEvent→sendEvent→eventFilter…と再帰する
        # （2026-12-22 実機の RecursionError の真因）
        self._forwarding_scrollbar_wheel = False
        # ホイールスクロール倍率（設定→操作→マウスとスクロール。1.0=従来通り）
        self.wheel_scroll_multiplier = 1.0
        self._wheel_scroll_remainder = 0.0
        self.on_image = lambda url: None
        # ImageViewURLReplace.dat にマッチしたら True
        self.on_image_replace_link = lambda url: False
        self.on_video = lambda url: None
        self.on_url_exec = lambda url: False
        # スレURLリンクを内部で開けたら True を返す
        self.on_thread_link = lambda url: False
        self.on_res_key = lambda payload: None
        self.on_font_size = lambda delta: None
        self.on_context_menu = lambda pos, anchor="": None
        self.on_escape = lambda: None
        self.on_gesture = lambda seq: None
        self.on_external = lambda url: QDesktopServices.openUrl(QUrl(url))
        # 見ていた位置が確定したときの通知（閲覧位置の記録用）。
        # スクロールが止まってから・意図的ジャンプ後に呼ばれる
        self.on_scroll_position = lambda anchor: None
        # 画面内レスが変わった通知（サムネイルの可視範囲取得用）
        self.on_viewport_changed = lambda: None
        # 新規タブの初回描画で当てる前回閲覧位置（sessionops）
        self._restore_position_pending = None
        self._gesture_points: list = []
        self.on_hover = lambda url: None
        # 未取得サムネイルの□クリック。手動取得で消費したら True
        self.on_thumbnail_placeholder = lambda resource: False
        self._press_image_resource = ""
        self._press_pos = None
        self._digit_buffer = ""
        # このタブで使っているスキンと、ローカル画像/CSSを
        # 読んでよいフォルダ（板別スキン＋既定スキン）。
        # render_thread_tab が描画のたびに設定する
        self.skin = None
        self.skin_dirs: list = []
        # Ctrl+ホイール時に非表示で、表示時に再描画が要るか
        self._font_rerender_pending = False
        self.anchorClicked.connect(self._on_anchor)
        # スクロール位置保持まわり。_pending は再描画後の当て直し待ち、
        # _snapshot はリサイズ（幅変更で折り返しが変わる）前の位置
        self._pending_scroll_anchor = None
        # 当て直しがスクロール範囲未拡大で切り詰められたままか、
        # セトル最終タイマーを過ぎたか。どちらも真なら範囲・
        # 文書の拡大で当て直して保留を解く
        self._pending_scroll_anchor_clamped = False
        self._pending_scroll_anchor_settle_done = False
        # レス番号アンカー位置のキャッシュ（文書指紋付き）。
        # スクロールのたびに文書先頭から全走査すると、末尾
        # 付近で1000レス分を毎回なめて詰まる
        self._anchor_positions_cache = None
        # 画像フラグメント位置のキャッシュ（URL→文字位置）。
        # サムネイル挿入で文書全体を再レイアウトしないため
        self._image_fragment_positions = None
        self._pending_defer_if_no_anchor = False
        self._scroll_snapshot = None
        # スレ内検索で中央へ寄せた一致箇所（開始・終了・文字列）。
        # サムネイル遅延適用で画面内の画像が伸びると一致が
        # 中央からずれるため、適用後に寄せ直す材料にする。
        # 自分でスクロール・ジャンプしたら消す
        self._find_centered_selection = None
        # 最新レス固定中か。新着チェックで新着があったら末尾へ
        # 移動し、画像読み込みやレイアウト確定で文書が伸びても
        # 末尾に張り付く。ユーザーが自分でスクロールしたら解除
        self._pinned_latest = False
        self._snapshot_timer = QTimer(self)
        self._snapshot_timer.setSingleShot(True)
        self._snapshot_timer.timeout.connect(
            self._update_scroll_snapshot)
        bar = self.verticalScrollBar()
        bar.valueChanged.connect(self._schedule_scroll_snapshot)
        bar.valueChanged.connect(
            lambda _value: self._schedule_viewport_changed())
        # ユーザーが自分でスクロールしたら、保留中の当て直しで
        # 引き戻さない（setValue では actionTriggered は出ない）
        bar.actionTriggered.connect(
            lambda _action: self.cancel_pending_scroll_anchor())
        # setHtml 直後はスクロール範囲（maximum）が未確定で、
        # その時点で当てた位置が切り詰められることがある。
        # 範囲が確定・拡大したら固定中は末尾へ当て直す
        # （rangeChanged は QAbstractSlider の実在シグナル）
        bar.rangeChanged.connect(self._on_scroll_range_changed)
        try:
            self.document().documentLayout().documentSizeChanged.connect(
                self._on_document_size_changed)
        except Exception:  # noqa: BLE001 - 無くても rangeChanged で足りる
            pass
        # 横バー操作は保留中の当て直しだけ取り消し、末尾固定は
        # 外さない（縦位置は動いていないため）
        self.horizontalScrollBar().actionTriggered.connect(
            lambda _action: self.cancel_pending_scroll_anchor(
                keep_pinned=True))
        # スクロールバー上でもホイール倍率を効かせる（バーは
        # 子ウィジェットが自前でホイールを処理するため、
        # wheelEvent には届かない）
        self.verticalScrollBar().installEventFilter(self)
        self.horizontalScrollBar().installEventFilter(self)

    def set_skin_dirs(self, dirs) -> None:
        seen: list = []
        for folder in dirs or []:
            if folder and folder not in seen:
                seen.append(folder)
        self.skin_dirs = seen

    def set_skin_colors(self, background: str = "",
                        foreground: str = "") -> None:
        """スキンの背景色・基本文字色をビュー自体にも当てる。

        文書側の body bgcolor だけでは、テーマ QSS の
        QWidget{background:...} がビューポートを塗ってしまい
        余白や短いスレで背景色が見えない。ウィジェット単位の
        スタイルシート＋パレットで上書きし、色が無いスキンでは
        解除してテーマに戻す。
        """
        import re as _re
        hex_color = _re.compile(r"^#[0-9a-fA-F]{6}$")
        background = background if background \
            and hex_color.match(background) else ""
        foreground = foreground if foreground \
            and hex_color.match(foreground) else ""
        if not background and not foreground:
            self.setStyleSheet("")
            self._reapply_thread_font()
            return
        rules = []
        if background:
            rules.append(f"background-color:{background}")
        if foreground:
            rules.append(f"color:{foreground}")
        self.setStyleSheet(
            "QTextBrowser{" + ";".join(rules) + "}")
        # QSS 適用でフォントが既定へ戻らないよう当て直す
        self._reapply_thread_font()
        try:
            from PySide6.QtGui import QColor, QPalette
            palette = self.palette()
            if background:
                palette.setColor(QPalette.ColorRole.Base,
                                 QColor(background))
            if foreground:
                palette.setColor(QPalette.ColorRole.Text,
                                 QColor(foreground))
            self.setPalette(palette)
            self.viewport().setPalette(palette)
        except Exception:  # noqa: BLE001 - 色が付かなくても表示は続ける
            pass

    def set_thread_font(self, family: str = "",
                        size: int = 15) -> None:
        """スレビューのフォント（種類・サイズ）を当てる。

        文書の既定フォントとウィジェット自体の両方へ当てる。
        スキンの <font face=...> 等の個別指定は残るが、本文の
        基準サイズ・種類は設定が優先される（描画時の注入CSSと
        同じ値を渡すこと）。種類未指定はアプリフォントへ戻す。
        """
        self._thread_font_family = family
        self._thread_font_size = size
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        font = QFont(app.font()) if app is not None \
            else QFont(self.font())
        if family:
            font.setFamily(family)
        if isinstance(size, bool):
            size = 0
        try:
            size = int(size or 0)
        except (TypeError, ValueError, OverflowError):
            size = 0
        if size:
            font.setPixelSize(max(6, min(72, size)))
        # 文書既定フォントは本文優先で Qt 既定描画に戻す。
        # 縦ヒンティングを全体へ当てるとスキン本文まで
        # ギザギザになったため、日時欄だけ setHtml 後に
        # 文字単位で当てる（datehint）
        from .colors import smooth_text_font
        font = smooth_text_font(font)
        self.setFont(font)
        try:
            self.document().setDefaultFont(font)
        except Exception:  # noqa: BLE001 - 描画は続ける
            pass
        # フォント変更は文書総高さが同じでも行位置の分布が
        # 変わり得る。指紋（総高さ等）だけでは検出できない
        # ため、アンカー位置キャッシュを捨てる
        self._anchor_positions_cache = None

    def setHtml(self, html: str) -> None:  # noqa: N802 - Qt名
        self._anchor_positions_cache = None
        self._image_fragment_positions = None
        super().setHtml(html)
        # 日時・ID欄だけ縦ヒンティングで滑らかにする。
        # 本文は文書既定フォントの Qt 既定描画のまま
        try:
            from .datehint import apply_date_hinting
            apply_date_hinting(self.document())
        except Exception:  # noqa: BLE001 - 描画は続ける
            pass

    def _reapply_thread_font(self) -> None:
        """set_skin_colors の QSS 適用後にフォントを当て直す。"""
        family = getattr(self, "_thread_font_family", None)
        size = getattr(self, "_thread_font_size", None)
        if family is not None and size is not None:
            self.set_thread_font(family, size)

    # --- スクロール位置の保持（レス番号アンカー基準） ---
    def _res_anchor_positions(self, target=None, upto_y=None):
        """表示中のレス番号アンカー (name="resN") のY座標一覧。

        表示順（ツリー表示では番号順とは限らない）で返す。
        target が見つかったら、upto_y を超えたアンカーを
        1つ含めたら、そこで打ち切る。

        一覧自体は文書指紋（revision・文字数・文書サイズ・
        ビューポート幅）が同じ間キャッシュする。スクロール
        通知と位置保持のたびに先頭から全走査すると、末尾
        付近では1000レス分を毎回なめてスクロールが詰まる。
        サムネイル挿入・リサイズ・再描画では指紋が変わる
        ので取り直す。
        """
        document = self.document()
        try:
            size = document.documentLayout().documentSize()
            fingerprint = (
                id(document), document.revision(),
                document.characterCount(),
                round(size.width()), round(size.height()),
                self.viewport().width())
        except (AttributeError, RuntimeError):
            fingerprint = None
        cache = getattr(self, "_anchor_positions_cache", None)
        if fingerprint is not None and cache is not None \
                and cache[0] == fingerprint:
            positions = cache[1]
        else:
            positions = self._scan_res_anchor_positions()
            if fingerprint is not None:
                self._anchor_positions_cache = (
                    fingerprint, positions)
        from .perfcache import anchor_positions_slice
        return anchor_positions_slice(positions, target, upto_y)

    def _scan_res_anchor_positions(self):
        """アンカー位置を文書先頭から全走査する（キャッシュ用）。"""
        import re as _re
        document = self.document()
        layout = document.documentLayout()
        positions = []
        seen: set = set()
        block = document.firstBlock()
        while block.isValid():
            block_top = layout.blockBoundingRect(block).top()
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                for name in fragment.charFormat().anchorNames():
                    match = _re.fullmatch(r"res(\d+)", name)
                    if match is None:
                        continue
                    number = int(match.group(1))
                    if number in seen:
                        continue  # <NUMBER/> 重複スキンは最初の1つ
                    seen.add(number)
                    y = block_top
                    # 番号が行頭でないスキンでも行の位置で取る
                    line = block.layout().lineForTextPosition(
                        fragment.position() - block.position())
                    if line.isValid():
                        y += line.rect().top()
                    positions.append((number, y))
                iterator += 1
            block = block.next()
        return positions

    def capture_scroll_anchor(self):
        """再描画・画像挿入の前に見ていた位置を覚える。

        空表示のときは None（戻す位置が無い）。ただし抽出0件や
        DAT落ち理由表示のようにレスが無い文書を挟んだ場合は、
        その前に覚えた位置を捨てずに引き継ぐ（全表示に戻した
        とき・取得し直したときに先頭へ飛ばないように）。
        """
        pending = getattr(self, "_pending_scroll_anchor", None)
        if pending is not None:
            # 保留中の当て直し先（前回位置の復元含む）がまだ
            # 当て切れていない。非表示タブだけでなく、表示直後
            # （showEventの当て直し前）にフォント再描画等が
            # 走った場合も、現在のスクロール値（先頭等）で
            # 上書きしない。ユーザーが自分で動いたら
            # cancel_pending_scroll_anchor で保留ごと消える
            return pending
        if getattr(self, "_pinned_latest", False):
            # 末尾固定中は再描画・画像挿入でも末尾を基準にする
            return ScrollAnchor(
                None, 0.0, 0, self.horizontalScrollBar().value(),
                bottom=True)
        # 空判定に全文生成（toPlainText）を使わない。理由表示・
        # 抽出0件のような小さい文書だけ従来通り中身を見て、
        # 大きい文書は文字数だけで「空でない」と判定する
        # （capture は再描画・flush・自動保存のたびに呼ばれる）
        try:
            char_count = self.document().characterCount()
        except (AttributeError, RuntimeError):
            char_count = 0
        if char_count <= 8192 and not self.toPlainText().strip():
            return pending
        try:
            # 表示直後・リサイズ直後でも古いレイアウトで掴まない
            self.document().documentLayout().documentSize()
        except Exception:  # noqa: BLE001 - 失敗しても現在値で取る
            pass
        bar = self.verticalScrollBar()
        scroll = bar.value()
        if is_at_bottom(scroll, bar.maximum()) and not \
                self.find_centered_active():
            # 末尾（最新レス）にいたら上端レスでなく末尾として。
            # 検索中央寄せで末尾付近に張り付いただけの場合は
            # 上端レス基準で覚える（最新追従に化けさせない）
            # 覚える。上端レス（212番表示中の194番等）を覚えて
            # 戻すと新着分だけ最新が画面外へ押し出され、数十レス
            # 戻ったように見える（実機報告の主因）
            return ScrollAnchor(
                None, 0.0, 0, self.horizontalScrollBar().value(),
                bottom=True)
        positions = self._res_anchor_positions(upto_y=scroll)
        if not positions and pending is not None \
                and pending.number is not None:
            return pending
        anchor = pick_scroll_anchor(
            positions, scroll,
            self.horizontalScrollBar().value())
        if anchor.number is not None:
            self._scroll_snapshot = anchor
        return anchor

    def restore_scroll_anchor(self, anchor,
                              defer_if_no_anchor: bool = False,
                              settle_delays=(0, 50, 150, 400)) -> None:
        """覚えた位置へ戻す。レイアウト確定後にもう一度当てる。

        setHtml 直後はレイアウトが未確定で、スクロール値を
        そのまま戻すと最大値に切り詰められて数十レス戻って
        しまう。文書サイズを確定させてからアンカー基準で
        戻し、表示直後（幅が決まった後）にも再適用する。
        非表示タブでは表示されたときに当てる。

        defer_if_no_anchor は抽出0件・理由表示などレスの無い
        文書への再描画用。その文書では位置を当てず保留したままに
        し、レスのある文書に戻ったときに capture 側で引き継ぐ。
        """
        if anchor is None:
            return
        self._pinned_latest = bool(getattr(anchor, "bottom", False))
        generation = getattr(self, "_scroll_restore_generation", 0) + 1
        self._scroll_restore_generation = generation
        self._pending_scroll_anchor = anchor
        self._pending_scroll_anchor_clamped = False
        self._pending_scroll_anchor_settle_done = False
        self._pending_defer_if_no_anchor = defer_if_no_anchor
        # 前の世代の再試行チェーン・通知予約の印は引き継がない
        self._pending_scroll_apply_scheduled = None
        self._pending_scroll_retry_scheduled = None
        if anchor.number is not None or anchor.bottom:
            self._scroll_snapshot = anchor
        self._apply_scroll_anchor(anchor, defer_if_no_anchor)
        # setHtml 直後はレイアウト／スクロール範囲が未確定で、
        # 1回の当て直しでは最大値に切り詰められたまま終わる
        # ことがある。イベントループを跨いで複数回当てる
        # （世代が変わっていたら＝ユーザーが動いたら何もしない）
        for delay in settle_delays:
            final = delay == settle_delays[-1]
            QTimer.singleShot(
                delay, self,
                lambda final=final:
                self._apply_pending_scroll_anchor(
                    generation, final=final))

    def cancel_pending_scroll_anchor(
            self, keep_pinned: bool = False) -> None:
        """保留中の当て直しを取り消す。

        アンカージャンプ・検索ジャンプ・Home/End・ユーザー自身の
        スクロールのように意図的に動いた後に、再描画の当て直しが
        元の位置へ引き戻さないようにする。横スクロールだけの
        ときは keep_pinned=True で末尾固定（縦の状態）は外さない。
        """
        self._pending_scroll_anchor = None
        self._pending_scroll_anchor_clamped = False
        self._pending_scroll_anchor_settle_done = False
        self._pending_defer_if_no_anchor = False
        self._pending_scroll_apply_scheduled = None
        self._pending_scroll_retry_scheduled = None
        if not keep_pinned:
            self._pinned_latest = False
            # 意図的に動いたら検索中央寄せの寄せ直し対象から外す
            # （横スクロールだけの keep_pinned では縦位置は
            # 変わっていないので残す）
            self._find_centered_selection = None
            # 未読タブ選択取得の予約後に明示ジャンプ・検索・
            # 手動スクロールがあったことを実行側が検出できる
            # よう世代を進める（取得完了で最新へ引き離さない）
            self._deliberate_move_generation = getattr(
                self, "_deliberate_move_generation", 0) + 1
        self._scroll_restore_generation = getattr(
            self, "_scroll_restore_generation", 0) + 1
        # レスが表示されている文書で自分で動いたら、保留中の
        # 前回位置復元（抽出中など）も取り消す。全表示へ
        # 戻したときに古い位置へ引き戻さないため。取得中・
        # DAT落ち理由表示（レス番号アンカー無し）での
        # スクロールでは取り消さない（過去ログ取得時に当てる）
        if getattr(self, "_restore_position_pending", None) \
                is not None and self._res_anchor_positions():
            self._restore_position_pending = None

    def note_find_centered(self) -> None:
        """検索一致箇所を中央へ寄せたことを覚える。

        サムネイルの遅延適用（最大600ms）で画面内の画像が
        伸びると、画面上端基準の位置保持では一致箇所だけが
        中央からずれる。適用後に寄せ直せるよう、選択範囲と
        文字列を控える。末尾付近で中央寄せが範囲内に切り
        詰められて末尾に張り付いた場合も、末尾固定には
        しない（検索で来た位置であって最新追従ではない）。
        """
        cursor = self.textCursor()
        if not cursor.hasSelection():
            self._find_centered_selection = None
            return
        self._find_centered_selection = (
            cursor.selectionStart(), cursor.selectionEnd(),
            cursor.selectedText())
        self._pinned_latest = False

    def find_centered_active(self) -> bool:
        """覚えた検索一致が今もそのまま選択されているか。

        再描画で選択が復元されなかった・NGで伏せられた・
        抽出で位置が変わった場合は文字列が合わないので
        対象から外す（伏せた内容へ寄せ直さない）。
        """
        record = getattr(self, "_find_centered_selection", None)
        if record is None:
            return False
        cursor = self.textCursor()
        if (cursor.selectionStart(), cursor.selectionEnd(),
                cursor.selectedText()) != record:
            self._find_centered_selection = None
            return False
        return True

    def recenter_find_centered(self) -> bool:
        """覚えた検索一致をもう一度中央へ寄せる。

        寄せたら True。保留中の当て直し（上端基準）は
        検索位置を上書きするので取り消すが、記録自体は
        次のサムネイル適用でも使えるよう残す。
        """
        if not self.find_centered_active() or not self.isVisible():
            return False
        record = self._find_centered_selection
        self.cancel_pending_scroll_anchor()
        self._find_centered_selection = record
        self.ensureCursorVisible()
        viewport = self.viewport()
        if viewport is None or viewport.height() <= 0:
            return False
        bar = self.verticalScrollBar()
        # 長い一致ではカーソル端（末尾行）でなく一致全体を
        # 中央へ寄せる（先頭が見切れないように）
        from PySide6.QtGui import QTextCursor
        start_cursor = QTextCursor(self.document())
        start_cursor.setPosition(record[0])
        start_rect = self.cursorRect(start_cursor)
        end_rect = self.cursorRect()
        top = min(start_rect.top(), end_rect.top())
        height = max(end_rect.bottom(), start_rect.bottom()) - top
        bar.setValue(centered_scroll_value(
            bar.value(), top, height,
            viewport.height(), bar.minimum(), bar.maximum()))
        self._pinned_latest = False
        return True

    def scroll_to_latest(self,
                         defer_if_no_anchor: bool = False) -> None:
        """最新レス（末尾）へ移動してそのまま保持する。

        固定はユーザーが自分でスクロールするまで続くので、
        画像読み込み完了やレイアウト確定で文書が伸びても
        末尾からずれていかない。
        """
        # 最新追従で移動したら検索中央寄せの対象ではない
        self._find_centered_selection = None
        self.restore_scroll_anchor(
            ScrollAnchor(None, 0.0, 0,
                         self.horizontalScrollBar().value(),
                         bottom=True),
            defer_if_no_anchor=defer_if_no_anchor)

    def _ensure_scrollable(self) -> None:
        """スクロール範囲が壊れていたら再計算させる（自己修復）。

        非表示タブ・ペイン切替・分離の最中の再描画や
        サムネイル一括挿入でレイアウトが変わると、範囲の
        再計算が古い文書サイズ基準のまま残り、最大値0で
        右のスクロールバーが消えホイールも効かなくなる
        ことがある（実機報告。原因は推定）。表示・リサイズ・
        文書サイズ確定・ホイールのたびに矛盾を検出し、
        レイアウト確定＋documentSizeChanged 再送で Qt に
        範囲を計算し直させる。それでも直らなければ
        ポリシーを当て直す（これも範囲再計算のきっかけ）。
        """
        if getattr(self, "_healing_scroll_range", False):
            return
        if not self.isVisible():
            return  # 表示時に showEvent から当てる
        viewport = self.viewport()
        if viewport is None or viewport.height() <= 0:
            return
        bar = self.verticalScrollBar()
        # 正常時（範囲がある）は文書サイズを測らずに済ませる
        # （ホイールのたびに全レイアウトを走らせない）
        if bar.maximum() > 0 and bar.isVisible():
            return
        try:
            layout = self.document().documentLayout()
            size = layout.documentSize()  # レイアウトを確定させる
        except Exception:  # noqa: BLE001 - 測れなければ何もしない
            return
        if not scrollbar_range_broken(
                size.height(), viewport.height(),
                bar.maximum(), bar.isVisible()):
            return  # 文書が画面に収まっているだけ
        self._healing_scroll_range = True
        try:
            # QTextEdit 内部の範囲再計算は documentSizeChanged と
            # リサイズで走る。確定済みサイズで再送して計算し直す
            layout.documentSizeChanged.emit(size)
            if bar.maximum() <= 0 or not bar.isVisible():
                self.setVerticalScrollBarPolicy(
                    Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            if bar.maximum() <= 0:
                # 最後の手段: 文書高さから範囲を直接当てる
                # （次の通常の再計算で上書きされてよい）
                bar.setRange(0, max(
                    0, int(size.height()) - viewport.height()))
                bar.setPageStep(viewport.height())
                bar.show()
        except Exception:  # noqa: BLE001 - 修復失敗でも表示は続ける
            pass
        finally:
            self._healing_scroll_range = False

    def _schedule_pending_scroll_anchor_apply(self) -> None:
        """範囲・文書が広がったら切り詰められた当て直しを再試行。

        セトル中は位置だけ当て直して保留は残す（最終タイマーが
        解く）。セトル後も切り詰められていた分は、届いたら
        保留を解く。意図的移動・新しい再描画で世代が変われば
        予約分は何もしない。
        """
        anchor = getattr(self, "_pending_scroll_anchor", None)
        if anchor is None or getattr(anchor, "bottom", False) \
                or not self.isVisible():
            return
        generation = getattr(
            self, "_scroll_restore_generation", None)
        if getattr(self, "_pending_scroll_apply_scheduled",
                   None) == generation:
            # 同じイベントループ内の通知連打（範囲・文書・
            # リサイズ）で全走査の当て直しを何本も積まない。
            # 適用は発火時点の状態を読むので1本で足りる
            return
        self._pending_scroll_apply_scheduled = generation
        final = bool(getattr(
            self, "_pending_scroll_anchor_settle_done", False))
        QTimer.singleShot(
            0, self,
            lambda: self._apply_scheduled_pending_scroll_anchor(
                generation, final=final))

    def _apply_scheduled_pending_scroll_anchor(
            self, generation, final: bool = False) -> None:
        if getattr(self, "_pending_scroll_apply_scheduled",
                   None) == generation:
            self._pending_scroll_apply_scheduled = None
        self._apply_pending_scroll_anchor(
            generation, final=final)

    def _on_scroll_range_changed(self, _min, _max) -> None:
        if getattr(self, "_pinned_latest", False) and self.isVisible():
            bar = self.verticalScrollBar()
            if bar.value() != bar.maximum():
                bar.setValue(bar.maximum())
        # 範囲未拡大で先頭付近に切り詰められていた当て直しは、
        # 範囲が広がったこのタイミングで目標へ届かせる
        self._schedule_pending_scroll_anchor_apply()

    def _on_document_size_changed(self, _size=None) -> None:
        # サムネイル挿入等で文書が伸びたのに範囲が0のまま
        # 残っていないか、次のイベントループで確かめる
        # （このシグナルの最中に再送すると再帰するため遅らせる）
        QTimer.singleShot(0, self, self._ensure_scrollable)
        self._schedule_pending_scroll_anchor_apply()
        if getattr(self, "_pinned_latest", False) and self.isVisible():
            # 文書が伸びた直後は maximum が追いついていない
            # ことがあるので、次のイベントループでも当て直す
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())
            QTimer.singleShot(0, self, self._repin_latest)

    def _repin_latest(self) -> None:
        if getattr(self, "_pinned_latest", False) and self.isVisible():
            bar = self.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _apply_pending_scroll_anchor(self, generation,
                                     final: bool = False,
                                     attempt: int = 0) -> None:
        if generation != getattr(
                self, "_scroll_restore_generation", None):
            return  # 新しい再描画・画像挿入に取って代わられた
        if attempt > 0 and getattr(
                self, "_pending_scroll_retry_scheduled",
                None) == generation:
            # 再試行チェーン自身の発火。次の1本を張り直せる
            # よう印を消費する（通知側の適用は消費しない）
            self._pending_scroll_retry_scheduled = None
        anchor = getattr(self, "_pending_scroll_anchor", None)
        if anchor is None or not self.isVisible():
            return  # 非表示なら showEvent で当てる
        defer = getattr(self, "_pending_defer_if_no_anchor", False)
        # 最初の適用で保留を消すと、レイアウト／スクロール範囲が
        # 未確定で切り詰められた位置のまま確定してしまう。
        # セトル最終タイマーまでは保留を残して当て直す
        # （ユーザーが動けば世代が変わって止まる）
        applied = self._apply_scroll_anchor(anchor, defer)
        if applied and not anchor.bottom and final:
            self._pending_scroll_anchor = None
            self._pending_scroll_anchor_clamped = False
            self._pending_scroll_anchor_settle_done = False
            self._pending_defer_if_no_anchor = False
            self._pending_scroll_retry_scheduled = None
        elif final and not anchor.bottom:
            # セトル最終でも届いていない。読み込みが遅く範囲の
            # 拡大が400msより後になる場合に、切り詰められた
            # 先頭付近（2番あたり）のまま保留を消さない。
            # 範囲・文書の拡大通知でも当て直すが、通知が来ない
            # 経路向けに上限付きで再試行もする（最大約10秒。
            # ユーザーが動けば世代が変わって止まる）
            self._pending_scroll_anchor_settle_done = True
            if getattr(self, "_pending_scroll_anchor_clamped",
                       False) and attempt < 40 and getattr(
                           self,
                           "_pending_scroll_retry_scheduled",
                           None) != generation:
                # 通知のたびに再試行チェーンを増やさない。
                # 既に走っているチェーンが次の250msで当てる
                self._pending_scroll_retry_scheduled = generation
                QTimer.singleShot(
                    250, self,
                    lambda: self._apply_pending_scroll_anchor(
                        generation, final=True,
                        attempt=attempt + 1))
        # 末尾固定は保留を残し、複数回のタイマー・範囲確定の
        # たびに当て直す（ユーザーのスクロールで取り消される）。
        # 当てられなかった（レスの無い文書）場合も保留したまま

    def _apply_scroll_anchor(self, anchor,
                             defer_if_no_anchor: bool = False) -> bool:
        """アンカー位置へスクロールする。目標へ届いたら True。

        範囲未拡大で切り詰められた場合は False（保留を残して
        範囲が広がってから当て直す）。レスの無い文書で当て
        られない場合も False。
        """
        document = self.document()
        document_height = 0.0
        try:
            # レイアウトを確定させてから位置を決める
            document_height = float(
                document.documentLayout().documentSize().height())
        except Exception:  # noqa: BLE001 - 失敗しても現在値で戻す
            pass
        bar = self.verticalScrollBar()
        if getattr(anchor, "bottom", False):
            self._pending_scroll_anchor_clamped = False
            if defer_if_no_anchor and \
                    not self._res_anchor_positions():
                return False  # レスの無い文書では保留したまま
            # カーソルを文書末尾へ移して表示させる。スクロール
            # 範囲（maximum）が未確定でもレイアウトを末尾まで
            # 確定させるので、setValue(maximum) の切り詰めで
            # 1ページ分戻ることがない
            try:
                from PySide6.QtGui import QTextCursor
                cursor = self.textCursor()
                cursor.movePosition(
                    QTextCursor.MoveOperation.End)
                self.setTextCursor(cursor)
                self.ensureCursorVisible()
            except Exception:  # noqa: BLE001 - 失敗しても下で当てる
                pass
            bar.setValue(bar.maximum())
            h_bar = self.horizontalScrollBar()
            h_bar.setValue(min(max(anchor.h_pixel, 0),
                               h_bar.maximum()))
            return True
        positions = self._res_anchor_positions(target=anchor.number)
        if defer_if_no_anchor and anchor.number is not None \
                and not positions:
            self._pending_scroll_anchor_clamped = False
            return False
        bar.setValue(resolve_scroll_anchor(
            positions, anchor, bar.maximum()))
        h_bar = self.horizontalScrollBar()
        h_bar.setValue(min(max(anchor.h_pixel, 0), h_bar.maximum()))
        viewport = self.viewport()
        reached = scroll_anchor_reached(
            desired_scroll_anchor_value(positions, anchor),
            bar.maximum(), document_height,
            viewport.height() if viewport is not None else 0)
        self._pending_scroll_anchor_clamped = not reached
        return reached

    # --- リサイズ（幅変更）で見ていたレスがずれないように ---
    def _schedule_viewport_changed(self) -> None:
        """スクロール・表示・リサイズ後に可視範囲を通知する。

        サムネイル取得がスクロールのたびに走らないよう少し
        溜める。通知先は取得済み分を覚えているため、文書が
        伸びて再通知されても同じ画像は取り直さない。
        """
        timer = getattr(self, "_viewport_timer", None)
        if timer is None:
            timer = self._viewport_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._notify_viewport_changed)
        timer.start(120)

    def _notify_viewport_changed(self) -> None:
        if not self.isVisible():
            return
        callback = getattr(self, "on_viewport_changed", None)
        if callback is not None:
            callback()

    def _schedule_scroll_snapshot(self, _value=None) -> None:
        timer = getattr(self, "_snapshot_timer", None)
        if timer is not None:
            timer.start(200)

    def _update_scroll_snapshot(self) -> None:
        if not self.isVisible():
            return
        if getattr(self, "_pending_scroll_anchor", None) is not None:
            return  # 当て直し待ちの位置を古い表示で上書きしない
        anchor = self.capture_scroll_anchor()
        if anchor is not None and (anchor.number is not None
                                   or anchor.bottom):
            self._scroll_snapshot = anchor
            self.on_scroll_position(anchor)
            # ホイール・スクロールバーで自分で末尾まで行ったら
            # 末尾固定に戻す（画像読み込みで文書が伸びても
            # 最新レスからずれない）。末尾でなければ固定しない。
            # 検索中央寄せで末尾付近に張り付いただけの場合は
            # 最新追従ではないので固定しない
            self._pinned_latest = bool(anchor.bottom) and not \
                self.find_centered_active()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        # 高さだけの変更でも範囲再計算のきっかけにする
        # （ペイン切替・分離・窓リサイズ直後にバーが消えたまま
        # 残らないように）。レイアウト確定後に当てる
        QTimer.singleShot(0, self, self._ensure_scrollable)
        self._schedule_viewport_changed()
        # 幅が変わると折り返しが変わり、ピクセル位置のままでは
        # 見ていたレスがずれる（分割・分離・ペイン切替・窓リサイズ）。
        # 高さだけの変更では上端は動かないので何もしない
        if event.oldSize().width() == event.size().width():
            return
        if getattr(self, "_pinned_latest", False):
            if self.isVisible():
                self.scroll_to_latest()
            return
        if getattr(self, "_pending_scroll_anchor", None) is not None:
            # 再描画の当て直しを新しい幅で当てる（セトル後も
            # 切り詰められていた分はここで届かせて保留を解く）
            self._schedule_pending_scroll_anchor_apply()
            return
        snapshot = getattr(self, "_scroll_snapshot", None)
        if snapshot is None or snapshot.number is None:
            return
        if not self.isVisible():
            return  # 非表示中の幅変更は表示時の resize で当てる
        self.restore_scroll_anchor(snapshot)

    def hideEvent(self, event):  # noqa: N802
        # タブ切替を挟んだ古い端数を次のスクロールへ混ぜない
        self._wheel_scroll_remainder = 0.0
        # 隠れる直前の位置を控える（表示時に幅が変わっていたら
        # resizeEvent がこの位置へ戻す）。当て直し待ちがある
        # ときはそちらが正なので上書きしない
        if getattr(self, "_pending_scroll_anchor", None) is None:
            anchor = self.capture_scroll_anchor()
            if anchor is not None and (anchor.number is not None
                                       or anchor.bottom):
                self._scroll_snapshot = anchor
                # タブ切替直後（スナップショット確定前）でも
                # 見ていた位置を記録しておく
                self.on_scroll_position(anchor)
        super().hideEvent(event)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        # 非表示中に再描画されたタブは、表示直後にスクロール
        # 範囲が古いまま（最大値0・バー消失）残ることがある
        QTimer.singleShot(0, self, self._ensure_scrollable)
        self._schedule_viewport_changed()
        if getattr(self, "_pinned_latest", False):
            QTimer.singleShot(0, self, self._repin_latest)
        generation = getattr(self, "_scroll_restore_generation", None)
        if generation is not None and getattr(
                self, "_pending_scroll_anchor", None) is not None:
            # 表示直後はレイアウト未確定のことがあるので、
            # 描画時と同じく複数回当て直して最後に保留を消す
            for delay in (0, 50, 150, 400):
                final = delay == 400
                QTimer.singleShot(
                    delay, self,
                    lambda final=final:
                    self._apply_pending_scroll_anchor(
                        generation, final=final))
        elif getattr(self, "_find_centered_selection", None) \
                is not None:
            # 非表示中にサムネイルが当たって検索一致が中央から
            # ずれていたら、表示時に寄せ直す
            QTimer.singleShot(0, self, self.recenter_find_centered)

    def set_wheel_scroll_multiplier(self, value) -> None:
        self.wheel_scroll_multiplier = \
            sanitize_wheel_scroll_multiplier(value)
        self._wheel_scroll_remainder = 0.0

    def eventFilter(self, obj, event):  # noqa: N802
        # 縦スクロールバー上のホイールも倍率経路へ回す。
        # ただし wheelEvent の既定処理（super）はホイールを
        # スクロールバーへ sendEvent し直すので、回している
        # 最中に戻ってきた分は消費せずバー自身に処理させる
        # （そうしないと eventFilter と wheelEvent が互いを
        # 呼び続けて RecursionError になる）
        if obj is self.verticalScrollBar() and \
                event.type() == QEvent.Type.Wheel:
            if getattr(self, "_forwarding_scrollbar_wheel", False):
                return False
            # 倍率1.0の素の縦ホイールはバー自身の既定処理で
            # 足りる。wheelEvent へ回すと既定処理がバーへ
            # sendEvent し直す往復になるので、回さずに渡す
            # （範囲の自己修復だけ先に当てる）
            if is_default_vertical_wheel(
                    event,
                    getattr(self, "wheel_scroll_multiplier", 1.0)):
                self._ensure_scrollable()
                return False
            self._forwarding_scrollbar_wheel = True
            try:
                self.wheelEvent(event)
            finally:
                self._forwarding_scrollbar_wheel = False
            return True
        # 横バー上も倍率を効かせる（縦へ化けさせず横移動。
        # 末尾固定は外さず、保留中の当て直しだけ取り消す）
        if obj is self.horizontalScrollBar() and \
                event.type() == QEvent.Type.Wheel:
            if event.modifiers() & \
                    Qt.KeyboardModifier.ControlModifier:
                if getattr(self, "_forwarding_scrollbar_wheel",
                           False):
                    return False
                self._forwarding_scrollbar_wheel = True
                try:
                    self.wheelEvent(event)  # 文字サイズ変更
                finally:
                    self._forwarding_scrollbar_wheel = False
                return True
            from .scrollspeed import apply_wheel_scroll_horizontal
            h_bar = self.horizontalScrollBar()
            before = h_bar.value()
            if apply_wheel_scroll_horizontal(
                    self, event,
                    getattr(self, "wheel_scroll_multiplier", 1.0)):
                if h_bar.value() != before:
                    self.cancel_pending_scroll_anchor(
                        keep_pinned=True)
                return True
        return super().eventFilter(obj, event)

    def wheelEvent(self, event) -> None:
        # Ctrl+ホイールでスレ欄の文字サイズ変更。横ホイールや
        # 縦成分ゼロのイベントで縮小し続けないよう、縦成分が
        # あるときだけ効かせる（pixelDelta のみも拾う）
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._wheel_scroll_remainder = 0.0
            vertical = event.angleDelta().y() \
                or event.pixelDelta().y()
            if vertical:
                self.on_font_size(1 if vertical > 0 else -1)
            event.accept()
            return
        # 範囲が壊れている（最大値0）とホイールが効かないので、
        # このホイール自体が効くよう先に直す
        self._ensure_scrollable()
        bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        before = (bar.value(), h_bar.value())
        handled, remainder = apply_wheel_scroll(
            self, event,
            getattr(self, "wheel_scroll_multiplier", 1.0),
            getattr(self, "_wheel_scroll_remainder", 0.0))
        self._wheel_scroll_remainder = remainder
        if not handled:
            # 既定処理はホイールをスクロールバーへ sendEvent
            # し直す。本文上起点では eventFilter の目印が
            # 立っていないため、ここで立てないとバー上の
            # eventFilter が wheelEvent へ回し直して二重に
            # 処理する（バー起点では既に立っているので
            # 元の値を戻す）
            _forwarding = getattr(
                self, "_forwarding_scrollbar_wheel", False)
            self._forwarding_scrollbar_wheel = True
            try:
                super().wheelEvent(event)
            finally:
                self._forwarding_scrollbar_wheel = _forwarding
        # 実際に縦が動いたときだけ、保留中の当て直し・末尾固定を
        # 取り消す（0.5倍の端数だけ・末尾でさらに下・Shift/横
        # ホイールで画面が動いていないのに固定が外れると、
        # その後の新着・画像展開で末尾に追随しなくなる）。
        # 横だけ動いたら当て直しだけ取り消し固定は残す
        if bar.value() != before[0]:
            self.cancel_pending_scroll_anchor()
        elif h_bar.value() != before[1]:
            self.cancel_pending_scroll_anchor(keep_pinned=True)

    def contextMenuEvent(self, event):  # noqa: N802
        # ジェスチャ直後の右クリックメニューは出さない
        if getattr(self, "_gesture_done", False):
            self._gesture_done = False
            return
        # レス番号・ID上の右クリックもメニューにする（返信ツリー
        # 表示／NGネーム・NGID追加をメニューから選ぶ）。アンカー
        # 文字列を渡し、対象レスの特定はメニュー側で行う
        anchor = self.anchorAt(event.pos())
        self.on_context_menu(event.pos(), anchor)

    def loadResource(self, resource_type, url):  # noqa: N802
        # スキンフォルダ配下のローカル画像/CSSだけ読む
        # （<SKINPATH/> の file URI と相対パス）。外部URLは
        # 従来通り読み込まない（同期取得で固まるため）。
        # スキンフォルダ外へのパストラバーサルも不可。
        text = url.toString() if hasattr(url, "toString") else str(url)
        path = resolve_skin_resource(
            text, getattr(self, "skin_dirs", []))
        if path is None:
            return None
        if path.suffix.lower() == ".css":
            try:
                raw = path.read_bytes()
            except OSError:
                return None
            for enc in ("utf-8", "cp932"):
                try:
                    return raw.decode(enc)
                except UnicodeDecodeError:
                    continue
            return raw.decode("utf-8", errors="replace")
        pixmap = QPixmap(str(path))
        return pixmap if not pixmap.isNull() else None

    def _on_anchor(self, url: QUrl) -> None:
        text = url.toString()
        if text.startswith("treetoggle:"):
            try:
                self.on_res_key(f"treetoggle:{int(text[11:])}")
            except ValueError:
                pass
            return
        if text.startswith("be:"):
            # BEリンクのクリックはプロフィールを外部ブラウザで
            from .beprofile import be_profile_url, valid_be_number
            number = valid_be_number(text[3:])
            if number:
                self.on_external(be_profile_url(number))
            return
        if text.startswith("resnum:"):
            # レス番号左クリック: アンカー元のレス表示
            try:
                self.on_res_key(f"refs:{int(text[7:])}")
            except ValueError:
                pass
            return
        # 外部URLの断片 #res123 をスレ内アンカーと誤認しない
        from .popup_chain import internal_res_number
        number = internal_res_number(text)
        if number is not None:
            self.on_res_key(f"jump:{number}")
            return
        if url.scheme().lower() in ("http", "https") \
                and self.on_image_replace_link(text):
            return
        if url.scheme().lower() in ("http", "https") \
                and url.path().lower().endswith(self.IMAGE_EXTS):
            self.on_image(text)
            return
        if url.scheme().lower() == "mailto":
            self.on_external(text)
            return
        if url.scheme().lower() in ("http", "https"):
            # URLExec の指定があればそちらを優先し、無ければ
            # 動画リンクは内部プレイヤーで開く
            if self.on_url_exec(text):
                return
            if self.on_thread_link(text):
                return
            from .video import is_video_url
            if is_video_url(text):
                self.on_video(text)
            else:
                self.on_external(text)

    def _image_resource_at(self, pos) -> str:
        """座標にある画像の資源キー（無ければ空）。"""
        try:
            cursor = self.cursorForPosition(pos)
            block = cursor.block()
            if not block.isValid():
                return ""
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                fmt = fragment.charFormat()
                start = fragment.position()
                if fmt.isImageFormat() and start <= \
                        cursor.position() < \
                        start + fragment.length():
                    return fmt.toImageFormat().name() or ""
                iterator += 1
        except (AttributeError, RuntimeError):
            return ""
        return ""

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._gesture_points = [event.pos()]
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_image_resource = \
                self._image_resource_at(event.pos())
            self._press_pos = event.pos()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton \
                and len(self._gesture_points) > 1:
            from .keyconf import gesture_sequence
            points = [(p.x(), p.y()) for p in self._gesture_points]
            self._gesture_points = []
            seq = gesture_sequence(points)
            if seq:
                self._gesture_done = True
                # ContextMenuイベントが来ない環境で次の右クリックを
                # 飲み込まないよう、少し待って解除する
                QTimer.singleShot(
                    200, lambda: setattr(self, "_gesture_done", False))
                self.on_gesture(seq)
                return
        self._gesture_points = []
        if event.button() == Qt.MouseButton.LeftButton:
            resource = getattr(
                self, "_press_image_resource", "")
            press_pos = getattr(self, "_press_pos", None)
            self._press_image_resource = ""
            self._press_pos = None
            # ドラッグ選択の離し際では手動取得しない。押した
            # □と同じ画像の上で、ほぼ動かず離したときだけ
            if resource and press_pos is not None and \
                    (event.pos() - press_pos).manhattanLength() \
                    <= 6 and \
                    self._image_resource_at(event.pos()) == \
                    resource and \
                    self.on_thumbnail_placeholder(resource):
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._gesture_points and \
                event.buttons() & Qt.MouseButton.RightButton:
            self._gesture_points.append(event.pos())
        elif self._gesture_points:
            self._gesture_points = []
        anchor = self.anchorAt(event.pos())
        self.on_hover(QUrl(anchor) if anchor else QUrl(""))
        # ドラッグ選択で画面端を越えるとオートスクロールする。
        # その意図的移動を保留中の当て直しで引き戻さない
        # （ホイールと同じく実際に動いたときだけ取り消す）
        bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        before = (bar.value(), h_bar.value())
        super().mouseMoveEvent(event)
        if event.buttons() & Qt.MouseButton.LeftButton:
            if bar.value() != before[0]:
                self.cancel_pending_scroll_anchor()
            elif h_bar.value() != before[1]:
                self.cancel_pending_scroll_anchor(keep_pinned=True)

    def select_all_body(self) -> bool:
        """スレ全体（表示中の分）を全部選択する（抽出中は抽出分）。

        文書にあるのは描画済みのレスだけなので、人気・検索・
        画像動画・リンク抽出や返信ツリー表示中は、その表示分が
        選択される（コピー・選択画像見開きの対象と一致する）。
        selectAll で末尾へ跳ばないようスクロール位置は保つ。
        空（未取得・本文なし）なら False。
        """
        if self.document().characterCount() <= 1:
            return False
        bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        pos = (bar.value(), h_bar.value())
        self.selectAll()
        bar.setValue(pos[0])
        h_bar.setValue(pos[1])
        return bool(self.textCursor().selectedText())

    def _res_entries(self):
        """表示順のレス境界一覧（resselect.res_selection_range 用）。

        境界マーカー（ojresstartN／ojresendN）の位置を優先し、
        空アンカーが文書に残らなかった場合に備えて番号
        アンカー（name="resN"／href="resnum:N"）の位置も拾う。
        同じ番号が複数回出るスキンでは最初の出現だけ使う
        （スクロール位置保持のアンカー取得と揃える）。
        """
        import re as _re
        found: dict[int, list] = {}
        order: list[int] = []

        def entry(number):
            if number not in found:
                found[number] = [number, None, None, None, None]
                order.append(number)
            return found[number]

        document = self.document()
        block = document.firstBlock()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                fmt = fragment.charFormat()
                pos = fragment.position()
                for name in fmt.anchorNames():
                    match = _re.fullmatch(
                        r"ojres(start|end)(\d+)", name)
                    if match:
                        e = entry(int(match.group(2)))
                        slot = 1 if match.group(1) == "start" else 2
                        if e[slot] is None:
                            e[slot] = pos
                        continue
                    match = _re.fullmatch(r"res(\d+)", name)
                    if match:
                        e = entry(int(match.group(1)))
                        if e[3] is None:
                            e[3] = pos
                            e[4] = block.position()
                href = fmt.anchorHref() or ""
                match = _re.fullmatch(r"resnum:(\d+)", href)
                if match:
                    e = entry(int(match.group(1)))
                    if e[3] is None:
                        e[3] = pos
                        e[4] = block.position()
                iterator += 1
            block = block.next()
        # 境界マーカーだけの出現（番号アンカー無しスキン）も
        # 表示順に並ぶよう、開始位置順に整える
        entries = [tuple(found[n]) for n in order]
        entries.sort(key=lambda e: (
            e[1] if e[1] is not None
            else e[3] if e[3] is not None else 0))
        return entries

    def select_res(self, number: int) -> bool:
        """その番号のレス内容だけを全部選択する。

        対象は表示済み文書のそのレス分だけ（NGあぼーんは
        あぼーん表示だけ、ReplaceStr適用後の表示だけが
        選択される）。表示に無いレス（抽出・透明あぼーん等）
        は False。スクロール位置は跳ばさない。選択後は
        そのままコピー・選択画像見開きが使える。
        """
        from .resselect import res_selection_range
        document = self.document()
        doc_end = max(0, document.characterCount() - 1)
        rng = res_selection_range(
            self._res_entries(), number, doc_end,
            self.toPlainText())
        if rng is None:
            return False
        bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        pos = (bar.value(), h_bar.value())
        cursor = self.textCursor()
        cursor.setPosition(rng[0])
        from PySide6.QtGui import QTextCursor
        cursor.setPosition(
            rng[1], QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        bar.setValue(pos[0])
        h_bar.setValue(pos[1])
        return bool(self.textCursor().selectedText().strip())

    def res_number_at(self, pos) -> int | None:
        """表示位置 pos を含むレス番号（レスの外なら None）。"""
        from .resselect import res_number_at_position
        document = self.document()
        doc_end = max(0, document.characterCount() - 1)
        return res_number_at_position(
            self._res_entries(),
            self.cursorForPosition(pos).position(),
            doc_end, self.toPlainText())

    def note_scroll_position(self) -> None:
        """意図的に移動した直後の位置を控える。

        保留中の当て直しを取り消し、リサイズ時の復元先も
        移動後の位置にする（移動前の位置へ引き戻さない）。
        """
        # 検索中央寄せ直後の記録では、保留取り消しで消える
        # 中央寄せ記録を残す（末尾付近の一致を bottom として
        # 記録して最新追従に化けさせない）
        centered = getattr(self, "_find_centered_selection", None) \
            if self.find_centered_active() else None
        self.cancel_pending_scroll_anchor()
        if centered is not None:
            self._find_centered_selection = centered
        anchor = self.capture_scroll_anchor()
        if anchor is not None and (anchor.number is not None
                                   or anchor.bottom):
            self._scroll_snapshot = anchor
            self.on_scroll_position(anchor)
            # ジャンプ・キー移動で末尾に着いたら末尾固定にする
            # （検索中央寄せで末尾付近にいるだけなら固定しない）
            self._pinned_latest = bool(anchor.bottom) and \
                centered is None

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_A and event.modifiers() == \
                Qt.KeyboardModifier.ControlModifier:
            # スレ全体を全部選択（表示分だけ。Ctrl+A は
            # 標準通りスレ全体で、レス単位は右クリック）。
            # 全体アクションの
            # Ctrl+A が届かない分離ウィンドウでも効かせる。
            # 検索欄等の入力欄ではこのビューにフォーカスが
            # 無いので、そちらの全選択を奪わない
            self.select_all_body()
            return
        if key == Qt.Key.Key_Escape:
            # 重ねポップアップを閉じる（ポップアップ自体は
            # フォーカスを奪わないのでキー入力はここへ来る）
            self.on_escape()
            return
        if key == Qt.Key.Key_Home:
            self.cancel_pending_scroll_anchor()
            self.verticalScrollBar().setValue(0)
            self.note_scroll_position()
            return
        if key == Qt.Key.Key_End:
            # 末尾へ意図的に移動したら前回位置復元はやめる
            # （抽出解除・過去ログ取得で引き戻さない）
            self._restore_position_pending = None
            self.scroll_to_latest()
            return
        text = event.text()
        if text.isdigit():
            self._digit_buffer += text
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.on_res_key(f"popup:{self._digit_buffer}")
                self._digit_buffer = ""
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) \
                and self._digit_buffer:
            self.on_res_key(f"jump:{self._digit_buffer}")
            self._digit_buffer = ""
            return
        self._digit_buffer = ""
        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown,
                   Qt.Key.Key_Up, Qt.Key.Key_Down,
                   Qt.Key.Key_Space):
            # ユーザーのスクロールを保留中の当て直しで引き戻さない
            self.cancel_pending_scroll_anchor()
            super().keyPressEvent(event)
            self.note_scroll_position()
            return
        # Left/Right・Shift/Ctrl+Right 等のカーソル移動でも
        # スクロールする。実際に動いたら保留中の当て直しを
        # 取り消す（動かないキーでは保留を維持する）
        bar = self.verticalScrollBar()
        h_bar = self.horizontalScrollBar()
        before = (bar.value(), h_bar.value())
        super().keyPressEvent(event)
        if bar.value() != before[0]:
            self.cancel_pending_scroll_anchor()
            self.note_scroll_position()
        elif h_bar.value() != before[1]:
            self.cancel_pending_scroll_anchor(keep_pinned=True)


class ExternalBoardDialog(QDialog):
    """外部板登録ダイアログ（URL＋板名）。

    URLを入れると板名を自動取得して欄へ入れる（入力が止まって
    少し経ってから／URL欄から離れたとき／「板名を取得」ボタン）。
    取得はワーカースレッド、欄の更新はGUIスレッド（run_async）。
    手で直した板名は自動取得で上書きしない（ボタン明示なら
    上書きする）。取得失敗時は理由を表示し、手入力は従来通り。
    """

    def __init__(self, parent, proxy_url: str = ""):
        super().__init__(parent)
        make_dialog_resizable(self, minimum=(360, 160))
        self.setWindowTitle("外部板登録")
        self._proxy_url = proxy_url or ""
        self._auto_name = ""        # 自動取得で入れた板名
        self._name_manual = False   # 板名を手で直したか
        self._fetch_generation = 0  # 古い取得結果を捨てる用
        self._last_attempt_url = ""
        self._fetching: dict[int, list] = {}  # 世代->[入力, 明示か]
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText(
            "例: https://jbbs.shitaraba.net/game/12345/"
            "（スレURLでも可）")
        self.fetch_button = QPushButton("板名を取得", self)
        # EnterはOK確定用。取得ボタンが既定ボタンになると
        # URL欄でEnterを押しただけで取得が走ってしまう
        self.fetch_button.setAutoDefault(False)
        self.fetch_button.setDefault(False)
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText(
            "URLを入れると自動取得します（手入力も可）")
        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        url_row = QHBoxLayout()
        url_row.addWidget(self.url_edit, 1)
        url_row.addWidget(self.fetch_button)
        form = QFormLayout()
        form.addRow("URL", url_row)
        form.addRow("板名", self.name_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.status_label)
        layout.addStretch(1)
        layout.addWidget(buttons)
        hint = self.sizeHint()
        resize_dialog_clamped(
            self, [max(460, hint.width()), max(220, hint.height())],
            minimum=(360, 160))
        guard_wheel_focus(self)
        # 入力が止まってから自動取得する（打ちかけのURLで
        # 何度も取りに行かない）
        self._fetch_timer = QTimer(self)
        self._fetch_timer.setSingleShot(True)
        self._fetch_timer.setInterval(900)
        self._fetch_timer.timeout.connect(
            lambda: self._start_fetch(explicit=False))
        self.url_edit.textEdited.connect(self._on_url_edited)
        self.url_edit.editingFinished.connect(self._on_url_finished)
        self.name_edit.textEdited.connect(self._on_name_edited)
        self.fetch_button.clicked.connect(
            lambda: self._start_fetch(explicit=True))
        self.url_edit.setFocus()

    def _on_url_edited(self, _text: str) -> None:
        self.status_label.setText("")
        if self.url_edit.text().strip():
            self._fetch_timer.start()
        else:
            self._fetch_timer.stop()

    def _on_url_finished(self) -> None:
        self._fetch_timer.stop()
        # 同じURLで既に試した／取得中なら繰り返さない
        if self.url_edit.text().strip() == self._last_attempt_url:
            return
        self._start_fetch(explicit=False, show_reason=True)

    def _on_name_edited(self, text: str) -> None:
        # 自動で入れた値と違う入力は手入力として守る
        # （空にしたら自動取得で埋め直してよい）
        self._name_manual = bool(text.strip()) and \
            text.strip() != self._auto_name.strip()

    def _start_fetch(self, explicit: bool,
                     show_reason: bool = False) -> None:
        from .boardname import fetch_board_name, normalize_board_url
        text = self.url_edit.text().strip()
        if not text:
            if explicit or show_reason:
                self.status_label.setText(
                    "板URL（スレURLでも可）を入力してください")
            return
        board_url, reason = normalize_board_url(text)
        if not board_url:
            # 打ちかけの自動取得では騒がず、明示操作と
            # フォーカスアウト時だけ理由を出す
            if explicit or show_reason:
                self.status_label.setText(reason)
            return
        # 同じ入力で取得中なら二重に取りに行かない。
        # ボタンの明示操作は取得中の結果を「上書き可」に格上げする
        for state in self._fetching.values():
            if state[0] == text:
                if explicit:
                    state[1] = True
                return
        if not explicit and text == self._last_attempt_url:
            return
        self._last_attempt_url = text
        self._fetch_generation += 1
        generation = self._fetch_generation
        self._fetching[generation] = [text, explicit]
        self.status_label.setText(f"板名を取得中… ({board_url})")
        proxy = self._proxy_url
        # 取得中にダイアログを閉じてもスレッドが道連れにならない
        # よう、親（メイン窓）を非同期の持ち主にする。結果は
        # 閉じていれば _on_fetched 側で捨てる
        run_async(
            self.parent() or self,
            lambda: fetch_board_name(text, proxy=proxy),
            lambda result: self._on_fetched(
                result, generation, explicit),
            on_error=lambda message: self._on_fetch_error(
                message, generation))

    def _on_fetched(self, result, generation: int,
                    explicit: bool) -> None:
        # GUIスレッドで呼ばれる（run_async）。URLが変わった後の
        # 古い結果や、閉じた後の結果で欄を書き換えない
        state = self._fetching.pop(generation, None)
        if state is not None:
            explicit = explicit or state[1]
        if generation != self._fetch_generation or not self.isVisible():
            return
        from .boardname import (normalize_board_url,
                                should_apply_board_name)
        current_url, _reason = normalize_board_url(
            self.url_edit.text().strip())
        if result.board_url and current_url != result.board_url:
            return
        if not result.name:
            self.status_label.setText(result.reason)
            return
        if should_apply_board_name(self.name_edit.text(),
                                   self._auto_name,
                                   self._name_manual, explicit):
            self.name_edit.setText(result.name)
            self._auto_name = result.name
            self._name_manual = False
            self.status_label.setText(
                f"板名を取得しました: {result.name}"
                f"（{result.source}）")
        else:
            self.status_label.setText(
                f"板名「{result.name}」を取得しました"
                "（手入力済みのため上書きしていません。"
                "入れる場合は「板名を取得」を押してください）")
        # スレURL等で入れた場合は板URLへ寄せて見せる
        # （明示操作／フォーカスアウト相当のときだけ。
        # 入力途中の自動取得でURL欄を書き換えない）
        if explicit and result.board_url:
            self.url_edit.setText(result.board_url)
            self._last_attempt_url = result.board_url

    def _on_fetch_error(self, message: str, generation: int) -> None:
        self._fetching.pop(generation, None)
        if generation != self._fetch_generation or not self.isVisible():
            return
        self.status_label.setText(
            f"板名を取得できませんでした（{message}）。"
            "板名を手入力してください")

    def values(self) -> tuple[str, str]:
        return self.name_edit.text().strip(), self.url_edit.text().strip()


class NGDialog(QDialog):
    """NG ルール追加ダイアログ。"""

    KINDS = [("word", "NGワード（本文）"), ("name", "NGネーム"),
             ("mail", "NGメール"), ("id", "NG ID"),
             ("be", "NGBE（BE基礎番号）"),
             ("url", "NG URL（画像）"),
             ("regex", "正規表現（本文）")]

    def __init__(self, parent):
        super().__init__(parent)
        make_dialog_resizable(self, minimum=(360, 160))
        self.setWindowTitle("NG追加")
        self.kind_combo = QComboBox(self)
        for _kind, label in self.KINDS:
            self.kind_combo.addItem(label)
        self.pattern_edit = QLineEdit(self)
        self.pattern_edit.setPlaceholderText(
            "NG URLは example.com / example.com/path / URL、"
            "NGBEは基礎番号（BE:番号-2BP(2000) 形式も可）")
        form = QFormLayout()
        form.addRow("種別", self.kind_combo)
        form.addRow("パターン", self.pattern_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form, 1)
        layout.addWidget(buttons)
        hint = self.sizeHint()
        resize_dialog_clamped(
            self, [max(420, hint.width()), max(200, hint.height())],
            minimum=(360, 160))
        guard_wheel_focus(self)

    def rule(self) -> tuple[str, str]:
        kind = self.KINDS[self.kind_combo.currentIndex()][0]
        return kind, self.pattern_edit.text().strip()


class NGManagerDialog(QDialog):
    """NG管理（種別ごとの一覧・追加・削除、Jane txt 取り込み/書き出し）。"""

    KINDS = NGDialog.KINDS + [("thread", "NGThread（スレタイ）"),
                              ("ex", "NGEx（複合条件）")]

    def __init__(self, parent, ng_filter: NGFilter, config_dir: Path):
        super().__init__(parent)
        self.ng_filter = ng_filter
        # NG*.txt の取り込み／書き出し先は config フォルダ
        self.config_dir = config_dir
        self.log_dir = config_dir
        self.setWindowTitle("NG管理")
        make_dialog_resizable(self, minimum=(420, 360))
        resize_dialog_clamped(self, [560, 520], minimum=(420, 360))
        self.kind_combo = QComboBox(self)
        for _kind, label in self.KINDS:
            self.kind_combo.addItem(label)
        self.kind_combo.currentIndexChanged.connect(self.refresh)
        self.list_widget = QListWidget(self)
        self.pattern_edit = QLineEdit(self)
        self.pattern_edit.setPlaceholderText("追加するパターン")
        add_button = QPushButton("追加", self)
        add_button.clicked.connect(self.add_rule)
        delete_button = QPushButton("削除", self)
        delete_button.clicked.connect(self.delete_rule)
        import_button = QPushButton("NG*.txt 取り込み", self)
        import_button.clicked.connect(self.import_txt)
        export_button = QPushButton("NG*.txt 書き出し", self)
        export_button.clicked.connect(self.export_txt)
        close_button = QPushButton("閉じる", self)
        close_button.clicked.connect(self.accept)
        # Enterで意図しないボタン（先頭の追加等）が押されない
        # よう既定ボタン化を止め、パターン欄のEnterだけ追加に
        # 明示的につなぐ
        for button in (add_button, delete_button, import_button,
                       export_button, close_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.pattern_edit.returnPressed.connect(self.add_rule)

        layout = QVBoxLayout(self)
        layout.addWidget(self.kind_combo)
        # 一覧だけ伸縮させ、追加・削除・閉じるは下部に固定する
        layout.addWidget(self.list_widget, 1)
        row = QHBoxLayout()
        row.addWidget(self.pattern_edit, 1)
        row.addWidget(add_button)
        row.addWidget(delete_button)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(import_button)
        row2.addWidget(export_button)
        row2.addWidget(close_button)
        layout.addLayout(row2)
        guard_wheel_focus(self)
        self.refresh()

    def _kind(self) -> str:
        return self.KINDS[self.kind_combo.currentIndex()][0]

    def refresh(self) -> None:
        self.list_widget.clear()
        for rule in self.ng_filter.rules:
            if rule.kind == self._kind():
                label = rule.pattern
                if rule.hits:
                    label += f"  （あぼーん {rule.hits}回）"
                item = QListWidgetItem(label)
                # 削除対象は表示文字列の解析でなく実パターンで
                # 持つ（パターン自体に「  （」が含まれると
                # 表示からの切り出しでは消せなくなる）
                item.setData(Qt.ItemDataRole.UserRole, rule.pattern)
                self.list_widget.addItem(item)

    def add_rule(self) -> None:
        from .ng import (is_generic_ng_name, ng_pattern_broad,
                         ng_pattern_error, normalize_ng_pattern)
        kind = self._kind()
        pattern = normalize_ng_pattern(
            kind, self.pattern_edit.text())
        error = ng_pattern_error(kind, pattern)
        if error:
            QMessageBox.information(
                self, "NG追加", f"追加できません（{error}）")
            return
        if self.ng_filter.has(kind, pattern):
            QMessageBox.information(
                self, "NG追加", f"既に登録済みです: 「{pattern}」")
            return
        if (kind == "name" and is_generic_ng_name(pattern)) \
                or ng_pattern_broad(kind, pattern):
            reason = "名無し等の共通名です" if kind == "name" \
                else "短い／広く当たるパターンです"
            effect = "そのドメインの画像がモザイクになります" \
                if kind == "url" else "多くのレスがあぼーんされます"
            answer = QMessageBox.question(
                self, "NG追加",
                f"「{pattern}」は{reason}。登録すると{effect}。"
                "登録しますか？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.ng_filter.add(kind, pattern)
        self.pattern_edit.clear()
        self.refresh()

    def delete_rule(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        pattern = item.data(Qt.ItemDataRole.UserRole)
        if pattern is None:
            pattern = item.text().split("  （")[0]
        self.ng_filter.rules = [
            r for r in self.ng_filter.rules
            if not (r.kind == self._kind() and r.pattern == pattern)]
        self.refresh()

    def import_txt(self) -> None:
        try:
            added = self.ng_filter.import_jane_txt(self.config_dir)
        except OSError as e:
            QMessageBox.warning(
                self, "NG取り込み", f"取り込めませんでした: {e}")
            return
        QMessageBox.information(self, "NG取り込み", f"{added} 件取り込みました")
        self.refresh()

    def export_txt(self) -> None:
        try:
            self.ng_filter.export_jane_txt(self.config_dir)
        except OSError as e:
            QMessageBox.warning(
                self, "NG書き出し", f"書き出せませんでした: {e}")
            return
        # 正規表現はJane形式に対応ファイルが無く書き出されない。
        # NG URLは NGurls.txt、NGBEは NGbe.txt へ書き出す
        # 移行したつもりで失わないよう件数を明示する
        regex_count = sum(
            1 for r in self.ng_filter.rules if r.kind == "regex")
        note = (f"（正規表現{regex_count}件は書き出されません）"
                if regex_count else "")
        QMessageBox.information(
            self, "NG書き出し",
            f"NGnames.txt 等に書き出しました{note}")


def set_window_on_top(window, on: bool) -> None:
    """最前面固定を切り替える。

    setWindowFlags はウィンドウを一旦隠すので、そのまま show() すると
    最大化・全画面が解除されてしまう。状態と位置・サイズを保存して
    復元する。
    """
    state = window.windowState()
    # 最大化・全画面・最小化中は geometry() がその矩形なので、
    # 通常サイズへ焼き込まないよう normalGeometry を使う
    geometry = window.normalGeometry() if state & (
        Qt.WindowState.WindowMaximized
        | Qt.WindowState.WindowFullScreen
        | Qt.WindowState.WindowMinimized) else window.geometry()
    flags = window.windowFlags()
    if on:
        window.setWindowFlags(
            flags | Qt.WindowType.WindowStaysOnTopHint)
    else:
        window.setWindowFlags(
            flags & ~Qt.WindowType.WindowStaysOnTopHint)
    window.setGeometry(geometry)
    window.show()
    if state & (Qt.WindowState.WindowMaximized
                | Qt.WindowState.WindowFullScreen):
        window.setWindowState(state)


class DetachedThreadWindow(QMainWindow):
    """分離したスレッドウィンドウ。閉じると元のタブに戻る。"""

    def __init__(self, main, view, title: str):
        super().__init__(None)  # 独立ウィンドウ（別モニタへ移動可能）
        self.main_window = main
        self.view = view
        self.title = title
        self.setWindowTitle(title)
        # 小さい画面で画面外へはみ出して開かない
        resize_dialog_clamped(self, [900, 700], minimum=(0, 0))
        self.setCentralWidget(view)
        view.show()
        menu = self.menuBar().addMenu("ウィンドウ(&W)")
        menu.addAction("タブに戻す(&T)", self.reattach)
        # 分離窓のスレを対象にする（無指定だとメイン側で
        # 表示中の別スレをチェックしてしまう）
        menu.addAction(
            "新着チェック(&N)",
            lambda: main.check_new_only(
                main._thread_for_view(self.view)))
        self._on_top = menu.addAction("最前面に固定")
        self._on_top.setCheckable(True)
        self._on_top.triggered.connect(self._toggle_on_top)
        menu.addAction("閉じる(&C)", self.close)

    def _toggle_on_top(self, checked: bool) -> None:
        set_window_on_top(self, checked)

    def reattach(self) -> None:
        """タブに戻す（閉じずに戻す）。"""
        if self in self.main_window.detached_windows:
            self.main_window.detached_windows.remove(self)
        self.main_window.reattach_view(self.view, self.title)
        self.view = None
        self.close()

    def closeEvent(self, event) -> None:
        if self.view is not None:
            if self in self.main_window.detached_windows:
                self.main_window.detached_windows.remove(self)
            self.main_window.reattach_view(self.view, self.title)
        super().closeEvent(event)


class DraftDialog(QDialog):
    """下書きリスト＋編集ダイアログ。

    編集そのものはメモ欄パネルと共通の DraftEditorWidget。
    入力のたび自動保存する。
    """

    def __init__(self, parent, window, kind: str):
        super().__init__(parent)
        self.window = window
        self.kind = kind
        self.store = window.draft_store
        self.setWindowTitle(
            "スレ立て下書き" if kind == "thread"
            else "メモ欄" if kind == "memo" else "レス下書き")
        make_dialog_resizable(self, minimum=(480, 360))
        resize_dialog_clamped(self, [640, 480], minimum=(480, 360))
        from .draft_editor import DraftEditorWidget
        self.editor = DraftEditorWidget(
            self, window, kind,
            on_post=self._post_draft, on_close=self.accept,
            on_direct_post=self._direct_post_draft)
        # 従来の属性名でも触れるようにする
        self.list_widget = self.editor.list_widget
        self.subject_edit = self.editor.subject_edit
        self.name_edit = self.editor.name_edit
        self.mail_edit = self.editor.mail_edit
        self.sage_check = self.editor.sage_check
        self.be_check = self.editor.be_check
        self.be_combo = self.editor.be_combo
        self.message_edit = self.editor.message_edit
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.editor, 1)

    @property
    def _current(self):
        return self.editor._current

    def _post_draft(self, draft) -> None:
        self.accept()
        self.window.open_draft(draft)

    def _direct_post_draft(self, draft, on_done) -> None:
        # そのまま書き込む。成功したらダイアログを閉じ、
        # 失敗したら下書き保持のまま理由を表示して開いたまま
        def done(ok: bool, message: str) -> None:
            on_done(ok, message)
            if ok:
                self.accept()

        self.window.post_draft_direct(draft, done)

    def _direct_posting(self) -> bool:
        editor = getattr(self, "editor", None)
        return bool(editor is not None
                    and getattr(editor, "_direct_posting", False))

    def accept(self) -> None:
        # 「閉じる」ボタンは editor 経由で accept に来る。
        # 成功時の accept は editor 側の送信中フラグが
        # 下りてから呼ばれるので、ここで弾いても通る
        if self._direct_posting():
            self.editor.status_label.setText(
                "送信中です（結果が出るまで閉じられません）")
            return
        super().accept()

    def reject(self) -> None:
        if self._direct_posting():
            # 送信中に閉じて開き直すと、同じ下書きを編集・
            # 再投稿でき、成功時の削除で編集が消える／
            # 二重投稿になる。結果が出るまで閉じない
            self.editor.status_label.setText(
                "送信中です（結果が出るまで閉じられません）")
            return
        super().reject()

    def closeEvent(self, event) -> None:
        if self._direct_posting():
            self.editor.status_label.setText(
                "送信中です（結果が出るまで閉じられません）")
            event.ignore()
            return
        super().closeEvent(event)
