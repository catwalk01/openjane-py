"""プロファイル管理・切り替え（MainWindowミックスイン）。

切り替えは別プロセスで起動し直す。設定・状態の読み込み先が
起動時に決まる作りなので、途中で差し替えると開いているタブ・
下書き・Cookie 等が混ざる。再起動方式なら、複数プロファイルを
同時に開くこともできる（ショートカットに --profile を付ける）。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from .dialogutil import make_dialog_resizable
from .profiles import (
    DEFAULT_PROFILE_ID,
    Profile,
    ProfileError,
    ProfileStore,
    launch_command,
)


class ProfileCreateDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新しいプロファイル")
        make_dialog_resizable(self, minimum=(420, 220))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "設定・お気に入り・NG・下書き・履歴・Cookie・BE等が"
            "分かれます。ログ（dat）は既定で共有します。", self))
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("プロファイル名（例: 仕事用）")
        layout.addWidget(self.name_edit)
        self.copy_check = QCheckBox(
            "現在の見た目・キー割り当て等をコピーする"
            "（お気に入り・NG・下書き・認証情報は写しません）", self)
        layout.addWidget(self.copy_check)
        self.separate_log_check = QCheckBox(
            "ログ（dat・検索索引・画像キャッシュ）も分ける", self)
        layout.addWidget(self.separate_log_check)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("キャンセル", self)
        cancel.clicked.connect(self.reject)
        create = QPushButton("作成", self)
        create.setDefault(True)
        create.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(create)
        layout.addLayout(buttons)
        self.name_edit.setFocus()


class ProfilePickerDialog(QDialog):
    """起動時選択。選んだプロファイルIDを profile_id に残す。"""

    def __init__(self, store: ProfileStore, registry,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("プロファイルを選択")
        make_dialog_resizable(self, minimum=(360, 260))
        self.profile_id = registry.last_profile
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "使うプロファイルを選んでください。", self))
        self.list_widget = QListWidget(self)
        for profile in registry.profiles:
            item = QListWidgetItem(profile.name, self.list_widget)
            item.setData(Qt.ItemDataRole.UserRole, profile.id)
            if profile.id == registry.last_profile:
                self.list_widget.setCurrentItem(item)
        self.list_widget.itemDoubleClicked.connect(
            lambda _item: self.accept())
        layout.addWidget(self.list_widget)
        self.ask_check = QCheckBox(
            "次回起動時もプロファイルを選ぶ", self)
        self.ask_check.setChecked(registry.ask_on_startup)
        layout.addWidget(self.ask_check)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("終了", self)
        cancel.clicked.connect(self.reject)
        start = QPushButton("起動", self)
        start.setDefault(True)
        start.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(start)
        layout.addLayout(buttons)

    def accept(self) -> None:
        item = self.list_widget.currentItem()
        if item is not None:
            self.profile_id = item.data(Qt.ItemDataRole.UserRole)
        super().accept()


class ProfileOpsMixin:
    # MainWindow が起動時に立てる:
    #   profile_id / profile_name / profile_managed
    #   （--config-dir 指定時は managed=False で管理を止める）

    def _profile_store(self) -> ProfileStore:
        store = getattr(self, "_profile_store_cache", None)
        if store is None:
            app_dir = getattr(self, "app_dir", None) or Path.cwd()
            store = self._profile_store_cache = ProfileStore(app_dir)
        return store

    def _profile_registry(self):
        store = self._profile_store()
        registry = store.load()
        if registry.error:
            self.statusBar().showMessage(registry.error)
        return store, registry

    def _profile_managed(self) -> bool:
        return getattr(self, "profile_managed", True) is not False

    def refresh_profile_menu(self, menu) -> None:
        menu.clear()
        if not self._profile_managed():
            item = menu.addAction(
                "プロファイル管理（--config-dir 指定中は使えません）")
            item.setEnabled(False)
            return
        store, registry = self._profile_registry()
        current = getattr(self, "profile_id", DEFAULT_PROFILE_ID)
        for profile in registry.profiles:
            action = menu.addAction(
                profile.name,
                lambda _checked=False, pid=profile.id:
                self.switch_profile(pid))
            action.setCheckable(True)
            action.setChecked(profile.id == current)
        menu.addSeparator()
        menu.addAction("新しいプロファイル…",
                       self.create_profile_action)
        menu.addAction("プロファイルを管理…",
                       self.manage_profiles_action)
        ask = menu.addAction("起動時にプロファイルを選ぶ")
        ask.setCheckable(True)
        ask.setChecked(registry.ask_on_startup)
        ask.triggered.connect(
            lambda checked: self._set_profile_ask(checked))

    def _set_profile_ask(self, ask: bool) -> None:
        store, registry = self._profile_registry()
        try:
            store.set_ask_on_startup(registry, ask)
        except ProfileError as e:
            self.statusBar().showMessage(str(e))
            return
        self.statusBar().showMessage(
            "次回起動時にプロファイルを選べます" if ask
            else "次回起動時は前回のプロファイルで開きます")

    def switch_profile(self, profile_id: str) -> None:
        if not self._profile_managed():
            self.statusBar().showMessage(
                "--config-dir 指定中はプロファイルを切り替えられません")
            return
        current = getattr(self, "profile_id", DEFAULT_PROFILE_ID)
        store, registry = self._profile_registry()
        target = store.find(registry, profile_id)
        if target is None:
            self.statusBar().showMessage(
                "そのプロファイルは見つかりません")
            return
        if target.id == current:
            self.statusBar().showMessage(
                f"プロファイル「{target.name}」を使用中です")
            return
        posting = getattr(
            self, "write_posting_in_progress", None)
        if posting is not None and posting():
            # 送信中に新プロセスを起動してから close すると、
            # 終了停止で旧窓が残り両プロファイルが並行する
            self.statusBar().showMessage(
                "書き込み送信中です"
                "（結果が出てからプロファイルを切り替えて"
                "ください）")
            return
        answer = QMessageBox.question(
            self, "プロファイルの切り替え",
            f"プロファイル「{target.name}」へ切り替えます。\n"
            "OpenJane-Py を起動し直し、このウィンドウは閉じます。"
            "よろしいですか？",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            store.ensure_config(target)
        except (ProfileError, OSError) as e:
            self.statusBar().showMessage(
                f"プロファイルを切り替えられませんでした: {e}")
            return
        # 開いている書き込み画面は下書きへ保存して閉じてから
        # 起動する（起動後に close が止まって旧窓が残る経路と、
        # 保存先プロファイルがずれる経路を断つ）
        close_dialogs = getattr(
            self, "close_write_dialogs_for_exit", None)
        if close_dialogs is not None and not close_dialogs():
            self.statusBar().showMessage(
                "書き込み画面を閉じられませんでした"
                "（プロファイルは切り替えていません）")
            return
        program, args = launch_command(
            target.id, getattr(self, "_launch_skin", ""))
        # PySide6 では (成功したか, PID) のタプルが返る
        started, _pid = QProcess.startDetached(
            program, args, str(store.app_dir))
        if not started:
            # 前回プロファイルはまだ書き換えていないので、
            # 次回起動も今のプロファイルで開く
            self.statusBar().showMessage(
                "新しいプロファイルで起動できませんでした"
                "（このウィンドウはそのまま使えます）")
            return
        # 前回記憶は起動できた後で書く。先に書くと起動失敗
        # でも次回だけ別プロファイルで開いてしまう（新しい
        # プロセス側でも記憶するので、ここは保険）
        try:
            store.remember(registry, target.id)
        except (ProfileError, OSError):
            pass
        self.close()

    def create_profile_action(self) -> None:
        if not self._profile_managed():
            self.statusBar().showMessage(
                "--config-dir 指定中はプロファイルを作れません")
            return
        dialog = ProfileCreateDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        store, registry = self._profile_registry()
        try:
            profile = store.create(
                registry, dialog.name_edit.text(),
                copy_from_config=self.config_dir
                if dialog.copy_check.isChecked() else None,
                separate_log=dialog.separate_log_check.isChecked())
        except ProfileError as e:
            QMessageBox.warning(self, "プロファイル", str(e))
            return
        answer = QMessageBox.question(
            self, "プロファイル",
            f"プロファイル「{profile.name}」を作成しました。"
            "今すぐ切り替えますか？",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if answer == QMessageBox.StandardButton.Yes:
            self.switch_profile(profile.id)
        else:
            self.statusBar().showMessage(
                f"プロファイル「{profile.name}」を作成しました"
                "（ツール→プロファイルから切り替えられます）")

    def manage_profiles_action(self) -> None:
        if not self._profile_managed():
            self.statusBar().showMessage(
                "--config-dir 指定中はプロファイルを管理できません")
            return
        store, registry = self._profile_registry()
        current = getattr(self, "profile_id", DEFAULT_PROFILE_ID)
        dialog = QDialog(self)
        dialog.setWindowTitle("プロファイルの管理")
        make_dialog_resizable(dialog, minimum=(460, 360))
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(
            "既定プロファイルは従来の config/ です。追加分は "
            "profiles/<id>/config/ に分かれます。ログは作成時に"
            "分けた場合を除き共有します。", dialog))
        list_widget = QListWidget(dialog)
        layout.addWidget(list_widget)
        path_label = QLabel("", dialog)
        path_label.setWordWrap(True)
        layout.addWidget(path_label)
        ask_check = QCheckBox("起動時にプロファイルを選ぶ", dialog)
        ask_check.setChecked(registry.ask_on_startup)
        layout.addWidget(ask_check)

        def refill(select_id: str = "") -> None:
            list_widget.clear()
            for profile in registry.profiles:
                suffix = "（使用中）" if profile.id == current \
                    else ""
                item = QListWidgetItem(
                    profile.name + suffix, list_widget)
                item.setData(Qt.ItemDataRole.UserRole, profile.id)
                if profile.id == (select_id or current):
                    list_widget.setCurrentItem(item)
            update_path()

        def selected() -> Profile | None:
            item = list_widget.currentItem()
            if item is None:
                return None
            pid = item.data(Qt.ItemDataRole.UserRole)
            return next((p for p in registry.profiles
                         if p.id == pid), None)

        def update_path() -> None:
            profile = selected()
            if profile is None:
                path_label.setText("プロファイルがありません")
                return
            path_label.setText(
                f"設定・状態: {store.config_dir_for(profile)}")
            delete_button.setEnabled(
                not profile.is_default and profile.id != current)
            switch_button.setEnabled(profile.id != current)

        def do_create() -> None:
            create = ProfileCreateDialog(dialog)
            if create.exec() != QDialog.DialogCode.Accepted:
                return
            try:
                profile = store.create(
                    registry, create.name_edit.text(),
                    copy_from_config=self.config_dir
                    if create.copy_check.isChecked() else None,
                    separate_log=create.separate_log_check
                    .isChecked())
            except ProfileError as e:
                QMessageBox.warning(dialog, "プロファイル", str(e))
                return
            refill(profile.id)

        def do_rename() -> None:
            profile = selected()
            if profile is None:
                return
            name, ok = QInputDialog.getText(
                dialog, "プロファイル名の変更",
                "新しい名前:", text=profile.name)
            if not ok:
                return
            try:
                store.rename(registry, profile.id, name)
            except ProfileError as e:
                QMessageBox.warning(dialog, "プロファイル", str(e))
                return
            if profile.id == current:
                self.profile_name = profile.name
                self._update_profile_title()
            refill(profile.id)

        def do_delete() -> None:
            profile = selected()
            if profile is None:
                return
            folder = store.profile_dir(profile.id)
            answer = QMessageBox.question(
                dialog, "プロファイルの削除",
                f"プロファイル「{profile.name}」を削除します。\n"
                f"{folder}\n"
                "設定・お気に入り・NG・下書き・履歴等と、"
                "ログを分けて作った場合はそのログも消えます。"
                "共有ログ（Logs/）は消えません。他のウィンドウでこの"
                "プロファイルを使っている場合は先に閉じてください。"
                "よろしいですか？",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                store.delete(registry, profile.id, current)
            except ProfileError as e:
                QMessageBox.warning(dialog, "プロファイル", str(e))
                return
            refill()

        def do_switch() -> None:
            profile = selected()
            if profile is None:
                return
            dialog.accept()
            self.switch_profile(profile.id)

        buttons = QHBoxLayout()
        create_button = QPushButton("新規…", dialog)
        create_button.clicked.connect(do_create)
        rename_button = QPushButton("名前変更…", dialog)
        rename_button.clicked.connect(do_rename)
        delete_button = QPushButton("削除", dialog)
        delete_button.clicked.connect(do_delete)
        switch_button = QPushButton("切り替え", dialog)
        switch_button.clicked.connect(do_switch)
        close_button = QPushButton("閉じる", dialog)
        close_button.clicked.connect(dialog.accept)
        for button in (create_button, rename_button, delete_button,
                       switch_button, close_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        list_widget.currentRowChanged.connect(
            lambda _row: update_path())
        list_widget.itemDoubleClicked.connect(
            lambda _item: do_switch())
        ask_check.toggled.connect(self._set_profile_ask)
        refill()
        dialog.exec()

    def _update_profile_title(self) -> None:
        name = getattr(self, "profile_name", "")
        if getattr(self, "profile_id", DEFAULT_PROFILE_ID) \
                == DEFAULT_PROFILE_ID and name in ("", "既定"):
            self.setWindowTitle("OpenJane-Py")
        else:
            self.setWindowTitle(f"OpenJane-Py [{name}]")
