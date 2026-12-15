"""設定ダイアログ。"""

from __future__ import annotations


from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config import Settings



class SettingsDialog(QDialog):
    """設定ダイアログ（Jane Style式: 左ツリー＋右ページ）。

    [基本] 一般/書き込み/User
    [機能] あぼーん/接続
    [外観] スレ覧項目/表示
    [ビューア] キャッシュ
    """

    COLUMNS = ["番号", "タイトル", "レス", "取得", "新着", "since",
               "勢い", "板"]

    def __init__(self, parent, settings: Settings, window=None):
        super().__init__(parent)
        self.window = window
        self.setWindowTitle("設定")
        self.resize(720, 540)
        from PySide6.QtWidgets import QStackedWidget
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        self.tree.setFixedWidth(180)
        self.pages = QStackedWidget(self)
        self._page_index: dict[str, int] = {}

        def add_page(category: str, name: str, widget: QWidget) -> None:
            index = self.pages.addWidget(widget)
            self._page_index[f"{category}/{name}"] = index
            for i in range(self.tree.topLevelItemCount()):
                cat_item = self.tree.topLevelItem(i)
                if cat_item.text(0) == category:
                    break
            else:
                cat_item = QTreeWidgetItem([category])
                self.tree.addTopLevelItem(cat_item)
                cat_item.setExpanded(True)
            item = QTreeWidgetItem([name])
            item.setData(0, 0x0100, index)
            cat_item.addChild(item)

        def form_page(rows) -> QWidget:
            page = QWidget(self)
            form = QFormLayout(page)
            for label, widget in rows:
                if label:
                    form.addRow(label, widget)
                else:
                    form.addRow(widget)
            return page

        # [基本] 一般
        self.restore_check = QCheckBox(
            "終了時に開いていたスレ・板を次回起動時に開く", self)
        self.restore_check.setChecked(settings.restore_session)
        self.sound_check = QCheckBox("スレッド更新時に効果音を鳴らす", self)
        self.sound_check.setChecked(settings.sound_on_update)
        self.embed_check = QCheckBox("画像サムネイルを埋め込む", self)
        self.embed_check.setChecked(settings.embed_images)
        self.theme_combo = QComboBox(self)
        self.theme_combo.addItems(["ライト", "ダーク"])
        self.theme_combo.setCurrentIndex(
            1 if settings.theme == "dark" else 0)
        add_page("基本", "一般", form_page([
            ("", self.restore_check), ("", self.sound_check),
            ("", self.embed_check), ("テーマ", self.theme_combo)]))

        # [基本] 書き込み
        self.default_name = QLineEdit(settings.default_name, self)
        self.default_mail = QLineEdit(settings.default_mail, self)
        self.kakikomi_check = QCheckBox(
            "書き込み履歴を kakikomi.txt に保存する", self)
        self.kakikomi_check.setChecked(settings.record_kakikomi)
        self.wait_adjust = QSpinBox(self)
        self.wait_adjust.setRange(0, 600)
        self.wait_adjust.setValue(settings.write_wait_adjust)
        add_page("基本", "書き込み", form_page([
            ("既定の名前", self.default_name),
            ("既定のメール", self.default_mail),
            ("", self.kakikomi_check),
            ("Sambaカウント補正（秒）", self.wait_adjust)]))

        # [基本] User
        self.account_id = QLineEdit(settings.account_id, self)
        self.account_password = QLineEdit(settings.account_password, self)
        self.account_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.session_id = QLineEdit(settings.session_id, self)
        self.be_mail = QLineEdit(settings.be_mail, self)
        self.be_password = QLineEdit(settings.be_password, self)
        self.be_confirm = QCheckBox("BE付き書き込み前に確認する", self)
        self.be_confirm.setChecked(settings.be_confirm)
        self.be_checkout = QSpinBox(self)
        self.be_checkout.setRange(0, 1440)
        self.be_checkout.setSuffix(" 分（0=無効）")
        self.be_checkout.setValue(settings.be_checkout_minutes)
        self.be_password.setEchoMode(QLineEdit.EchoMode.Password)
        add_page("基本", "User", form_page([
            ("●ユーザーID", self.account_id),
            ("●パスワード", self.account_password),
            ("セッションID (sid)", self.session_id),
            ("BEメール", self.be_mail),
            ("BEパスワード", self.be_password),
            ("BE確認", self.be_confirm),
            ("BE自動チェックアウト", self.be_checkout),
            ("", QLabel("※パスワードは設定ファイルに平文で保存されます",
                        self))]))

        # [機能] あぼーん
        self.transparent_check = QCheckBox(
            "透明あぼーん（完全非表示）", self)
        self.transparent_check.setChecked(settings.ng_transparent)
        ng_button = QPushButton("NG管理を開く", self)
        ng_button.clicked.connect(
            lambda: window.manage_ng() if window else None)
        add_page("機能", "あぼーん", form_page([
            ("", self.transparent_check), ("", ng_button)]))

        # [機能] 接続
        self.proxy_url = QLineEdit(settings.proxy_url, self)
        self.proxy_url.setPlaceholderText("http://127.0.0.1:8080")
        self.external_browser = QLineEdit(settings.external_browser, self)
        self.external_browser.setPlaceholderText(
            r"C:\Program Files\...\chrome.exe（空=既定ブラウザ）")
        self.log_dir_path = QLineEdit(settings.log_dir_path, self)
        self.skin_path = QLineEdit(settings.skin_path, self)
        self.skin_path.setPlaceholderText(
            "空=実行ファイル直下のskin、無ければ既定（保存で即反映）")
        self.log_dir_path.setPlaceholderText("空=既定（再起動後に反映）")
        self.image_cache_path = QLineEdit(settings.image_cache_path, self)
        self.image_cache_path.setPlaceholderText("空=ログフォルダ/VwCache")
        def with_browse(edit, directory=False):
            row = QWidget(self)
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            button = QPushButton("参照…", row)

            def pick():
                from PySide6.QtWidgets import QFileDialog
                if directory:
                    path = QFileDialog.getExistingDirectory(
                        self, "フォルダを選択", edit.text())
                else:
                    path, _ = QFileDialog.getOpenFileName(
                        self, "実行ファイルを選択", edit.text(),
                        "実行ファイル (*.exe);;すべて (*)")
                if path:
                    edit.setText(path)
            button.clicked.connect(pick)
            layout.addWidget(edit, 1)
            layout.addWidget(button)
            return row

        add_page("機能", "接続", form_page([
            ("Proxy", self.proxy_url),
            ("外部ブラウザのパス", with_browse(self.external_browser)),
            ("ログフォルダのパス",
             with_browse(self.log_dir_path, directory=True)),
            ("スキンフォルダ",
             with_browse(self.skin_path, directory=True)),
            ("画像キャッシュフォルダ",
             with_browse(self.image_cache_path, directory=True))]))

        # [外観] スレ覧項目
        self.column_checks: dict[str, QCheckBox] = {}
        column_rows = []
        for col in self.COLUMNS:
            check = QCheckBox(col, self)
            check.setChecked(col not in settings.hidden_columns)
            check.setEnabled(col != "タイトル")
            self.column_checks[col] = check
            column_rows.append(("", check))
        add_page("外観", "スレ覧項目", form_page(column_rows))

        # [外観] 表示
        self.font_size = QSpinBox(self)
        self.font_size.setRange(8, 40)
        self.font_size.setValue(settings.font_size)
        self.font_size_board = QSpinBox(self)
        self.font_size_board.setRange(8, 32)
        self.font_size_board.setValue(settings.font_size_board)
        self.font_size_list = QSpinBox(self)
        self.font_size_list.setRange(8, 32)
        self.font_size_list.setValue(settings.font_size_list)
        self.font_size_board_tab = QSpinBox(self)
        self.font_size_board_tab.setRange(8, 32)
        self.font_size_board_tab.setValue(settings.font_size_board_tab)
        self.font_size_thread_tab = QSpinBox(self)
        self.font_size_thread_tab.setRange(8, 32)
        self.font_size_thread_tab.setValue(settings.font_size_thread_tab)
        self.skin_name = QLineEdit(settings.skin_name, self)
        self.skin_name.setPlaceholderText(
            "default=従来通り。スキンフォルダ内／実行ファイル直下"
            "skin・直下の同名フォルダを探す（保存で即反映）")
        add_page("外観", "表示", form_page([
            ("スレ欄フォントサイズ", self.font_size),
            ("板一覧フォントサイズ", self.font_size_board),
            ("スレ一覧フォントサイズ", self.font_size_list),
            ("板タブフォントサイズ", self.font_size_board_tab),
            ("スレタブフォントサイズ", self.font_size_thread_tab),
            ("スキン名", self.skin_name)]))

        # [ビューア] キャッシュ
        self.cache_check = QCheckBox("画像ビューアのキャッシュを使う", self)
        self.cache_check.setChecked(settings.image_cache)
        self.image_two_page_check = QCheckBox(
            "見開き（二画面）で開く", self)
        self.image_two_page_check.setChecked(settings.image_two_page)
        self.image_rtl_check = QCheckBox(
            "右開き（マンガ式）", self)
        self.image_rtl_check.setChecked(settings.image_right_to_left)
        self.image_fit_check = QCheckBox(
            "画面にフィット（オフ=原寸）", self)
        self.image_fit_check.setChecked(settings.image_fit)
        add_page("ビューア", "キャッシュ", form_page([
            ("", self.cache_check),
            ("", self.image_two_page_check),
            ("", self.image_rtl_check),
            ("", self.image_fit_check)]))

        self.tree.itemClicked.connect(self._on_tree_clicked)
        first = self.tree.topLevelItem(0).child(0)
        self.tree.setCurrentItem(first)
        self.pages.setCurrentIndex(0)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        body = QHBoxLayout()
        body.addWidget(self.tree)
        body.addWidget(self.pages)
        layout = QVBoxLayout(self)
        layout.addLayout(body)
        layout.addWidget(buttons)

    def _on_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        index = item.data(0, 0x0100)
        if index is not None:
            self.pages.setCurrentIndex(index)

    def apply_to(self, settings: Settings) -> None:
        settings.restore_session = self.restore_check.isChecked()
        settings.sound_on_update = self.sound_check.isChecked()
        settings.embed_images = self.embed_check.isChecked()
        settings.theme = "dark" if self.theme_combo.currentIndex() else "light"
        settings.default_name = self.default_name.text()
        settings.default_mail = self.default_mail.text()
        settings.record_kakikomi = self.kakikomi_check.isChecked()
        settings.write_wait_adjust = self.wait_adjust.value()
        settings.account_id = self.account_id.text()
        settings.account_password = self.account_password.text()
        settings.session_id = self.session_id.text()
        settings.be_mail = self.be_mail.text()
        settings.be_password = self.be_password.text()
        settings.be_confirm = self.be_confirm.isChecked()
        settings.be_checkout_minutes = self.be_checkout.value()
        settings.ng_transparent = self.transparent_check.isChecked()
        settings.proxy_url = self.proxy_url.text().strip()
        settings.external_browser = self.external_browser.text().strip()
        settings.log_dir_path = self.log_dir_path.text().strip()
        settings.skin_path = self.skin_path.text().strip()
        settings.image_cache_path = self.image_cache_path.text().strip()
        settings.hidden_columns = [
            col for col, check in self.column_checks.items()
            if not check.isChecked()]
        settings.font_size = self.font_size.value()
        settings.font_size_board = self.font_size_board.value()
        settings.font_size_list = self.font_size_list.value()
        settings.font_size_board_tab = self.font_size_board_tab.value()
        settings.font_size_thread_tab = self.font_size_thread_tab.value()
        settings.skin_name = self.skin_name.text().strip() or "default"
        settings.image_cache = self.cache_check.isChecked()
        settings.image_two_page = self.image_two_page_check.isChecked()
        settings.image_right_to_left = self.image_rtl_check.isChecked()
        settings.image_fit = self.image_fit_check.isChecked()
