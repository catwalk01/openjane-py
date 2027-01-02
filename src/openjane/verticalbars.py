"""縦メニュー・縦アイコン・縦アドレス／検索バー。

既存の横バーを左右へ移して回す方式は QMenuBar 等が縦に
ならないため使わない。左右専用のドックを新しく作り、同じ
QMenu / QAction を共有する縦専用ボタンを、メニュー列と
アイコン列の2列で横並びにする。アドレス／検索欄は開閉式
で、閉じている間は縦バー自体を細くし、開いたときだけ
入力欄の分だけ広げる。縦を使う間は横バーを隠せる。
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QDockWidget,
                               QFrame, QHBoxLayout, QLineEdit,
                               QPushButton, QScrollArea, QToolButton,
                               QVBoxLayout, QWidget)


def _clean_menu_label(text: str) -> str:
    return re.sub(r"\(&.\)|&", "", text or "")


class _VerticalDock(QDockWidget):
    """×で閉じたときだけ通知するドック。

    visibilityChanged はタブ化して裏へ回ったときも飛ぶため、
    それで縦バーをオフにするとタブ切替で消えてしまう。
    """

    on_user_close = None

    def closeEvent(self, event) -> None:
        callback = self.on_user_close
        if callback is not None:
            callback()
        super().closeEvent(event)


class VerticalBarsMixin:
    # --- 構築 ---
    def _build_vertical_bars(self) -> None:
        dock = _VerticalDock("縦バー", self)
        dock.setObjectName("vertical_bars_dock")
        dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea)
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.vertical_bars_dock = dock

        content = QWidget(dock)
        self.vertical_bars_content = content
        # ボタンの横padding（テーマ既定16px）が太さに効くため、
        # 縦バー内だけ詰める。色・フォントはテーマ／設定のまま
        content.setStyleSheet(
            "QPushButton { padding: 4px 6px; }"
            "QToolButton { padding: 3px; }"
            "QPushButton:checked { font-weight: bold; }")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)

        # メニュー列とアイコン列を分離して横並びにする。
        # 縦積み（メニューの下にアイコン格子）より細くなる
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(4)
        menu_column = QWidget(content)
        self.vertical_menu_column = menu_column
        menu_layout = QVBoxLayout(menu_column)
        menu_layout.setContentsMargins(0, 0, 0, 0)
        menu_layout.setSpacing(2)
        self.vertical_menu_buttons = []
        for menu in getattr(self, "_vertical_menus", []):
            button = QPushButton(
                _clean_menu_label(menu.title()), menu_column)
            button.setToolTip(
                f"{_clean_menu_label(menu.title())}メニューを開く")
            button.clicked.connect(
                lambda _checked=False, m=menu, b=button:
                self._open_vertical_menu(m, b))
            menu_layout.addWidget(button)
            self.vertical_menu_buttons.append(button)
        menu_layout.addStretch(1)
        # 列幅は中身に合わせる。欄を開いてドックが広がっても
        # メニューボタンまで横に伸びないようにする
        columns.addWidget(menu_column, 0)

        icon_column = QWidget(content)
        self.vertical_icon_column = icon_column
        icon_layout = QVBoxLayout(icon_column)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_layout.setSpacing(2)
        self.vertical_icon_buttons = []
        self.vertical_scroll_buttons = {}
        from .windowlayout import (VERTICAL_SCROLL_ACTIONS,
                                   vertical_icon_action_names)
        scroll_info = {name: (glyph, label)
                       for name, glyph, label
                       in VERTICAL_SCROLL_ACTIONS}
        names = vertical_icon_action_names(
            getattr(self, "toolbar_action_names", []))
        for name in names:
            action = self.actions.get(name)
            if action is None:
                continue
            if name in scroll_info and \
                    not self.vertical_scroll_buttons:
                # ⇧／⇩ は通常アイコンと区切って末尾にそろえる
                separator = QFrame(icon_column)
                separator.setFrameShape(QFrame.Shape.HLine)
                separator.setFrameShadow(QFrame.Shadow.Sunken)
                icon_layout.addWidget(separator)
            button = QToolButton(icon_column)
            button.setDefaultAction(action)
            # アイコン非表示（文字表示）でも列が太くならないよう
            # 幅は apply_vertical_icon_size で固定し、全文は
            # ツールチップ（アクション名）で読めるようにする
            if name in scroll_info:
                glyph, label = scroll_info[name]
                button.setObjectName(f"vertical_{name}_button")
                button.setText(glyph)
                button.setToolTip(label)
                self.vertical_scroll_buttons[name] = button
                # アイコン付け替え等で共有アクションが変わると
                # ボタン文字がアクション名へ戻るため、⇧／⇩ を
                # 当て直す（QAction.changed は実在シグナル）
                action.changed.connect(
                    lambda _checked=False, n=name:
                    self._sync_vertical_scroll_button(n))
            elif not button.toolTip():
                button.setToolTip(
                    _clean_menu_label(action.text()))
            icon_layout.addWidget(button)
            self.vertical_icon_buttons.append(button)
        icon_layout.addStretch(1)
        columns.addWidget(icon_column, 0)
        columns.addStretch(1)
        layout.addLayout(columns)

        separator = QFrame(content)
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(separator)

        # アドレス／検索は開閉式。普段はボタンだけにして
        # 縦バーを細く保ち、開いたときだけ欄と幅を広げる
        toggle_row = QHBoxLayout()
        toggle_row.setContentsMargins(0, 0, 0, 0)
        toggle_row.setSpacing(4)
        self.vertical_address_toggle = QPushButton(
            "▸ アドレス", content)
        self.vertical_address_toggle.setCheckable(True)
        self.vertical_address_toggle.setToolTip(
            "縦アドレスバーを開く／閉じる")
        self.vertical_search_toggle = QPushButton(
            "▸ 検索", content)
        self.vertical_search_toggle.setCheckable(True)
        self.vertical_search_toggle.setToolTip(
            "縦検索バー（過去ログ検索・スレ一覧絞り込み・"
            "スレ内検索）を"
            "開く／閉じる")
        toggle_row.addWidget(self.vertical_address_toggle, 1)
        toggle_row.addWidget(self.vertical_search_toggle, 1)
        layout.addLayout(toggle_row)

        # 縦アドレスバー: 横側 url_edit と同期する専用欄
        self.vertical_address_panel = QWidget(content)
        address_layout = QVBoxLayout(self.vertical_address_panel)
        address_layout.setContentsMargins(0, 0, 0, 0)
        address_layout.setSpacing(3)
        self.vertical_url_edit = QLineEdit(
            self.vertical_address_panel)
        self.vertical_url_edit.setPlaceholderText(
            "板／スレURL（Enterで開く）")
        self.vertical_url_edit.returnPressed.connect(
            self._open_vertical_address)
        address_layout.addWidget(self.vertical_url_edit)
        go = QPushButton("開く", self.vertical_address_panel)
        go.setToolTip("縦アドレスバーのURLを開く（Enterでも可）")
        go.clicked.connect(self._open_vertical_address)
        address_layout.addWidget(go)
        layout.addWidget(self.vertical_address_panel)

        # 縦検索バー: 過去ログ検索・スレ一覧絞り込み・スレ内検索
        self.vertical_search_panel = QWidget(content)
        search_layout = QVBoxLayout(self.vertical_search_panel)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.setSpacing(3)
        self.vertical_search_edit = QComboBox(
            self.vertical_search_panel)
        self.vertical_search_edit.setEditable(True)
        self.vertical_search_edit.addItems(self.search_history.items)
        self.vertical_search_edit.setCurrentText("")
        self.vertical_search_edit.lineEdit().setPlaceholderText(
            "過去ログ検索（Enter）")
        self.vertical_search_edit.lineEdit().returnPressed.connect(
            self._do_vertical_search)
        search_layout.addWidget(self.vertical_search_edit)
        self.vertical_list_search = QComboBox(
            self.vertical_search_panel)
        self.vertical_list_search.setEditable(True)
        self.vertical_list_search.addItems(self.search_history.items)
        self.vertical_list_search.setCurrentText("")
        self.vertical_list_search.lineEdit().setPlaceholderText(
            "スレ一覧を検索（タイトル絞り込み）")
        self.vertical_list_search.editTextChanged.connect(
            self._on_vertical_list_search_changed)
        self.vertical_list_search.lineEdit().returnPressed.connect(
            self._on_vertical_list_search_committed)
        search_layout.addWidget(self.vertical_list_search)
        # スレ内検索（横のCtrl+F検索バーと双方向同期）。
        # 欄・前後・抽出・オプションまでそろえ、横バーを
        # 隠したままハイライト／次・前／抽出が使えるようにする
        self.vertical_find_edit = QComboBox(
            self.vertical_search_panel)
        self.vertical_find_edit.setEditable(True)
        self.vertical_find_edit.addItems(self.search_history.items)
        self.vertical_find_edit.setCurrentText("")
        self.vertical_find_edit.lineEdit().setPlaceholderText(
            "スレ内検索（Enter=次、Shift+Enter=前）")
        self.vertical_find_edit.lineEdit().returnPressed.connect(
            lambda: self._find_from_vertical(True))
        self.vertical_find_edit.editTextChanged.connect(
            self._on_vertical_find_changed)
        self.vertical_find_edit.lineEdit().installEventFilter(self)
        search_layout.addWidget(self.vertical_find_edit)
        find_nav_row = QHBoxLayout()
        find_nav_row.setContentsMargins(0, 0, 0, 0)
        find_nav_row.setSpacing(3)
        self.vertical_find_prev_button = QPushButton(
            "前へ", self.vertical_search_panel)
        self.vertical_find_prev_button.setToolTip(
            "スレ内検索の前の一致へ")
        self.vertical_find_prev_button.clicked.connect(
            lambda _checked=False: self._find_from_vertical(False))
        self.vertical_find_next_button = QPushButton(
            "次へ", self.vertical_search_panel)
        self.vertical_find_next_button.setToolTip(
            "スレ内検索の次の一致へ")
        self.vertical_find_next_button.clicked.connect(
            lambda _checked=False: self._find_from_vertical(True))
        find_nav_row.addWidget(self.vertical_find_prev_button, 1)
        find_nav_row.addWidget(self.vertical_find_next_button, 1)
        search_layout.addLayout(find_nav_row)
        find_extract_row = QHBoxLayout()
        find_extract_row.setContentsMargins(0, 0, 0, 0)
        find_extract_row.setSpacing(3)
        self.vertical_find_extract_button = QPushButton(
            "抽出", self.vertical_search_panel)
        self.vertical_find_extract_button.setCheckable(True)
        self.vertical_find_extract_button.setToolTip(
            "一致したレスだけを抽出表示（もう一度押すと解除）")
        self.vertical_find_extract_button.toggled.connect(
            lambda on: self._on_find_extract_toggled(
                "extract", on))
        self.vertical_find_extract_tree_button = QPushButton(
            "抽出＋ツリー", self.vertical_search_panel)
        self.vertical_find_extract_tree_button.setCheckable(True)
        self.vertical_find_extract_tree_button.setToolTip(
            "一致レスと返信関係（祖先・子孫）をツリーで抽出表示")
        self.vertical_find_extract_tree_button.toggled.connect(
            lambda on: self._on_find_extract_toggled(
                "extract_tree", on))
        find_extract_row.addWidget(
            self.vertical_find_extract_button, 1)
        find_extract_row.addWidget(
            self.vertical_find_extract_tree_button, 1)
        search_layout.addLayout(find_extract_row)
        # 検索オプションも横バーと同じ共有設定で出す
        # （build_find_option_widgets が同期対象へ登録する）
        _vertical_find_opts = self.build_find_option_widgets(
            self.vertical_search_panel)
        for _key in ("mode", "multi", "incremental", "width"):
            search_layout.addWidget(_vertical_find_opts[_key])
        layout.addWidget(self.vertical_search_panel)
        layout.addStretch(1)

        # 初期の開閉は設定どおり。接続前にチェックを当てるので
        # 起動時に保存が走ることはない
        address_open, search_open = self._vertical_panel_state()
        self.vertical_address_toggle.setChecked(address_open)
        self.vertical_search_toggle.setChecked(search_open)
        self.vertical_address_panel.setVisible(address_open)
        self.vertical_search_panel.setVisible(search_open)
        self.vertical_address_toggle.toggled.connect(
            lambda checked: self.set_vertical_panel_open(
                "address", checked))
        self.vertical_search_toggle.toggled.connect(
            lambda checked: self.set_vertical_panel_open(
                "search", checked))

        scroll = QScrollArea(dock)
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        dock.setWidget(scroll)
        self._vertical_width_applied = False
        self._sync_vertical_bars_width(resize=False)

        side = self._vertical_bars_side()
        self.addDockWidget(
            Qt.DockWidgetArea.LeftDockWidgetArea
            if side == "left"
            else Qt.DockWidgetArea.RightDockWidgetArea, dock)
        # dockLocationChanged / visibilityChanged は
        # QDockWidget の実在シグナル
        dock.dockLocationChanged.connect(
            self._on_vertical_bars_moved)
        # 分離・結合（タイトルバーのダブルクリック等）では
        # dockLocationChanged が飛ばないことがあるため、
        # 最小幅の解除・再適用と左右の取り込みをこちらでも受ける
        dock.topLevelChanged.connect(
            self._on_vertical_bars_moved)
        dock.visibilityChanged.connect(
            self._on_vertical_bars_visibility)
        dock.on_user_close = self._on_vertical_bars_closed
        # 表示は apply_vertical_bars が config を正として決める。
        # 構築直後に見えていると、起動復元の途中で分離ドック
        # としてウィンドウ外へ一瞬出て消えることがある
        dock.hide()
        self._sync_vertical_fields_from_horizontal()
        self._connect_vertical_field_sync()
        self._connect_horizontal_bar_visibility()
        self.apply_vertical_icon_size()

    def detach_vertical_bars_for_restore(self) -> None:
        """window_state.txt 復元から縦バーだけ外す。

        縦バーの表示・左右・開閉は config が正で、復元側の
        古い状態（小さい窓で保存した分離・タブ化・非表示）に
        従わせない。復元に含めると、分離ドックとして
        ウィンドウ外へ一瞬表示されて消えることがあるため、
        復元前にメイン窓から外し、apply_vertical_bars で
        設定の側へ結合し直す。
        """
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None:
            return
        self._applying_vertical_bars = True
        try:
            dock.hide()
            dock.setFloating(False)
            self.removeDockWidget(dock)
            dock.hide()
        finally:
            self._applying_vertical_bars = False

    def _vertical_bars_side(self) -> str:
        from .windowlayout import sanitize_vertical_side
        return sanitize_vertical_side(
            getattr(self.settings, "vertical_bars_side", "left"))

    def _vertical_bars_enabled(self) -> bool:
        return getattr(
            self.settings, "vertical_bars_enabled", False) is True

    def _hide_horizontal_bars(self) -> bool:
        return getattr(
            self.settings, "vertical_hide_horizontal", True) \
            is not False

    # --- アドレス／検索欄の開閉と幅 ---
    def _vertical_panel_state(self):
        from .windowlayout import vertical_panel_state
        return vertical_panel_state(
            getattr(self.settings, "vertical_address_open", False),
            getattr(self.settings, "vertical_search_open", False))

    def _vertical_panel_widgets(self, panel: str):
        if panel == "address":
            return (getattr(self, "vertical_address_toggle", None),
                    getattr(self, "vertical_address_panel", None),
                    "vertical_address_open", "アドレス")
        return (getattr(self, "vertical_search_toggle", None),
                getattr(self, "vertical_search_panel", None),
                "vertical_search_open", "検索")

    def _sync_vertical_toggle_labels(self) -> None:
        # 閉じていても入力が残っている欄は ● で分かるようにする
        # （絞り込みが効いたまま理由が見えなくなるのを防ぐ）
        address_text = ""
        url = getattr(self, "vertical_url_edit", None)
        if url is not None:
            address_text = url.text().strip()
        search_text = ""
        for name in ("vertical_search_edit",
                     "vertical_list_search",
                     "vertical_find_edit"):
            combo = getattr(self, name, None)
            if combo is not None and combo.currentText().strip():
                search_text = combo.currentText().strip()
                break
        for panel, text in (("address", address_text),
                            ("search", search_text)):
            toggle, _panel_widget, _attr, label = \
                self._vertical_panel_widgets(panel)
            if toggle is None:
                continue
            opened = toggle.isChecked()
            toggle.setText(
                f"{'▾' if opened else '▸'} {label}"
                + (" ●" if text and not opened else ""))

    def _sync_vertical_bars_width(self, resize: bool = True) -> None:
        """開閉状態に応じた最小幅を当て、必要なら幅も寄せる。

        resize=False は最小／最大幅の更新だけ（手で広げた幅を
        無関係な設定保存で戻さないため）。開閉・起動・初期化
        のときだけ標準幅へ寄せる。
        """
        from .menuui import sanitize_toolbar_icon_size
        from .windowlayout import vertical_bars_width
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None:
            return
        icon_size = sanitize_toolbar_icon_size(
            getattr(self.settings, "toolbar_icon_size", 24))
        width = vertical_bars_width(
            *self._vertical_panel_state(), icon_size)
        content = getattr(self, "vertical_bars_content", None)
        if content is not None:
            # ドック枠と縦スクロールバー分を引いても切れない幅
            content.setMinimumWidth(max(0, width - 16))
        dock.setMinimumWidth(width)
        dock.setMaximumWidth(max(320, width))
        self._sync_vertical_main_minimum_width(width)
        self._sync_vertical_toggle_labels()
        if not resize or dock.isHidden():
            if dock.isHidden():
                # 隠れている間にアイコンサイズや開閉が変わったら、
                # 前に当てた標準幅は古い。次に出すとき
                # apply_vertical_bars が標準幅へ寄せ直す
                # （隠れていない resize=False では手で広げた
                # 幅を保つため印を落とさない）
                self._vertical_width_applied = False
            return
        self._vertical_width_applied = True

        def _apply_width() -> None:
            # 遅延実行の間に開閉が変わっていたら古い幅を当てない
            if vertical_bars_width(
                    *self._vertical_panel_state(),
                    icon_size) != width:
                return
            if dock.isHidden():
                return
            if dock.isFloating():
                dock.resize(width, dock.height())
            else:
                self.resizeDocks(
                    [dock], [width], Qt.Orientation.Horizontal)

        _apply_width()
        # 起動直後などレイアウト確定前は resizeDocks が
        # 効かないことがあるため、イベントループへ回して再適用
        QTimer.singleShot(0, _apply_width)

    def _sync_vertical_main_minimum_width(
            self, width: int | None = None) -> None:
        """小さい窓で縦バーが潰れないようメイン窓の最小幅を保つ。

        自分が当てた最小幅だけを覚え、オフ／分離中はその分
        だけ戻す（他の理由で付いた最小幅を消さない）。
        """
        from .windowlayout import (
            CENTRAL_MIN_WIDTH, vertical_main_minimum_transition)
        dock = getattr(self, "vertical_bars_dock", None)
        if width is None:
            from .menuui import sanitize_toolbar_icon_size
            from .windowlayout import vertical_bars_width
            width = vertical_bars_width(
                *self._vertical_panel_state(),
                sanitize_toolbar_icon_size(
                    getattr(self.settings,
                            "toolbar_icon_size", 24)))
        required = 0
        if self._vertical_bars_enabled() and dock is not None \
                and not dock.isFloating():
            required = width + CENTRAL_MIN_WIDTH + 24
        applied = getattr(
            self, "_vertical_main_min_width", 0) or 0
        # 欄を閉じて要求が小さくなったときも、自分が当てた
        # 最小幅だけを下げる（広いまま残ると窓を細くできない）
        new_minimum, new_applied = \
            vertical_main_minimum_transition(
                self.minimumWidth(), applied, required)
        if new_minimum != self.minimumWidth():
            self.setMinimumWidth(new_minimum)
        self._vertical_main_min_width = new_applied

    def set_vertical_panel_open(self, panel: str, open_: bool,
                                save: bool = True,
                                resize: bool = True) -> bool:
        """アドレス／検索欄を開閉し、設定と幅へ反映する。

        保存した／保存不要なら True。保存失敗時は理由を
        表示済みなので、呼び出し側は成功メッセージで
        上書きしないこと。
        """
        from .windowlayout import VERTICAL_PANELS, vertical_panel_state
        if panel not in VERTICAL_PANELS:
            return True
        toggle, panel_widget, attr, _label = \
            self._vertical_panel_widgets(panel)
        state = vertical_panel_state(
            *self._vertical_panel_state(), panel, open_)
        setattr(self.settings, "vertical_address_open", state[0])
        setattr(self.settings, "vertical_search_open", state[1])
        opened = getattr(self.settings, attr) is True
        if toggle is not None and toggle.isChecked() != opened:
            toggle.blockSignals(True)
            try:
                toggle.setChecked(opened)
            finally:
                toggle.blockSignals(False)
        if panel_widget is not None:
            if not opened:
                # 隠れる欄にフォーカスが残るとキー操作の
                # 行き先が無くなるため、開閉ボタンへ移す
                focus = QApplication.focusWidget()
                if focus is not None and (
                        focus is panel_widget
                        or panel_widget.isAncestorOf(focus)) \
                        and toggle is not None:
                    toggle.setFocus()
            panel_widget.setVisible(opened)
        self._sync_vertical_bars_width(resize=resize)
        if save:
            return self._save_vertical_bars_settings()
        return True

    def _sync_vertical_panels_from_settings(
            self, resize: bool = False) -> bool:
        """設定の開閉状態を表示へ当て直す。変わったら True。"""
        changed = False
        for panel, opened in zip(
                ("address", "search"),
                self._vertical_panel_state()):
            _toggle, panel_widget, _attr, _label = \
                self._vertical_panel_widgets(panel)
            # isVisible はドック自体が隠れていると常に False に
            # なるため、欄自体の表示フラグ（isHidden）で比べる
            if panel_widget is not None and \
                    (not panel_widget.isHidden()) != opened:
                changed = True
            self.set_vertical_panel_open(
                panel, opened, save=False, resize=False)
        if resize or changed:
            self._sync_vertical_bars_width(resize=True)
        return changed

    def ensure_vertical_panel_open(self, panel: str) -> None:
        """検索フォーカス等から、閉じた欄を開いて使えるようにする。

        縦バーが板一覧等とタブ化して裏へ回っているときは、
        欄を開くだけではフォーカス先が見えないため前面へ出す
        （横バーを出し直すフォールバックにしない）。縦バー
        自体がオフのときは勝手に出さない。
        """
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is not None and self._vertical_bars_enabled() \
                and not dock.isVisible():
            dock.show()
            dock.raise_()
        address_open, search_open = self._vertical_panel_state()
        opened = address_open if panel == "address" else search_open
        if not opened:
            self.set_vertical_panel_open(panel, True)

    def reset_vertical_bars(self) -> None:
        """配置初期化用。縦バーを隠し、開閉・幅も既定へ戻す。"""
        self.settings.vertical_bars_enabled = False
        self.settings.vertical_address_open = False
        self.settings.vertical_search_open = False
        self._sync_vertical_panels_from_settings(resize=False)
        self._sync_vertical_main_minimum_width()
        self._vertical_width_applied = False
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is not None:
            # 結合し直す移動で、初期化した左右（左）を
            # 結合先の側で上書きしないよう先に印を立てる
            self._applying_vertical_bars = True
            try:
                dock.setFloating(False)
                dock.hide()
                # 結合し直す移動でも、初期化した左右（左）を
                # 結合先の側で上書きしない（addDockWidget の
                # dockLocationChanged まで適用中として扱う）
                self.addDockWidget(
                    Qt.DockWidgetArea.LeftDockWidgetArea, dock)
                dock.hide()
            finally:
                self._applying_vertical_bars = False
            self._sync_vertical_bars_width(resize=False)
        self._sync_vertical_bars_action()

    # --- 同期 ---
    def _connect_vertical_field_sync(self) -> None:
        self._vertical_syncing = False
        url = getattr(self, "url_edit", None)
        if url is not None:
            url.textChanged.connect(
                lambda text: self._mirror_vertical_text(
                    self.vertical_url_edit, text))
        search = getattr(self, "search_edit", None)
        if search is not None:
            search.editTextChanged.connect(
                lambda text: self._mirror_vertical_text(
                    self.vertical_search_edit, text))
        list_search = getattr(self, "list_search", None)
        if list_search is not None:
            list_search.editTextChanged.connect(
                lambda text: self._mirror_vertical_text(
                    self.vertical_list_search, text))
        if url is not None:
            self.vertical_url_edit.textChanged.connect(
                lambda text: self._mirror_vertical_text(url, text))
        if search is not None:
            self.vertical_search_edit.editTextChanged.connect(
                lambda text: self._mirror_vertical_text(
                    search, text))
        find = getattr(self, "find_edit", None)
        if find is not None:
            find.editTextChanged.connect(
                lambda text: self._mirror_vertical_text(
                    self.vertical_find_edit, text))

    def _mirror_vertical_text(self, combo_or_edit, text) -> None:
        if getattr(self, "_vertical_syncing", False):
            return
        current = (combo_or_edit.currentText()
                   if hasattr(combo_or_edit, "currentText")
                   else combo_or_edit.text())
        if current == text:
            return
        self._vertical_syncing = True
        try:
            if hasattr(combo_or_edit, "setCurrentText"):
                combo_or_edit.setCurrentText(text)
            else:
                combo_or_edit.setText(text)
        finally:
            self._vertical_syncing = False
        self._sync_vertical_toggle_labels()

    def _sync_vertical_fields_from_horizontal(self) -> None:
        url = getattr(self, "url_edit", None)
        if url is not None:
            self._mirror_vertical_text(
                self.vertical_url_edit, url.text())
        search = getattr(self, "search_edit", None)
        if search is not None:
            self._mirror_vertical_text(
                self.vertical_search_edit, search.currentText())
        list_search = getattr(self, "list_search", None)
        if list_search is not None:
            self._mirror_vertical_text(
                self.vertical_list_search,
                list_search.currentText())
        find = getattr(self, "find_edit", None)
        if find is not None:
            self._mirror_vertical_text(
                self.vertical_find_edit, find.currentText())

    def _open_vertical_menu(self, menu, button) -> None:
        # 履歴メニューは開く直前に最新化する（横側と同じ内容）
        if menu is getattr(self, "history_menu", None):
            self._refresh_history_menu()
        side = self._vertical_bars_side()
        dock = getattr(self, "vertical_bars_dock", None)
        floating = dock is not None and dock.isFloating()
        if side == "right" and not floating:
            pos = button.mapToGlobal(button.rect().topLeft())
            # メニューの右端がボタン左端に来るよう後で寄せる
            menu.popup(pos)
            menu.move(pos.x() - menu.sizeHint().width(), pos.y())
        else:
            menu.popup(button.mapToGlobal(
                button.rect().topRight()))

    def _open_vertical_address(self) -> None:
        text = self.vertical_url_edit.text()
        self._vertical_syncing = True
        try:
            self.url_edit.setText(text)
        finally:
            self._vertical_syncing = False
        self.open_board_url()
        # 開いた結果（正規化されたURL）を縦欄へ戻す
        self._mirror_vertical_text(
            self.vertical_url_edit, self.url_edit.text())

    def _do_vertical_search(self) -> None:
        text = self.vertical_search_edit.currentText()
        self._vertical_syncing = True
        try:
            self.search_edit.setCurrentText(text)
        finally:
            self._vertical_syncing = False
        self.do_search()

    def _on_vertical_list_search_changed(self, text: str) -> None:
        if getattr(self, "_vertical_syncing", False):
            return
        list_search = getattr(self, "list_search", None)
        if list_search is None:
            return
        # 横側へ写すと editTextChanged 経由で絞り込みが走る。
        # 戻りの鏡写しは _vertical_syncing で止める
        self._vertical_syncing = True
        try:
            list_search.setCurrentText(text)
        finally:
            self._vertical_syncing = False
        self._sync_vertical_toggle_labels()

    def _on_vertical_list_search_committed(self) -> None:
        self._on_vertical_list_search_changed(
            self.vertical_list_search.currentText())
        self._on_list_search_committed()

    def _on_vertical_find_changed(self, text: str) -> None:
        if getattr(self, "_vertical_syncing", False):
            return
        find = getattr(self, "find_edit", None)
        if find is None:
            return
        # 横側へ写すと editTextChanged 経由でインクリメンタル
        # 検索・ハイライトが走る。戻りの鏡写しは
        # _vertical_syncing で止める（検索は1回だけ）
        self._mirror_vertical_text(find, text)
        self._sync_vertical_toggle_labels()

    def _find_from_vertical(self, forward: bool) -> None:
        # 横バーが隠れていても縦欄の語で次／前へ移動する
        # （find_in_thread の既定はバー非表示時に過去ログ
        # 検索欄の語を使うため、明示的に渡す）
        self._on_vertical_find_changed(
            self.vertical_find_edit.currentText())
        query = self.vertical_find_edit.currentText().strip()
        if not query and getattr(
                self, "_find_query_cleared", False):
            # 検索後に欄を空にした分は実行済みの語で次／前へ
            query = self._find_box_query()
        self.find_in_thread(forward, query=query)

    def _vertical_find_available(self) -> bool:
        """横を隠して縦バーでスレ内検索する状態か。

        タブ化して裏へ回っていても縦側を使う（前面化は
        ensure_vertical_panel_open が行う）。見えていること
        を条件にすると、Ctrl+F が横の検索バーを出し直して
        「横を隠す」設定と食い違う。
        """
        dock = getattr(self, "vertical_bars_dock", None)
        return (dock is not None
                and self._vertical_bars_enabled()
                and self._hide_horizontal_bars()
                and getattr(self, "vertical_find_edit", None)
                is not None)

    def _sync_vertical_scroll_button(self, name: str) -> None:
        """⇧／⇩ ボタンの文字・有効状態を共有アクションへ合わせる。"""
        from .windowlayout import VERTICAL_SCROLL_ACTIONS
        button = getattr(
            self, "vertical_scroll_buttons", {}).get(name)
        action = getattr(self, "actions", {}).get(name)
        if button is None or action is None:
            return
        for action_name, glyph, label in VERTICAL_SCROLL_ACTIONS:
            if action_name == name:
                button.setText(glyph)
                button.setToolTip(label)
                break
        button.setEnabled(action.isEnabled())
        button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextOnly)

    def apply_vertical_icon_size(self) -> None:
        from PySide6.QtCore import QSize
        from .menuui import sanitize_toolbar_icon_size
        size = sanitize_toolbar_icon_size(
            getattr(self.settings, "toolbar_icon_size", 24))
        icons = getattr(
            self.settings, "menu_icons_enabled", True) is not False
        scroll_buttons = set(
            getattr(self, "vertical_scroll_buttons", {}).values())
        for button in getattr(self, "vertical_icon_buttons", []):
            button.setIconSize(QSize(size, size))
            if button in scroll_buttons:
                # ⇧／⇩ はアイコン表示設定によらず文字で出す。
                # 大きさはアイコンサイズ設定に追随させる
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonTextOnly)
                button.setStyleSheet(
                    f"font-size: {max(14, size)}px; "
                    "font-weight: bold; padding: 0;")
            else:
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonIconOnly
                    if icons
                    else Qt.ToolButtonStyle.ToolButtonTextOnly)
            # アイコン列の幅はアイコン＋余白だけに固定する。
            # 文字表示でも列が太くならず、全文はツールチップで読める
            button.setFixedSize(size + 10, size + 8)
        for name in getattr(self, "vertical_scroll_buttons", {}):
            self._sync_vertical_scroll_button(name)
        if getattr(self, "vertical_bars_content", None) is not None:
            # アイコン大で列が切れないよう最小幅だけ追随させる
            # （手で広げた幅そのものは戻さない）
            self._sync_vertical_bars_width(resize=False)

    # --- 表示・配置 ---
    def createPopupMenu(self):
        """ツールバー／ドック右クリックの既定メニュー。

        Qt 既定では全ドックの表示トグルが並ぶが、縦バーを
        そこで隠すと設定オン・横バー非表示・チェック済みの
        まま操作手段だけ消え、逆にオフのまま出すことも
        できてしまう。縦バーの表示は表示メニュー／×閉じ
        （設定と同期する経路）だけに絞る。横バーも同じで、
        「縦使用中は横を隠す」設定中はここから横バーだけ
        出せてしまうと設定と食い違い、無関係な設定保存で
        また隠れる。横を出す経路は Alt+M 等（設定も追随
        する経路）だけに絞る。併用・縦オフのときは個別の
        表示切替として残し、個別希望として config へ保つ。
        """
        menu = super().createPopupMenu()
        if menu is None:
            return menu
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is not None:
            menu.removeAction(dock.toggleViewAction())
        from .windowlayout import vertical_visibility_plan
        if vertical_visibility_plan(
                self._vertical_bars_enabled(),
                self._hide_horizontal_bars()) == (True, False):
            for bar in self._horizontal_bars():
                menu.removeAction(bar.toggleViewAction())
        return menu

    def _horizontal_bar_items(self) -> list:
        return [(name, bar) for name, bar in (
            ("menubar", getattr(self, "menubar_toolbar", None)),
            ("toolbar", getattr(self, "main_toolbar", None)),
            ("address", getattr(self, "address_toolbar", None)),
            ("list_search",
             getattr(self, "list_search_bar", None)))
            if bar is not None]

    def _horizontal_bars(self) -> list:
        return [bar for _name, bar in self._horizontal_bar_items()]

    def _horizontal_bars_desired(self) -> dict:
        from .windowlayout import horizontal_bars_visible_state
        return horizontal_bars_visible_state(getattr(
            self.settings, "horizontal_bars_visible", None))

    def _horizontal_bars_suppressed(self) -> bool:
        from .windowlayout import vertical_visibility_plan
        return vertical_visibility_plan(
            self._vertical_bars_enabled(),
            self._hide_horizontal_bars()) == (True, False)

    def _apply_horizontal_bars_visibility(self) -> None:
        """個別希望へ縦バーの一括非表示を重ねて当てる。

        設定保存・再適用・縦バーのオン／オフで、個別に隠した
        ツールバー／アドレスバーまで全部表示へ戻さない。
        """
        from .windowlayout import \
            horizontal_bars_effective_state
        effective = horizontal_bars_effective_state(
            getattr(self.settings, "horizontal_bars_visible", None),
            self._vertical_bars_enabled(),
            self._hide_horizontal_bars())
        self._applying_horizontal_bars = True
        try:
            for name, bar in self._horizontal_bar_items():
                bar.setVisible(effective[name])
        finally:
            self._applying_horizontal_bars = False

    def _capture_legacy_horizontal_bars(self) -> None:
        """旧configでは復元済み window_state から個別希望を取る。

        縦バーで一括非表示中は全バーが隠れて見えるため、
        その状態を個別希望として取り込まない。未指定のまま
        残し、併用／縦オフへ戻したときに全表示から始める。
        """
        if getattr(self.settings,
                   "horizontal_bars_visible", None) is not None:
            return
        if self._horizontal_bars_suppressed():
            return
        desired = self._horizontal_bars_desired()
        for name, bar in self._horizontal_bar_items():
            # 親ペインが隠れていても、バー自体の明示状態を見る
            desired[name] = not bar.isHidden()
        self.settings.horizontal_bars_visible = desired

    def _set_horizontal_bar_visible(self, name: str,
                                    visible: bool,
                                    save: bool = True) -> bool:
        """横バー1件の個別希望を更新して表示へ当てる。"""
        from .windowlayout import HORIZONTAL_BARS
        if name not in HORIZONTAL_BARS:
            return False
        desired = self._horizontal_bars_desired()
        desired[name] = visible is True
        self.settings.horizontal_bars_visible = desired
        self._apply_horizontal_bars_visibility()
        if save:
            return self._save_vertical_bars_settings()
        return True

    def _connect_horizontal_bar_visibility(self) -> None:
        """右クリック表示トグル・分離バーの×等を取り込む。

        QToolBar.visibilityChanged は実在シグナル。起動復元や
        縦バーの一括非表示など、こちらで当てている間の変化は
        個別希望へ書き戻さない。
        """
        if getattr(self, "_horizontal_visibility_connected",
                   False):
            return
        self._horizontal_visibility_connected = True
        for name, bar in self._horizontal_bar_items():
            bar.visibilityChanged.connect(
                lambda _visible, n=name, b=bar:
                self._on_horizontal_bar_visibility(n, b))

    def _on_horizontal_bar_visibility(self, name: str,
                                      bar) -> None:
        if getattr(self, "_applying_horizontal_bars", False) \
                or getattr(self, "_applying_vertical_bars", False) \
                or not getattr(self, "_vertical_bars_applied",
                               False) \
                or getattr(self, "_app_closing", False) \
                or self._horizontal_bars_suppressed():
            return
        desired = self._horizontal_bars_desired()
        visible = not bar.isHidden()
        if desired.get(name) is visible and getattr(
                self.settings, "horizontal_bars_visible",
                None) is not None:
            return
        desired[name] = visible
        self.settings.horizontal_bars_visible = desired
        self._save_vertical_bars_settings()

    def apply_vertical_bars(self, startup: bool = False,
                            previous: dict | None = None,
                            _from_rescue: bool = False) -> None:
        """設定どおり縦バーを出し、横バーを隠す／戻す。

        起動時は window_state.txt の復元後に呼ぶ。config を正と
        し、復元側の古い表示状態で縦バーを消したり横バーを
        出したりしない。起動時に分離・タブ化していた縦バーは
        設定の側へ結合し直す（ウィンドウ外へ一瞬出て消える／
        板一覧の裏へ回るのを防ぐ）。起動後の分離は、設定変更で
        左右を選んだときだけ結合し直す。
        """
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None:
            return
        enabled = self._vertical_bars_enabled()
        if startup:
            self._capture_legacy_horizontal_bars()
        self._applying_vertical_bars = True
        try:
            if enabled:
                side = self._vertical_bars_side()
                area = (Qt.DockWidgetArea.LeftDockWidgetArea
                        if side == "left"
                        else Qt.DockWidgetArea.RightDockWidgetArea)
                side_changed = previous is None or \
                    previous.get("side") != side or \
                    previous.get("enabled") is not True
                from .windowlayout import \
                    vertical_dock_rescue_plan
                tabified = bool(
                    self.tabifiedDockWidgets(dock)) \
                    if not dock.isFloating() else False
                plan = vertical_dock_rescue_plan(
                    True, dock.isFloating(), tabified,
                    dock.isVisible(), startup, side_changed)
                if plan == "redock" or (
                        not dock.isFloating()
                        and self.dockWidgetArea(dock) != area):
                    # 分離・タブ化・未配置・反対側のいずれでも、
                    # 一度外して設定の側へ横並びで結合し直す。
                    # 無関係な設定保存で意図的に分離した縦バーを
                    # 引き戻さない判定は rescue_plan 側にある
                    dock.hide()
                    dock.setFloating(False)
                    self.removeDockWidget(dock)
                    self.addDockWidget(
                        area, dock, Qt.Orientation.Horizontal)
                    self._vertical_width_applied = False
                dock.show()
                dock.raise_()
                # 併用でも個別に隠したバーは出さない。起動時も
                # config の個別希望を window_state より優先する
                self._apply_horizontal_bars_visibility()
                if self._hide_horizontal_bars():
                    # スレ内検索バーも縦側へ移るので隠す。
                    # ハイライト・抽出は消さない（縦欄と同期
                    # しているのでそのまま続けられる）
                    find_bar = getattr(self, "find_bar", None)
                    if find_bar is not None:
                        find_bar.hide()
                self._sync_vertical_fields_from_horizontal()
                # 開閉状態を設定へ寄せる。起動時（旧い太い幅の
                # 復元を含む）と、まだ標準幅を当てていないとき
                # だけ幅も寄せ、手で広げた幅は無関係な設定保存で
                # 戻さない
                self._sync_vertical_panels_from_settings(
                    resize=startup or not getattr(
                        self, "_vertical_width_applied", False))
            else:
                if self._sync_vertical_panels_from_settings(
                        resize=False):
                    self._vertical_width_applied = False
                dock.hide()
                self._sync_vertical_main_minimum_width()
                # 縦オフでも個別に隠した横バーは勝手に出さない
                self._apply_horizontal_bars_visibility()
        finally:
            self._applying_vertical_bars = False
        self._vertical_bars_applied = True
        self._sync_vertical_bars_action()
        if enabled and not _from_rescue:
            self._vertical_rescue_attempts = 0
        if enabled and getattr(
                self, "_vertical_rescue_attempts", 0) < 2:
            # 表示直後に別の復元・タイマーが縦バーを隠したり
            # 分離・タブ化へ戻したりしたら、イベントループで
            # 一度だけ出し直す（×で閉じた場合は設定オフに
            # なっているので復活しない）
            QTimer.singleShot(
                0, lambda: self._rescue_vertical_bars(startup))

    def _rescue_vertical_bars(self, startup: bool = False) -> None:
        """設定オンなのに見えていない縦バーを出し直す。

        起動直後の復元順序や小さい窓でのドック圧縮で、分離・
        タブ化・非表示へ戻された場合の最後の寄せ直し。終了中・
        設定オフ（×閉じ含む）では何もしない。
        """
        if getattr(self, "_app_closing", False) \
                or not self._vertical_bars_enabled():
            return
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None:
            return
        from .windowlayout import vertical_dock_rescue_plan
        tabified = bool(self.tabifiedDockWidgets(dock)) \
            if not dock.isFloating() else False
        plan = vertical_dock_rescue_plan(
            True, dock.isFloating(), tabified,
            dock.isVisible(), startup)
        self._vertical_rescue_attempts = getattr(
            self, "_vertical_rescue_attempts", 0) + 1
        if plan == "redock":
            # 小さい窓で Qt がタブ化へ戻し続けても無限に
            # 結合し直さないよう、救済は2回まで
            self.apply_vertical_bars(
                startup=startup, _from_rescue=True)
        elif not dock.isVisible():
            # タブ化でも分離でもないのに隠れている場合だけ
            # その場で出し直す（意図的な分離はそのまま）
            dock.show()
            dock.raise_()
            self._sync_vertical_bars_width(resize=True)

    def _sync_vertical_bars_action(self) -> None:
        action = getattr(self, "vertical_bars_action", None)
        if action is not None:
            checked = self._vertical_bars_enabled()
            if action.isChecked() != checked:
                action.setChecked(checked)

    def toggle_vertical_bars_action(self) -> None:
        self.settings.vertical_bars_enabled = \
            not self._vertical_bars_enabled()
        self.apply_vertical_bars()
        if not self._save_vertical_bars_settings():
            # 保存失敗の理由を成功メッセージで上書きしない
            return
        self.statusBar().showMessage(
            "縦バーを表示しました（横バーは"
            + ("隠しています" if self._hide_horizontal_bars()
               else "そのままです") + "）"
            if self._vertical_bars_enabled()
            else "縦バーを隠しました"
                 "（横バーは個別の表示状態に戻しました）")

    def _save_vertical_bars_settings(self) -> bool:
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"バーの表示設定を保存できませんでした: {e}"
                "（再起動で戻ります）")
            return False
        return True

    def toggle_horizontal_bar(self, name: str) -> None:
        """Alt+M 等。縦バー使用中は横バーの表示設定を切り替える。

        縦＋横非表示のときに押したら横を出し、もう一度で
        隠す。設定（vertical_hide_horizontal）も追随させて
        再起動後に食い違わないようにする。
        """
        bars = {
            "menubar": getattr(self, "menubar_toolbar", None),
            "toolbar": getattr(self, "main_toolbar", None),
            "address": getattr(self, "address_toolbar", None),
        }
        bar = bars.get(name)
        if bar is None:
            return
        # Alt+A は縦使用中（横非表示）なら横バーを全部出し直さず、
        # 開閉式の縦アドレス欄を開閉する。縦バーがタブ化して
        # 裏へ回っていても前面へ出して縦欄を使う（横バーを
        # 出して「横を隠す」設定まで書き換えない）
        dock = getattr(self, "vertical_bars_dock", None)
        if name == "address" and self._vertical_bars_enabled() \
                and self._hide_horizontal_bars() \
                and not bar.isVisible() \
                and dock is not None:
            if not dock.isVisible():
                dock.show()
                dock.raise_()
            opened = not self._vertical_panel_state()[0]
            saved = self.set_vertical_panel_open("address", opened)
            if opened:
                self.vertical_url_edit.setFocus()
                self.vertical_url_edit.selectAll()
            if not saved:
                return
            self.statusBar().showMessage(
                "縦アドレスバーを"
                + ("開きました" if opened else "閉じました"))
            return
        if self._horizontal_bars_suppressed():
            # 対象バーは必ず出し、他のバーは個別希望のまま
            # （Alt+Mで隠していたツールバーまで戻さない）
            self.settings.vertical_hide_horizontal = False
            if not self._set_horizontal_bar_visible(
                    name, True, save=False):
                return
            if not self._save_vertical_bars_settings():
                return
            labels = {
                "menubar": "メニューバー",
                "toolbar": "ツールバー",
                "address": "アドレスバー",
            }
            self.statusBar().showMessage(
                f"{labels.get(name, '横バー')}を表示しました"
                "（縦バーと併用。設定で戻せます）")
            return
        visible = not self._horizontal_bars_desired().get(
            name, True)
        self._set_horizontal_bar_visible(name, visible)

    def capture_vertical_bars(self) -> bool:
        """ドラッグで移した左右を設定へ取り込む（分離中は据置）。

        左右が変わったら True（呼び出し側で保存する）。
        """
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None or dock.isFloating():
            return False
        area = self.dockWidgetArea(dock)
        if area == Qt.DockWidgetArea.LeftDockWidgetArea:
            side = "left"
        elif area == Qt.DockWidgetArea.RightDockWidgetArea:
            side = "right"
        else:
            return False
        if getattr(self.settings, "vertical_bars_side",
                   None) == side:
            return False
        self.settings.vertical_bars_side = side
        return True

    def _on_vertical_bars_moved(self, _area) -> None:
        if getattr(self, "_applying_vertical_bars", False):
            return
        # 起動時の window_state 復元で古い左右へ移っても、
        # config の左右を上書きしない（復元後に config を
        # 正として当て直す）。適用後のドラッグだけ取り込む
        if not getattr(self, "_vertical_bars_applied", False):
            return
        if getattr(self, "_app_closing", False):
            return
        # 分離したらメイン窓の最小幅要求を外し、結合したら
        # 戻す（小さい窓で縦バーだけ潰れないように）
        self._sync_vertical_main_minimum_width()
        # ドラッグで移した左右はその場で保存する。終了時の
        # 取り込みだけだと、異常終了で移す前の側へ戻る
        if self.capture_vertical_bars():
            self._save_vertical_bars_settings()

    def _on_vertical_bars_visibility(self, visible: bool) -> None:
        # タブ化して裏へ回っていた縦バーが表に出たとき、
        # まだ標準幅を当てていなければここで寄せる。
        # 既に当てた後のタブ切替では手で広げた幅を戻さない
        if not visible or not self._vertical_bars_enabled():
            return
        if getattr(self, "_vertical_width_applied", False):
            return
        self._sync_vertical_bars_width(resize=True)

    def _on_vertical_bars_closed(self) -> None:
        # ドックの×で閉じたら縦バー自体をオフとして扱う。
        # 閉じたのに設定だけオンで、横バーも隠れたまま
        # 操作手段が無くなる状態を作らない
        from .windowlayout import vertical_close_is_user_close
        app = QApplication.instance()
        closing_down = bool(
            app is not None and app.closingDown())
        if not vertical_close_is_user_close(
                self._vertical_bars_enabled(),
                getattr(self, "_applying_vertical_bars", False),
                getattr(self, "_vertical_bars_applied", False),
                getattr(self, "_app_closing", False)
                or closing_down):
            # ソフト終了時はドックにも closeEvent が届く。
            # それを×閉じと誤判定して表示オンをオフで保存
            # し直すと、次回起動で縦バーが消えてしまう
            return
        self.settings.vertical_bars_enabled = False
        # 横バーは全部ではなく個別希望の状態へ戻す
        self._apply_horizontal_bars_visibility()
        # メニュー／設定でオフにしたときと同じく、メイン窓の
        # 最小幅要求も外す（×経路だけ広いまま残さない）
        self._sync_vertical_main_minimum_width()
        self._sync_vertical_bars_action()
        if not self._save_vertical_bars_settings():
            return
        self.statusBar().showMessage(
            "縦バーを閉じました"
            "（横バーは個別の表示状態に戻しました）")
