"""スレッドタイトル検索（外部サイト連携）の入口。

検索メニュー／キー／ジェスチャから開き、検索語とサイトを
選ぶと、結果を仮想板タブ（スレ一覧）として新規タブで開く。
一覧のスレをクリックすれば通常のスレタブとしてアプリ内で
開ける（URLは自前で扱える read.cgi 形式へ正規化済み）。
"""

from __future__ import annotations

from .model import Board
from .titlesearch import EDDI, FF5CH, PROVIDERS, board_name, search_url


class TitleSearchOpsMixin:
    def title_search_action(self, provider: str = "") -> None:
        """スレタイ検索ダイアログ。provider 指定でそのサイト固定。"""
        from PySide6.QtWidgets import (
            QComboBox, QDialog, QDialogButtonBox, QLabel,
            QLineEdit, QVBoxLayout,
        )
        from .dialogutil import make_dialog_resizable, resize_dialog_clamped
        dialog = QDialog(self)
        dialog.setWindowTitle("スレッドタイトル検索")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(
            "外部サイトでスレッドタイトルを検索し、結果を"
            "新しいタブ（スレ一覧）で開きます。"))
        combo = QComboBox(dialog)
        for key in (FF5CH, EDDI):
            combo.addItem(PROVIDERS[key], key)
        if provider in PROVIDERS:
            combo.setCurrentIndex(
                combo.findData(provider))
        layout.addWidget(combo)
        edit = QLineEdit(dialog)
        edit.setPlaceholderText("検索語（スペースでAND）")
        selection = ""
        current = getattr(self, "_current_selection_text", None)
        if current is not None:
            selection = (current() or "").strip().splitlines()
            selection = selection[0].strip() if selection else ""
        if selection:
            edit.setText(selection[:100])
        edit.selectAll()
        layout.addWidget(edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.button(
            QDialogButtonBox.StandardButton.Ok).setText("検索")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        make_dialog_resizable(dialog, minimum=(360, 180))
        resize_dialog_clamped(dialog, (480, 220))
        edit.setFocus()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.open_title_search(combo.currentData(), edit.text())

    def open_title_search(self, provider: str,
                          query: str) -> None:
        query = (query or "").strip()
        url = search_url(provider, query)
        if not url:
            self.statusBar().showMessage(
                "スレタイ検索: 検索語を入力してください")
            return
        specs = getattr(self, "_command_list_specs", None)
        if specs is None:
            specs = self._command_list_specs = {}
        name = board_name(provider, query)
        specs[url] = (name, url, "", provider)
        board = Board(name=name, url=url,
                      category="外部コマンド")  # $LIST仮想板と同じ扱い
        self._fetch_command_list(board)
