"""設定ダイアログのページ構築（色・フォント／タブ色／メニュー）。

settings_dialog.py から分割（2026-12-28 リファクタリング）。SettingsDialog が継承する。"""

from __future__ import annotations
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget)
from .config import Settings


class SettingsPagesMixin:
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
        # 旧「文字サイズ」ページの項目。色・フォントと被るため
        # ここへ統合した（保存キー font_size_* と既定値は不変。
        # 領域別フォントでサイズを指定した場合はそちらが優先）
        from PySide6.QtWidgets import QFormLayout as _Form
        size_section = QWidget(content)
        size_form = _Form(size_section)
        size_heading = QLabel("文字サイズ", size_section)
        _heading_font = size_heading.font()
        _heading_font.setBold(True)
        size_heading.setFont(_heading_font)
        size_form.addRow(size_heading)
        for _label, _spin in (
                ("スレ欄", self.font_size),
                ("板一覧", self.font_size_board),
                ("スレ一覧", self.font_size_list),
                ("板タブ", self.font_size_board_tab),
                ("スレタブ", self.font_size_thread_tab)):
            size_form.addRow(_label, _spin)
        size_form.addRow(QLabel(
            "画面の場所ごとの文字の大きさです。下の領域別"
            "フォントでサイズを指定した場合はそちらが"
            "優先されます。", size_section))
        content_layout.addWidget(size_section)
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

