"""スレビュー内検索・抽出と検索オプション（MainWindowミックスイン）。

Jane Style の検索バー相当: 通常/正規表現/migemo、マルチワード
AND/OR、全角半角一致、インクリメンタル検索、抽出、抽出＋ツリー。
オプションはスレ一覧のタイトル絞り込みと共有し、config.json に
保存する（どちらのバーで変えても両方に反映される）。
"""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox

from .findquery import FindOptions, compile_find, sanitize_find_options

_MODE_LABELS = (("normal", "通常"), ("regex", "正規表現"),
                ("migemo", "migemo"))
_MULTI_LABELS = (("and", "AND"), ("or", "OR"))


class FindOpsMixin:
    # --- オプション ---
    def find_options(self) -> FindOptions:
        s = self.settings
        return sanitize_find_options(
            getattr(s, "find_mode", "normal"),
            getattr(s, "find_multiword", "and"),
            getattr(s, "find_incremental", True),
            getattr(s, "find_width_insensitive", False))

    def _find_matcher(self, query: str | None = None):
        if query is None:
            edit = getattr(self, "find_edit", None)
            query = edit.currentText() if edit is not None else ""
        return compile_find(query, self.find_options())

    def build_find_option_widgets(self, parent) -> dict:
        """検索オプションワジェット一式を作る（両バーで共有設定）。"""
        options = self.find_options()
        mode = QComboBox(parent)
        for value, label in _MODE_LABELS:
            mode.addItem(label, value)
        mode.setCurrentIndex(
            [v for v, _ in _MODE_LABELS].index(options.mode))
        mode.setToolTip("検索方法（通常／正規表現／migemo）")
        multi = QComboBox(parent)
        for value, label in _MULTI_LABELS:
            multi.addItem(label, value)
        multi.setCurrentIndex(
            [v for v, _ in _MULTI_LABELS].index(options.multiword))
        multi.setToolTip("マルチワード（空白区切り）の結合方法")
        incremental = QCheckBox("インクリメンタル", parent)
        incremental.setChecked(options.incremental)
        incremental.setToolTip("入力しながら即時に検索する")
        width = QCheckBox("全半角一致", parent)
        width.setChecked(options.width_insensitive)
        width.setToolTip(
            "全角/半角・大文字小文字・ひらがな/カタカナの揺れを吸収")
        widgets = {"mode": mode, "multi": multi,
                   "incremental": incremental, "width": width}
        if not hasattr(self, "_find_option_widgets"):
            self._find_option_widgets = []
        self._find_option_widgets.append(widgets)
        mode.currentIndexChanged.connect(
            lambda _i: self._on_find_options_changed())
        multi.currentIndexChanged.connect(
            lambda _i: self._on_find_options_changed())
        incremental.toggled.connect(
            lambda _on: self._on_find_options_changed())
        width.toggled.connect(
            lambda _on: self._on_find_options_changed())
        return widgets

    def _sync_find_option_widgets(self) -> None:
        options = self.find_options()
        for widgets in getattr(self, "_find_option_widgets", []):
            for key, value, labels in (
                    ("mode", options.mode, _MODE_LABELS),
                    ("multi", options.multiword, _MULTI_LABELS)):
                combo = widgets[key]
                combo.blockSignals(True)
                combo.setCurrentIndex(
                    [v for v, _ in labels].index(value))
                combo.blockSignals(False)
            for key, value in (("incremental", options.incremental),
                               ("width", options.width_insensitive)):
                box = widgets[key]
                box.blockSignals(True)
                box.setChecked(value)
                box.blockSignals(False)

    def _on_find_options_changed(self) -> None:
        # 変更元のウィジェットから読み、設定へ保存して両バーへ同期
        sender_widgets = None
        for widgets in getattr(self, "_find_option_widgets", []):
            if self.sender() in widgets.values():
                sender_widgets = widgets
                break
        if sender_widgets is None:
            return
        s = self.settings
        s.find_mode = sender_widgets["mode"].currentData()
        s.find_multiword = sender_widgets["multi"].currentData()
        s.find_incremental = sender_widgets["incremental"].isChecked()
        s.find_width_insensitive = sender_widgets["width"].isChecked()
        s.save(self.log_dir / "config.json")
        self._sync_find_option_widgets()
        # スレ一覧の絞り込みとスレビューのハイライト/抽出へ即反映
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(search.currentText(),
                                     announce=True)
        self._apply_find_to_thread()

    # --- 検索バー開閉・抽出 ---
    def toggle_find_bar(self) -> None:
        if self.find_bar.isVisible():
            self.find_bar.hide()
            # 抽出中まま閉じるとレスが隠れたままになるので解除する
            if getattr(self, "find_extract_mode", "none") != "none":
                self.set_find_extract("none", rerender=True)
            view = self.active_group.currentWidget()
            if view is not None:
                view.setExtraSelections([])
                view.setFocus()
        else:
            # 検索バーはスレビュー側。2ペインで一覧側のときは寄せる
            self.show_pane_right_side("review")
            self.find_bar.show()
            self.find_edit.setFocus()
            self.find_edit.lineEdit().selectAll()

    def set_find_extract(self, mode: str, rerender: bool = True) -> None:
        """抽出 / 抽出＋ツリー / 解除（mode: none/extract/extract_tree）。"""
        if mode not in ("none", "extract", "extract_tree"):
            mode = "none"
        if mode != "none":
            query = self.find_edit.currentText().strip()
            if not query:
                self.statusBar().showMessage(
                    "抽出する検索語を入力してください")
                mode = "none"
            else:
                matcher = self._find_matcher(query)
                if matcher.error:
                    self.statusBar().showMessage(matcher.error)
                    mode = "none"
                else:
                    self._record_search_history(query)
        self.find_extract_mode = mode
        for key, button in (("extract", getattr(
                self, "find_extract_button", None)),
                ("extract_tree", getattr(
                    self, "find_extract_tree_button", None))):
            if button is not None:
                button.blockSignals(True)
                button.setChecked(mode == key)
                button.blockSignals(False)
        if rerender:
            # 抽出状態は全タブ共通。現在のタブだけ描き直すと
            # 他タブが旧表示のまま残り、そちらで▼▶を押した
            # ときに抽出文脈の折りたたみへ突然切り替わる
            self._rerender_all_tabs()
        if mode == "none" and rerender:
            self.statusBar().showMessage("抽出を解除しました（全レス表示）")

    def toggle_find_extract_from_menu(self, mode: str) -> None:
        if getattr(self, "find_extract_mode", "none") == mode:
            self.set_find_extract("none")
            return
        if not self.find_bar.isVisible():
            self.toggle_find_bar()
        self.set_find_extract(mode)

    def _on_find_extract_toggled(self, mode: str, checked: bool) -> None:
        self.set_find_extract(mode if checked else "none")

    def _on_list_search_text_changed(self, text: str) -> None:
        if self.find_options().incremental:
            self._filter_thread_list(text, announce=True)

    def _on_list_search_committed(self) -> None:
        text = self.list_search.currentText()
        self._record_search_history(text)
        self._filter_thread_list(text, announce=True)

    # --- 入力・ハイライト・次/前 ---
    def _on_find_text_changed(self, text: str) -> None:
        if not self.find_options().incremental:
            return  # Enter/次へ/抽出ボタンで確定したときだけ検索
        self._apply_find_to_thread(debounce_extract=True)

    def _apply_find_to_thread(self, debounce_extract: bool = False) -> None:
        view = self.active_group.currentWidget()
        if view is None:
            return
        query = self.find_edit.currentText().strip()
        if getattr(self, "find_extract_mode", "none") != "none":
            if debounce_extract:
                # 入力のたびに全再描画しないよう少し待つ
                timer = getattr(self, "_find_debounce", None)
                if timer is None:
                    timer = QTimer(self)
                    timer.setSingleShot(True)
                    timer.timeout.connect(self._rerender_for_extract)
                    self._find_debounce = timer
                timer.start(250)
            else:
                self._rerender_for_extract()
            return
        if query:
            self._highlight_thread_matches(view, query)
        else:
            view.setExtraSelections([])

    def _rerender_for_extract(self) -> None:
        # 抽出クエリは全タブ共通。現在タブだけ描くと分割・
        # 分離側が旧クエリの抽出結果のまま残り、非表示タブにも
        # 保留印が付かない（表示中＋現在だけ即時、他は表示時）
        self._rerender_all_tabs()

    def find_in_thread(self, forward: bool) -> None:
        """F3/Shift+F3・Enter: 検索条件で次/前の一致へ移動する。"""
        query = (self.find_edit.currentText().strip()
                 if self.find_bar.isVisible()
                 else self.search_edit.currentText().strip())
        view = self.active_group.currentWidget()
        if view is None:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if not query:
            self.statusBar().showMessage(
                "検索語がありません（Ctrl+Fでスレ内検索を開いてください）")
            return
        matcher = self._find_matcher(query)
        if matcher.error:
            self.statusBar().showMessage(matcher.error)
            return
        self.show_pane_right_side("review")
        self._record_search_history(query)
        if getattr(self, "find_extract_mode", "none") != "none":
            # 抽出中は現在の検索語で抽出し直してから移動する
            self._rerender_for_extract()
            view = self.active_group.currentWidget()
            if view is None:
                return
        text = view.document().toPlainText()
        spans = matcher.spans(text, cap=100000)
        self._highlight_thread_matches(view, query, announce=False)
        if not spans:
            self.statusBar().showMessage(
                f"「{query}」に一致するレスはありません（0件）")
            return
        cursor = view.textCursor()
        pos = cursor.selectionEnd() if forward \
            else cursor.selectionStart()
        if forward:
            target = next((s for s in spans if s[0] >= pos), None)
            wrapped = target is None
            if wrapped:
                target = spans[0]
        else:
            before = [s for s in spans if s[1] <= pos]
            wrapped = not before
            target = before[-1] if before else spans[-1]
        from PySide6.QtGui import QTextCursor
        new_cursor = QTextCursor(view.document())
        new_cursor.setPosition(target[0])
        new_cursor.setPosition(target[1],
                               QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(new_cursor)
        # 抽出中の再描画で保留中の当て直しが残っていても
        # 検索ジャンプ先から引き戻さない
        if hasattr(view, "cancel_pending_scroll_anchor"):
            view.cancel_pending_scroll_anchor()
        view.ensureCursorVisible()
        if hasattr(view, "note_scroll_position"):
            view.note_scroll_position()
        index = spans.index(target) + 1
        note = "（先頭へ戻りました）" if wrapped and forward else \
            "（末尾へ戻りました）" if wrapped else ""
        self.statusBar().showMessage(
            f"「{query}」{index}/{len(spans)} 件目{note}")

    def _highlight_thread_matches(self, view, query: str,
                                  announce: bool = True) -> int:
        """スレッド欄の一致箇所を全件ハイライトする（先頭500件）。"""
        from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
        from PySide6.QtWidgets import QTextEdit
        matcher = self._find_matcher(query)
        if matcher.error:
            view.setExtraSelections([])
            if announce:
                self.statusBar().showMessage(matcher.error)
            return 0
        text = view.document().toPlainText()
        spans = matcher.spans(text, cap=501)
        capped = len(spans) > 500
        spans = spans[:500]
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#ffe58a"))
        fmt.setForeground(QColor("#1c1e21"))
        selections = []
        for start, end in spans:
            cursor = QTextCursor(view.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = fmt
            selections.append(selection)
        view.setExtraSelections(selections)
        if announce:
            if spans:
                suffix = "件以上（先頭500件をハイライト）" \
                    if capped else "件"
                self.statusBar().showMessage(
                    f"「{query}」{len(spans)} {suffix}")
            elif query.strip():
                self.statusBar().showMessage(
                    f"「{query}」に一致する箇所はありません（0件）")
        return len(spans)
