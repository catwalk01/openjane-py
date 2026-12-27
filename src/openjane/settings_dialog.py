"""設定ダイアログ。"""

from __future__ import annotations


from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config import Settings
from .listcolumns import (MAX_MOMENTUM_THRESHOLD, THREAD_COLUMNS,
                          sanitize_momentum_color,
                          sanitize_momentum_threshold,
                          sanitize_new_mark_hours)
from .scrollspeed import (MAX_WHEEL_SCROLL_MULTIPLIER,
                          MIN_WHEEL_SCROLL_MULTIPLIER,
                          sanitize_wheel_scroll_multiplier)
from .dialogutil import (ensure_dialog_on_screen,
                         make_dialog_resizable, resize_dialog_clamped,
                         resolve_captured_geometry,
                         sanitize_dialog_size,
                         sanitize_splitter_width, scrollable_page)



class SettingsDialog(QDialog):
    """設定ダイアログ（左ツリー＋右ページ）。

    分類は実装都合ではなく、ユーザーの作業と対象画面への
    マッピングで決める（D・A・ノーマン: 可視性／マッピング／
    一貫性）。新しい設定は、まず下の PAGE_ORDER のどこに
    属するか決めてから足す。属する場所が無いときだけ、
    作業名のカテゴリ／ページを新設する。

    [閲覧] テーマとスキン/スレ表示/スレ一覧/文字サイズ/
           色・フォント/タブ色/画像・動画/サムネイル
    [書く] 書き込み/校正/アカウント
    [見つける・隠す] あぼーん/検索・抽出
    [操作] タブとペイン/マウスとスクロール/メニュー/
           キーコンフィグ/外部コマンド
    [データと接続] 起動・復元/保存場所と接続/ログ削除/
                   バックアップ/Janeからインポート
    """

    # ツリーの表示順はこの表が正。ページ生成の順序と切り離す
    # ことで、生成コードの都合で分類が崩れないようにする
    PAGE_ORDER = (
        ("閲覧", ("テーマとスキン", "スレ表示", "スレ一覧",
                  "文字サイズ", "色・フォント", "タブ色",
                  "画像・動画", "サムネイル")),
        ("書く", ("書き込み", "校正", "アカウント")),
        ("見つける・隠す", ("あぼーん", "検索・抽出")),
        ("操作", ("タブとペイン", "マウスとスクロール",
                  "メニュー", "キーコンフィグ", "外部コマンド")),
        ("データと接続", ("起動・復元", "保存場所と接続",
                          "ログ削除", "バックアップ",
                          "Janeからインポート")),
    )

    COLUMNS = THREAD_COLUMNS

    def __init__(self, parent, settings: Settings, window=None):
        super().__init__(parent)
        # QWidget.window() を隠さないよう別名で持つ
        self._owner_window = window
        self.setWindowTitle("設定")
        # リサイズ可能（最大化・最小化・サイズグリップ付き）。
        # 前回の大きさで開き、画面より大きくはしない
        make_dialog_resizable(self, minimum=(520, 360))
        self._initial_dialog_size = sanitize_dialog_size(
            getattr(settings, "settings_dialog_size", None))
        resize_dialog_clamped(
            self, self._initial_dialog_size, minimum=(520, 360))
        self._initial_tree_width = sanitize_splitter_width(
            getattr(settings, "settings_dialog_tree_width", None))
        # 表示直後の実サイズ（画面クランプ後の値）。未変更で
        # 閉じたら保存値を浸食しないよう capture_geometry で使う
        self._shown_size = None
        self._shown_tree_width = None
        from PySide6.QtWidgets import QStackedWidget
        self.tree = QTreeWidget(self)
        self.tree.setHeaderHidden(True)
        # 固定幅にせずスプリッタで調整できるようにする
        self.tree.setMinimumWidth(110)
        self.pages = QStackedWidget(self)
        self.pages.setMinimumSize(0, 0)
        self.pages.setSizePolicy(QSizePolicy.Policy.Expanding,
                                 QSizePolicy.Policy.Expanding)
        self._page_index: dict[str, int] = {}

        self._page_keywords: dict[str, str] = {}

        def add_page(category: str, name: str, widget: QWidget,
                     scroll: bool = True) -> None:
            # 長いページはスクロールさせる（中身の最小サイズで
            # ダイアログ全体が小さくできなくなるのを防ぐ）。
            # 色・フォント／タブ色はページ内にスクロール済み
            # 検索でページ名だけでなく項目名でも見つかるよう、
            # ページ内の表示文言を検索語として集める（可視性）
            texts = [category, name]
            for child in widget.findChildren(QWidget):
                for attr in ("text", "placeholderText", "toolTip"):
                    getter = getattr(child, attr, None)
                    if callable(getter):
                        try:
                            value = getter()
                        except Exception:  # noqa: BLE001
                            value = ""
                        if value:
                            texts.append(str(value))
            if scroll:
                widget = scrollable_page(widget)
            index = self.pages.addWidget(widget)
            key = f"{category}/{name}"
            self._page_index[key] = index
            self._page_keywords[key] = " ".join(texts).lower()

        def section(text: str) -> QLabel:
            # ページ内のまとまりを見出しで示す（マッピング）
            label = QLabel(text, self)
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            return label

        def form_page(rows, description: str = "") -> QWidget:
            page = QWidget(self)
            form = QFormLayout(page)
            # 長い説明文が1行のまま最小幅を押し広げないよう折り返す
            form.setRowWrapPolicy(
                QFormLayout.RowWrapPolicy.WrapLongRows)
            if description:
                # 何を決めるページか先に示す（可視性・フィードバック）
                form.addRow(QLabel(description, self))
            for label, widget in rows:
                if label:
                    form.addRow(label, widget)
                else:
                    form.addRow(widget)
            return page

        # [データと接続] 起動・復元／[閲覧] スレ表示／[データと接続] ログ削除
        self.restore_check = QCheckBox(
            "前回開いていた板・スレを復元する", self)
        self.restore_check.setChecked(settings.restore_session)
        self.restore_position_check = QCheckBox(
            "スレを開いたとき前回の閲覧位置へ移動する",
            self)
        self.restore_position_check.setChecked(
            settings.restore_view_position)
        self.sound_check = QCheckBox("スレッド更新時に効果音を鳴らす", self)
        self.sound_check.setChecked(settings.sound_on_update)
        self.embed_check = QCheckBox(
            "画像・動画サムネイルを埋め込む", self)
        self.embed_check.setChecked(settings.embed_images)
        self.res_url_prefetch_check = QCheckBox(
            "レス番付きURLのホバーで未取得のスレを先読みする", self)
        self.res_url_prefetch_check.setChecked(
            getattr(settings, "res_url_popup_prefetch", True)
            is not False)
        from .popupsize import id_popup_max_res as _id_popup_max_res
        _id_max_res = _id_popup_max_res(settings)
        self.id_popup_max_res_spin = QSpinBox(self)
        self.id_popup_max_res_spin.setRange(1, 20)
        self.id_popup_max_res_spin.setSuffix(" レス（既定7）")
        self.id_popup_max_res_spin.setValue(_id_max_res)
        self.log_delete_confirm_check = QCheckBox(
            "ログ削除の前に確認する", self)
        self.log_delete_confirm_check.setChecked(
            getattr(settings, "log_delete_confirm", True)
            is not False)
        self.log_delete_image_cache_check = QCheckBox(
            "ログ削除のときにそのスレの画像・"
            "サムネイルキャッシュも削除する", self)
        self.log_delete_image_cache_check.setChecked(
            getattr(settings,
                    "log_delete_include_image_cache", False)
            is True)
        self.log_clean_confirm_check = QCheckBox(
            "ログ一括削除の前に確認する", self)
        self.log_clean_confirm_check.setChecked(
            getattr(settings, "log_clean_confirm", True)
            is not False)
        self.theme_combo = QComboBox(self)
        from .theme import THEME_LABELS as _THEME_LABELS
        from .theme import THEME_ORDER as _THEME_ORDER
        self.theme_combo.addItems(
            [_THEME_LABELS[name] for name in _THEME_ORDER])
        self.theme_combo.setCurrentIndex(
            _THEME_ORDER.index(settings.theme)
            if settings.theme in _THEME_ORDER else 0)
        add_page("データと接続", "起動・復元", form_page([
            ("", self.restore_check),
            ("", self.restore_position_check),
            ("", QLabel(
                "開いていたタブと閲覧位置は操作のたびに保存されます。上の2つは、次回開くか・位置へ移動するかだけを決めます。オフの間の状態も記録されます。", self)),
            ("", section("通知")),
            ("", self.sound_check)],
            "起動したときに前回の続きから開くかどうかを決めます。"))
        add_page("閲覧", "スレ表示", form_page([
            ("", section("埋め込みと先読み")),
            ("", self.embed_check),
            ("", self.res_url_prefetch_check),
            ("", QLabel(
                "レス番付きURLにマウスを乗せると、そのレスを表示します。オフのときは取得済みのスレだけ表示します。クリックではそのレスへ移動します。",
                self)),
            ("", section("ポップアップ")),
            ("IDポップアップの最大表示レス数",
             self.id_popup_max_res_spin),
            ("", QLabel(
                "IDポップアップに表示する上限です。件数が収まるよう文字と行間を自動で縮め、入りきらない分はスクロールします。",
                self))],
            "スレ欄の中身の見せ方を決めます。サムネイルの大きさや上限は「サムネイル」で決めます。"))
        add_page("データと接続", "ログ削除", form_page([
            ("", self.log_delete_confirm_check),
            ("", self.log_delete_image_cache_check),
            ("", self.log_clean_confirm_check),
            ("", QLabel(
                "オフにすると確認なしで削除し、結果をステータスバーに表示します。ログ削除と一括削除は別々に切り替えられます。一括削除では、最後に選んだ削除内容で実行されます。",
                self))],
            "削除は取り消せないため、確認を出すかどうかを決めます。"))

        # [データと接続] バックアップ（config/ 一式の世代管理）
        from .backup import sanitize_keep as _sanitize_keep
        self.backup_auto_check = QCheckBox(
            "設定を変更するたびに自動でバックアップする", self)
        self.backup_auto_check.setChecked(
            getattr(settings, "backup_auto_enabled", True)
            is not False)
        self.backup_periodic_check = QCheckBox(
            "日次・週次・月次でもバックアップする", self)
        self.backup_periodic_check.setChecked(
            getattr(settings, "backup_periodic_enabled", True)
            is not False)
        self.backup_interval_spin = QSpinBox(self)
        self.backup_interval_spin.setRange(0, 1440)
        self.backup_interval_spin.setSuffix(" 分（既定1、0で制限なし）")
        _interval = getattr(
            settings, "backup_auto_interval_minutes", 1)
        self.backup_interval_spin.setValue(
            _interval if isinstance(_interval, int)
            and not isinstance(_interval, bool)
            and 0 <= _interval <= 1440 else 1)
        self.backup_keep_spins = {}
        _keep_rows = []
        for _kind, _label, _attr in (
                ("manual", "手動で残す世代数", "backup_keep_manual"),
                ("auto", "自動で残す世代数",
                 "backup_keep_auto"),
                ("daily", "日次で残す世代数", "backup_keep_daily"),
                ("weekly", "週次で残す世代数",
                 "backup_keep_weekly"),
                ("monthly", "月次で残す世代数",
                 "backup_keep_monthly")):
            _spin = QSpinBox(self)
            _spin.setRange(1, 100)
            _spin.setValue(_sanitize_keep(
                getattr(settings, _attr, None), _kind))
            self.backup_keep_spins[_attr] = _spin
            _keep_rows.append((_label, _spin))
        from .credentials import (BACKUP_LABELS, BACKUP_VALUES,
                                  sanitize_backup_policy)
        self.backup_credential_combo = QComboBox(self)
        for _value in BACKUP_VALUES:
            self.backup_credential_combo.addItem(
                BACKUP_LABELS[_value], _value)
        self.backup_credential_combo.setCurrentIndex(
            BACKUP_VALUES.index(sanitize_backup_policy(
                getattr(settings, "backup_credential_policy",
                        "exclude"))))
        self.backup_legacy_button = QPushButton(
            "平文入りの可能性がある旧バックアップを整理…", self)
        self.backup_legacy_button.clicked.connect(
            self._cleanup_legacy_backups)
        add_page("データと接続", "バックアップ", form_page([
            ("", self.backup_auto_check),
            ("", self.backup_periodic_check),
            ("自動バックアップの最短間隔", self.backup_interval_spin),
            ("認証情報の含め方", self.backup_credential_combo),
            *_keep_rows,
            ("", self.backup_legacy_button),
            ("", QLabel(
                "設定フォルダ一式を config/backups/ に保存します（ログは含みません）。既定では認証情報を除外します。平文入りは手動作成時の警告確認後だけです。復元後は再起動が必要です。", self))]))

        # [データと接続] インポート（既存Janeフォルダから取り込む）
        self.jane_import_path = QLineEdit(self)
        self.jane_import_path.setPlaceholderText(
            "Jane / Jane Style / JaneXeno のフォルダ")
        self.jane_import_browse = QPushButton("フォルダを選ぶ…", self)
        self.jane_import_browse.clicked.connect(
            self._browse_jane_import)
        self.jane_import_scan = QPushButton(
            "取り込めるものを確認", self)
        self.jane_import_scan.clicked.connect(
            self._scan_jane_import)
        self.jane_import_checks = {}
        _import_check_row = QHBoxLayout()
        from .janeimport import CATEGORY_LABELS as _IMPORT_LABELS
        for _category, _label in _IMPORT_LABELS.items():
            _check = QCheckBox(_label, self)
            _check.setChecked(True)
            self.jane_import_checks[_category] = _check
            _import_check_row.addWidget(_check)
        _import_check_row.addStretch(1)
        _import_checks_widget = QWidget(self)
        _import_checks_widget.setLayout(_import_check_row)
        self.jane_import_plan_text = QPlainTextEdit(self)
        self.jane_import_plan_text.setReadOnly(True)
        self.jane_import_plan_text.setPlaceholderText(
            "フォルダを選んで「取り込めるものを確認」を押すと、"
            "件数と上書きの有無がここに出ます。")
        self.jane_import_plan_text.setMinimumHeight(120)
        self.jane_import_button = QPushButton(
            "確認した内容でインポート…", self)
        self.jane_import_button.setEnabled(False)
        self.jane_import_button.clicked.connect(
            self._run_jane_import)
        self._jane_import_plan = None
        self._jane_import_running = False
        _import_path_row = QHBoxLayout()
        _import_path_row.addWidget(self.jane_import_path, 1)
        _import_path_row.addWidget(self.jane_import_browse)
        _import_path_row.addWidget(self.jane_import_scan)
        _import_path_widget = QWidget(self)
        _import_path_widget.setLayout(_import_path_row)
        add_page("データと接続", "Janeからインポート", form_page([
            ("Janeフォルダ", _import_path_widget),
            ("取り込むもの", _import_checks_widget),
            ("", self.jane_import_plan_text),
            ("", self.jane_import_button),
            ("", QLabel(
                "現在のプロファイルへ取り込みます。元は変更せず、"
                "上書き前には退避を取り、既存ログは上書きしません。"
                "Jane2ch.ini・タブ・既読位置は取り込みません。",
                self))]))

        # [書く] 書き込み
        self.default_name = QLineEdit(settings.default_name, self)
        self.default_mail = QLineEdit(settings.default_mail, self)
        # 未変更のままOKしたときに、片側だけ空／両方空の全体
        # 固定を無言で解除しないよう開いた時点の値を覚える
        self._initial_global_fixed = (
            settings.default_name, settings.default_mail,
            bool(getattr(settings, "global_fixed_set", False)))
        self.kakikomi_check = QCheckBox(
            "書き込み履歴を kakikomi.txt に保存する", self)
        self.kakikomi_check.setChecked(settings.record_kakikomi)
        self.memo_panel_check = QCheckBox(
            "下書きをメモ欄で開く",
            self)
        self.memo_panel_check.setChecked(
            getattr(settings, "memo_panel_enabled", False) is True)
        self.post_target_confirm_check = QCheckBox(
            "表示中のスレと違うスレへ書き込む前に確認する"
            "（誤爆防止）", self)
        self.post_target_confirm_check.setChecked(
            getattr(settings, "post_target_confirm", True)
            is not False)
        # 簡易校正（textlint相当の警告のみ。投稿は止めない）
        from .proofread import RULES, sanitize_proofread_rules
        self.proofread_check = QCheckBox(
            "簡易校正を使う", self)
        self.proofread_check.setToolTip(
            "オフにすると校正欄とハイライトが消えます。")
        self.proofread_check.setChecked(
            getattr(settings, "proofread_enabled", True)
            is not False)
        _proof_rules = sanitize_proofread_rules(
            getattr(settings, "proofread_rules", None))
        self.proofread_rule_checks = {}
        for _rule, _label in RULES:
            _check = QCheckBox(_label, self)
            _check.setChecked(_proof_rules[_rule])
            self.proofread_rule_checks[_rule] = _check
        from .proofread import sanitize_long_sentence_limit
        self.proofread_long_sentence_limit = QSpinBox(self)
        self.proofread_long_sentence_limit.setRange(50, 1000)
        self.proofread_long_sentence_limit.setSingleStep(10)
        self.proofread_long_sentence_limit.setSuffix(
            " 文字（既定200）")
        self.proofread_long_sentence_limit.setValue(
            sanitize_long_sentence_limit(getattr(
                settings, "proofread_long_sentence_limit", 200)))
        self.wait_adjust = QSpinBox(self)
        self.wait_adjust.setRange(0, 600)
        self.wait_adjust.setValue(settings.write_wait_adjust)
        add_page("書く", "書き込み", form_page([
            ("固定ハンドルの名前（全体）", self.default_name),
            ("固定ハンドルのメール（全体）", self.default_mail),
            ("", self.kakikomi_check),
            ("", self.post_target_confirm_check),
            ("", QLabel(
                "投稿先が表示中のスレ（スレ立てでは板）と違うときだけ、投稿先を示して確認します。",
                self)),
            ("", self.memo_panel_check),
            ("", QLabel(
                "スレを見ながら書けるメモ欄で下書きを開きます。ステータスバーのクリックで開閉、Shift+クリックでレス下書き、Ctrl+右クリックでスレ立て下書きです。閉じても下書きは残ります。", self)),
            ("Sambaカウント補正（秒）", self.wait_adjust),
            ("", QLabel(
                "メールに sage と入れると sage 投稿になります。名前・メールを両方空にして保存すると、全体の固定は解除されます。", self))]))

        # [書く] 校正（書き込みページの奥に埋もれて見つけにくかった
        # ため専用ページ。オン／オフはここが正で、スレメニューと
        # 校正欄の「オフにする」も同じ設定を切り替える）
        def _sync_proofread_controls(checked=None):
            on = self.proofread_check.isChecked()
            for check in self.proofread_rule_checks.values():
                check.setEnabled(on)
            self.proofread_long_sentence_limit.setEnabled(on)
        # toggled は QCheckBox の実在シグナル
        self.proofread_check.toggled.connect(
            _sync_proofread_controls)
        _sync_proofread_controls()
        add_page("書く", "校正", form_page([
            ("", self.proofread_check),
            ("", QLabel(
                "オフにすると校正欄とハイライトが消えます。スレメニューの「簡易校正」でも切り替えられます。", self)),
            ("", QLabel(
                "誤字・表記ゆれ、二重助詞、ら抜き、括弧の対応、長文などを指摘します。警告のみで、投稿は止めません。", self)),
            *[("校正ルール", check)
              for check in self.proofread_rule_checks.values()],
            ("長文とみなす文字数",
             self.proofread_long_sentence_limit),
            ("", QLabel(
                "この文字数を超えた文を指摘します。改行も文の区切りとして扱います。", self))]))

        # [書く] アカウント
        self.account_id = QLineEdit(settings.account_id, self)
        self.account_password = QLineEdit(settings.account_password, self)
        self.account_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.session_id = QLineEdit(settings.session_id, self)
        self.be_mail = QLineEdit(settings.be_mail, self)
        self.be_password = QLineEdit(settings.be_password, self)
        self.be_confirm = QCheckBox("BEで書き込む前に確認する", self)
        self.be_confirm.setChecked(settings.be_confirm)
        self.be_checkout = QSpinBox(self)
        self.be_checkout.setRange(0, 1440)
        self.be_checkout.setSuffix(" 分（0=無効）")
        self.be_checkout.setValue(settings.be_checkout_minutes)
        self.be_password.setEchoMode(QLineEdit.EchoMode.Password)
        from .credentials import (STORAGE_LABELS, STORAGE_VALUES,
                                  sanitize_storage)
        self.credential_storage_combo = QComboBox(self)
        for _value in STORAGE_VALUES:
            self.credential_storage_combo.addItem(
                STORAGE_LABELS[_value], _value)
        self.credential_storage_combo.setCurrentIndex(
            STORAGE_VALUES.index(sanitize_storage(
                getattr(settings, "credential_storage", "session"))))
        self.be_import_button = QPushButton(
            "BEIDList.txt をインポート…", self)
        self.be_import_button.clicked.connect(
            self._import_be_list)
        self._imported_be_accounts = list(getattr(
            settings, "_session_be_accounts", []) or [])
        add_page("書く", "アカウント", form_page([
            ("UPLIFTメール", self.account_id),
            ("UPLIFTパスワード", self.account_password),
            ("UPLIFT sid（手動）", self.session_id),
            ("BEメール", self.be_mail),
            ("BEパスワード", self.be_password),
            ("認証情報の保存", self.credential_storage_combo),
            ("", self.be_import_button),
            ("書き込み前の確認", self.be_confirm),
            ("自動チェックアウト", self.be_checkout),
            ("", QLabel(
                "既定では認証情報を保存しません（セッション中のみ）。"
                "OS保護は同一Windowsユーザーだけが復号できます。"
                "平文保存は非推奨です。UPLIFTのsidは通常"
                "自動取得します（手動sidは予備）。",
                self))]))

        # [見つける・隠す] あぼーん
        self.transparent_check = QCheckBox(
            "透明あぼーん（痕跡なく非表示）", self)
        self.transparent_check.setChecked(settings.ng_transparent)
        self.ng_chain_check = QCheckBox(
            "連鎖NG（返信したレスもあぼーん）", self)
        self.ng_chain_check.setChecked(
            settings.ng_chain_enabled is not False)
        self.ng_chain_depth = QSpinBox(self)
        self.ng_chain_depth.setRange(0, 10)
        self.ng_chain_depth.setSpecialValueText("無制限")
        self.ng_chain_depth.setSuffix(" 段まで")
        from .ng import sanitize_chain_depth
        self.ng_chain_depth.setValue(
            sanitize_chain_depth(settings.ng_chain_depth))
        self.ng_chain_depth.setEnabled(
            self.ng_chain_check.isChecked())
        self.ng_chain_check.toggled.connect(
            self.ng_chain_depth.setEnabled)
        self.image_mosaic_ng_url_check = QCheckBox(
            "NG URLに当たる画像にモザイクを掛ける", self)
        self.image_mosaic_ng_url_check.setChecked(
            getattr(settings, "image_mosaic_ng_url", True)
            is not False)
        self.image_mosaic_ng_url_check.setToolTip(
            "画像URL右クリックやNG管理で登録したドメイン／"
            "パターンに当たる画像だけを伏せます。"
            "クリックするとその画像だけ解除できます")
        ng_button = QPushButton("NG管理を開く", self)
        ng_button.clicked.connect(
            lambda: window.manage_ng() if window else None)
        add_page("見つける・隠す", "あぼーん", form_page([
            ("", self.transparent_check),
            ("", self.ng_chain_check),
            ("連鎖の深さ", self.ng_chain_depth),
            ("", QLabel(
                "1で直接の返信まで、2以上でその先の返信まで伏せます。重要レスは伏せず、連鎖もそこで止まります。",
                self)),
            ("", self.image_mosaic_ng_url_check),
            ("", QLabel(
                "NG URLは画像だけを伏せ、レス自体はあぼーんしません。登録は画像右クリック→「URLをNGに追加」からもできます。",
                self)),
            ("", ng_button)]))

        # [データと接続] 保存場所と接続
        self.proxy_url = QLineEdit(settings.proxy_url, self)
        self.proxy_url.setPlaceholderText("http://127.0.0.1:8080")
        self.external_browser = QLineEdit(settings.external_browser, self)
        self.external_browser.setPlaceholderText(
            r"C:\Program Files\...\chrome.exe（空=既定ブラウザ）")
        self.log_dir_path = QLineEdit(settings.log_dir_path, self)
        self.skin_path = QLineEdit(settings.skin_path, self)
        self.skin_path.setPlaceholderText(
            "空欄で既定のスキン（保存で即反映）")
        self.log_dir_path.setPlaceholderText(
            "空欄で実行ファイル直下の Logs（再起動後に反映。"
            "Jane の Logs フォルダや Jane フォルダ自体でも可）")
        self.image_cache_path = QLineEdit(settings.image_cache_path, self)
        self.image_cache_path.setPlaceholderText(
            "空欄でログフォルダ内の VwCache")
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

        # 設定・状態ファイルの置き場（configフォルダ）の表示と
        # 開くボタン。手編集するファイル（MenuConfig.ini 等）の
        # 場所が分かるようにする
        config_dir = getattr(window, "config_dir", None)
        profile_name = getattr(window, "profile_name", "")
        profile_prefix = (
            f"プロファイル「{profile_name}」: "
            if profile_name else "")
        self.config_dir_label = QLabel(
            profile_prefix
            + (str(config_dir) if config_dir else "config"), self)
        self.config_dir_label.setWordWrap(True)
        config_row = QWidget(self)
        config_layout = QHBoxLayout(config_row)
        config_layout.setContentsMargins(0, 0, 0, 0)
        config_layout.addWidget(self.config_dir_label, 1)
        open_config = QPushButton("開く", config_row)
        open_config.setEnabled(bool(config_dir))

        def _open_config_dir(_checked=False, path=config_dir):
            if not path:
                return
            from pathlib import Path

            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            Path(path).mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(path)))

        open_config.clicked.connect(_open_config_dir)
        config_layout.addWidget(open_config)
        portable_note = QLabel(
            "設定とログは実行ファイル直下に保存されます。プロファイルの作成・切り替えは「ツール→プロファイル」から。旧データを移す場合は config/ と Logs/ へ手動でコピーしてください。", self)
        portable_note.setWordWrap(True)
        log_dir_note = QLabel(
            "既存Janeの Logs を指定しても、過去ログは既定では"
            "スレ一覧に出ません。スレ覧→「スレ一覧に過去ログも"
            "表示する」をオンにしてください（ログフォルダの"
            "変更は再起動後に反映されます）。", self)
        log_dir_note.setWordWrap(True)
        add_page("データと接続", "保存場所と接続", form_page([
            ("", section("保存場所")),
            ("設定フォルダ", config_row),
            ("保存場所", portable_note),
            ("ログフォルダのパス",
             with_browse(self.log_dir_path, directory=True)),
            ("", log_dir_note),
            ("画像キャッシュフォルダ",
             with_browse(self.image_cache_path, directory=True)),
            ("", section("接続と外部連携")),
            ("Proxy", self.proxy_url),
            ("外部ブラウザのパス", with_browse(self.external_browser))],
            "設定・ログの置き場と、外部へつなぐ方法を決めます。"))

        # [操作] 外部コマンド（command.dat 編集）
        from .commandedit_ui import CommandEditorPage
        self.command_editor = CommandEditorPage(
            self, getattr(window, "config_dir", None))
        add_page("操作", "外部コマンド", self.command_editor)

        # [操作] キーコンフィグ（keyconf.ini 編集）
        from .keyconfedit_ui import KeyConfEditorPage
        self.keyconf_editor = KeyConfEditorPage(
            self, getattr(window, "config_dir", None))
        add_page("操作", "キーコンフィグ", self.keyconf_editor)

        # [閲覧] スレ一覧
        self.column_checks: dict[str, QCheckBox] = {}
        column_rows = []
        for col in self.COLUMNS:
            check = QCheckBox(col, self)
            check.setChecked(col not in settings.hidden_columns)
            check.setEnabled(col != "タイトル")
            self.column_checks[col] = check
            column_rows.append(("", check))
        self.new_thread_mark_hours = QSpinBox(self)
        self.new_thread_mark_hours.setRange(1, 24 * 30)
        self.new_thread_mark_hours.setSuffix(" 時間以内（既定24）")
        self.new_thread_mark_hours.setValue(sanitize_new_mark_hours(
            getattr(settings, "new_thread_mark_hours", 24)))
        column_rows.append(
            ("！マーク（作成から）", self.new_thread_mark_hours))
        # dat落ちした過去ログ（ローカルdat）を現行スレと
        # 一緒にスレ一覧へ出す。過去ログだけのタブは
        # スレ覧メニュー／右クリックから開く
        self.show_past_logs_check = QCheckBox(
            "スレ一覧に過去ログ（dat落ち）も表示する", self)
        self.show_past_logs_check.setChecked(
            getattr(settings, "show_past_logs_in_list", False)
            is True)
        column_rows.append(("", self.show_past_logs_check))
        column_rows.append(("", QLabel(
            "過去ログも通常のスレと同じ見た目で表示します。", self)))
        # 勢い着色（閾値以上の勢いセルを着色＋太字）
        self.momentum_highlight_check = QCheckBox(
            "勢いの大きいスレを着色する", self)
        self.momentum_highlight_check.setChecked(
            getattr(settings, "momentum_highlight_enabled", True)
            is not False)
        self.momentum_highlight_threshold = QSpinBox(self)
        self.momentum_highlight_threshold.setRange(
            0, MAX_MOMENTUM_THRESHOLD)
        self.momentum_highlight_threshold.setSuffix(
            " 以上（既定10000）")
        self.momentum_highlight_threshold.setValue(
            sanitize_momentum_threshold(getattr(
                settings, "momentum_highlight_threshold", 10000)))
        self._momentum_highlight_color = sanitize_momentum_color(
            getattr(settings, "momentum_highlight_color", ""))
        momentum_color_row = QWidget(self)
        momentum_color_layout = QHBoxLayout(momentum_color_row)
        momentum_color_layout.setContentsMargins(0, 0, 0, 0)
        self.momentum_highlight_color_button = QPushButton(
            self._momentum_highlight_color, momentum_color_row)
        self.momentum_highlight_preview = QLabel(
            "12345.6", momentum_color_row)

        def refresh_momentum_preview() -> None:
            self.momentum_highlight_color_button.setText(
                self._momentum_highlight_color)
            self.momentum_highlight_preview.setStyleSheet(
                f"color:{self._momentum_highlight_color};"
                "font-weight:bold")
            enabled = self.momentum_highlight_check.isChecked()
            self.momentum_highlight_threshold.setEnabled(enabled)
            self.momentum_highlight_color_button.setEnabled(enabled)
            self.momentum_highlight_preview.setEnabled(enabled)

        def pick_momentum_color(_checked: bool = False) -> None:
            from PySide6.QtGui import QColor
            from PySide6.QtWidgets import QColorDialog
            color = QColorDialog.getColor(
                QColor(self._momentum_highlight_color), self,
                "着色の色を選択")
            if color.isValid():
                self._momentum_highlight_color = \
                    sanitize_momentum_color(color.name())
                refresh_momentum_preview()

        self.momentum_highlight_color_button.clicked.connect(
            pick_momentum_color)
        self.momentum_highlight_check.toggled.connect(
            lambda _checked: refresh_momentum_preview())
        momentum_color_layout.addWidget(
            self.momentum_highlight_color_button)
        momentum_color_layout.addWidget(
            self.momentum_highlight_preview)
        momentum_color_layout.addStretch(1)
        refresh_momentum_preview()
        column_rows.append(("", self.momentum_highlight_check))
        column_rows.append(
            ("着色する勢いの下限", self.momentum_highlight_threshold))
        column_rows.append(
            ("着色の色", momentum_color_row))
        column_rows.append(("", QLabel(
            "下限以上の勢いを着色して太字にします（お気に入りでも同様）。", self)))
        column_rows.append(("", QLabel(
            "「最終書込（推定）」はレス数の増加から推定した時刻です。")))
        column_rows.append(("", QLabel(
            "列幅は見出しの境界をドラッグして変えられます。タイトル列は境界のダブルクリックで自動幅に戻ります。")))
        add_page("閲覧", "スレ一覧", form_page(column_rows, "スレ一覧の列と、目立たせる条件を決めます。"))

        # [閲覧] 文字サイズ／テーマとスキン、[操作] タブとペイン等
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
        # タブの固定幅・高さpx（板／スレ別、0=自動）。右クリック
        # 「タブ固定幅・サイズの設定…」と同じ値を共有し、
        # 固定幅では多段タブのボタンが同じ幅でそろう
        from .tabsize import (MAX_TAB_HEIGHT, MAX_TAB_WIDTH,
                              sanitize_tab_height,
                              sanitize_tab_width)

        def tab_size_spin(value, maximum, sanitize, step=1):
            spin = QSpinBox(self)
            spin.setRange(0, maximum)
            spin.setSingleStep(step)
            spin.setSuffix(" px")
            spin.setSpecialValueText("自動")
            spin.setValue(sanitize(value))
            # 下限未満（幅1〜39等）は実効値へ寄るので、
            # 入力確定時に表示もそろえる（入力途中は寄せない）
            def snap(spin=spin, sanitize=sanitize):
                spin.setValue(sanitize(spin.value()))
            spin.editingFinished.connect(snap)
            return spin

        self.board_tab_width = tab_size_spin(
            getattr(settings, "board_tab_width", 0),
            MAX_TAB_WIDTH, sanitize_tab_width, step=10)
        self.board_tab_height = tab_size_spin(
            getattr(settings, "board_tab_height", 0),
            MAX_TAB_HEIGHT, sanitize_tab_height)
        self.thread_tab_width = tab_size_spin(
            getattr(settings, "thread_tab_width", 0),
            MAX_TAB_WIDTH, sanitize_tab_width, step=10)
        self.thread_tab_height = tab_size_spin(
            getattr(settings, "thread_tab_height", 0),
            MAX_TAB_HEIGHT, sanitize_tab_height)
        # 色・フォントの領域サイズが表示サイズと同値（Ctrl+ホイール
        # 同期等）のまま表示サイズだけ変えたら、領域側も追随させる
        # ための初期値（apply_to で使う）
        self._initial_font_sizes = {
            "font_size": settings.font_size,
            "font_size_board": settings.font_size_board,
            "font_size_list": settings.font_size_list,
            "font_size_board_tab": settings.font_size_board_tab,
            "font_size_thread_tab": settings.font_size_thread_tab,
        }
        self.wheel_scroll_multiplier = QDoubleSpinBox(self)
        self.wheel_scroll_multiplier.setRange(
            MIN_WHEEL_SCROLL_MULTIPLIER,
            MAX_WHEEL_SCROLL_MULTIPLIER)
        self.wheel_scroll_multiplier.setDecimals(1)
        self.wheel_scroll_multiplier.setSingleStep(0.5)
        self.wheel_scroll_multiplier.setSuffix(" 倍")
        # スピンは小数1桁表示なので、手編集した 2.37倍等は
        # 表示上2.4に丸まる。触らずOKしたときに無言で値を
        # 変えないよう初期値を控える（apply_to で使う）
        self._initial_wheel_scroll_multiplier = \
            sanitize_wheel_scroll_multiplier(
                getattr(settings, "wheel_scroll_multiplier", 1.0))
        self.wheel_scroll_multiplier.setValue(
            self._initial_wheel_scroll_multiplier)
        # 触ったかどうかは丸め値の比較でなく変更通知で見る
        # （0.95等の .x5 値は Qt と Python で丸め先が食い違い、
        # 比較方式だと触らずOKでも値が変わる。丸め先の値を
        # 明示入力した場合も変更として扱う）
        self._wheel_scroll_multiplier_dirty = False

        def _mark_multiplier_dirty(*_args) -> None:
            self._wheel_scroll_multiplier_dirty = True

        self.wheel_scroll_multiplier.valueChanged.connect(
            _mark_multiplier_dirty)
        self.wheel_scroll_multiplier.lineEdit().textEdited.connect(
            _mark_multiplier_dirty)
        # タブバー上のホイール操作（板・スレ・画像／動画タブ共通）
        from .tabwheel import tab_wheel_settings as _tab_wheel
        _wheel_on, _wheel_reverse, _middle_close = _tab_wheel(settings)
        self.tab_wheel_switch_check = QCheckBox(
            "タブバーのホイールでタブを切り替える",
            self)
        self.tab_wheel_switch_check.setChecked(_wheel_on)
        self.tab_wheel_direction_combo = QComboBox(self)
        self.tab_wheel_direction_combo.addItem(
            "下へ回すと次のタブ", False)
        self.tab_wheel_direction_combo.addItem(
            "下へ回すと前のタブ", True)
        self.tab_wheel_direction_combo.setCurrentIndex(
            1 if _wheel_reverse else 0)
        self.tab_wheel_direction_combo.setEnabled(_wheel_on)
        self.tab_wheel_switch_check.toggled.connect(
            self.tab_wheel_direction_combo.setEnabled)
        self.tab_middle_click_close_check = QCheckBox(
            "タブの中クリックで閉じる", self)
        self.tab_middle_click_close_check.setChecked(_middle_close)
        from .tabwheel import tab_middle_click_restore_closed
        self.tab_middle_click_restore_check = QCheckBox(
            "タブバーの空きを中クリックして閉じたタブを開く", self)
        self.tab_middle_click_restore_check.setChecked(
            tab_middle_click_restore_closed(settings))
        # 板一覧の左端ホバー自動開閉とピン留め（固定表示）
        self.board_edge_hover_check = QCheckBox(
            "板一覧を左端ホバーで開閉する", self)
        self.board_edge_hover_check.setChecked(
            getattr(settings, "board_list_edge_hover", True)
            is not False)
        self.board_pin_check = QCheckBox(
            "板一覧を固定表示する",
            self)
        self.board_pin_check.setChecked(
            getattr(settings, "board_list_pinned", False) is True)
        # スレタブ分割・ドラッグ移動
        self.split_tab_drag_check = QCheckBox(
            "スレタブをドラッグして反対側へ移動・並べ替え", self)
        self.split_tab_drag_check.setChecked(
            getattr(settings, "split_tab_drag", True) is not False)
        self.split_drop_to_split_check = QCheckBox(
            "端へドロップして分割する", self)
        self.split_drop_to_split_check.setChecked(
            getattr(settings, "split_drop_to_split", True)
            is not False)
        self.split_remember_ratio_check = QCheckBox(
            "分割の比率を覚える", self)
        self.split_remember_ratio_check.setChecked(
            getattr(settings, "split_remember_ratio", True)
            is not False)
        from .splitdrag import sanitize_ratio_percent
        self.split_default_ratio = QSpinBox(self)
        self.split_default_ratio.setRange(20, 80)
        self.split_default_ratio.setSuffix(" %")
        self.split_default_ratio.setValue(sanitize_ratio_percent(
            getattr(settings, "split_default_ratio_percent", 50)))
        self.find_extract_new_tab_check = QCheckBox(
            "検索の抽出を別タブで開く", self)
        self.find_extract_new_tab_check.setChecked(
            getattr(settings, "find_extract_in_new_tab", False)
            is True)
        self.skin_name = QLineEdit(settings.skin_name, self)
        self.skin_name.setPlaceholderText(
            "default で既定のスキン（保存で即反映）")
        add_page("閲覧", "文字サイズ", form_page([
            ("スレ欄", self.font_size),
            ("板一覧", self.font_size_board),
            ("スレ一覧", self.font_size_list),
            ("板タブ", self.font_size_board_tab),
            ("スレタブ", self.font_size_thread_tab)],
            "画面の場所ごとに文字の大きさを決めます。種類や色は「色・フォント」で決めます。"))
        add_page("閲覧", "テーマとスキン", form_page([
            ("テーマ", self.theme_combo),
            ("スキン名", self.skin_name),
            ("スキンフォルダ",
             with_browse(self.skin_path, directory=True))],
            "全体の配色と、スレ表示の見た目を決めます。保存で即反映されます。"))
        add_page("操作", "タブとペイン", form_page([
            ("", section("タブの大きさ")),
            ("板タブの固定幅", self.board_tab_width),
            ("板タブの高さ", self.board_tab_height),
            ("スレタブの固定幅", self.thread_tab_width),
            ("スレタブの高さ", self.thread_tab_height),
            ("", QLabel(
                "0で自動です。固定幅にすると多段タブが同じ幅でそろいます。タブの右クリックからも変更できます。", self)),
            ("", section("板一覧")),
            ("", self.board_edge_hover_check),
            ("", self.board_pin_check),
            ("", QLabel(
                "左端にマウスを寄せると開き、離れると閉じます。板一覧の操作中は閉じません。固定表示にすると常に出たままになります。", self)),
            ("", section("分割")),
            ("", self.split_tab_drag_check),
            ("", self.split_drop_to_split_check),
            ("", self.split_remember_ratio_check),
            ("分割の既定の割合", self.split_default_ratio),
            ("", QLabel(
                "未分割のとき、スレ表示の右端・下端へドロップすると分割します。", self))],
            "タブとペインの並び・大きさを決めます。"))
        add_page("操作", "マウスとスクロール", form_page([
            ("", section("スクロール")),
            ("ホイールスクロールの倍率",
             self.wheel_scroll_multiplier),
            ("", QLabel(
                "スレ欄・スレ一覧・板一覧のスクロールに効きます。Ctrl+ホイールの文字サイズ変更には効きません。", self)),
            ("", section("タブのホイールと中クリック")),
            ("", self.tab_wheel_switch_check),
            ("タブ切り替えの方向",
             self.tab_wheel_direction_combo),
            ("", self.tab_middle_click_close_check),
            ("", self.tab_middle_click_restore_check),
            ("", QLabel(
                "1ノッチで1タブ進み、端では反対側へ回ります。ロック中のタブは中クリックで閉じません。空きの中クリックでは、閉じたタブを古い順に開きます。",
                self))],
            "マウスの動きに対して何が起きるかを決めます。"))
        add_page("見つける・隠す", "検索・抽出", form_page([
            ("", self.find_extract_new_tab_check),
            ("", QLabel(
                "オンにすると抽出結果を別タブで開き、元のタブはそのまま残ります。", self))],
            "検索結果の出し方を決めます。"))

        # [操作] メニュー（表示／順序は MenuConfig.ini、アイコンは設定）
        add_page("操作", "メニュー",
                 self._build_menu_page(settings, window))

        # [閲覧] 色・フォント（Jane Style「色・フォント」相当）
        add_page("閲覧", "色・フォント",
                 self._build_color_font_page(settings), scroll=False)

        # [閲覧] タブ色（Jane Xeno「タブ色」相当）
        add_page("閲覧", "タブ色", self._build_tab_color_page(settings),
                 scroll=False)

        # [閲覧] 画像・動画／サムネイル
        self.cache_check = QCheckBox(
            "画像・動画ビューアのキャッシュを使う", self)
        self.cache_check.setChecked(settings.image_cache)
        self.image_two_page_check = QCheckBox(
            "見開きで開く", self)
        self.image_two_page_check.setChecked(settings.image_two_page)
        self.image_rtl_check = QCheckBox(
            "右開き（マンガの読み順）", self)
        self.image_rtl_check.setChecked(settings.image_right_to_left)
        self.image_fit_check = QCheckBox(
            "画面に合わせて表示する", self)
        self.image_fit_check.setChecked(settings.image_fit)
        self.image_mosaic_all_check = QCheckBox(
            "すべての画像にモザイクを掛ける"
            "（クリックで解除）", self)
        self.image_mosaic_all_check.setChecked(
            getattr(settings, "image_mosaic_all", False) is True)
        self.image_mosaic_all_check.setToolTip(
            "サムネイル・ホバー・画像ビューアの画像を"
            "伏せます。クリックした画像だけセッション中"
            "解除され、もう一度クリックで開きます")
        self.video_in_window_check = QCheckBox(
            "動画を別ウィンドウで開く", self)
        self.video_in_window_check.setChecked(
            settings.video_viewer_in_window is True)
        self.video_repeat_check = QCheckBox(
            "動画を繰り返し再生する", self)
        self.video_repeat_check.setChecked(
            settings.video_repeat is True)
        from .video import (GIF_FPS_CHOICES, GIF_WIDTH_CHOICES,
                            sanitize_gif_fps, sanitize_gif_width)
        self.video_gif_fps_combo = QComboBox(self)
        for fps in GIF_FPS_CHOICES:
            self.video_gif_fps_combo.addItem(f"{fps} fps", fps)
        self.video_gif_fps_combo.setCurrentIndex(
            GIF_FPS_CHOICES.index(
                sanitize_gif_fps(settings.video_gif_fps)))
        self.video_gif_width_combo = QComboBox(self)
        for width in GIF_WIDTH_CHOICES:
            self.video_gif_width_combo.addItem(
                "原寸（最大800px）" if width == 0
                else f"幅 {width}px", width)
        self.video_gif_width_combo.setCurrentIndex(
            GIF_WIDTH_CHOICES.index(
                sanitize_gif_width(settings.video_gif_width)))
        self.thumbnail_auto_fetch_check = QCheckBox(
            "サムネイルを自動で取得する", self)
        self.thumbnail_auto_fetch_check.setChecked(
            getattr(settings, "thumbnail_auto_fetch", True)
            is not False)
        self.thumbnail_auto_fetch_check.setToolTip(
            "オフではレス描画時・マウスオーバー時のどちらでも"
            "サムネイルを新規取得しません。キャッシュ済みの"
            "表示と、クリックで開く取得はそのままです")
        self.thumbnail_fetch_on_render_check = QCheckBox(
            "レスを描画したら自動で取得する", self)
        self.thumbnail_fetch_on_render_check.setChecked(
            getattr(settings, "thumbnail_fetch_on_render", True)
            is not False)
        self.thumbnail_fetch_on_render_check.setToolTip(
            "画面内と前後1画面分のレスだけサムネイルを"
            "取得し、スクロールで入った分をその都度取得"
            "します。スレ全体を一度に取得しません。オフでは"
            "キャッシュ済みだけを表示します")
        self.thumbnail_fetch_on_hover_check = QCheckBox(
            "マウスオーバーで取得する", self)
        self.thumbnail_fetch_on_hover_check.setChecked(
            getattr(settings, "thumbnail_fetch_on_hover", True)
            is not False)
        self.thumbnail_fetch_on_hover_check.setToolTip(
            "画像リンクへマウスを重ねたときに画像を"
            "取得してポップアップします。オフでは"
            "キャッシュ済みだけを表示し、無ければ理由を出します")
        self.animate_gif_thumbnails_check = QCheckBox(
            "GIFサムネイルを再生する"
            "（表示中のみ・同時8件まで）", self)
        self.animate_gif_thumbnails_check.setChecked(
            getattr(settings, "animate_gif_thumbnails", False)
            is True)
        self.animate_gif_thumbnails_check.setToolTip(
            "スレ内のアニメーションGIFサムネイルを再生します。"
            "表示中のものだけ同時8件まで（大きいGIFは合計量で"
            "制限）再生しますが、数が多いと重くなることが"
            "あります。下のサイズ上限／約1600万画素を超える"
            "GIFは静止画のままです")
        from .thumblimits import (DEFAULT_GIF_THUMB_MAX_MB,
                                  MAX_GIF_THUMB_MAX_MB,
                                  MIN_GIF_THUMB_MAX_MB,
                                  sanitize_gif_thumb_max_mb)
        self.gif_thumbnail_max_mb_spin = QSpinBox(self)
        self.gif_thumbnail_max_mb_spin.setRange(
            MIN_GIF_THUMB_MAX_MB, MAX_GIF_THUMB_MAX_MB)
        self.gif_thumbnail_max_mb_spin.setSuffix(
            f" MB（既定{DEFAULT_GIF_THUMB_MAX_MB}）")
        self.gif_thumbnail_max_mb_spin.setValue(
            sanitize_gif_thumb_max_mb(
                getattr(settings, "gif_thumbnail_max_mb",
                        DEFAULT_GIF_THUMB_MAX_MB)))
        self.gif_thumbnail_max_mb_spin.setToolTip(
            "これより大きいGIFサムネイルは再生せず静止画の"
            "ままにします。大きくすると重くなることがあります")
        from .thumblimits import (DEFAULT_THUMBNAIL_SIZE_PX,
                                  MAX_BE_ICON_LIMIT,
                                  MAX_IMAGE_LIMIT,
                                  MAX_THUMBNAIL_SIZE_PX,
                                  MAX_VIDEO_LIMIT,
                                  MIN_THUMBNAIL_SIZE_PX,
                                  limits_from_settings,
                                  sanitize_thumbnail_size_px)
        self.thumbnail_size_px_spin = QSpinBox(self)
        self.thumbnail_size_px_spin.setRange(
            MIN_THUMBNAIL_SIZE_PX, MAX_THUMBNAIL_SIZE_PX)
        self.thumbnail_size_px_spin.setSuffix(
            f" px（既定{DEFAULT_THUMBNAIL_SIZE_PX}）")
        self.thumbnail_size_px_spin.setValue(
            sanitize_thumbnail_size_px(
                getattr(settings, "thumbnail_size_px",
                        DEFAULT_THUMBNAIL_SIZE_PX)))
        self.thumbnail_size_px_spin.setToolTip(
            "スレ内の画像・GIF・YouTube・動画サムネイルの"
            "表示幅です。高さは縦横比を保って追随します。"
            "BEアイコンは原寸のままです。大きくすると"
            "表示とメモリが重くなることがあります")
        _thumb_limits = limits_from_settings(settings)
        self.thumbnail_image_limit_spin = QSpinBox(self)
        self.thumbnail_image_limit_spin.setRange(
            0, MAX_IMAGE_LIMIT)
        self.thumbnail_image_limit_spin.setSuffix(
            " 件（既定30、0=なし）")
        self.thumbnail_image_limit_spin.setValue(
            _thumb_limits.image)
        self.thumbnail_be_icon_limit_spin = QSpinBox(self)
        self.thumbnail_be_icon_limit_spin.setRange(
            0, MAX_BE_ICON_LIMIT)
        self.thumbnail_be_icon_limit_spin.setSuffix(
            " 件（既定60、0=なし）")
        self.thumbnail_be_icon_limit_spin.setValue(
            _thumb_limits.be_icon)
        self.thumbnail_video_limit_spin = QSpinBox(self)
        self.thumbnail_video_limit_spin.setRange(
            0, MAX_VIDEO_LIMIT)
        self.thumbnail_video_limit_spin.setSuffix(
            " 件（既定8、0=なし）")
        self.thumbnail_video_limit_spin.setValue(
            _thumb_limits.video)
        add_page("閲覧", "画像・動画", form_page([
            ("", section("画像ビューア")),
            ("", self.image_two_page_check),
            ("", self.image_rtl_check),
            ("", self.image_fit_check),
            ("", section("モザイク")),
            ("", self.image_mosaic_all_check),
            ("", section("動画ビューア")),
            ("", self.video_in_window_check),
            ("", self.video_repeat_check),
            ("GIF切り出しのフレームレート", self.video_gif_fps_combo),
            ("GIF切り出しの幅", self.video_gif_width_combo),
            ("", section("キャッシュとURL補正")),
            ("", self.cache_check),
            ("URLの補正", QLabel(
                "config/ImageViewURLReplace.dat で、ビューアへ送るURLを補正できます。ファイルの更新時に自動で読み直します。", self))],
            "画像・動画を開いたときの見せ方を決めます。"))
        add_page("閲覧", "サムネイル", form_page([
            ("", section("取得タイミング")),
            ("", self.thumbnail_auto_fetch_check),
            ("", self.thumbnail_fetch_on_render_check),
            ("", self.thumbnail_fetch_on_hover_check),
            ("", section("表示")),
            ("サムネイルの表示サイズ",
             self.thumbnail_size_px_spin),
            ("", self.animate_gif_thumbnails_check),
            ("GIFサムネイルのサイズ上限",
             self.gif_thumbnail_max_mb_spin),
            ("", section("取得する上限")),
            ("画像サムネイルの上限",
             self.thumbnail_image_limit_spin),
            ("BEアイコンの上限",
             self.thumbnail_be_icon_limit_spin),
            ("動画サムネイルの上限",
             self.thumbnail_video_limit_spin),
            ("", QLabel(
                "1スレで取得するサムネイルの上限です（0で取得しません）。大きくすると表示が重くなることがあります。埋め込み自体は「スレ表示」で切り替えます。", self))],
            "スレ欄に並ぶサムネイルの大きさと取得量を決めます。"))

        # 制約: 効かない項目は無効にして、理由をツールチップで示す
        def _sync_gif_thumb_limit(checked=None):
            on = self.animate_gif_thumbnails_check.isChecked()
            self.gif_thumbnail_max_mb_spin.setEnabled(on)
            self.gif_thumbnail_max_mb_spin.setToolTip(
                "" if on else
                "GIFサムネイルの再生がオフのため効きません")
        self.animate_gif_thumbnails_check.toggled.connect(
            _sync_gif_thumb_limit)
        _sync_gif_thumb_limit()

        _fetch_timing_tips = {
            check: check.toolTip() for check in (
                self.thumbnail_fetch_on_render_check,
                self.thumbnail_fetch_on_hover_check)}

        def _sync_thumbnail_fetch_timing(checked=None):
            on = self.thumbnail_auto_fetch_check.isChecked()
            for check, tip in _fetch_timing_tips.items():
                check.setEnabled(on)
                check.setToolTip(
                    tip if on else
                    "サムネイルを自動で取得するがオフのため"
                    "効きません")
        self.thumbnail_auto_fetch_check.toggled.connect(
            _sync_thumbnail_fetch_timing)
        _sync_thumbnail_fetch_timing()

        def _sync_board_hover(checked=None):
            pinned = self.board_pin_check.isChecked()
            self.board_edge_hover_check.setEnabled(not pinned)
            self.board_edge_hover_check.setToolTip(
                "固定表示中は左端ホバーで開閉しません"
                if pinned else "")
        self.board_pin_check.toggled.connect(_sync_board_hover)
        _sync_board_hover()

        # テーマをこの画面で変えたら、色プレビュー（選択・絞り込み
        # 一致・タブ色のテーマ既定）も新しいテーマで見せる。
        # 旧テーマの既定色で選んで保存後に見え方が変わるのを防ぐ
        self.theme_combo.currentIndexChanged.connect(
            lambda _i: self._refresh_theme_previews())
        self.tree.itemClicked.connect(self._on_tree_clicked)
        # 矢印キーで項目を移ってもページを切り替える
        # （currentItemChanged は QTreeWidget の実在シグナル）
        self.tree.currentItemChanged.connect(
            lambda item, _prev: self._on_tree_clicked(item, 0)
            if item is not None else None)
        registered = set()
        for category, names in self.PAGE_ORDER:
            cat_item = QTreeWidgetItem([category])
            self.tree.addTopLevelItem(cat_item)
            cat_item.setExpanded(True)
            for name in names:
                key = f"{category}/{name}"
                if key not in self._page_index:
                    continue
                registered.add(key)
                item = QTreeWidgetItem([name])
                item.setData(0, 0x0100, self._page_index[key])
                item.setData(0, 0x0101, key)
                cat_item.addChild(item)
        # PAGE_ORDER へ足し忘れたページも隠さず末尾に出す
        # （追加時に分類を決めるまでの受け皿）
        leftover = [key for key in self._page_index
                    if key not in registered]
        if leftover:
            cat_item = QTreeWidgetItem(["その他"])
            self.tree.addTopLevelItem(cat_item)
            cat_item.setExpanded(True)
            for key in leftover:
                item = QTreeWidgetItem([key.split("/", 1)[-1]])
                item.setData(0, 0x0100, self._page_index[key])
                item.setData(0, 0x0101, key)
                cat_item.addChild(item)
        first = self.tree.topLevelItem(0).child(0)
        self.tree.setCurrentItem(first)
        self.pages.setCurrentIndex(
            first.data(0, 0x0100))

        # 説明ラベルは折り返して、最小幅を押し広げない
        for label in self.findChildren(QLabel):
            label.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        # 左ツリーと右ページはスプリッタで幅を調整できる
        from PySide6.QtCore import Qt
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setChildrenCollapsible(False)
        # 項目が増えて下の方のページ（キーコンフィグ等）が
        # 見落とされやすいので、ツリー上部に絞り込み欄を置く
        self.tree_search = QLineEdit(self)
        self.tree_search.setPlaceholderText("設定項目を検索（項目名でも可）")
        self.tree_search.setClearButtonEnabled(True)
        self.tree_search.textChanged.connect(self._filter_tree)
        _left = QWidget(self)
        _left_layout = QVBoxLayout(_left)
        _left_layout.setContentsMargins(0, 0, 0, 0)
        _left_layout.addWidget(self.tree_search)
        _left_layout.addWidget(self.tree, 1)
        self.splitter.addWidget(_left)
        self.splitter.addWidget(self.pages)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        tree_width = self._initial_tree_width
        self.splitter.setSizes(
            [tree_width, max(320, self.width() - tree_width)])
        layout = QVBoxLayout(self)
        # 本体だけ伸縮させ、OK/キャンセルは常に見える下部に固定
        layout.addWidget(self.splitter, 1)
        layout.addWidget(buttons)
        # スクロールページをホイールで送る途中にスピン／コンボへ
        # カーソルが乗っても値が変わらないようにする（フォーカス
        # があるときだけホイールで変更できる）
        # PySide6 の findChildren は型タプルを受け付けない
        # （TypeError）ので型ごとに探して結合する
        for widget_type in (QComboBox, QSpinBox, QDoubleSpinBox):
            for widget in self.findChildren(widget_type):
                widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _selected_theme(self) -> str:
        """この画面で選択中のテーマ（保存前でもプレビューに使う）。"""
        combo = getattr(self, "theme_combo", None)
        from .theme import THEME_ORDER
        if combo is None:
            return "light"
        index = combo.currentIndex()
        return THEME_ORDER[index] \
            if 0 <= index < len(THEME_ORDER) else "light"

    def _selected_theme_background(self) -> str:
        """プレビューの地色（選択中テーマ。画面自体の地色とは別）。

        ライト表示中に黒板を選ぶとチョーク色のプレビュー文字が
        明るいダイアログ地に乗って読めなくなるため、プレビュー
        ラベルには選択中テーマの背景を明示する。
        """
        from .skin import THEME_CSS_PALETTES
        return THEME_CSS_PALETTES[self._selected_theme()]["BG"]

    def _refresh_theme_previews(self) -> None:
        for name in ("_refresh_area_previews",
                     "_refresh_list_row_preview",
                     "_refresh_tab_color_preview",
                     "_refresh_res_preview"):
            refresh = getattr(self, name, None)
            if refresh is not None:
                refresh()

    def _filter_tree(self, text: str) -> None:
        # ページ名だけでなく項目名・説明でも当てる（可視性）。
        # 複数語はすべて含むページだけ残す
        terms = text.strip().lower().split()
        first_match = None
        for i in range(self.tree.topLevelItemCount()):
            cat = self.tree.topLevelItem(i)
            visible_children = 0
            for j in range(cat.childCount()):
                child = cat.child(j)
                key = child.data(0, 0x0101) or ""
                haystack = self._page_keywords.get(
                    key, f"{cat.text(0)} {child.text(0)}".lower())
                match = all(term in haystack for term in terms)
                child.setHidden(not match)
                visible_children += bool(match)
                if match:
                    # ページ名に当たるものを項目名だけの一致より
                    # 優先して開く（例: Jane→Janeからインポート）
                    name_hit = all(
                        term in child.text(0).lower()
                        for term in terms)
                    if first_match is None or (
                            name_hit and not first_match[0]):
                        first_match = (name_hit, child)
            cat.setHidden(visible_children == 0)
            if terms and visible_children:
                cat.setExpanded(True)
        # 表示中のページが絞り込みで消えたら、最初の一致へ移る
        # （検索したのに何も変わらない、を避けるフィードバック）
        current = self.tree.currentItem()
        if terms and first_match is not None and (
                current is None or current.isHidden()
                or (current.parent() is not None
                    and current.parent().isHidden())):
            self.tree.setCurrentItem(first_match[1])

    def _on_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        index = item.data(0, 0x0100)
        if index is not None:
            self.pages.setCurrentIndex(index)

    def _build_color_font_page(self, settings: Settings) -> QWidget:
        """色・フォントページ。プレビュー付きで領域ごとに設定する。

        フォント（種類・サイズ）/文字色/背景色を個別に指定でき、
        「既定に戻す」で未指定（テーマ・既存文字サイズ設定）へ戻る。
        「すべて」は全領域へ一括適用。スレビューは Jane の仕様通り
        文字色だけスキン優先で、フォント（種類・サイズ）と
        背景色は設定できる（設定がスキンより優先される）。
        変更はプレビューへ即反映し、OK（保存）で本体へ即反映する。
        """
        import copy

        from PySide6.QtWidgets import QGridLayout, QScrollArea

        from .colors import (AREAS, FONT_ONLY_AREAS,
                             SKIN_COLOR_AREAS, area_style,
                             qss_rules,
                             sanitize_area_styles)

        self._area_styles = sanitize_area_styles(
            copy.deepcopy(settings.area_styles or {}))
        # 被アンカー色・リンク色・ID基本色（保存で即反映）
        self._anchor_thresholds = (
            list(settings.anchor_color_thresholds)
            + [1, 3, 10])[:3]
        self._anchor_colors = (
            list(settings.anchor_colors)
            + ["#e91e63", "#c62828", "#ffffff"])[:3]
        from .popular import sanitize_stage
        self._popular_stage = sanitize_stage(
            getattr(settings, "popular_stage", 2))
        self._link_color = settings.link_color
        self._anchor_link_color = settings.anchor_link_color
        self._id_base_color = settings.id_base_color
        self._area_previews: dict[str, QLabel] = {}
        self._area_labels: dict[str, QLabel] = {}

        page = QWidget(self)
        outer = QVBoxLayout(page)
        grid_widget = QWidget(page)
        grid = QGridLayout(grid_widget)
        headers = ["プレビュー", "フォント", "文字色", "背景色", ""]
        for col, text in enumerate(headers):
            grid.addWidget(QLabel(text, grid_widget), 0, col)

        def refresh_preview(key: str) -> None:
            label = self._area_previews[key]
            style = area_style(self._area_styles, key)
            rules = qss_rules(style)
            if key == "date_id":
                # 種類は代替順付き setFont 側で当てる。QSS の
                # 単一指定が残ると未インストール時に代替順が
                # 効かずプレビューだけ見え方が変わる
                rules = [rule for rule in rules
                         if not rule.startswith("font-family:")]
            # 未指定部分は選択中テーマの既定で見せる（テーマを
            # 変えたのに旧テーマの地色のままにならないように）
            from .colors import table_theme_defaults
            defaults = table_theme_defaults(self._selected_theme())
            if not style["background"]:
                rules.append(
                    f"background-color:{defaults['row_odd']}")
            if not style["font_color"]:
                rules.append(f"color:{defaults['foreground']}")
            rules.append("border:1px solid #888888")
            rules.append("padding:6px")
            label.setStyleSheet(";".join(rules) + ";")
            if style["font_family"] or style["font_size"]:
                from PySide6.QtGui import QFont
                # 前回プレビューの種類を引き継がないよう基準は
                # ダイアログのフォント（サイズだけ指定等で残る）
                font = QFont(self.font())
                if style["font_family"]:
                    if key == "date_id":
                        # 本表示と同じ代替順でプレビューする
                        # （MaruGoR-AA 等が無い環境でも代替表示）
                        from .colors import DATE_FONT_FALLBACKS
                        try:
                            font.setFamilies(
                                [style["font_family"],
                                 *DATE_FONT_FALLBACKS])
                        except Exception:  # noqa: BLE001
                            font.setFamily(style["font_family"])
                    else:
                        font.setFamily(style["font_family"])
                if style["font_size"]:
                    font.setPixelSize(style["font_size"])
                from .colors import smooth_text_font
                label.setFont(smooth_text_font(font))
            else:
                label.setFont(self.font())
            if key == "date_id":
                # 指定フォントが入っていない環境では、理由が
                # 分かるようラベルとツールチップに出す
                from .colors import font_family_installed
                family = style["font_family"]
                installed = font_family_installed(family)
                area_label = self._area_labels.get(key)
                if family and installed is False:
                    note = (f"「{family}」は未インストールのため"
                            "代替フォントで表示します")
                    label.setToolTip(note)
                    if area_label is not None:
                        area_label.setText(
                            "投稿日時・ID（代替表示中）")
                        area_label.setToolTip(note)
                else:
                    label.setToolTip(
                        f"投稿日時・IDのフォント: {family}"
                        if family else
                        "投稿日時・IDのフォント: 未指定（従来通り）")
                    if area_label is not None:
                        area_label.setText("投稿日時・ID")
                        area_label.setToolTip(label.toolTip())
            if key == "list":
                refresh_rows = getattr(
                    self, "_refresh_list_row_preview", None)
                if refresh_rows is not None:
                    refresh_rows()

        self._refresh_area_previews = lambda: [
            refresh_preview(key)
            for key in list(self._area_previews)]

        def set_style(key: str, **changes) -> None:
            style = area_style(self._area_styles, key)
            style.update(changes)
            if any(style.values()):
                self._area_styles[key] = style
            else:
                self._area_styles.pop(key, None)
            refresh_preview(key)

        def choose_font(key: str) -> dict | None:
            from PySide6.QtGui import QFont
            from PySide6.QtWidgets import QFontDialog
            style = area_style(self._area_styles, key)
            initial = QFont(self.font())
            if style["font_family"]:
                initial.setFamily(style["font_family"])
            if style["font_size"]:
                initial.setPixelSize(style["font_size"])
            # getFont は (ok, font) の順（getText 等と逆）。
            # 逆に受けると例外で選択が保存・反映されない
            from .colors import font_choice_from_dialog_result
            return font_choice_from_dialog_result(
                QFontDialog.getFont(
                    initial, self, "フォントを選択"))

        def choose_color(key: str, field: str,
                         title: str) -> dict | None:
            from PySide6.QtGui import QColor
            from PySide6.QtWidgets import QColorDialog
            style = area_style(self._area_styles, key)
            if style[field]:
                initial = QColor(style[field])
            else:
                # 未指定の初期値は実効色（開いてそのままOKしても
                # 見え方が変わらないように。背景だけ指定時の
                # 自動文字色や、背景色フォールバックの奇数行色も
                # 解決済みの値から始める）
                from .colors import (list_filter_match_colors,
                                     list_row_colors,
                                     list_selected_colors,
                                     table_theme_defaults)
                theme = self._selected_theme()
                defaults = table_theme_defaults(theme)
                odd, _even, _grid = list_row_colors(style)
                initial = QColor({
                    "font_color": defaults["foreground"],
                    "background": defaults["row_odd"],
                    "row_odd_background":
                        odd or defaults["row_odd"],
                    "row_even_background": defaults["row_even"],
                    "gridline_color": defaults["gridline"],
                    "selected_background":
                        list_selected_colors(style, theme)[0],
                    "selected_color":
                        list_selected_colors(style, theme)[1],
                    "filter_match_background":
                        list_filter_match_colors(style, theme)[0],
                    "filter_match_color":
                        list_filter_match_colors(style, theme)[1],
                }.get(field, defaults["row_odd"]))
            color = QColorDialog.getColor(initial, self, title)
            if not color.isValid():
                return None
            return {field: color.name()}

        def add_row(row: int, key: str, label_text: str,
                    preview_text: str, bulk: bool = False) -> None:
            preview = QLabel(preview_text, grid_widget)
            preview.setMinimumWidth(150)
            grid.addWidget(preview, row, 0)
            if not bulk:
                self._area_previews[key] = preview
            # スレビューは文字色だけスキン優先（フォントは設定可）
            skin_color = key in SKIN_COLOR_AREAS
            # 投稿日時・IDはフォントだけ（日時色・ID着色を保つ）
            font_only = key in FONT_ONLY_AREAS

            def apply_choice(choose, skip_skin_color: bool,
                             skip_font_only: bool = False) -> None:
                # 一括でもダイアログは1回だけ開いて全領域へ当てる
                changes = choose(key if not bulk else AREAS[0][0])
                if changes is None:
                    return
                keys = [k for k, _l, _p in AREAS] if bulk else [key]
                for area_key in keys:
                    if skip_skin_color \
                            and area_key in SKIN_COLOR_AREAS:
                        continue
                    if skip_font_only \
                            and area_key in FONT_ONLY_AREAS:
                        continue
                    set_style(area_key, **changes)

            font_button = QPushButton("フォント…", grid_widget)
            font_button.clicked.connect(
                lambda: apply_choice(choose_font, False))
            grid.addWidget(font_button, row, 1)
            color_button = QPushButton("文字色…", grid_widget)
            color_button.setEnabled(not skin_color and not font_only)
            if font_only:
                color_button.setToolTip(
                    "投稿日時・IDの文字色は日時色・ID着色のままです")
            color_button.clicked.connect(lambda: apply_choice(
                lambda k: choose_color(k, "font_color",
                                       "文字色を選択"), True, True))
            grid.addWidget(color_button, row, 2)
            bg_button = QPushButton("背景色…", grid_widget)
            bg_button.setEnabled(not font_only)
            if font_only:
                bg_button.setToolTip(
                    "投稿日時・IDには背景色を付けません")
            bg_button.clicked.connect(lambda: apply_choice(
                lambda k: choose_color(k, "background",
                                       "背景色を選択"), False, True))
            grid.addWidget(bg_button, row, 3)
            reset_button = QPushButton("既定に戻す", grid_widget)

            def reset() -> None:
                keys = [k for k, _l, _p in AREAS] if bulk else [key]
                for area_key in keys:
                    self._area_styles.pop(area_key, None)
                    refresh_preview(area_key)

            reset_button.clicked.connect(reset)
            grid.addWidget(reset_button, row, 4)
            area_label = QLabel(label_text, grid_widget)
            grid.addWidget(area_label, row, 5)
            if not bulk:
                self._area_labels[key] = area_label

        row = 1
        for key, label_text, preview_text in AREAS:
            add_row(row, key, label_text, preview_text)
            refresh_preview(key)
            row += 1
        add_row(row, "all", "すべて", "すべて", bulk=True)

        # スレ一覧の偶奇行色・グリッド線色（スレ一覧だけの追加項目）
        from PySide6.QtWidgets import (QHBoxLayout as _HBox,
                                       QTableWidget,
                                       QTableWidgetItem,
                                       QVBoxLayout as _VBox)

        from .colors import (apply_thread_table_style,
                             list_filter_match_colors,
                             resolved_row_background,
                             table_theme_defaults)
        row_section = QWidget(page)
        row_layout = _HBox(row_section)
        preview_table = QTableWidget(4, 2, row_section)
        preview_table.setHorizontalHeaderLabels(["番号", "タイトル"])
        # ラベルと表示順パリティを一致させる（3行目が偶数色に
        # ならないと偶数行色を設定しても効いて見えない）
        preview_labels = ["奇数行", "偶数行", "絞り込み一致", "選択行"]
        for r in range(4):
            preview_table.setItem(
                r, 0, QTableWidgetItem(str(r + 1)))
            preview_table.setItem(
                r, 1, QTableWidgetItem(preview_labels[r]))
        preview_table.setShowGrid(True)
        preview_table.setAlternatingRowColors(False)
        preview_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        # プレビューなので編集不可（ラベルを書き換えられないように）
        from PySide6.QtWidgets import QAbstractItemView as _AIV
        preview_table.setEditTriggers(
            _AIV.EditTrigger.NoEditTriggers)
        preview_table.verticalHeader().setVisible(False)
        preview_table.setMaximumHeight(140)
        # 選択行のプレビュー（フォーカスが無くても色が見える）。
        # クリックで選択が移っても4行目へ戻して固定する
        preview_table.selectRow(3)

        def _keep_preview_selection() -> None:
            rows = {index.row() for index in
                    preview_table.selectedIndexes()}
            if rows != {3}:
                preview_table.blockSignals(True)
                preview_table.selectRow(3)
                preview_table.blockSignals(False)

        preview_table.itemSelectionChanged.connect(
            _keep_preview_selection)
        row_layout.addWidget(preview_table, 1)
        row_buttons = _VBox()
        row_status = QLabel("", row_section)

        def refresh_row_preview() -> None:
            from PySide6.QtGui import QBrush, QColor
            style = area_style(self._area_styles, "list")
            theme = self._selected_theme()
            defaults = table_theme_defaults(theme)
            # フォントを既定に戻したときに前回の大きさが
            # プレビューへ残らないよう基準へ戻してから当てる
            preview_table.setFont(self.font())
            preview_table.horizontalHeader().setFont(self.font())
            # 本体と同じ適用（選択色は QSS＋パレット、非フォーカス
            # でも見える）。選択行は4行目に固定して見せる
            apply_thread_table_style(
                preview_table, style, self._selected_theme())
            # 後段の QSS（縦線・見出し色）で実効フォントが
            # 既定へ戻らないよう、適用前の値を控えて後で当てる
            from PySide6.QtGui import QFont as _QFont
            effective_font = _QFont(preview_table.font())
            if not style["gridline_color"]:
                # 未指定のグリッド線も選択中テーマ既定で見せる
                preview_table.setStyleSheet(
                    preview_table.styleSheet()
                    + "QTableWidget{gridline-color:"
                    + defaults["gridline"] + "}")
            # 見出しも実物と同じく一覧の背景・文字色を当てる
            # （未指定は選択中テーマ既定）
            # 見出しは実物と同じタイトな余白・小さい文字・
            # 全体背景（右端の余白も同じ色）で見せる
            from .colors import apply_header_style
            apply_header_style(
                preview_table.horizontalHeader(), style, theme,
                effective_font.pixelSize() or 13)
            preview_table.setFont(effective_font)
            preview_table.viewport().setFont(effective_font)
            filter_bg, filter_fg = list_filter_match_colors(
                style, theme)
            for r in range(preview_table.rowCount()):
                color = resolved_row_background(style, r, theme)
                brush = QBrush(QColor(color))
                for c in range(preview_table.columnCount()):
                    item = preview_table.item(r, c)
                    if item is None:
                        continue
                    if r == 2 and c == 1:
                        # 絞り込み一致タイトルのプレビュー
                        item.setBackground(QBrush(QColor(filter_bg)))
                        item.setForeground(QBrush(QColor(filter_fg)))
                    else:
                        item.setBackground(brush)
                        item.setForeground(QBrush())
            _keep_preview_selection()
            def show(field: str) -> str:
                return style[field] or "未指定（テーマ）"
            row_status.setText(
                f"奇数行: {show('row_odd_background')} / "
                f"偶数行: {show('row_even_background')} / "
                f"縦線: {show('gridline_color')}\n"
                f"選択行: 背景 {show('selected_background')} / "
                f"文字 {show('selected_color')}\n"
                f"絞り込み一致: 背景 "
                f"{show('filter_match_background')} / "
                f"文字 {show('filter_match_color')}")

        self._refresh_list_row_preview = refresh_row_preview
        for field, label_text, title in (
                ("row_odd_background", "奇数行の背景色…",
                 "奇数行（1・3・5…行目）の背景色を選択"),
                ("row_even_background", "偶数行の背景色…",
                 "偶数行（2・4・6…行目）の背景色を選択"),
                ("gridline_color", "縦線（グリッド線）の色…",
                 "グリッド線の色を選択"),
                ("selected_background", "選択行の背景色…",
                 "選択行の背景色を選択"),
                ("selected_color", "選択行の文字色…",
                 "選択行の文字色を選択"),
                ("filter_match_background", "絞り込み一致の背景色…",
                 "検索で絞り込んだときの一致タイトルの背景色を選択"),
                ("filter_match_color", "絞り込み一致の文字色…",
                 "検索で絞り込んだときの一致タイトルの文字色を選択")):
            button = QPushButton(label_text, row_section)
            button.clicked.connect(
                lambda _checked=False, f=field, t=title:
                (lambda changes: changes is not None
                 and set_style("list", **changes))(
                     choose_color("list", f, t)))
            row_buttons.addWidget(button)
        row_reset = QPushButton(
            "行色・縦線・選択・絞り込みを既定に戻す", row_section)
        row_reset.clicked.connect(lambda: set_style(
            "list", row_odd_background="",
            row_even_background="", gridline_color="",
            selected_background="", selected_color="",
            filter_match_background="", filter_match_color=""))
        row_buttons.addWidget(row_reset)
        row_buttons.addWidget(row_status)
        row_layout.addLayout(row_buttons)
        refresh_row_preview()

        # 被アンカー色分け・リンク色・ID基本色
        from PySide6.QtWidgets import QGridLayout as _Grid

        res_section = QWidget(page)
        res_layout = _VBox(res_section)
        res_layout.addWidget(QLabel(
            "被アンカー・リンク・IDの色（段階の境目は人気レス抽出と共通）:", res_section))
        # 人気レス抽出で使う段階。閾値自体は下の三段階スピン
        popular_row = QWidget(res_section)
        popular_layout = QHBoxLayout(popular_row)
        popular_layout.setContentsMargins(0, 0, 0, 0)
        popular_layout.addWidget(QLabel(
            "人気レス抽出の段階:", popular_row))
        self._popular_stage_combo = QComboBox(popular_row)
        self._popular_stage_combo.addItems([
            "1段階目以上", "2段階目以上（既定）", "3段階目以上"])
        self._popular_stage_combo.setCurrentIndex(
            self._popular_stage - 1)
        popular_layout.addWidget(self._popular_stage_combo)
        popular_layout.addStretch(1)
        res_layout.addWidget(popular_row)
        res_grid_widget = QWidget(res_section)
        res_grid = _Grid(res_grid_widget)
        stage_labels = ["1段階目", "2段階目", "3段階目"]
        self._anchor_spins = []
        self._anchor_previews = []
        self._anchor_color_buttons = []

        def refresh_res_preview() -> None:
            from .skin import number_style
            for i in range(3):
                color = self._anchor_colors[i]
                style = number_style(color)
                self._anchor_previews[i].setText(
                    f"{self._anchor_thresholds[i]}件以上")
                self._anchor_previews[i].setStyleSheet(
                    f"color:{color};font-weight:bold;"
                    + ("background-color:#333333;padding:0 4px;"
                       if "background-color" in style else
                       "background-color:"
                       f"{self._selected_theme_background()};"
                       "padding:0 4px;"))
                self._anchor_color_buttons[i].setText(color)
            # 未指定はスキン/既定（既定スキンはID2〜4回目と同じ
            # 薄赤 #ff7d7d）。プレビューもその色で示す
            self._link_preview.setStyleSheet(
                f"color:{self._link_color or '#ff7d7d'};"
                "background-color:"
                f"{self._selected_theme_background()};"
                "padding:0 4px;")
            self._link_preview.setText(
                "URLリンク" + (f" {self._link_color}"
                                if self._link_color
                                else "（未指定・既定スキンは薄赤）"))
            # >>N 未指定時はURLリンク色、それも未指定なら既定
            # スキンのアンカー色（ピンク系）。無色で示すと実表示
            # と食い違うのでテーマのアンカー色で示す
            from .skin import THEME_CSS_PALETTES as _PALETTES
            anchor_color = self._anchor_link_color \
                or self._link_color or _PALETTES[
self._selected_theme()]["ANCHOR"]
            self._anchor_link_preview.setStyleSheet(
                f"color:{anchor_color};font-weight:bold;"
                "background-color:"
                f"{self._selected_theme_background()};"
                "padding:0 4px;")
            self._anchor_link_preview.setText(
                ">>12" + (f" {self._anchor_link_color}"
                          if self._anchor_link_color
                          else "（URLリンク色）"
                          if self._link_color
                          else "（未指定・既定スキンはピンク系）"))
            self._id_preview.setStyleSheet(
                "background-color:"
                f"{self._selected_theme_background()};"
                "padding:0 4px;")
            # 本表示と同じく着色は「ID:」だけ。1回だけのIDは
            # 濃いめグレー固定なので、その例と2回以上の基本色
            # の例（[1/2]）を並べて示す。基本色は色分け未満の
            # ときだけ付く（既定では2〜4回目は薄赤が優先
            # される）ため、例にもその旨を明記する
            from .skin import ID_SINGLE_COLOR, THEME_CSS_PALETTES
            # 1回だけのIDはテーマによらず #454545（JaneXeno風。
            # 暗い背景でも明るめへ寄せない）
            single_color = ID_SINGLE_COLOR
            # ID本体・回数表示は本表示と同じく日時の銀色グレー
            date_color = THEME_CSS_PALETTES[
self._selected_theme()]["MUTED"]
            single = (f'<span style="color:{single_color}">'
                      "ID:</span>"
                      f'<span style="color:{date_color}">'
                      "abcd1234（1回） </span>")
            self._id_preview.setText(
                single + (
                    f'<span style="color:{self._id_base_color}">'
                    "ID:</span>"
                    f'<span style="color:{date_color}">'
                    "abcd1234 [1/2]</span>"
                    f" {self._id_base_color}（色分け未満の場合）"
                    if self._id_base_color
                    else f'<span style="color:{date_color}">'
                    "ID:abcd1234 [1/2]（未指定・色分け未満の場合）"
                    "</span>"))

        def pick_color(current: str, title: str) -> str | None:
            from PySide6.QtGui import QColor
            from PySide6.QtWidgets import QColorDialog
            color = QColorDialog.getColor(
                QColor(current or "#000000"), self, title)
            return color.name() if color.isValid() else None

        for i in range(3):
            res_grid.addWidget(QLabel(stage_labels[i],
                                      res_grid_widget), i, 0)
            spin = QSpinBox(res_grid_widget)
            spin.setRange(1, 1000)
            spin.setSuffix(" 件以上")
            spin.setValue(self._anchor_thresholds[i])
            self._anchor_spins.append(spin)
            res_grid.addWidget(spin, i, 1)
            button = QPushButton(self._anchor_colors[i],
                                 res_grid_widget)
            self._anchor_color_buttons.append(button)
            res_grid.addWidget(button, i, 2)
            preview = QLabel("", res_grid_widget)
            self._anchor_previews.append(preview)
            res_grid.addWidget(preview, i, 3)

            def on_spin(value: int, index: int = i) -> None:
                self._anchor_thresholds[index] = value
                # 段階順が逆転しないよう前後を挟み込む
                if index == 1:
                    self._anchor_thresholds[0] = min(
                        self._anchor_thresholds[0], value)
                    self._anchor_thresholds[2] = max(
                        self._anchor_thresholds[2], value)
                elif index == 0:
                    self._anchor_thresholds[1] = max(
                        self._anchor_thresholds[1], value)
                    self._anchor_thresholds[2] = max(
                        self._anchor_thresholds[2],
                        self._anchor_thresholds[1])
                else:
                    self._anchor_thresholds[1] = min(
                        self._anchor_thresholds[1], value)
                    self._anchor_thresholds[0] = min(
                        self._anchor_thresholds[0],
                        self._anchor_thresholds[1])
                for j, other in enumerate(self._anchor_spins):
                    if other.value() != self._anchor_thresholds[j]:
                        other.blockSignals(True)
                        other.setValue(self._anchor_thresholds[j])
                        other.blockSignals(False)
                refresh_res_preview()

            spin.valueChanged.connect(on_spin)

            def on_color(_checked: bool = False,
                         index: int = i) -> None:
                picked = pick_color(
                    self._anchor_colors[index],
                    f"被アンカー色 {stage_labels[index]}")
                if picked:
                    self._anchor_colors[index] = picked
                    refresh_res_preview()

            button.clicked.connect(on_color)

        link_rows = [
            ("URLリンク色", "_link_color", "_link_preview"),
            (">>N アンカーリンク色", "_anchor_link_color",
             "_anchor_link_preview"),
            ("IDの基本色", "_id_base_color",
             "_id_preview"),
        ]
        for offset, (label_text, attr, preview_attr) in \
                enumerate(link_rows):
            row_index = 3 + offset
            res_grid.addWidget(QLabel(label_text, res_grid_widget),
                               row_index, 0)
            button = QPushButton("色…", res_grid_widget)
            res_grid.addWidget(button, row_index, 2)
            preview = QLabel("", res_grid_widget)
            setattr(self, preview_attr, preview)
            res_grid.addWidget(preview, row_index, 3)
            clear = QPushButton("未指定に戻す", res_grid_widget)
            res_grid.addWidget(clear, row_index, 1)

            def on_pick(_checked: bool = False, a: str = attr,
                        label: str = label_text) -> None:
                picked = pick_color(getattr(self, a), label)
                if picked:
                    setattr(self, a, picked)
                    refresh_res_preview()

            def on_clear(_checked: bool = False,
                         a: str = attr) -> None:
                setattr(self, a, "")
                refresh_res_preview()

            button.clicked.connect(on_pick)
            clear.clicked.connect(on_clear)

        def reset_res_colors() -> None:
            self._anchor_thresholds = [1, 3, 10]
            self._anchor_colors = ["#e91e63", "#c62828", "#ffffff"]
            self._link_color = ""
            self._anchor_link_color = ""
            self._id_base_color = ""
            for j, spin in enumerate(self._anchor_spins):
                spin.blockSignals(True)
                spin.setValue(self._anchor_thresholds[j])
                spin.blockSignals(False)
            self._popular_stage = 2
            combo = getattr(self, "_popular_stage_combo", None)
            if combo is not None:
                combo.setCurrentIndex(1)
            refresh_res_preview()

        res_reset = QPushButton(
            "色と人気レスの段階を既定に戻す", res_section)
        res_reset.clicked.connect(reset_res_colors)
        res_layout.addWidget(res_grid_widget)
        res_layout.addWidget(res_reset)
        # テーマ切替でプレビューの日時色等を追随させる
        self._refresh_res_preview = refresh_res_preview
        refresh_res_preview()

        content = QWidget(page)
        content_layout = _VBox(content)
        content_layout.addWidget(grid_widget)
        content_layout.addWidget(QLabel(
            "スレ一覧の行色・縦線:", content))
        content_layout.addWidget(row_section)
        content_layout.addWidget(res_section)
        content_layout.addWidget(QLabel(
            "※スレビューの文字色はスキンが優先されます。未指定の項目はテーマのままです。",
            content))
        scroll = QScrollArea(page)
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll, 1)
        return page

    def _build_tab_color_page(self, settings: Settings) -> QWidget:
        """タブ色ページ（Xeno式）。

        タブ色の決め方（おまかせ/カスタム）と状態の表示
        （●マーク/文字色）を選び、アクティブ/
        非アクティブそれぞれの状態色を指定する。おまかせでは
        テーマ既定の色になり、色ボタンは無効化する。
        変更はプレビューへ即反映し、OK（保存）で本体へ即反映する。
        Qt のタブは背景色を持てないため、色は文字色／●マーク色
        として反映される。
        """
        from PySide6.QtWidgets import QGridLayout, QScrollArea

        from .tabcolors import (TAB_STATES, default_tab_colors,
                                resolve_tab_color, sanitize_tab_colors)

        self._tab_colors = sanitize_tab_colors(settings.tab_colors)
        page = QWidget(self)
        outer = QVBoxLayout(page)

        # モード・表示のラジオ（スクリーンショット上段）
        top = QHBoxLayout()
        mode_box = QVBoxLayout()
        mode_box.addWidget(QLabel("タブ色の決め方", page))
        self._tab_mode_auto = QRadioButton("おまかせ", page)
        self._tab_mode_custom = QRadioButton("カスタム", page)
        mode_row = QHBoxLayout()
        mode_row.addWidget(self._tab_mode_auto)
        mode_row.addWidget(self._tab_mode_custom)
        mode_box.addLayout(mode_row)
        top.addLayout(mode_box)
        display_box = QVBoxLayout()
        display_box.addWidget(QLabel("色の付け方", page))
        self._tab_display_mark = QRadioButton("●マーク", page)
        self._tab_display_style = QRadioButton("文字色", page)
        display_row = QHBoxLayout()
        display_row.addWidget(self._tab_display_mark)
        display_row.addWidget(self._tab_display_style)
        display_box.addLayout(display_row)
        top.addLayout(display_box)
        top.addStretch(1)
        outer.addLayout(top)
        self._tab_mode_auto.setChecked(
            self._tab_colors["mode"] == "auto")
        self._tab_mode_custom.setChecked(
            self._tab_colors["mode"] == "custom")
        self._tab_display_mark.setChecked(
            self._tab_colors["display"] == "mark")
        self._tab_display_style.setChecked(
            self._tab_colors["display"] == "style")

        # 状態ごとの色ボタン（アクティブ/非アクティブ）とプレビュー
        grid_widget = QWidget(page)
        grid = QGridLayout(grid_widget)
        for col, text in enumerate(
                ("状態", "アクティブタブ", "非アクティブタブ",
                 "プレビュー")):
            grid.addWidget(QLabel(text, grid_widget), 0, col)
        self._tab_color_buttons: dict[tuple[str, str], QPushButton] = {}
        self._tab_color_previews: dict[str, QLabel] = {}

        def refresh() -> None:
            custom = self._tab_colors["mode"] == "custom"
            for (side, key), button in \
                    self._tab_color_buttons.items():
                color = resolve_tab_color(
                    self._tab_colors, self._selected_theme(),
                    side == "active", key)
                label = dict(TAB_STATES)[key]
                button.setText(f"{label} {color}")
                button.setStyleSheet(f"color:{color}")
                button.setEnabled(custom)
            for key, preview in self._tab_color_previews.items():
                parts = []
                for side, active in (("active", True),
                                     ("inactive", False)):
                    color = resolve_tab_color(
                        self._tab_colors, self._selected_theme(), active, key)
                    if self._tab_colors["display"] == "mark" \
                            and key != "default":
                        parts.append(
                            f'<span style="color:{color}">●</span>'
                            f" スレタイトル")
                    else:
                        parts.append(
                            f'<span style="color:{color}">'
                            "スレタイトル</span>")
                preview.setStyleSheet(
                    "background-color:"
                    f"{self._selected_theme_background()};"
                    "padding:0 4px;")
                preview.setText(" / ".join(parts))

        self._refresh_tab_color_preview = refresh

        def pick(side: str, key: str, label: str) -> None:
            from PySide6.QtGui import QColor
            from PySide6.QtWidgets import QColorDialog
            current = self._tab_colors[side][key]
            color = QColorDialog.getColor(
                QColor(current), self,
                f"{'アクティブ' if side == 'active' else '非アクティブ'}"
                f"タブ: {label}")
            if color.isValid():
                self._tab_colors[side][key] = color.name()
                refresh()

        for row, (key, label) in enumerate(TAB_STATES, start=1):
            grid.addWidget(QLabel(label, grid_widget), row, 0)
            for col, side in enumerate(("active", "inactive"), start=1):
                button = QPushButton(label, grid_widget)
                button.clicked.connect(
                    lambda _c=False, sd=side, k=key, lb=label:
                    pick(sd, k, lb))
                self._tab_color_buttons[(side, key)] = button
                grid.addWidget(button, row, col)
            preview = QLabel("", grid_widget)
            self._tab_color_previews[key] = preview
            grid.addWidget(preview, row, 3)

        def on_mode() -> None:
            self._tab_colors["mode"] = (
                "custom" if self._tab_mode_custom.isChecked()
                else "auto")
            refresh()

        def on_display() -> None:
            self._tab_colors["display"] = (
                "mark" if self._tab_display_mark.isChecked()
                else "style")
            refresh()

        self._tab_mode_auto.toggled.connect(lambda _on: on_mode())
        self._tab_mode_custom.toggled.connect(lambda _on: on_mode())
        self._tab_display_mark.toggled.connect(
            lambda _on: on_display())
        self._tab_display_style.toggled.connect(
            lambda _on: on_display())

        def reset() -> None:
            # 色だけ既定へ戻す（モード・表示の選択は保つ）
            defaults = default_tab_colors()
            self._tab_colors["active"] = defaults["active"]
            self._tab_colors["inactive"] = defaults["inactive"]
            refresh()

        reset_button = QPushButton("タブ色を既定に戻す", page)
        reset_button.clicked.connect(reset)

        content = QWidget(page)
        content_layout = QVBoxLayout(content)
        content_layout.addWidget(grid_widget)
        content_layout.addWidget(reset_button)
        content_layout.addWidget(QLabel(
            "※「おまかせ」ではテーマの色を使います。色は文字色か●マークで示します。重要レスありは新着ありより優先されます。", content))
        scroll = QScrollArea(page)
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll, 1)
        refresh()
        return page

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # 画面外に出て「開かない」ように見えるのを防ぐ
        # （保存サイズ・モニタ構成変化・最前面の親の裏など）
        ensure_dialog_on_screen(self)
        if self._shown_size is not None:
            return
        # レイアウト確定後（スプリッタの実配分が決まってから）に
        # 表示直後の大きさを控える。最小化からの復帰等で
        # 上書きしないよう初回だけ
        from PySide6.QtCore import QTimer

        def record() -> None:
            if self._shown_size is not None:
                return
            from PySide6.QtCore import Qt
            if self.windowState() & (
                    Qt.WindowState.WindowMaximized
                    | Qt.WindowState.WindowMinimized
                    | Qt.WindowState.WindowFullScreen):
                return  # 通常サイズで開いた時点だけを基準にする
            self._shown_size = [self.width(), self.height()]
            splitter = getattr(self, "splitter", None)
            if splitter is not None and splitter.sizes():
                self._shown_tree_width = splitter.sizes()[0]

        QTimer.singleShot(0, record)

    def capture_geometry(self):
        """閉じた時点の大きさと左ツリー幅（次回も同じで開く）。

        最大化・最小化中は通常サイズを覚える（次回いきなり
        最大化で開かないように）。小さい画面でクランプされて
        開いたまま未変更で閉じた場合は、元の保存値を
        小さい画面の大きさへ浸食しない。
        """
        from PySide6.QtCore import Qt
        if self.windowState() & (
                Qt.WindowState.WindowMaximized
                | Qt.WindowState.WindowMinimized
                | Qt.WindowState.WindowFullScreen):
            rect = self.normalGeometry()
            size = [rect.width(), rect.height()]
        else:
            size = [self.width(), self.height()]
        tree_width = self._initial_tree_width
        splitter = getattr(self, "splitter", None)
        if splitter is not None and splitter.sizes():
            tree_width = splitter.sizes()[0]
        return resolve_captured_geometry(
            size, tree_width,
            self._shown_size, self._shown_tree_width,
            self._initial_dialog_size, self._initial_tree_width)

    def _build_menu_page(self, settings, window) -> QWidget:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        from .menuconfig import MENU_KINDS
        page = QWidget(self)
        layout = QVBoxLayout(page)
        self.menu_icons_check = QCheckBox(
            "メニュー項目にアイコンを表示する", self)
        self.menu_icons_check.setChecked(
            getattr(settings, "menu_icons_enabled", True)
            is not False)
        layout.addWidget(self.menu_icons_check)
        icon_size_row = QHBoxLayout()
        icon_size_row.addWidget(QLabel(
            "ツールバーのアイコンサイズ", self))
        self.toolbar_icon_size_combo = QComboBox(self)
        for _size, _label in ((16, "小（16px）"),
                              (24, "中（24px・既定）"),
                              (32, "大（32px）")):
            self.toolbar_icon_size_combo.addItem(_label, _size)
        from .menuui import sanitize_toolbar_icon_size
        _current = sanitize_toolbar_icon_size(
            getattr(settings, "toolbar_icon_size", 24))
        self.toolbar_icon_size_combo.setCurrentIndex(
            self.toolbar_icon_size_combo.findData(_current))
        icon_size_row.addWidget(self.toolbar_icon_size_combo)
        icon_size_row.addWidget(QLabel(
            "小ではツールバーも低くなります", self))
        icon_size_row.addStretch(1)
        layout.addLayout(icon_size_row)
        # 縦バー（縦メニュー・縦アイコン・縦アドレス／検索）。
        # 既存の横バーを回すのではなく左右専用の縦バーを出し、
        # 横バーは非表示にできる
        self.vertical_bars_check = QCheckBox(
            "縦バーを表示する", self)
        self.vertical_bars_check.setChecked(
            getattr(settings, "vertical_bars_enabled", False)
            is True)
        layout.addWidget(self.vertical_bars_check)
        _vrow = QHBoxLayout()
        _vrow.addWidget(QLabel("縦バーの配置", self))
        self.vertical_side_combo = QComboBox(self)
        from .windowlayout import (VERTICAL_BARS_SIDES,
                                   sanitize_vertical_side)
        for _side, _side_label in VERTICAL_BARS_SIDES.items():
            self.vertical_side_combo.addItem(_side_label, _side)
        self.vertical_side_combo.setCurrentIndex(
            self.vertical_side_combo.findData(
                sanitize_vertical_side(
                    getattr(settings, "vertical_bars_side", "left"))))
        _vrow.addWidget(self.vertical_side_combo)
        _vrow.addWidget(QLabel(
            "ドラッグでも左右を移せます", self))
        _vrow.addStretch(1)
        layout.addLayout(_vrow)
        self.vertical_hide_horizontal_check = QCheckBox(
            "縦バー表示中は横バーを隠す", self)
        self.vertical_hide_horizontal_check.setChecked(
            getattr(settings, "vertical_hide_horizontal", True)
            is not False)
        layout.addWidget(self.vertical_hide_horizontal_check)
        # アドレス／検索欄は開閉式。閉じると縦バーが細くなる
        self.vertical_address_open_check = QCheckBox(
            "縦アドレス欄を開いておく", self)
        self.vertical_address_open_check.setChecked(
            getattr(settings, "vertical_address_open", False)
            is True)
        layout.addWidget(self.vertical_address_open_check)
        self.vertical_search_open_check = QCheckBox(
            "縦検索欄を開いておく", self)
        self.vertical_search_open_check.setChecked(
            getattr(settings, "vertical_search_open", False)
            is True)
        layout.addWidget(self.vertical_search_open_check)
        layout.addWidget(QLabel(
            "チェックで表示・非表示、上下ボタンで順序を変えられます。項目のダブルクリックで表示文字も編集できます（空欄で既定に戻ります）。隠してもショートカットやジェスチャは使えます。",
            self))
        self.menu_kind_combo = QComboBox(self)
        for kind, label in MENU_KINDS.items():
            self.menu_kind_combo.addItem(label, kind)
        layout.addWidget(self.menu_kind_combo)
        catalog = {}
        # 手編集分（カタログ外項目・ラベル別名）の保持用に
        # 現在の MenuConfig を控える。保存時にカタログ分だけ
        # で再構築すると手編集が黙って消えてしまう
        self._menu_original_config = getattr(
            window, "menu_config", None)
        self._menu_reset_kinds = set()
        if window is not None and hasattr(window, "menu_catalog"):
            try:
                catalog = window.menu_catalog()
            except Exception:  # noqa: BLE001
                catalog = {}
        # kind -> [[id, label, hidden, default_index, custom], ...]
        self._menu_edit_state = {
            kind: [(list(entry) + [""])[:5]
                   for entry in catalog.get(kind, [])]
            for kind in MENU_KINDS}
        self._menu_edit_kind = None
        # カタログが取れなかったときは保存で既存の
        # MenuConfig.ini を空で上書きしない
        self._menu_catalog_available = any(
            self._menu_edit_state.values())
        self.menu_item_list = QListWidget(self)
        layout.addWidget(self.menu_item_list)
        buttons = QHBoxLayout()
        up = QPushButton("上へ", self)
        down = QPushButton("下へ", self)
        reset_label = QPushButton("選択項目の文字を既定に戻す", self)
        reset = QPushButton("このメニューを既定に戻す", self)
        buttons.addWidget(up)
        buttons.addWidget(down)
        buttons.addWidget(reset_label)
        buttons.addWidget(reset)
        layout.addLayout(buttons)

        def store_current():
            if self._menu_edit_kind is None:
                return
            from .menuconfig import sanitize_custom_label
            entries = []
            for row in range(self.menu_item_list.count()):
                item = self.menu_item_list.item(row)
                default_label = item.data(
                    Qt.ItemDataRole.UserRole + 2)
                edited = sanitize_custom_label(item.text())
                entries.append([
                    item.data(Qt.ItemDataRole.UserRole),
                    default_label,
                    # entry[2] は hidden（チェックなし=非表示）
                    item.checkState() != Qt.CheckState.Checked,
                    item.data(Qt.ItemDataRole.UserRole + 1),
                    # 空・既定と同じ文字は既定に戻す
                    "" if edited == sanitize_custom_label(
                        default_label) else edited])
            self._menu_edit_state[self._menu_edit_kind] = entries

        def show_kind(kind):
            store_current()
            self._menu_edit_kind = kind
            self.menu_item_list.clear()
            for entry in self._menu_edit_state.get(kind, []):
                item_id, label, hidden, default_index = entry[:4]
                custom = entry[4] if len(entry) > 4 else ""
                item = QListWidgetItem(
                    custom or label, self.menu_item_list)
                item.setData(Qt.ItemDataRole.UserRole, item_id)
                item.setData(Qt.ItemDataRole.UserRole + 1,
                             default_index)
                item.setData(Qt.ItemDataRole.UserRole + 2, label)
                item.setToolTip(
                    f"既定: {label}\n"
                    "ダブルクリックで表示文字を編集"
                    "（空にすると既定に戻ります）")
                item.setFlags(
                    item.flags()
                    | Qt.ItemFlag.ItemIsUserCheckable
                    | Qt.ItemFlag.ItemIsEditable)
                item.setCheckState(
                    Qt.CheckState.Unchecked if hidden
                    else Qt.CheckState.Checked)

        def move(delta):
            row = self.menu_item_list.currentRow()
            target = row + delta
            if row < 0 or not 0 <= target < \
                    self.menu_item_list.count():
                return
            item = self.menu_item_list.takeItem(row)
            self.menu_item_list.insertItem(target, item)
            self.menu_item_list.setCurrentRow(target)

        def reset_kind():
            kind = self._menu_edit_kind
            if kind is None:
                return
            entries = sorted(
                self._menu_edit_state.get(kind, []),
                key=lambda e: e[3])
            for entry in entries:
                entry[2] = False
                if len(entry) > 4:
                    entry[4] = ""
            self._menu_edit_state[kind] = entries
            self._menu_reset_kinds.add(kind)
            self._menu_edit_kind = None
            show_kind(kind)

        def reset_selected_label():
            item = self.menu_item_list.currentItem()
            if item is not None:
                item.setText(item.data(
                    Qt.ItemDataRole.UserRole + 2))

        def on_item_changed(item):
            # 空に編集したら既定文字へ戻して見せる
            # （itemChanged は QListWidget の実在シグナル。
            # スタブで確認。setText の再発火は値が空でない
            # ので止まる）
            if not item.text().strip():
                default_label = item.data(
                    Qt.ItemDataRole.UserRole + 2)
                if default_label:
                    item.setText(default_label)

        # currentIndexChanged / clicked は実在シグナル
        self.menu_kind_combo.currentIndexChanged.connect(
            lambda _i: show_kind(
                self.menu_kind_combo.currentData()))
        up.clicked.connect(lambda: move(-1))
        down.clicked.connect(lambda: move(1))
        reset_label.clicked.connect(reset_selected_label)
        reset.clicked.connect(reset_kind)
        self.menu_item_list.itemChanged.connect(on_item_changed)
        self._menu_store_current = store_current
        show_kind(self.menu_kind_combo.currentData())
        return page

    def show_page(self, category: str, name: str) -> bool:
        """指定ページを開いた状態にする（外部コマンド編集への直行用）。"""
        index = self._page_index.get(f"{category}/{name}")
        if index is None:
            return False
        self.pages.setCurrentIndex(index)
        for i in range(self.tree.topLevelItemCount()):
            cat_item = self.tree.topLevelItem(i)
            if cat_item.text(0) != category:
                continue
            for j in range(cat_item.childCount()):
                item = cat_item.child(j)
                if item.data(0, 0x0100) == index:
                    self.tree.setCurrentItem(item)
                    return True
        return True

    def command_result(self) -> bytes | None:
        """command.dat の保存内容（未編集なら None）。"""
        editor = getattr(self, "command_editor", None)
        return editor.result_bytes() if editor is not None else None

    def keyconf_result(self):
        """keyconf.ini の (保存内容, キー, キャプション)。
        未編集なら None。"""
        editor = getattr(self, "keyconf_editor", None)
        return editor.result() if editor is not None else None

    def accept(self) -> None:
        # 外部コマンドの不正入力・外部変更の上書きは、閉じる前に
        # 理由を出して止める（黙って壊れた command.dat を書かない）
        editor = getattr(self, "command_editor", None)
        # 編集を元に戻した等で書く内容が無いときは、外部変更の
        # 上書き確認もしない（確認して元の内容で上書きすると
        # 外部変更を消してしまう）
        if editor is not None and editor.dirty \
                and editor.result_bytes() is not None:
            problems = editor.validation_errors()
            if problems:
                self.show_page("機能", "外部コマンド")
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(
                    self, "外部コマンド",
                    "command.dat を保存できません:\n"
                    + "\n".join(problems))
                return
            if editor.disk_changed():
                self.show_page("機能", "外部コマンド")
                from PySide6.QtWidgets import QMessageBox
                answer = QMessageBox.question(
                    self, "外部コマンド",
                    "command.dat が設定画面を開いている間に"
                    "外部で変更されています。"
                    "編集内容で上書きしますか？")
                if answer != QMessageBox.StandardButton.Yes:
                    return
        # キーコンフィグも同様（不正なキー・外部変更の上書きは
        # 閉じる前に理由を出して止める。競合は表示のみ）
        key_editor = getattr(self, "keyconf_editor", None)
        if key_editor is not None:
            key_editor.flush_pending()
        if key_editor is not None and key_editor.dirty \
                and key_editor.result() is not None:
            problems = key_editor.validation_errors()
            if problems:
                self.show_page("機能", "キーコンフィグ")
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.warning(
                    self, "キーコンフィグ",
                    "keyconf.ini を保存できません:\n"
                    + "\n".join(problems))
                return
            if key_editor.disk_changed():
                self.show_page("機能", "キーコンフィグ")
                from PySide6.QtWidgets import QMessageBox
                answer = QMessageBox.question(
                    self, "キーコンフィグ",
                    "keyconf.ini が設定画面を開いている間に"
                    "外部で変更されています。"
                    "編集内容で上書きしますか？")
                if answer != QMessageBox.StandardButton.Yes:
                    return
        super().accept()

    def menu_config_result(self):
        """編集結果の MenuConfig（カタログ無しなら None）。"""
        if not getattr(self, "_menu_catalog_available", False):
            return None
        from .menuconfig import merge_catalog_result
        store = getattr(self, "_menu_store_current", None)
        if store is not None:
            store()
        return merge_catalog_result(
            getattr(self, "_menu_original_config", None),
            getattr(self, "_menu_edit_state", {}),
            getattr(self, "_menu_reset_kinds", set()))

    def _cleanup_legacy_backups(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        window = self._owner_window
        config_dir = getattr(window, "config_dir", None)
        if config_dir is None:
            QMessageBox.information(
                self, "旧バックアップの整理",
                "設定フォルダを特定できませんでした")
            return
        from .backup import legacy_plaintext_backups
        legacy = legacy_plaintext_backups(config_dir)
        if not legacy:
            QMessageBox.information(
                self, "旧バックアップの整理",
                "平文入りの可能性がある旧バックアップは"
                "ありません")
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle("旧バックアップの整理")
        confirm.setText(
            f"平文の認証情報を含む可能性がある旧世代が"
            f"{len(legacy)}件あります。削除しますか？\n"
            "削除後は、認証情報除外の新しい世代を手動で"
            "作り直してください。")
        confirm.setStandardButtons(
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No)
        confirm.setDefaultButton(QMessageBox.StandardButton.No)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        removed = 0
        for info in legacy:
            try:
                info.path.unlink()
                removed += 1
            except OSError:
                pass
        QMessageBox.information(
            self, "旧バックアップの整理",
            f"{removed}件を削除しました。必要ならツール→"
            "設定バックアップ→今すぐバックアップで作り直して"
            "ください")

    def _browse_jane_import(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, "Janeフォルダを選ぶ",
            self.jane_import_path.text().strip())
        if folder:
            self.jane_import_path.setText(folder)
            self._scan_jane_import()

    def _jane_import_dirs(self):
        window = self._owner_window
        config_dir = getattr(window, "config_dir", None)
        log_dir = getattr(window, "log_dir", None)
        return config_dir, log_dir

    def _jane_import_set_running(self, running: bool) -> None:
        self._jane_import_running = running
        self.jane_import_browse.setEnabled(not running)
        self.jane_import_scan.setEnabled(not running)
        self.jane_import_button.setEnabled(
            not running
            and bool(getattr(self, "_jane_import_plan", None)
                     and self._jane_import_plan.items))

    def _jane_import_dialog(self, label: str):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QProgressDialog
        progress = QProgressDialog(label, "キャンセル", 0, 0, self)
        progress.setWindowTitle("Janeからインポート")
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        # 実行中に設定画面を閉じて、完了コールバックが
        # 破棄済みダイアログを触らないようにする。
        # GUI自体はワーカー実行中も描画・キャンセル可能。
        progress.setWindowModality(
            Qt.WindowModality.ApplicationModal)
        progress.show()
        return progress

    def _scan_jane_import(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        if getattr(self, "_jane_import_running", False):
            return
        config_dir, log_dir = self._jane_import_dirs()
        if config_dir is None or log_dir is None:
            QMessageBox.information(
                self, "Janeからインポート",
                "設定／ログフォルダを特定できませんでした")
            return
        source = self.jane_import_path.text().strip()
        if not source:
            QMessageBox.information(
                self, "Janeからインポート",
                "Janeフォルダを選んでください")
            return
        # 数GB・数万ファイルの走査でGUIを塞がないよう
        # ワーカーで数え、進捗とキャンセルを出す
        self._jane_import_set_running(True)
        self.jane_import_plan_text.setPlainText(
            "取り込めるものを確認中…")
        progress = self._jane_import_dialog(
            "取り込めるものを確認中…")

        def job(emit, is_cancelled):
            from .janeimport import scan_jane_folder

            def _progress(count, size):
                emit((count, size))
                return not is_cancelled()

            return scan_jane_folder(source, config_dir, log_dir,
                                    _progress)

        def on_progress(value):
            count, size = value
            from .janeimport import _format_size
            progress.setLabelText(
                f"取り込めるものを確認中… {count}件"
                f"（{_format_size(size)}）")

        def done(plan):
            progress.close()
            self._jane_import_set_running(False)
            if plan.cancelled:
                self._jane_import_plan = None
                self.jane_import_plan_text.setPlainText(
                    "確認をキャンセルしました")
                self.jane_import_button.setEnabled(False)
                return
            self._jane_import_plan = plan
            lines = plan.summary_lines()
            self.jane_import_plan_text.setPlainText(
                "\n".join(lines) if lines
                else "取り込めるものが見つかりませんでした")
            self.jane_import_button.setEnabled(bool(plan.items))

        def failed(message):
            progress.close()
            self._jane_import_set_running(False)
            self.jane_import_plan_text.setPlainText(
                f"確認に失敗しました: {message}")
            QMessageBox.warning(
                self, "Janeからインポート",
                f"確認に失敗しました: {message}")

        from .asyncutil import run_async_cancellable
        cancel = run_async_cancellable(
            self, job, done, on_error=failed,
            on_progress=on_progress)
        progress.canceled.connect(cancel.set)

    def _run_jane_import(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        if getattr(self, "_jane_import_running", False):
            return
        plan = getattr(self, "_jane_import_plan", None)
        if plan is None or not plan.items:
            self._scan_jane_import()
            return
        categories = {
            category for category, check
            in self.jane_import_checks.items() if check.isChecked()}
        if not categories:
            QMessageBox.information(
                self, "Janeからインポート",
                "取り込むものが選ばれていません")
            return
        lines = plan.summary_lines(categories)
        confirm = QMessageBox(self)
        confirm.setWindowTitle("Janeからインポート")
        confirm.setText(
            "次の内容を取り込みますか？\n\n"
            + "\n".join(lines)
            + "\n\n設定ファイルは上書き前に退避します。"
              "既存のdatログは上書きしません。"
              "元のフォルダは変更しません。"
              "この設定画面で編集中のメニュー編集・"
              "キー割り当て編集は取り込み結果を優先して"
              "破棄されます。")
        confirm.setStandardButtons(
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No)
        confirm.setDefaultButton(QMessageBox.StandardButton.No)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        # コピーはワーカーで。進捗はバイト単位（数GBでも
        # int範囲に収まるよう千分率で表示）、キャンセルは
        # 大きなファイルの途中でも効く
        self._jane_import_set_running(True)
        progress = self._jane_import_dialog("インポート中…")
        progress.setMaximum(1000)
        progress.setValue(0)

        def job(emit, is_cancelled):
            from .janeimport import execute_import

            def _progress(done_bytes, total_bytes):
                emit((done_bytes, total_bytes))
                return not is_cancelled()

            return execute_import(plan, categories, _progress)

        def on_progress(value):
            done_bytes, total_bytes = value
            from .janeimport import _format_size
            if total_bytes:
                progress.setValue(
                    min(1000, done_bytes * 1000 // total_bytes))
                progress.setLabelText(
                    f"インポート中… {_format_size(done_bytes)}"
                    f" / {_format_size(total_bytes)}")

        def done(result):
            progress.close()
            self._jane_import_set_running(False)
            if result.be_accounts:
                known = {(a.get("mail"), a.get("password"))
                         for a in self._imported_be_accounts}
                for account in result.be_accounts:
                    if (account.get("mail"),
                            account.get("password")) not in known:
                        self._imported_be_accounts.append(account)
            # 取り込んだ MenuConfig.ini / command.dat を、設定OK時の
            # 旧編集状態で上書き戻さない
            self._menu_catalog_available = False
            editor = getattr(self, "command_editor", None)
            if editor is not None and not editor.dirty:
                editor.load()
            # 取り込んだ keyconf.ini を、設定OK時の旧編集状態で
            # 上書き戻さない（編集中分は確認文の通り破棄）
            key_editor = getattr(self, "keyconf_editor", None)
            if key_editor is not None:
                key_editor.load()
            window = self._owner_window
            apply_result = getattr(window, "apply_jane_import", None)
            if callable(apply_result):
                try:
                    apply_result(result)
                except Exception as e:  # noqa: BLE001
                    result.errors.append(
                        f"取り込み後の再読込に失敗: {e}"
                        "（再起動で反映されます）")
            QMessageBox.information(
                self, "Janeからインポート", result.summary())
            # 件数が変わるので計画を取り直す（これもワーカー）
            self._scan_jane_import()

        def failed(message):
            progress.close()
            self._jane_import_set_running(False)
            QMessageBox.warning(
                self, "Janeからインポート",
                f"インポートに失敗しました: {message}")

        from .asyncutil import run_async_cancellable
        cancel = run_async_cancellable(
            self, job, done, on_error=failed,
            on_progress=on_progress)
        progress.canceled.connect(cancel.set)

    def _import_be_list(self) -> None:
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        path, _ = QFileDialog.getOpenFileName(
            self, "BEIDList.txt をインポート", "",
            "BEIDList (BEIDList.txt *.txt);;すべてのファイル (*)")
        if not path:
            return
        from .be import load_be_list
        accounts = load_be_list(path)
        if not accounts:
            QMessageBox.warning(
                self, "BEIDList.txt をインポート",
                "読み込めるアカウントがありませんでした"
                "（メアド:パスワード を1行ずつ）")
            return
        self._imported_be_accounts = [
            {"mail": a.mail, "password": a.password}
            for a in accounts]
        QMessageBox.information(
            self, "BEIDList.txt をインポート",
            f"{len(accounts)}件を読み込みました。設定を保存すると"
            "選択中の保存方法（既定はセッション中のみ）で"
            "扱われます。元のファイルは変更しません")

    def apply_to(self, settings: Settings) -> None:
        size, tree_width = self.capture_geometry()
        settings.settings_dialog_size = size
        settings.settings_dialog_tree_width = tree_width
        settings.restore_session = self.restore_check.isChecked()
        settings.restore_view_position = \
            self.restore_position_check.isChecked()
        settings.sound_on_update = self.sound_check.isChecked()
        settings.embed_images = self.embed_check.isChecked()
        settings.res_url_popup_prefetch = \
            self.res_url_prefetch_check.isChecked()
        from .popupsize import sanitize_id_popup_max_res
        settings.id_popup_max_res = sanitize_id_popup_max_res(
            self.id_popup_max_res_spin.value())
        settings.log_delete_confirm = \
            self.log_delete_confirm_check.isChecked()
        settings.log_delete_include_image_cache = \
            self.log_delete_image_cache_check.isChecked()
        settings.log_clean_confirm = \
            self.log_clean_confirm_check.isChecked()
        settings.backup_auto_enabled = \
            self.backup_auto_check.isChecked()
        settings.backup_periodic_enabled = \
            self.backup_periodic_check.isChecked()
        settings.backup_auto_interval_minutes = \
            self.backup_interval_spin.value()
        for _attr, _spin in self.backup_keep_spins.items():
            setattr(settings, _attr, _spin.value())
        from .credentials import (sanitize_backup_policy,
                                  sanitize_storage)
        settings.backup_credential_policy = sanitize_backup_policy(
            self.backup_credential_combo.currentData())
        settings.credential_storage = sanitize_storage(
            self.credential_storage_combo.currentData())
        settings._session_be_accounts = list(
            getattr(self, "_imported_be_accounts", []) or [])
        settings.theme = self._selected_theme()
        from .write_identity import (global_fixed_set_after_settings,
                                     normalize_mail, normalize_name)
        settings.default_name = normalize_name(self.default_name.text())
        settings.default_mail = normalize_mail(self.default_mail.text())
        # 未変更なら指定済みフラグを保持（片側だけ空／両方空の
        # 固定を無関係な設定変更で解除しない）。変更して両方
        # 空にしたら解除、片側だけでもその組で固定する
        initial = getattr(self, "_initial_global_fixed",
                          ("", "", False))
        settings.global_fixed_set = global_fixed_set_after_settings(
            initial[0], initial[1], initial[2],
            settings.default_name, settings.default_mail)
        settings.record_kakikomi = self.kakikomi_check.isChecked()
        settings.memo_panel_enabled = \
            self.memo_panel_check.isChecked()
        settings.post_target_confirm = \
            self.post_target_confirm_check.isChecked()
        settings.proofread_enabled = \
            self.proofread_check.isChecked()
        settings.menu_icons_enabled = \
            self.menu_icons_check.isChecked()
        from .menuui import sanitize_toolbar_icon_size
        settings.toolbar_icon_size = sanitize_toolbar_icon_size(
            self.toolbar_icon_size_combo.currentData())
        from .windowlayout import sanitize_vertical_side
        settings.vertical_bars_enabled = \
            self.vertical_bars_check.isChecked()
        settings.vertical_bars_side = sanitize_vertical_side(
            self.vertical_side_combo.currentData())
        settings.vertical_hide_horizontal = \
            self.vertical_hide_horizontal_check.isChecked()
        settings.vertical_address_open = \
            self.vertical_address_open_check.isChecked()
        settings.vertical_search_open = \
            self.vertical_search_open_check.isChecked()
        # 横バーは上下だけ。ドラッグで下へ移した配置は
        # 無関係な設定保存で上へ戻さない
        from .windowlayout import sanitize_toolbar_area
        settings.menubar_area = sanitize_toolbar_area(
            settings.menubar_area)
        settings.toolbar_area = sanitize_toolbar_area(
            settings.toolbar_area)
        from .proofread import sanitize_proofread_rules
        settings.proofread_rules = sanitize_proofread_rules({
            rule: check.isChecked()
            for rule, check in
            self.proofread_rule_checks.items()})
        from .proofread import sanitize_long_sentence_limit
        settings.proofread_long_sentence_limit = \
            sanitize_long_sentence_limit(
                self.proofread_long_sentence_limit.value())
        settings.write_wait_adjust = self.wait_adjust.value()
        settings.account_id = self.account_id.text().strip()
        settings.account_password = self.account_password.text()
        settings.session_id = self.session_id.text().strip()
        settings.be_mail = self.be_mail.text()
        settings.be_password = self.be_password.text()
        settings.be_confirm = self.be_confirm.isChecked()
        settings.be_checkout_minutes = self.be_checkout.value()
        settings.ng_transparent = self.transparent_check.isChecked()
        settings.ng_chain_enabled = self.ng_chain_check.isChecked()
        from .ng import sanitize_chain_depth
        settings.ng_chain_depth = sanitize_chain_depth(
            self.ng_chain_depth.value())
        settings.image_mosaic_ng_url = \
            self.image_mosaic_ng_url_check.isChecked()
        settings.proxy_url = self.proxy_url.text().strip()
        settings.external_browser = self.external_browser.text().strip()
        from .paths import normalized_log_dir_setting
        settings.log_dir_path = normalized_log_dir_setting(
            self.log_dir_path.text().strip(),
            getattr(self._owner_window, "app_dir", None))
        settings.skin_path = self.skin_path.text().strip()
        settings.image_cache_path = self.image_cache_path.text().strip()
        settings.hidden_columns = [
            col for col, check in self.column_checks.items()
            if not check.isChecked()]
        settings.new_thread_mark_hours = sanitize_new_mark_hours(
            self.new_thread_mark_hours.value())
        # オフ→オンの遷移は設定保存後に共通経路で走査を
        # 発火させるため印を付ける（app側で消費する）
        settings._past_turned_on = (
            settings.show_past_logs_in_list is not True
            and self.show_past_logs_check.isChecked())
        settings.show_past_logs_in_list = \
            self.show_past_logs_check.isChecked()
        settings.momentum_highlight_enabled = \
            self.momentum_highlight_check.isChecked()
        settings.momentum_highlight_threshold = \
            sanitize_momentum_threshold(
                self.momentum_highlight_threshold.value())
        settings.momentum_highlight_color = \
            sanitize_momentum_color(
                self._momentum_highlight_color)
        settings.font_size = self.font_size.value()
        settings.font_size_board = self.font_size_board.value()
        settings.font_size_list = self.font_size_list.value()
        settings.font_size_board_tab = self.font_size_board_tab.value()
        settings.font_size_thread_tab = self.font_size_thread_tab.value()
        from .tabsize import sanitize_tab_height, sanitize_tab_width
        settings.board_tab_width = sanitize_tab_width(
            self.board_tab_width.value())
        settings.board_tab_height = sanitize_tab_height(
            self.board_tab_height.value())
        settings.thread_tab_width = sanitize_tab_width(
            self.thread_tab_width.value())
        settings.thread_tab_height = sanitize_tab_height(
            self.thread_tab_height.value())
        # 旧共通設定を残すと、両方自動に戻したときに移行で
        # 古い値が復活してしまう（右クリック設定と同じ扱い）
        settings.tab_width = 0
        settings.tab_height = 0
        spin_value = self.wheel_scroll_multiplier.value()
        initial = getattr(
            self, "_initial_wheel_scroll_multiplier", None)
        if initial is not None and not getattr(
                self, "_wheel_scroll_multiplier_dirty", False):
            # スピンを触っていない（表示丸め分だけ）なら
            # 手編集値をそのまま残す
            spin_value = initial
        settings.wheel_scroll_multiplier = \
            sanitize_wheel_scroll_multiplier(spin_value)
        settings.tab_wheel_switch = \
            self.tab_wheel_switch_check.isChecked()
        settings.tab_wheel_reverse = \
            self.tab_wheel_direction_combo.currentData() is True
        settings.tab_middle_click_close = \
            self.tab_middle_click_close_check.isChecked()
        settings.tab_middle_click_restore_closed = \
            self.tab_middle_click_restore_check.isChecked()
        settings.board_list_edge_hover = \
            self.board_edge_hover_check.isChecked()
        settings.board_list_pinned = \
            self.board_pin_check.isChecked()
        settings.find_extract_in_new_tab = \
            self.find_extract_new_tab_check.isChecked()
        settings.split_tab_drag = \
            self.split_tab_drag_check.isChecked()
        settings.split_drop_to_split = \
            self.split_drop_to_split_check.isChecked()
        settings.split_remember_ratio = \
            self.split_remember_ratio_check.isChecked()
        from .splitdrag import sanitize_ratio_percent as _srp
        settings.split_default_ratio_percent = _srp(
            self.split_default_ratio.value())
        settings.skin_name = self.skin_name.text().strip() or "default"
        settings.image_cache = self.cache_check.isChecked()
        settings.image_two_page = self.image_two_page_check.isChecked()
        settings.image_right_to_left = self.image_rtl_check.isChecked()
        settings.image_fit = self.image_fit_check.isChecked()
        settings.image_mosaic_all = \
            self.image_mosaic_all_check.isChecked()
        settings.video_viewer_in_window = \
            self.video_in_window_check.isChecked()
        settings.video_repeat = \
            self.video_repeat_check.isChecked()
        settings.video_gif_fps = \
            self.video_gif_fps_combo.currentData()
        settings.video_gif_width = \
            self.video_gif_width_combo.currentData()
        from .thumblimits import (sanitize_be_icon_limit,
                                  sanitize_image_limit,
                                  sanitize_video_limit)
        settings.thumbnail_auto_fetch = \
            self.thumbnail_auto_fetch_check.isChecked()
        settings.thumbnail_fetch_on_render = \
            self.thumbnail_fetch_on_render_check.isChecked()
        settings.thumbnail_fetch_on_hover = \
            self.thumbnail_fetch_on_hover_check.isChecked()
        settings.animate_gif_thumbnails = \
            self.animate_gif_thumbnails_check.isChecked()
        from .thumblimits import sanitize_gif_thumb_max_mb
        settings.gif_thumbnail_max_mb = \
            sanitize_gif_thumb_max_mb(
                self.gif_thumbnail_max_mb_spin.value())
        settings.thumbnail_image_limit = sanitize_image_limit(
            self.thumbnail_image_limit_spin.value())
        settings.thumbnail_be_icon_limit = \
            sanitize_be_icon_limit(
                self.thumbnail_be_icon_limit_spin.value())
        settings.thumbnail_video_limit = sanitize_video_limit(
            self.thumbnail_video_limit_spin.value())
        from .thumblimits import sanitize_thumbnail_size_px
        settings.thumbnail_size_px = \
            sanitize_thumbnail_size_px(
                self.thumbnail_size_px_spin.value())
        from .colors import sanitize_area_styles
        settings.area_styles = sanitize_area_styles(self._area_styles)
        # 表示サイズと領域サイズが同値だった領域は、表示サイズの
        # 変更へ追随させる（領域が優先されるため、表示サイズだけ
        # 変えても効かないように見えるのを防ぐ）。領域で意図的に
        # 違うサイズを指定している場合はそちらを正とする
        for spin_name, area_key in (
                ("font_size", "thread_view"),
                ("font_size_board", "tree"),
                ("font_size_list", "list"),
                ("font_size_board_tab", "other"),
                ("font_size_thread_tab", "thread_title")):
            initial = self._initial_font_sizes.get(spin_name)
            new_value = getattr(settings, spin_name)
            entry = settings.area_styles.get(area_key)
            if initial is not None and new_value != initial \
                    and isinstance(entry, dict) \
                    and entry.get("font_size") == initial:
                entry["font_size"] = new_value
        settings.anchor_color_thresholds = list(
            self._anchor_thresholds)
        settings.anchor_colors = list(self._anchor_colors)
        # 人気レス閾値は被アンカー色の2段階目と共通。
        # 抽出で使う段階は別に保存する（既定2＝従来通り）
        settings.popular_threshold = self._anchor_thresholds[1]
        combo = getattr(self, "_popular_stage_combo", None)
        if combo is not None:
            from .popular import sanitize_stage
            settings.popular_stage = sanitize_stage(
                combo.currentIndex() + 1)
        settings.link_color = self._link_color
        settings.anchor_link_color = self._anchor_link_color
        settings.id_base_color = self._id_base_color
        from .tabcolors import sanitize_tab_colors
        settings.tab_colors = sanitize_tab_colors(self._tab_colors)
