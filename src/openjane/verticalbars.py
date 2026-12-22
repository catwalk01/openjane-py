"""縦メニュー・縦アイコン・縦アドレス／検索バー。

既存の横バーを左右へ移して回す方式は QMenuBar 等が縦に
ならないため使わない。左右専用のドックを新しく作り、同じ
QMenu / QAction を共有する縦専用ボタンと、横側と同期する
アドレス／検索欄を縦に並べる。縦を使う間は横バーを隠せる。
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDockWidget, QGridLayout,
                               QLabel, QLineEdit, QPushButton,
                               QScrollArea, QToolButton, QVBoxLayout,
                               QWidget)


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
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        def section(title: str) -> None:
            label = QLabel(title, content)
            label.setStyleSheet("font-weight: bold;")
            layout.addWidget(label)

        # 縦メニュー: 横メニューバーと同じ QMenu を開くボタン列。
        # メニューの中身・チェック状態・MenuConfig は共有される
        section("メニュー")
        self.vertical_menu_buttons = []
        for menu in getattr(self, "_vertical_menus", []):
            button = QPushButton(
                _clean_menu_label(menu.title()), content)
            button.setToolTip(
                f"{_clean_menu_label(menu.title())}メニューを開く")
            button.clicked.connect(
                lambda _checked=False, m=menu, b=button:
                self._open_vertical_menu(m, b))
            layout.addWidget(button)
            self.vertical_menu_buttons.append(button)

        # 縦アイコン: 横ツールバーと同じ QAction のボタン列。
        # mtoolbar.txt の構成もそのまま共有する
        section("アイコン")
        icon_grid = QGridLayout()
        icon_grid.setContentsMargins(0, 0, 0, 0)
        icon_grid.setSpacing(2)
        self.vertical_icon_buttons = []
        names = getattr(self, "toolbar_action_names", [])
        for index, name in enumerate(names):
            action = self.actions.get(name)
            if action is None:
                continue
            button = QToolButton(content)
            button.setDefaultAction(action)
            icon_grid.addWidget(button, index // 4, index % 4)
            self.vertical_icon_buttons.append(button)
        layout.addLayout(icon_grid)

        # 縦アドレスバー: 横側 url_edit と同期する専用欄
        section("アドレス")
        self.vertical_url_edit = QLineEdit(content)
        self.vertical_url_edit.setPlaceholderText(
            "板／スレURL（Enterで開く）")
        self.vertical_url_edit.returnPressed.connect(
            self._open_vertical_address)
        layout.addWidget(self.vertical_url_edit)
        go = QPushButton("開く", content)
        go.setToolTip("縦アドレスバーのURLを開く（Enterでも可）")
        go.clicked.connect(self._open_vertical_address)
        layout.addWidget(go)

        # 縦検索バー: 過去ログ検索とスレ一覧絞り込み
        section("検索")
        self.vertical_search_edit = QComboBox(content)
        self.vertical_search_edit.setEditable(True)
        self.vertical_search_edit.addItems(self.search_history.items)
        self.vertical_search_edit.setCurrentText("")
        self.vertical_search_edit.lineEdit().setPlaceholderText(
            "過去ログ検索（Enter）")
        self.vertical_search_edit.lineEdit().returnPressed.connect(
            self._do_vertical_search)
        layout.addWidget(self.vertical_search_edit)
        self.vertical_list_search = QComboBox(content)
        self.vertical_list_search.setEditable(True)
        self.vertical_list_search.addItems(self.search_history.items)
        self.vertical_list_search.setCurrentText("")
        self.vertical_list_search.lineEdit().setPlaceholderText(
            "スレ一覧を検索（タイトル絞り込み）")
        self.vertical_list_search.editTextChanged.connect(
            self._on_vertical_list_search_changed)
        self.vertical_list_search.lineEdit().returnPressed.connect(
            self._on_vertical_list_search_committed)
        layout.addWidget(self.vertical_list_search)
        layout.addStretch(1)

        scroll = QScrollArea(dock)
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        dock.setWidget(scroll)
        content.setMinimumWidth(168)
        dock.setMinimumWidth(180)
        dock.setMaximumWidth(320)

        side = self._vertical_bars_side()
        self.addDockWidget(
            Qt.DockWidgetArea.LeftDockWidgetArea
            if side == "left"
            else Qt.DockWidgetArea.RightDockWidgetArea, dock)
        # dockLocationChanged / visibilityChanged は
        # QDockWidget の実在シグナル
        dock.dockLocationChanged.connect(
            self._on_vertical_bars_moved)
        dock.on_user_close = self._on_vertical_bars_closed
        self._sync_vertical_fields_from_horizontal()
        self._connect_vertical_field_sync()
        self.apply_vertical_icon_size()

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

    def _on_vertical_list_search_committed(self) -> None:
        self._on_vertical_list_search_changed(
            self.vertical_list_search.currentText())
        self._on_list_search_committed()

    def apply_vertical_icon_size(self) -> None:
        from PySide6.QtCore import QSize
        from .menuui import sanitize_toolbar_icon_size
        size = sanitize_toolbar_icon_size(
            getattr(self.settings, "toolbar_icon_size", 24))
        icons = getattr(
            self.settings, "menu_icons_enabled", True) is not False
        for button in getattr(self, "vertical_icon_buttons", []):
            button.setIconSize(QSize(size, size))
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly
                if icons
                else Qt.ToolButtonStyle.ToolButtonTextOnly)

    # --- 表示・配置 ---
    def _horizontal_bars(self) -> list:
        return [bar for bar in (
            getattr(self, "menubar_toolbar", None),
            getattr(self, "main_toolbar", None),
            getattr(self, "address_toolbar", None),
            getattr(self, "list_search_bar", None))
            if bar is not None]

    def apply_vertical_bars(self, startup: bool = False,
                            previous: dict | None = None) -> None:
        """設定どおり縦バーを出し、横バーを隠す／戻す。

        起動時は window_state.txt の復元後に呼ぶ。config を正と
        し、復元側の古い表示状態で縦バーを消したり横バーを
        出したりしない。分離中（浮動）の縦バーは設定変更で
        左右を選んだときだけ結合し直す。
        """
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None:
            return
        enabled = self._vertical_bars_enabled()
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
                if not dock.isFloating() \
                        and self.dockWidgetArea(dock) != area:
                    self.addDockWidget(area, dock)
                elif dock.isFloating() and not startup \
                        and side_changed:
                    # 左右を変えたときだけ結合し直す。無関係な
                    # 設定保存で浮かせた縦バーを引き戻さない
                    dock.setFloating(False)
                    self.addDockWidget(area, dock)
                dock.show()
                if self._hide_horizontal_bars():
                    for bar in self._horizontal_bars():
                        bar.hide()
                elif not startup:
                    for bar in self._horizontal_bars():
                        bar.show()
                self._sync_vertical_fields_from_horizontal()
            else:
                dock.hide()
                if not startup:
                    # 起動時は前回隠していた横バーを勝手に出さない
                    for bar in self._horizontal_bars():
                        bar.show()
        finally:
            self._applying_vertical_bars = False
        self._vertical_bars_applied = True
        self._sync_vertical_bars_action()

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
        self._save_vertical_bars_settings()
        self.statusBar().showMessage(
            "縦バーを表示しました（横バーは"
            + ("隠しています" if self._hide_horizontal_bars()
               else "そのままです") + "）"
            if self._vertical_bars_enabled()
            else "縦バーを隠し、横バーを戻しました")

    def _save_vertical_bars_settings(self) -> None:
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"縦バーの設定を保存できませんでした: {e}"
                "（再起動で戻ります）")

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
        if self._vertical_bars_enabled() \
                and self._hide_horizontal_bars() \
                and not bar.isVisible():
            self.settings.vertical_hide_horizontal = False
            for horizontal in self._horizontal_bars():
                horizontal.show()
            self._save_vertical_bars_settings()
            self.statusBar().showMessage(
                "横バーを表示しました"
                "（縦バーと併用。設定で戻せます）")
            return
        bar.setVisible(not bar.isVisible())

    def capture_vertical_bars(self) -> None:
        """ドラッグで移した左右を設定へ取り込む（分離中は据置）。"""
        dock = getattr(self, "vertical_bars_dock", None)
        if dock is None or dock.isFloating():
            return
        area = self.dockWidgetArea(dock)
        if area == Qt.DockWidgetArea.LeftDockWidgetArea:
            self.settings.vertical_bars_side = "left"
        elif area == Qt.DockWidgetArea.RightDockWidgetArea:
            self.settings.vertical_bars_side = "right"

    def _on_vertical_bars_moved(self, _area) -> None:
        if getattr(self, "_applying_vertical_bars", False):
            return
        self.capture_vertical_bars()

    def _on_vertical_bars_closed(self) -> None:
        # ドックの×で閉じたら縦バー自体をオフとして扱う。
        # 閉じたのに設定だけオンで、横バーも隠れたまま
        # 操作手段が無くなる状態を作らない
        if getattr(self, "_applying_vertical_bars", False):
            return
        if not self._vertical_bars_enabled():
            return
        if not getattr(self, "_vertical_bars_applied", False):
            return
        self.settings.vertical_bars_enabled = False
        for bar in self._horizontal_bars():
            bar.show()
        self._sync_vertical_bars_action()
        self._save_vertical_bars_settings()
        self.statusBar().showMessage(
            "縦バーを閉じ、横バーを戻しました")
