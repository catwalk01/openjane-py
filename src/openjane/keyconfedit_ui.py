"""設定画面のキーコンフィグ（keyconf.ini）編集ページ。

一覧・キー入力キャプチャ・手入力・未割り当て・既定に戻すと、
競合（同じキーの重複）表示を持つ。保存は設定OK時
（SettingsDialog 経由で app が書き、ショートカットへ即反映）。
コメント・未知項目・未編集項目は元の行のまま残す
（keyconfedit.KeyConfDocument 参照）。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .keyconf import DEFAULT_ACTIONS
from .keyconfedit import (
    KeyConfDocument, normalize_key, validate_key,
)


class KeyConfEditorPage(QWidget):
    """keyconf.ini 編集ページ。config_dir が無ければ理由を出して無効。"""

    def __init__(self, parent, config_dir) -> None:
        super().__init__(parent)
        self._config_dir = Path(config_dir) \
            if config_dir is not None else None
        self._doc = KeyConfDocument()
        self._dirty = False
        self._loading = False
        self._disk_digest: str | None = None
        self._original_raw: bytes | None = None
        self._load_error = ""

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "キー割り当て（config/keyconf.ini）を編集します。"
            "保存は設定の「OK」で行い、すぐ反映されます。"
            "コメントや未知の項目、編集していない項目は"
            "元のまま残ります。",
            self))
        self._path_label = QLabel("", self)
        layout.addWidget(self._path_label)
        self._filter_edit = QLineEdit(self)
        self._filter_edit.setPlaceholderText(
            "操作名・アクション名・キーで絞り込み")
        self._filter_edit.setClearButtonEnabled(True)
        layout.addWidget(self._filter_edit)
        self._list = QListWidget(self)
        self._list.setMinimumHeight(160)
        layout.addWidget(self._list, 1)

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self._selected_label = QLabel("", self)
        self._capture_edit = QKeySequenceEdit(self)
        self._capture_edit.setMaximumSequenceLength(1)
        self._capture_edit.setClearButtonEnabled(True)
        self._key_edit = QLineEdit(self)
        self._key_edit.setPlaceholderText(
            "例: Ctrl+Shift+T（空欄＝未割り当て）")
        form.addRow("選択中の操作", self._selected_label)
        form.addRow("キーを押して割り当て", self._capture_edit)
        form.addRow("キー（手入力）", self._key_edit)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        self._unassign_button = QPushButton("未割り当てにする", self)
        self._reset_button = QPushButton("既定に戻す", self)
        self._reset_all_button = QPushButton(
            "すべて既定に戻す", self)
        self._reload_button = QPushButton("再読込", self)
        for button in (self._unassign_button, self._reset_button,
                       self._reset_all_button, self._reload_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self._message_label = QLabel("", self)
        self._message_label.setWordWrap(True)
        layout.addWidget(self._message_label)

        # currentRowChanged / clicked / textChanged /
        # editingFinished / keySequenceChanged は実在シグナル
        # （PySide6 スタブで確認）
        self._list.currentRowChanged.connect(
            lambda _row: self._show_selected())
        self._filter_edit.textChanged.connect(
            lambda _text: self._apply_filter())
        self._capture_edit.keySequenceChanged.connect(
            self._capture_changed)
        self._key_edit.editingFinished.connect(
            lambda: self._manual_changed())
        self._unassign_button.clicked.connect(
            lambda _checked=False: self._set_selected(""))
        self._reset_button.clicked.connect(
            lambda _checked=False: self._reset_selected())
        self._reset_all_button.clicked.connect(
            lambda _checked=False: self._reset_all())
        self._reload_button.clicked.connect(
            lambda _checked=False: self._reload())
        self.load()

    # --- 読み込み ---------------------------------------------------
    @property
    def _path(self) -> Path | None:
        if self._config_dir is None:
            return None
        return self._config_dir / "keyconf.ini"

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
                self._load_error = \
                    f"keyconf.ini を読めませんでした: {e}"
        self._disk_digest = hashlib.sha1(raw).hexdigest() \
            if raw is not None else None
        self._original_raw = raw
        self._doc = KeyConfDocument.from_bytes(raw)
        self._dirty = False
        self._refresh_list(select_first=True)

    def _reload(self) -> None:
        if self._dirty:
            answer = QMessageBox.question(
                self, "キーコンフィグ",
                "編集中の変更を捨てて keyconf.ini を"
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

    def flush_pending(self) -> None:
        """手入力欄の未確定分を取り込む（設定OK直前に呼ぶ）。"""
        if self._loading:
            return
        name = self._selected_name()
        if name is None:
            return
        text = self._key_edit.text().strip()
        if text != self._doc.keys().get(name, ""):
            self._manual_changed()

    def validation_errors(self) -> list[str]:
        if self._config_dir is None or not self._dirty:
            return []
        return self._doc.validate()

    def result(self):
        """(保存内容, キー一式, キャプション一式)。未編集は None。"""
        if not self.dirty:
            return None
        data = self._doc.to_bytes()
        if data == self._original_raw or (
                self._original_raw is None
                and not data.strip()):
            return None
        return data, self._doc.keys(), self._doc.captions()

    # --- 一覧表示 ---------------------------------------------------
    def _conflict_names(self) -> set[str]:
        names: set[str] = set()
        for group in self._doc.conflicts().values():
            names.update(group)
        return names

    def _item_text(self, name: str, conflicts: set[str]) -> str:
        keys = self._doc.keys()
        captions = self._doc.captions()
        key = keys.get(name, "")
        default_key = DEFAULT_ACTIONS[name][0]
        text = f"{captions[name]}　[{key or '未割り当て'}]"
        if key != default_key:
            text += f"　（既定: {default_key or '未割り当て'}）"
        if name in conflicts:
            text += "　⚠競合"
        text += f"　({name})"
        return text

    def _refresh_list(self, select: str | None = None,
                      select_first: bool = False) -> None:
        conflicts = self._conflict_names()
        self._loading = True
        try:
            self._list.clear()
            for name in DEFAULT_ACTIONS:
                item = QListWidgetItem(
                    self._item_text(name, conflicts), self._list)
                item.setToolTip(
                    f"{name}"
                    + ("　※書き込み欄・下書きの中だけで効きます"
                       if name == "post_submit" else ""))
            names = list(DEFAULT_ACTIONS)
            row = -1
            if select in names:
                row = names.index(select)
            elif select_first and self._list.count():
                row = 0
            self._list.setCurrentRow(row)
        finally:
            self._loading = False
        self._apply_filter()
        self._show_selected()
        self._refresh_message()

    def _apply_filter(self) -> None:
        query = self._filter_edit.text().strip().lower()
        keys = self._doc.keys()
        captions = self._doc.captions()
        for row, name in enumerate(DEFAULT_ACTIONS):
            item = self._list.item(row)
            if item is None:
                continue
            haystack = (f"{captions[name]} {name} "
                        f"{keys.get(name, '')}").lower()
            item.setHidden(bool(query) and query not in haystack)

    def _selected_name(self) -> str | None:
        row = self._list.currentRow()
        names = list(DEFAULT_ACTIONS)
        if 0 <= row < len(names):
            return names[row]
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
                "編集してOKで作成します）")
        messages = []
        if self._load_error:
            messages.append(self._load_error)
        captions = self._doc.captions()
        for key, group in self._doc.conflicts().items():
            messages.append(
                f"⚠ {key} が競合しています: "
                + "／".join(captions[name] for name in group)
                + "（先に登録された方だけ効きます）")
        messages.extend(self._doc.errors)
        messages.extend(self.validation_errors())
        self._message_label.setText("\n".join(messages))

    def _show_selected(self) -> None:
        if self._loading:
            return
        name = self._selected_name()
        self._loading = True
        try:
            enabled = name is not None \
                and self._config_dir is not None
            for widget in (self._capture_edit, self._key_edit,
                           self._unassign_button,
                           self._reset_button):
                widget.setEnabled(enabled)
            self._reset_all_button.setEnabled(
                self._config_dir is not None)
            self._reload_button.setEnabled(
                self._config_dir is not None)
            if name is None:
                self._selected_label.setText("（未選択）")
                self._capture_edit.clear()
                self._key_edit.clear()
                return
            key = self._doc.keys().get(name, "")
            self._selected_label.setText(
                f"{self._doc.captions()[name]} ({name})")
            self._capture_edit.setKeySequence(
                QKeySequence(key) if key
                and not validate_key(key) else QKeySequence())
            self._key_edit.setText(key)
        finally:
            self._loading = False

    # --- 編集操作 ---------------------------------------------------
    def _apply_key(self, name: str, key: str) -> None:
        before = self._doc.keys().get(name, "")
        self._doc.set_key(name, key)
        if self._doc.keys().get(name, "") != before:
            self._dirty = True
        # 競合表示は他項目にも及ぶので一覧を作り直す
        self._refresh_list(select=name)

    def _set_selected(self, key: str) -> None:
        name = self._selected_name()
        if name is not None:
            self._apply_key(name, key)

    def _reset_selected(self) -> None:
        name = self._selected_name()
        if name is not None:
            self._apply_key(name, DEFAULT_ACTIONS[name][0])

    def _reset_all(self) -> None:
        answer = QMessageBox.question(
            self, "キーコンフィグ",
            "キー割り当てをすべて既定に戻しますか？\n"
            "（コメント・未知の項目・キャプションは残ります。"
            "保存は設定の「OK」です）")
        if answer != QMessageBox.StandardButton.Yes:
            return
        selected = self._selected_name()
        self._doc.reset_all()
        self._dirty = True
        self._refresh_list(select=selected)

    def _capture_changed(self, sequence) -> None:
        if self._loading:
            return
        name = self._selected_name()
        if name is None:
            return
        text = sequence.toString(
            QKeySequence.SequenceFormat.PortableText)
        self._apply_key(name, normalize_key(text))

    def _manual_changed(self) -> None:
        if self._loading:
            return
        name = self._selected_name()
        if name is None:
            return
        self._apply_key(name, self._key_edit.text().strip())
