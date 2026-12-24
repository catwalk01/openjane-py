"""設定画面の外部コマンド（command.dat）編集ページ。

一覧・追加・子項目追加・削除・並べ替えと、名前／表示場所／
コマンド／抽出正規表現の編集、キーワード挿入補助を持つ。
保存は設定OK時（SettingsDialog 経由で app が書く）。
コメント・壊れた行・未編集項目は元の行のまま残す
（commandedit.CommandDocument 参照）。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .commandedit import (
    INHERIT_PLACE_LABEL, KEYWORD_CHOICES, PLACE_CHOICES,
    CommandDocument, EditNode,
)


class CommandEditorPage(QWidget):
    """command.dat 編集ページ。config_dir が無ければ理由を出して無効。"""

    def __init__(self, parent, config_dir) -> None:
        super().__init__(parent)
        self._config_dir = Path(config_dir) \
            if config_dir is not None else None
        self._doc = CommandDocument()
        self._dirty = False
        self._loading = False
        self._disk_digest: str | None = None
        self._original_raw: bytes | None = None
        self._load_error = ""

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "外部コマンド（config/command.dat）を編集します。"
            "保存は設定の「OK」で行い、メニューへすぐ反映されます。"
            "コメントや壊れた行、編集していない項目は元のまま残ります。",
            self))
        self._path_label = QLabel("", self)
        layout.addWidget(self._path_label)
        self._list = QListWidget(self)
        self._list.setMinimumHeight(140)
        layout.addWidget(self._list, 1)
        buttons = QHBoxLayout()
        self._add_button = QPushButton("追加", self)
        self._add_child_button = QPushButton("子項目を追加", self)
        self._delete_button = QPushButton("削除", self)
        self._up_button = QPushButton("上へ", self)
        self._down_button = QPushButton("下へ", self)
        self._reload_button = QPushButton("再読込", self)
        for button in (self._add_button, self._add_child_button,
                       self._delete_button, self._up_button,
                       self._down_button, self._reload_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._name_edit = QLineEdit(self)
        self._place_combo = QComboBox(self)
        self._command_edit = QLineEdit(self)
        self._command_edit.setPlaceholderText(
            "URL単体は外部ブラウザ、それ以外は外部プロセス")
        self._pattern_edit = QLineEdit(self)
        self._pattern_edit.setPlaceholderText(
            "$LIST のときだけ（グループ1=スレURL、2=タイトル、3=レス数）")
        form.addRow("名前", self._name_edit)
        form.addRow("表示場所", self._place_combo)
        form.addRow("コマンド", self._command_edit)
        form.addRow("抽出正規表現", self._pattern_edit)
        layout.addLayout(form)

        keyword_row = QHBoxLayout()
        keyword_row.addWidget(QLabel("キーワード", self))
        self._keyword_combo = QComboBox(self)
        for keyword, description in KEYWORD_CHOICES:
            self._keyword_combo.addItem(
                f"{keyword.strip()} — {description}", keyword)
        keyword_row.addWidget(self._keyword_combo, 1)
        self._insert_button = QPushButton("コマンドへ挿入", self)
        keyword_row.addWidget(self._insert_button)
        layout.addLayout(keyword_row)

        self._message_label = QLabel("", self)
        self._message_label.setWordWrap(True)
        layout.addWidget(self._message_label)

        # currentRowChanged / clicked / textChanged /
        # currentIndexChanged は実在シグナル（スタブで確認）
        self._list.currentRowChanged.connect(
            lambda _row: self._show_selected())
        self._add_button.clicked.connect(
            lambda _checked=False: self._add(child=False))
        self._add_child_button.clicked.connect(
            lambda _checked=False: self._add(child=True))
        self._delete_button.clicked.connect(
            lambda _checked=False: self._delete())
        self._up_button.clicked.connect(
            lambda _checked=False: self._move(-1))
        self._down_button.clicked.connect(
            lambda _checked=False: self._move(1))
        self._reload_button.clicked.connect(
            lambda _checked=False: self._reload())
        self._name_edit.textChanged.connect(
            lambda _text: self._field_changed())
        self._command_edit.textChanged.connect(
            lambda _text: self._field_changed())
        self._pattern_edit.textChanged.connect(
            lambda _text: self._field_changed())
        self._place_combo.currentIndexChanged.connect(
            lambda _index: self._field_changed())
        self._insert_button.clicked.connect(
            lambda _checked=False: self._insert_keyword())
        self.load()

    # --- 読み込み ---------------------------------------------------
    @property
    def _path(self) -> Path | None:
        if self._config_dir is None:
            return None
        return self._config_dir / "command.dat"

    def load(self) -> None:
        """ファイルから読み直す（編集は捨てる）。"""
        self._load_error = ""
        raw = None
        path = self._path
        if path is not None:
            try:
                raw = path.read_bytes()
            except FileNotFoundError:
                raw = None
            except OSError as e:
                self._load_error = f"command.dat を読めませんでした: {e}"
        self._disk_digest = hashlib.sha1(raw).hexdigest() \
            if raw is not None else None
        self._original_raw = raw
        self._doc = CommandDocument.from_bytes(raw)
        self._dirty = False
        self._refresh_list(select_first=True)

    def _reload(self) -> None:
        if self._dirty:
            answer = QMessageBox.question(
                self, "外部コマンド",
                "編集中の変更を捨てて command.dat を"
                "読み直しますか？")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.load()

    def disk_changed(self) -> bool:
        """開いている間にファイルが外部で書き換わったか。"""
        path = self._path
        if path is None:
            return False
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            raw = None
        except OSError:
            return True
        digest = hashlib.sha1(raw).hexdigest() \
            if raw is not None else None
        return digest != self._disk_digest

    # --- 結果 -------------------------------------------------------
    @property
    def dirty(self) -> bool:
        return self._dirty and self._config_dir is not None

    def validation_errors(self) -> list[str]:
        if self._config_dir is None or not self._dirty:
            return []
        return self._doc.validate()

    def result_bytes(self) -> bytes | None:
        """保存すべき内容。未編集なら None（ファイルを触らない）。"""
        if not self.dirty:
            return None
        data = self._doc.to_bytes()
        # 編集を元に戻した（追加して消した等）なら書かない。
        # 元々ファイルが無く中身も空なら空ファイルを作らない
        if data == self._original_raw or (
                self._original_raw is None
                and not data.strip()):
            return None
        return data

    # --- 一覧表示 ---------------------------------------------------
    def _item_text(self, node: EditNode) -> str:
        prefix = "　└ " if node.is_child else ""
        command = node.command.strip()
        if len(command) > 48:
            command = command[:48] + "…"
        text = f"{prefix}{node.name}　[{node.place_label()}]"
        if command:
            text += f"　{command}"
        elif self._doc.children_of(node):
            text += "　（サブメニュー）"
        else:
            text += "　（コマンド未入力）"
        return text

    def _refresh_list(self, select: EditNode | None = None,
                      select_first: bool = False) -> None:
        self._loading = True
        try:
            self._list.clear()
            for node in self._doc.items():
                item = QListWidgetItem(self._item_text(node),
                                       self._list)
                item.setToolTip(
                    node.command
                    + (f"\n抽出: {node.pattern}"
                       if node.pattern else ""))
            row = -1
            if select is not None:
                items = self._doc.items()
                if select in items:
                    row = items.index(select)
            elif select_first and self._list.count():
                row = 0
            self._list.setCurrentRow(row)
        finally:
            self._loading = False
        self._show_selected()
        self._refresh_message()

    def _selected_node(self) -> EditNode | None:
        row = self._list.currentRow()
        items = self._doc.items()
        if 0 <= row < len(items):
            return items[row]
        return None

    def _refresh_message(self) -> None:
        path = self._path
        if path is None:
            self._path_label.setText(
                "設定フォルダが分からないため編集できません。")
        elif self._doc.existed:
            self._path_label.setText(f"ファイル: {path}")
        else:
            self._path_label.setText(
                f"ファイル: {path}（まだありません。"
                "追加してOKで作成します）")
        messages = []
        if self._load_error:
            messages.append(self._load_error)
        if not self._doc.items():
            messages.append(
                "コマンドがありません。「追加」で作成できます。")
        messages.extend(self._doc.errors)
        selected = self._selected_node()
        if selected is not None and selected.pattern \
                and not selected.command.lstrip().startswith(
                    "$LIST"):
            messages.append(
                f"「{selected.name}」: 抽出正規表現は $LIST の"
                "ときだけ使われます")
        messages.extend(self.validation_errors())
        self._message_label.setText("\n".join(messages))

    def _show_selected(self) -> None:
        if self._loading:
            return
        node = self._selected_node()
        self._loading = True
        try:
            enabled = node is not None \
                and self._config_dir is not None
            for widget in (self._name_edit, self._place_combo,
                           self._command_edit, self._pattern_edit,
                           self._insert_button,
                           self._delete_button, self._up_button,
                           self._down_button,
                           self._add_child_button):
                widget.setEnabled(enabled)
            self._add_button.setEnabled(
                self._config_dir is not None)
            self._reload_button.setEnabled(
                self._config_dir is not None)
            if node is None:
                self._name_edit.clear()
                self._command_edit.clear()
                self._pattern_edit.clear()
                self._place_combo.clear()
                return
            self._name_edit.setText(node.name)
            self._command_edit.setText(node.command)
            self._pattern_edit.setText(node.pattern)
            self._place_combo.clear()
            if node.is_child:
                self._place_combo.addItem(INHERIT_PLACE_LABEL, None)
            for prefix, label in PLACE_CHOICES:
                self._place_combo.addItem(label, prefix)
            index = 0
            for i in range(self._place_combo.count()):
                if self._place_combo.itemData(i) == node.prefix:
                    index = i
                    break
            self._place_combo.setCurrentIndex(index)
        finally:
            self._loading = False

    # --- 編集操作 ---------------------------------------------------
    def _field_changed(self) -> None:
        if self._loading:
            return
        node = self._selected_node()
        if node is None:
            return
        node.name = self._name_edit.text().strip()
        node.command = self._command_edit.text().strip()
        node.pattern = self._pattern_edit.text().strip()
        node.prefix = self._place_combo.currentData()
        node.modified = True
        self._dirty = True
        row = self._list.currentRow()
        item = self._list.item(row)
        if item is not None:
            item.setText(self._item_text(node))
            item.setToolTip(
                node.command
                + (f"\n抽出: {node.pattern}" if node.pattern else ""))
        self._refresh_message()

    def _add(self, child: bool) -> None:
        selected = self._selected_node()
        if child:
            if selected is None:
                return
            node = self._doc.add_child(selected)
        else:
            node = self._doc.add_item(selected)
        self._dirty = True
        self._refresh_list(select=node)
        self._name_edit.setFocus()
        self._name_edit.selectAll()

    def _delete(self) -> None:
        node = self._selected_node()
        if node is None:
            return
        children = self._doc.children_of(node) \
            if not node.is_child else []
        if children:
            answer = QMessageBox.question(
                self, "外部コマンド",
                f"「{node.name}」と子項目{len(children)}件を"
                "削除しますか？")
            if answer != QMessageBox.StandardButton.Yes:
                return
        items = self._doc.items()
        index = items.index(node)
        self._doc.remove(node)
        self._dirty = True
        remaining = self._doc.items()
        select = remaining[min(index, len(remaining) - 1)] \
            if remaining else None
        self._refresh_list(select=select)

    def _move(self, delta: int) -> None:
        node = self._selected_node()
        if node is None:
            return
        if self._doc.move(node, delta):
            self._dirty = True
            self._refresh_list(select=node)

    def _insert_keyword(self) -> None:
        keyword = self._keyword_combo.currentData()
        if not keyword:
            return
        edit = self._command_edit
        edit.setFocus()
        cursor = edit.cursorPosition()
        text = edit.text()
        # 前が空白でなければ区切りを入れる（$LIST 等の先頭指定でも
        # 既存コマンドへくっつかないように）
        insert = keyword
        if cursor > 0 and (text[cursor - 1].isalnum()
                           or text[cursor - 1] in "_-."):
            # notepad$TEXT のようにくっつかないよう区切る
            # （q=$TEXTU のようなURL内では区切らない）
            insert = " " + insert
        edit.setText(text[:cursor] + insert + text[cursor:])
        edit.setCursorPosition(cursor + len(insert))
