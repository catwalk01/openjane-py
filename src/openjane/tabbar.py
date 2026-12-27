"""多段タブバー — タブを折り返して複数行に表示する。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QPushButton,
                               QTabWidget, QVBoxLayout, QWidget)

from .tabsize import (effective_multi_row_width,
                      multi_row_drop_index, multi_row_text_width,
                      pack_multi_row_rows)


class MultiRowTabBar(QWidget):
    """QTabWidget のタブを折り返しボタン列として表示する。

    1行の個数は固定せず、バーの幅と各ボタンの幅から詰める
    （タブ幅を大きく設定したときや窓が狭いときに右側が切れない）。
    非表示の間は組み直さず、表示されたときにまとめて作る
    （多段OFFでもタブ切替のたびにボタンを作り直していた）。

    性能面: ポーリングは表示中だけ回し、ボタンは位置で再利用して
    テキスト・チェック状態だけ更新する。タブ増減時も増えた分だけ
    作り、余った分だけ捨てる
    （以前は500ms×最大3本が常時回り、変化のたび全ボタン再構築）。
    """

    def __init__(self, tabs: QTabWidget, parent=None):
        super().__init__(parent)
        # ボタンなし移動でも古い中クリック候補を捨てられるよう
        # トラッキングする（通常タブバーは既定で有効）
        self.setMouseTracking(True)
        self.tabs = tabs
        self.buttons: list[QPushButton] = []
        self.on_context_menu = None  # (index, global_pos) -> None
        self.on_double_click = None  # (index) -> None。ダブルクリック更新用
        # (index) -> None。表示中タブのボタンを押し直したとき用
        # （setCurrentIndex では currentChanged が出ないため）
        self.on_current_tab_clicked = None
        self.on_tab_drag = None  # (index) -> None。タブドラッグ開始用
        self.on_tab_move = None
        # (from_index, to_index) -> bool。多段ボタン同士の
        # ドラッグ並べ替え用（板タブ用だけ配線する。スレタブは
        # 分割移動の on_tab_drag 側で並べ替えも受ける）
        self.on_gesture = None  # (seq, index) -> None。右ドラッグ用
        # (angle_y, pixel_y) -> bool。ボタン／バー上のホイール切替用
        self.on_tab_wheel = None
        # (index) -> bool。中クリックでタブを閉じる用
        self.on_middle_click_close = None
        # () -> bool。空き領域の中クリックで閉じたタブを開く用
        # （スレタブ用だけ配線し、板タブでは None のまま）
        self.on_middle_click_restore = None
        self._middle_candidate = None
        self._middle_restore_candidate = False
        self._gesture_points: list = []
        self._gesture_index = -1
        self._gesture_done = False
        self._drag_candidate = None
        self._reorder_candidate = None
        self._reorder_done_at = -10.0
        self.is_locked = None  # (index) -> bool。ロック中は🔒を付ける
        # (index) -> (文字色, マーク色 or None, 状態ラベル) or None。
        # タブ色設定（状態別の文字色／●マーク）用
        self.tab_appearance = None
        self._appearances: list = []  # ボタン位置ごとの適用済み見た目
        self._button_width = 0
        self._button_height = 0
        self._dirty = True
        self._last_width = 0
        self._layout_key = None  # 行詰めをやり直す条件
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(2, 2, 2, 2)
        self._layout.setSpacing(2)
        # QTabBar/QTabWidgetにtabInserted/tabRemovedというシグナルは無い
        # （同名のprotected仮想関数があるだけ。connectすると
        # 'builtin_function_or_method' object has no attribute 'connect'
        # で起動時に落ちる。2026-12-15に2回踏んだ）。
        # 追加・削除・タイトル変更は定期チェックで拾い、
        # タブ切替だけは実在するcurrentChangedで即時反映する
        # （ボタンが2つチェックされたまま最大0.5秒残るのを防ぐ）。
        self._signature = None
        tabs.currentChanged.connect(lambda _i: self._on_current_changed())
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        # 表示中だけポーリングする（showEvent/hideEventで開始/停止）

    def _appearance(self, index: int):
        if self.tab_appearance is None:
            return None
        try:
            return self.tab_appearance(index)
        except Exception:  # noqa: BLE001 — 色判定でタブ表示を落とさない
            return None

    def _apply_appearance(self, index: int, button) -> None:
        """ボタンへ状態色を当てる（変わったときだけ触る）。"""
        appearance = self._appearance(index)
        while len(self._appearances) <= index:
            self._appearances.append(None)
        if self._appearances[index] == appearance:
            return
        if appearance is None:
            button.setStyleSheet("")
            from PySide6.QtGui import QIcon
            button.setIcon(QIcon())
        else:
            text_color, mark_color, _label = appearance
            # 文字色だけを当てる（背景・枠はテーマ／色・フォント設定の
            # まま。ボタンのスタイルシートは親バーの指定より優先される
            # ので、色・フォントで多段ボタンに背景等を指定している場合は
            # その分が状態色に置き換わる）
            button.setStyleSheet(f"color:{text_color}")
            if mark_color:
                from .tabcolorops import TabColorOpsMixin
                button.setIcon(TabColorOpsMixin._mark_icon(mark_color))
            else:
                from PySide6.QtGui import QIcon
                button.setIcon(QIcon())
        # ボタン自身の QSS（状態色）適用でフォントがアプリ
        # 既定へ戻らないよう、バーの実効フォントを当て直す。
        # 起動時はボタン生成がフォント適用より後になるため、
        # ここで当てないと多段タブだけ既定サイズで残る
        button.setFont(self.font())
        # 適用済みは当て終わってから記録する（途中の例外で
        # 「適用済み」と誤判定して古い色が固定されないように）
        self._appearances[index] = appearance

    def _on_current_changed(self) -> None:
        # 切替だけなら署名（全タブテキスト）を作らず、
        # チェック状態の付け替えで済ませる
        if not self.isVisible():
            self._dirty = True
            return
        # showEventを取りこぼしていても、切替を機にポーリングを戻す
        self._ensure_polling()
        if len(self.buttons) == self.tabs.count():
            current = self.tabs.currentIndex()
            for index, button in enumerate(self.buttons):
                checked = index == current
                if button.isChecked() != checked:
                    button.setChecked(checked)
                # アクティブ/非アクティブでタブ色が変わる
                self._apply_appearance(index, button)
            # 署名の現在位置だけ追随させる（次のポーリングで
            # 無駄な再描画をしないため）
            if self._signature is not None:
                self._signature = (self._signature[0], current,
                                   self._signature[2])
        else:
            self._poll()

    def _poll(self) -> None:
        if not self.isVisible():
            return
        signature = (self.tabs.count(), self.tabs.currentIndex(),
                     tuple((self.tabs.tabText(i),
                            self.tabs.tabToolTip(i),
                            self._appearance(i),
                            # 🔒表示もボタンの見た目の一部。
                            # 署名に入れないと、非表示中にロック
                            # して表示し直したときに取りこぼす
                            bool(self.is_locked(i))
                            if self.is_locked is not None else False)
                           for i in range(self.tabs.count())))
        if signature != self._signature:
            self._dirty = True
            self.refresh()
            # 署名は組み直しが成功してから保存する（例外時に
            # 次回ポーリングで省略されて古いまま固定されない）
            self._signature = signature

    def _ensure_polling(self) -> None:
        # 表示中なのにポーリングが止まっていたら戻す。showEventは
        # 通常は親の表示切替でも届くが、届かない経路（親への
        # 組み込み順・ドックの浮動化等）があっても、タブ切替・
        # resize・refreshのどれかで自己修復させる。開始直後に
        # 一度照合し、止まっていた間の変化も取りこぼさない
        if self.isVisible() and not self._timer.isActive():
            self._timer.start(500)
            self._poll()

    def set_button_size(self, width: int, height: int) -> None:
        if (width, height) == (self._button_width, self._button_height):
            # 同値でも、非表示中に溜まった未反映分があれば反映する
            # （表示時にshowEventを取りこぼした場合の保険）
            if self._dirty:
                self.refresh()
            else:
                self._ensure_polling()
            return
        self._button_width = width
        self._button_height = height
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start(500)
        # 非表示中はポーリングしていないので、表示時に必ず照合する
        self._signature = None
        self._poll()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()
        # 隠れている間に解放されると候補が残り、次に別の場所で
        # 押してここで離しただけで閉じる／開いてしまう
        self._middle_candidate = None
        self._middle_restore_candidate = False
        self._reorder_candidate = None

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.isVisible():
            self._ensure_polling()
        # 幅が変わったら行の詰め方も変わる（高さだけの変化では作り直さない）
        if self.isVisible() and self.width() != self._last_width:
            self.refresh()

    def _button_text(self, index: int) -> str:
        text = self.tabs.tabText(index)
        if self.is_locked is not None and self.is_locked(index):
            text = "🔒 " + text
        return text

    def _display_text(self, index: int) -> str:
        """ボタン表示用テキスト。固定幅では末尾を省略する。

        そのまま入れると中央寄せのまま両端が切れて、タイトルの
        頭が読めず多段で見分けにくい。省略しても全文は
        ツールチップ（タブのツールチップ／タイトル）で見られる。
        自動幅では従来通り全文を出す。
        """
        text = self._button_text(index)
        width = effective_multi_row_width(
            self._button_width, self.width() - 4)
        if not width:
            return text
        appearance = self._appearance(index)
        has_mark = bool(appearance and appearance[1])
        text_width = multi_row_text_width(width, has_mark)
        if text_width <= 0:
            return "…"
        return QFontMetrics(self.font()).elidedText(
            text, Qt.TextElideMode.ElideRight, text_width)

    def _make_button(self, index: int) -> QPushButton:
        button = QPushButton(self._display_text(index), self)
        button.setMouseTracking(True)
        # 後から作られたボタンへもバーの実効フォントを当てる
        # （親からの継承だけに頼らない）
        button.setFont(self.font())
        button.setCheckable(True)
        button.setChecked(index == self.tabs.currentIndex())
        # 省略表示でも全文が分かるよう、ツールチップが空なら
        # タブ名そのものを入れる
        button.setToolTip(self.tabs.tabToolTip(index)
                          or self._button_text(index))
        button.clicked.connect(
            lambda _c=False, i=index: self._on_button_clicked(i))
        # QPushButtonにダブルクリック用シグナルは無いので
        # イベントフィルタで拾う（左ボタンだけ。右クリックメニューや
        # 中クリックでは更新しない）
        button.installEventFilter(self)
        # 多段表示でもタブロック等の右クリックメニューを使えるように
        button.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda pos, i=index, b=button:
            self._button_context_menu(i, b, pos))
        return button

    def _button_context_menu(self, index, button, pos) -> None:
        # ジェスチャ直後の右クリックメニューは出さない
        if self._gesture_done:
            self._gesture_done = False
            return
        if self.on_context_menu:
            self.on_context_menu(index, button.mapToGlobal(pos))

    def wheelEvent(self, event) -> None:  # noqa: N802
        # ボタンの無い空き領域でもホイール切替を効かせる
        if self.on_tab_wheel is not None and not event.modifiers() & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.ShiftModifier
                | Qt.KeyboardModifier.MetaModifier
                | Qt.KeyboardModifier.AltModifier):
            angle = event.angleDelta()
            pixel = event.pixelDelta()
            if abs(angle.x()) <= abs(angle.y()) and \
                    abs(pixel.x()) <= abs(pixel.y()) and \
                    self.on_tab_wheel(angle.y(), pixel.y()):
                event.accept()
                return
        super().wheelEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        # ボタンの無い空き領域の中クリック候補
        # （ボタン上は eventFilter 側で閉じる操作になる）
        if event.button() == Qt.MouseButton.MiddleButton and \
                self.on_middle_click_restore is not None:
            self._middle_restore_candidate = True
            self._middle_candidate = None
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        # 速い連打の2回目押下は DblClick で届くので、
        # 空き領域では通常押下と同じ候補にする
        if event.button() == Qt.MouseButton.MiddleButton and \
                self.on_middle_click_restore is not None:
            self._middle_restore_candidate = True
            self._middle_candidate = None
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        # 中ボタンを押していない移動が届いたら、バー外で
        # 解放済みの古い候補を捨てる（ボタン上の押下は
        # eventFilter で消費されグラブが付かないため）
        if not event.buttons() & Qt.MouseButton.MiddleButton:
            self._middle_candidate = None
            self._middle_restore_candidate = False
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton:
            # ボタン上で押して空き領域で離した分もここで捨てる
            self._middle_candidate = None
        if event.button() == Qt.MouseButton.MiddleButton and \
                self._middle_restore_candidate:
            self._middle_restore_candidate = False
            # 空き領域で押してボタン上／バーの外で離したら開かない
            pos = event.position().toPoint()
            on_button = any(
                button.geometry().contains(pos)
                for button in self.buttons)
            if self.rect().contains(pos) and not on_button and \
                    self.on_middle_click_restore is not None:
                self.on_middle_click_restore()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # 多段ボタン上のホイール切替・中クリックで閉じる
        # （通常タブバーと揃える。ここが無いと多段表示中だけ
        # 無反応になる）
        if obj in self.buttons:
            if event.type() == QEvent.Type.MouseMove and \
                    not event.buttons() & Qt.MouseButton.MiddleButton:
                # バー外で解放済みの古い候補を捨てる
                self._middle_candidate = None
                self._middle_restore_candidate = False
            if event.type() == QEvent.Type.Wheel:
                if self.on_tab_wheel is None or event.modifiers() & (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.ShiftModifier
                        | Qt.KeyboardModifier.MetaModifier
                        | Qt.KeyboardModifier.AltModifier):
                    return False
                angle = event.angleDelta()
                pixel = event.pixelDelta()
                if abs(angle.x()) > abs(angle.y()) or \
                        abs(pixel.x()) > abs(pixel.y()):
                    return False
                return bool(self.on_tab_wheel(angle.y(), pixel.y()))
            # Resize/Paint 等では button() が無い（起動時クラッシュ）
            if event.type() in (QEvent.Type.MouseButtonPress,
                                QEvent.Type.MouseButtonRelease,
                                QEvent.Type.MouseButtonDblClick) and \
                    event.button() == Qt.MouseButton.MiddleButton:
                if event.type() == QEvent.Type.MouseButtonPress:
                    # ボタンは位置で再利用されるのでタブ実体を控える。
                    # 空き領域の復元候補が残っていたら捨てる
                    # （解放がボタンへ行くと復元候補だけ残り、
                    # 次の解放で勝手に開いてしまう）
                    self._middle_restore_candidate = False
                    self._middle_candidate = self.tabs.widget(
                        self.buttons.index(obj))
                    return True
                if event.type() == QEvent.Type.MouseButtonRelease:
                    candidate = self._middle_candidate
                    self._middle_candidate = None
                    self._middle_restore_candidate = False
                    index = self.buttons.index(obj)
                    # ボタン上で押して外で離したら閉じない
                    # （通常タブバーと揃える。空き領域で離しても
                    # 閉じたタブを開く操作にはならない）
                    inside = obj.rect().contains(
                        event.position().toPoint())
                    if inside and candidate is not None and \
                            self.tabs.widget(index) is candidate and \
                            self.on_middle_click_close is not None:
                        self.on_middle_click_close(index)
                    return True
                if event.type() == QEvent.Type.MouseButtonDblClick:
                    self._middle_restore_candidate = False
                    return True
        # 多段ボタン上の右ボタンドラッグもジェスチャにする
        # （通常タブバー・スレ表示と揃える。ここが無いと
        # 多段表示中だけジェスチャが無反応になる）
        if obj in self.buttons and self.on_gesture is not None:
            if event.type() == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.RightButton:
                self._gesture_points = [
                    event.position().toPoint()]
                # ボタンは位置で再利用されるのでタブ実体も控える
                self._gesture_index = self.buttons.index(obj)
                self._gesture_view = self.tabs.widget(
                    self._gesture_index)
                return False
            if event.type() == QEvent.Type.MouseMove and \
                    self._gesture_points:
                if event.buttons() & Qt.MouseButton.RightButton:
                    self._gesture_points.append(
                        event.position().toPoint())
                else:
                    self._gesture_points = []
                return False
            if event.type() == QEvent.Type.MouseButtonRelease and \
                    event.button() == Qt.MouseButton.RightButton and \
                    self._gesture_points:
                from .keyconf import gesture_sequence
                points = [(p.x(), p.y())
                          for p in self._gesture_points]
                view = getattr(self, "_gesture_view", None)
                index = self.tabs.indexOf(view) \
                    if view is not None else self._gesture_index
                self._gesture_points = []
                seq = gesture_sequence(points)
                if seq and index >= 0:
                    self._gesture_done = True
                    QTimer.singleShot(
                        200,
                        lambda: setattr(
                            self, "_gesture_done", False))
                    self.on_gesture(seq, index)
                    return True
                return False
        # 多段ボタン同士のドラッグ並べ替え（板タブ用）。
        # 押下で候補を控え、一定距離動いたら開始して、
        # カーソル下（いちばん近い）の位置へその都度移す。
        # ボタンは位置で再利用されるので、並べ替えで中身が
        # 入れ替わっても押したボタンのグラブは残り、移動は
        # ここへ届き続ける。解放は消費して、位置のボタンが
        # 指す別のタブへクリック切替しないようにする
        if obj in self.buttons and self.on_tab_move is not None:
            if event.type() == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.LeftButton:
                self._reorder_candidate = [
                    self.tabs.widget(self.buttons.index(obj)),
                    event.globalPosition().toPoint(), False]
            elif event.type() == QEvent.Type.MouseMove and \
                    self._reorder_candidate is not None:
                candidate = self._reorder_candidate
                if not event.buttons() & Qt.MouseButton.LeftButton:
                    self._reorder_candidate = None
                else:
                    if not candidate[2] and \
                            (event.globalPosition().toPoint()
                             - candidate[1]).manhattanLength() \
                            >= QApplication.startDragDistance():
                        candidate[2] = True
                    if candidate[2]:
                        view = candidate[0]
                        current = self.tabs.indexOf(view) \
                            if view is not None else -1
                        if current < 0:
                            self._reorder_candidate = None
                            return True
                        pos = self.mapFromGlobal(
                            event.globalPosition().toPoint())
                        # バーから大きく外れたら移さない
                        # （離せばその位置で確定する）
                        if self.rect().adjusted(
                                -24, -24, 24, 24).contains(pos):
                            rects = [
                                (b.x(), b.y(), b.width(),
                                 b.height())
                                for b in self.buttons]
                            target = multi_row_drop_index(
                                rects, pos.x(), pos.y())
                            if target is not None and \
                                    target != current:
                                self.on_tab_move(current, target)
                        return True
            elif event.type() == QEvent.Type.MouseButtonRelease and \
                    event.button() == Qt.MouseButton.LeftButton and \
                    self._reorder_candidate is not None:
                started = self._reorder_candidate[2]
                self._reorder_candidate = None
                if started:
                    import time as _time
                    self._reorder_done_at = _time.monotonic()
                    return True
        # 多段ボタンからのタブドラッグ（左ボタンで一定距離動かしたら
        # 開始。クリックだけなら通常のタブ切替のまま）
        if obj in self.buttons and self.on_tab_drag is not None:
            if event.type() == QEvent.Type.MouseButtonPress and \
                    event.button() == Qt.MouseButton.LeftButton:
                # index ではなくタブ実体を控える。ボタンは位置で
                # 再利用されるため、押下後にタブが閉じる/ずれる
                # と index のままでは別のタブをドラッグしてしまう
                self._drag_candidate = (
                    self.tabs.widget(self.buttons.index(obj)),
                    event.globalPosition().toPoint())
            elif event.type() == QEvent.Type.MouseMove and \
                    self._drag_candidate is not None:
                if not event.buttons() & Qt.MouseButton.LeftButton:
                    self._drag_candidate = None
                elif (event.globalPosition().toPoint()
                      - self._drag_candidate[1]).manhattanLength() \
                        >= QApplication.startDragDistance():
                    view = self._drag_candidate[0]
                    self._drag_candidate = None
                    index = self.tabs.indexOf(view) \
                        if view is not None else -1
                    if index < 0:
                        return False
                    # 設定オフ等で開始できなかったら移動を
                    # 消費しない（ボタンの通常動作へ戻す）
                    return bool(self.on_tab_drag(index))
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self._drag_candidate = None
        if event.type() == QEvent.Type.MouseButtonDblClick and \
                event.button() == Qt.MouseButton.LeftButton and \
                obj in self.buttons:
            import time as _time
            if _time.monotonic() - self._reorder_done_at < 0.6:
                # ドラッグ並べ替え直後の連打をダブルクリック
                # 更新にしない（位置のボタンは別のタブを指す）
                return True
            if self.on_double_click is not None:
                self.on_double_click(self.buttons.index(obj))
            # 2回目の押下でチェックが外れるのを防ぐため消費する
            # （タブ切替は1回目のクリックで済んでいる）
            return True
        return super().eventFilter(obj, event)

    def _on_button_clicked(self, index: int) -> None:
        already_current = index == self.tabs.currentIndex()
        self.tabs.setCurrentIndex(index)
        if already_current and self.on_current_tab_clicked is not None:
            self.on_current_tab_clicked(index)
        # 表示中タブのボタンを押すと、チェック可能ボタンが自分で
        # チェックを外すのにcurrentChangedは出ない（同じindex）。
        # 署名も変わらないのでポーリングでも直らず、表示中タブが
        # 未選択に見えたままになる。押した直後に付け直す
        self._on_current_changed()

    def _apply_button_size(self, button: QPushButton) -> None:
        if self._button_width:
            # バーより広い指定でも右が切れて押せなくならないよう、
            # バーの幅に収まる範囲で頭打ちにする
            button.setFixedWidth(effective_multi_row_width(
                self._button_width, self.width() - 4))
        elif button.maximumWidth() != 16777215:
            button.setMinimumWidth(0)
            button.setMaximumWidth(16777215)
        if self._button_height:
            button.setFixedHeight(self._button_height)
        elif button.maximumHeight() != 16777215:
            button.setMinimumHeight(0)
            button.setMaximumHeight(16777215)

    def refresh(self) -> None:
        if not self.isVisible():
            self._dirty = True
            return
        self._dirty = False
        self._last_width = self.width()
        count = self.tabs.count()
        # タブ0件のときは余白の帯だけ残さない。ただし空き領域
        # 中クリックで閉じたタブを開けるスレタブ用バーは、
        # 全タブを閉じた直後こそ押す場所が要るので帯を残す
        restore_strip = count == 0 and \
            self.on_middle_click_restore is not None
        self.setMaximumHeight(
            0 if count == 0 and not restore_strip else 16777215)
        self.setMinimumHeight(28 if restore_strip else 0)
        # ボタンは位置（index）で再利用する。増えた分だけ作り、
        # 余った分だけ捨てる（増減のたび全再構築すると
        # 「他のタブを全て閉じる」等で生成が二乗になる）。
        # 余ったボタンは行レイアウトに残っていても、直後の
        # _relayout が行を組み直すときに取り除く
        # （widthsの長さが変わるので行詰めスキップにはならない）
        if len(self.buttons) < count:
            self.buttons.extend(
                self._make_button(i)
                for i in range(len(self.buttons), count))
        elif len(self.buttons) > count:
            for button in self.buttons[count:]:
                button.hide()
                button.deleteLater()
            del self.buttons[count:]
        # テキスト・ツールチップ・チェック状態は差分更新する
        # （タブがずれても位置のボタンが新しいタブを引き継ぐ）
        current = self.tabs.currentIndex()
        for index, button in enumerate(self.buttons):
            text = self._display_text(index)
            if button.text() != text:
                button.setText(text)
            tooltip = (self.tabs.tabToolTip(index)
                       or self._button_text(index))
            if button.toolTip() != tooltip:
                button.setToolTip(tooltip)
            checked = index == current
            if button.isChecked() != checked:
                button.setChecked(checked)
            self._apply_appearance(index, button)
        del self._appearances[count:]
        for button in self.buttons:
            # 明示フォントを持つボタンは親バーのフォント変更を
            # 継承しないので、現在の実効フォントへ揃える
            # （行詰めの sizeHint 計算より前に当てる）
            if button.font() != self.font():
                button.setFont(self.font())
            self._apply_button_size(button)
        self._relayout()
        self._ensure_polling()

    def _relayout(self) -> None:
        # 幅に収まる分だけ1行に詰める（幅未確定の間は8個/行で仮置きし、
        # resizeEventで詰め直す）。詰め方が変わらない場合は
        # レイアウトを触らない。固定幅では全ボタン同じ幅なので
        # 列がそろい、行末の間隔を数え過ぎて1個早く落ちない
        available = self.width() - 4
        fixed = effective_multi_row_width(
            self._button_width, available)
        widths = tuple(
            fixed or button.sizeHint().width()
            for button in self.buttons)
        key = (available, widths)
        if key == self._layout_key and self._layout.count():
            return
        self._layout_key = key
        # ボタン自体は捨てず、行レイアウトだけ組み直す
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.layout() is not None:
                row_layout = item.layout()
                while row_layout.count():
                    row_layout.takeAt(0)
                row_layout.deleteLater()
        for positions in pack_multi_row_rows(widths, available):
            row = QHBoxLayout()
            row.setSpacing(2)
            self._layout.addLayout(row)
            for position in positions:
                button = self.buttons[position]
                row.addWidget(button)
                button.show()
            row.addStretch(1)
        if self.buttons:
            self._layout.addStretch(0)
