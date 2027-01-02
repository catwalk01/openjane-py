"""スレビュー内検索・抽出と検索オプション（MainWindowミックスイン）。

Jane Style の検索バー相当: 通常/正規表現/migemo、マルチワード
AND/OR、全角半角一致、インクリメンタル検索、抽出、抽出＋ツリー。
オプションはスレ一覧のタイトル絞り込みと共有し、config.json に
保存する（どちらのバーで変えても両方に反映される）。
"""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox

from .findquery import (FindOptions, compile_find,
                        sanitize_find_options, to_utf16_spans)
from .scroll_anchor import centered_scroll_value

_MODE_LABELS = (("normal", "通常"), ("regex", "正規表現"),
                ("migemo", "migemo"))
_MULTI_LABELS = (("and", "AND"), ("or", "OR"))


class FindOpsMixin:
    def apply_search_mode_setting(self, previous_mode) -> None:
        """検索方式の切替を searcher と開いている検索窓へ反映。

        起動時の方式のままにすると、走査へ切り替えた後の
        ログ一括削除で既存 search.db を空にしたり、索引へ
        切り替えても索引更新が始まらなかったりする。
        """
        from .searchmode import log_search_mode
        mode = log_search_mode(self.settings)
        if mode == previous_mode:
            return
        searcher = getattr(self, "searcher", None)
        if searcher is not None:
            searcher.set_mode(mode)
        refresh = getattr(
            getattr(self, "_search_dialog", None),
            "refresh_search_mode", None)
        if refresh is not None:
            refresh()

    # --- 検索後に検索欄を空にする（設定、既定オフ） ---
    # 欄の文字だけ消し、結果・絞り込み・ハイライト・抽出は
    # 実行済みの語（_active_find／_thread_list_filtered_query）
    # で維持する。消去はシグナルを止めて行い、インクリメンタル
    # 検索や絞り込み解除が後から走って結果を消さないようにする。
    # 空欄のまま次へ／前へ・抽出・一覧の当て直しをしたら、
    # 実行済みの語で続ける（手で消した場合は通常の空欄扱い）
    def _clear_search_box_enabled(self) -> bool:
        return getattr(getattr(self, "settings", None),
                       "clear_search_box_after_search",
                       False) is True

    def _clear_combo_texts(self, *names: str) -> None:
        self._clearing_search_box = True
        try:
            for name in names:
                combo = getattr(self, name, None)
                if combo is None or not combo.currentText():
                    continue
                combo.blockSignals(True)
                try:
                    combo.setCurrentText("")
                finally:
                    combo.blockSignals(False)
        finally:
            self._clearing_search_box = False
        sync = getattr(self, "_sync_vertical_toggle_labels", None)
        if sync is not None:
            sync()

    def _clear_past_log_search_boxes(self) -> None:
        if self._clear_search_box_enabled():
            self._clear_combo_texts(
                "search_edit", "vertical_search_edit")

    def _clear_find_boxes(self) -> None:
        if self._clear_search_box_enabled():
            self._find_query_cleared = True
            self._clear_combo_texts(
                "find_edit", "vertical_find_edit")

    def _clear_list_search_boxes(self) -> None:
        if self._clear_search_box_enabled():
            self._list_query_cleared = True
            self._clear_combo_texts(
                "list_search", "vertical_list_search")

    def _find_box_query(self) -> str:
        """スレ内検索欄の語。検索後に空にした場合だけ実行済みを返す。"""
        edit = getattr(self, "find_edit", None)
        query = edit.currentText().strip() if edit is not None else ""
        if not query and getattr(self, "_find_query_cleared", False):
            active = getattr(self, "_active_find", None)
            if active is not None:
                return active[0]
        return query

    def _list_filter_query(self) -> str:
        """一覧絞り込みの当て直しに使う語。

        検索後に欄を空にした場合は実行済みの絞り込み語を返す
        （並べ替え・再読み込みで絞り込みが外れないように）。
        手で消した場合は空のまま全件表示へ戻る。
        """
        search = getattr(self, "list_search", None)
        text = search.currentText() if search is not None else ""
        if not text.strip() and getattr(
                self, "_list_query_cleared", False):
            return getattr(
                self, "_thread_list_filtered_query", "") or ""
        return text

    def do_search(self) -> None:
        query = self.search_edit.currentText().strip()
        self._record_search_history(query)
        self.open_search_dialog(query)
        if query:
            # ダイアログ側へ語を渡してから欄だけ空にする
            self._clear_past_log_search_boxes()

    def open_search_dialog(self, query: str = "") -> None:
        # triggered(bool) 等で文字列以外が来たら空として扱う
        if not isinstance(query, str):
            query = ""
        # ダイアログを複数開くと索引更新が並行し、板選択の
        # 保存も競合するので1つだけ使い回す。閉じた後に
        # 開き直したら候補・簡易選択を最新化する
        dialog = getattr(self, "_search_dialog", None)
        if dialog is not None:
            try:
                visible = dialog.isVisible()
            except RuntimeError:
                dialog = None
            else:
                if not visible:
                    dialog.refresh_on_reopen()
        if dialog is None:
            from .search_dialog import SearchDialog
            dialog = SearchDialog(self, self)
            self._search_dialog = dialog
        if query:
            dialog.query_edit.setCurrentText(query)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.query_edit.setFocus()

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

    # --- 実行済み検索の状態 ---
    # ハイライトは「ユーザーが実行した検索」だけに付ける。検索バーに
    # 残っているだけの語（履歴・前スレの検索語）をスレ読み込みや
    # オプション変更で勝手に検索しない。_active_find は
    # (検索語, スレキー or None) で、None は抽出中（全タブ共通）。
    # スレキーは (board_url, dat_name)。別スレを開いても検索は
    # 引き継がず、同じスレの再描画（新着・設定反映）でのみ
    # 当て直す。再描画で当て直さないビューは旧ハイライトを消す
    # （ExtraSelection は setHtml 後も旧位置に残り、無関係な
    # 文字列を光らせるため）。
    def _thread_key(self, thread):
        if thread is None:
            return None
        return (getattr(thread, "board_url", ""),
                getattr(thread, "dat_name", ""))

    def _set_active_find(self, query: str, thread=None,
                         global_scope: bool = False) -> None:
        query = query.strip()
        if not query or (not global_scope and thread is None):
            # スレが無い状態で打った語を実行済みにしない。
            # ("", "") のような仮キーに紐付けると、後で開いた
            # キーの空なスレで勝手に検索されてしまう
            self._clear_active_find()
            return
        key = None if global_scope else self._thread_key(thread)
        self._active_find = (query, key)
        self._active_find_view = None
        # 旧ハイライトは全タブ消す。同じスレの重複タブも例外に
        # しない（実行したタブだけ新しい語で光り、重複側に
        # 前の語のハイライトが残ってしまう。重複側はタブ切替・
        # 再描画の当て直しで新しい語になる）。抽出中
        # （global_scope）は直後の全タブ再描画で当て直すので
        # ここでは消さない（入力デバウンス中のちらつき防止）
        self._clear_find_highlights(keep_all=global_scope)

    def _cancel_find_debounce(self) -> None:
        timer = getattr(self, "_find_debounce", None)
        if timer is not None:
            timer.stop()

    def _clear_active_find(self) -> None:
        self._active_find = None
        self._active_find_view = None
        # 保留中の抽出再描画が、バーを閉じた後などに遅れて
        # 全タブを描き直さないようにする
        self._cancel_find_debounce()
        self._clear_find_highlights()

    def _clear_find_highlights(self,
                               keep_all: bool = False) -> None:
        if keep_all:
            return
        for _thread, view in list(
                getattr(self, "tabs", {}).values()):
            # 別タブ抽出タブのハイライトは抽出状態に紐付くので、
            # 元タブ側の検索・バー閉じで消さない
            if self._view_extract_state(view) is None:
                view.setExtraSelections([])

    def _extract_query(self, view=None) -> str:
        """抽出表示に使う実行済みの検索語（無ければ空）。

        抽出の描画が検索バーの現在値を直接読むと、インクリ
        メンタルOFFで語を書き換えただけ（未実行）の状態で
        新着・スキン変更等の再描画が走ったときに、未実行の語で
        勝手に抽出し直してしまう。抽出は全タブ共通の実行済み
        検索（key=None）だけを材料にする。
        """
        # 別タブ抽出タブはビューごとの実行済み語が材料
        state = self._view_extract_state(view) \
            if view is not None else None
        if state is not None:
            return state[1]
        active = getattr(self, "_active_find", None)
        if active is not None and active[1] is None:
            return active[0]
        return ""

    # --- 別タブ抽出（設定 find_extract_in_new_tab） ---
    # オン時は抽出状態を全タブ共通でなくビューごとに持つ
    # （view._find_extract_state = (mode, query)）。元タブは
    # 書き換えず、重複タブ側だけ抽出表示になる。オフ時は
    # 従来通り find_extract_mode の全タブ共通抽出。
    def _extract_in_new_tab(self) -> bool:
        return getattr(getattr(self, "settings", None),
                       "find_extract_in_new_tab", False) is True

    @staticmethod
    def _view_extract_state(view):
        state = getattr(view, "_find_extract_state", None)
        if isinstance(state, tuple) and len(state) == 2 \
                and state[0] in ("extract", "extract_tree") \
                and isinstance(state[1], str) and state[1]:
            return state
        return None

    def _extract_state_for_view(self, view):
        """(mode, query)。別タブ抽出タブならその状態、
        それ以外は全タブ共通抽出の状態（無ければ none）。"""
        state = self._view_extract_state(view)
        if state is not None:
            return state
        mode = getattr(self, "find_extract_mode", "none")
        if mode in ("extract", "extract_tree"):
            return mode, self._extract_query()
        return "none", ""

    def _extract_views(self) -> list:
        """別タブ抽出中の (thread, view) 一覧。"""
        return [(t, v) for t, v in
                getattr(self, "tabs", {}).values()
                if self._view_extract_state(v) is not None]

    def _current_extract_target(self):
        """抽出の対象 (thread, view)。ジェスチャ元を優先する
        （分割・分離の反対側で実行してもメイン側に効かない）。"""
        context = getattr(self, "_gesture_context", None) or {}
        view = context.get("view")
        thread = context.get("thread")
        if view is None:
            group = getattr(self, "active_group", None)
            view = group.currentWidget() if group is not None \
                else None
        if thread is None:
            thread = getattr(self, "current_thread", None)
        if thread is None and view is not None:
            thread = next((t for t, v in
                           getattr(self, "tabs", {}).values()
                           if v is view), None)
        return thread, view

    def _find_extract_buttons(self) -> list:
        """抽出ボタン一覧（横バー＋縦バー）。"""
        buttons = []
        for key, names in (
                ("extract", ("find_extract_button",
                             "vertical_find_extract_button")),
                ("extract_tree",
                 ("find_extract_tree_button",
                  "vertical_find_extract_tree_button"))):
            for name in names:
                button = getattr(self, name, None)
                if button is not None:
                    buttons.append((key, button))
        return buttons

    def _sync_find_extract_buttons(self) -> None:
        """抽出ボタンのチェックを現在のタブの状態へ合わせる。

        別タブ抽出ではタブごとに状態が違うので、タブ切替の
        たびに合わせ直さないと元タブでも抽出中表示になる。
        """
        _thread, view = self._current_extract_target()
        mode, _query = self._extract_state_for_view(view)
        for key, button in self._find_extract_buttons():
            button.blockSignals(True)
            button.setChecked(mode == key)
            button.blockSignals(False)

    def _on_thread_tab_closed(self, thread) -> None:
        """タブを閉じたら、そのスレに紐付いた実行済み検索を捨てる。

        残すと、同じスレを開き直したときに実行していないのに
        ハイライトが復活する。同じスレの重複タブが残っている
        場合と、抽出中（全タブ共通）は捨てない。
        """
        active = getattr(self, "_active_find", None)
        if active is None or active[1] is None:
            return
        scoped = getattr(self, "_active_find_view", None)
        if scoped is not None and not any(
                v is scoped for _t, v in
                getattr(self, "tabs", {}).values()):
            # 別タブ抽出タブを閉じたら、その語のハイライトを
            # 元タブへ引き継がない
            self._clear_active_find()
            return
        key = self._thread_key(thread)
        if active[1] != key:
            return
        if any(self._thread_key(tab_thread) == key
               for tab_thread, _view in
               getattr(self, "tabs", {}).values()):
            return
        self._clear_active_find()

    def _refresh_find_highlight(self, view, thread) -> None:
        """再描画後のビューへ、実行済み検索だけを当て直す。

        実行していない／別スレの検索なら旧ハイライトを消す。
        """
        # 別タブ抽出タブは自分の抽出語で光らせる。元タブ
        # （同じ板+キー）へは抽出語のハイライトを漏らさない
        state = self._view_extract_state(view)
        if state is not None:
            self._highlight_thread_matches(view, state[1],
                                           announce=False)
            return
        active = getattr(self, "_active_find", None)
        if active is not None:
            query, key = active
            if key is None or key == self._thread_key(thread):
                # 別タブ抽出の実行済み検索は抽出タブ専用
                scoped = getattr(self, "_active_find_view", None)
                if scoped is None or scoped is view:
                    self._highlight_thread_matches(
                        view, query, announce=False)
                    return
        view.setExtraSelections([])

    def _refresh_all_find_highlights(self) -> None:
        """全タブ（分割・分離・重複含む）へ実行済み検索を当て直す。

        オプション変更を現在タブにだけ当てると、実行したスレが
        別タブ／分離ウィンドウ側にあるときにそちらのハイライトが
        旧オプションのまま残る。当て直しで一致計算が走るのは
        実行済み検索に紐付いたタブだけで、他は消去のみ。
        """
        for thread, view in list(
                getattr(self, "tabs", {}).values()):
            self._refresh_find_highlight(view, thread)

    def build_find_option_widgets(self, parent) -> dict:
        """検索オプションワジェット一式を作る（両バーで共有設定）。"""
        options = self.find_options()
        mode = QComboBox(parent)
        for value, label in _MODE_LABELS:
            mode.addItem(label, value)
        mode.setCurrentIndex(
            [v for v, _ in _MODE_LABELS].index(options.mode))
        mode.setToolTip(
            "検索方法（通常／正規表現／migemo）。正規表現では"
            "クエリ全体が1つのパターンで、空白では分割しない"
            "（|は選択、全角｜も可、|の前後の空白は無視）")
        multi = QComboBox(parent)
        for value, label in _MULTI_LABELS:
            multi.addItem(label, value)
        multi.setCurrentIndex(
            [v for v, _ in _MULTI_LABELS].index(options.multiword))
        multi.setToolTip(
            "マルチワード（空白区切り）の結合方法"
            "（正規表現では空白で分割しないため無効）")
        multi.setEnabled(options.mode != "regex")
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
        # lambda接続では QObject.sender() が None になる
        # （PySide6で実測）。sender() で変更元を探すと常に
        # 見つからず、モード等を変更しても設定へ反映され
        # なかった（正規表現を選んでも通常検索のままになる）。
        # 変更元のウィジェット一式を閉包で直接渡す
        mode.currentIndexChanged.connect(
            lambda _i, w=widgets: self._on_find_options_changed(w))
        multi.currentIndexChanged.connect(
            lambda _i, w=widgets: self._on_find_options_changed(w))
        incremental.toggled.connect(
            lambda _on, w=widgets: self._on_find_options_changed(w))
        width.toggled.connect(
            lambda _on, w=widgets: self._on_find_options_changed(w))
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
            # 正規表現ではマルチワード分割しないことを見た目でも示す
            widgets["multi"].setEnabled(options.mode != "regex")

    def _on_find_options_changed(self, sender_widgets=None) -> None:
        # 変更元のウィジェットから読み、設定へ保存して両バーへ同期。
        # 変更元は接続側から直接受け取る（lambda接続では
        # sender() が None になり、変更が捨てられてしまう）
        if sender_widgets is None:
            return
        s = self.settings
        s.find_mode = sender_widgets["mode"].currentData()
        s.find_multiword = sender_widgets["multi"].currentData()
        s.find_incremental = sender_widgets["incremental"].isChecked()
        s.find_width_insensitive = sender_widgets["width"].isChecked()
        s.save(self.config_dir / "config.json")
        self._sync_find_option_widgets()
        _mode_label = dict(_MODE_LABELS).get(s.find_mode, s.find_mode)
        self.statusBar().showMessage(
            f"検索モード: {_mode_label}"
            + ("（|は選択として使えます）"
               if s.find_mode == "regex" else ""))
        # スレ一覧の絞り込みへ即反映。スレビューは実行済み検索が
        # あるときだけ当て直す（バーに残った語を勝手に検索しない。
        # 抽出中は抽出自体が実行済みなので新しい条件で描き直す）
        if getattr(self, "list_search", None) is not None:
            self._filter_thread_list(self._list_filter_query(),
                                     announce=True)
        if getattr(self, "find_extract_mode", "none") != "none" \
                or self._extract_views():
            # 抽出中は実行済みの語を新しい条件で抽出し直す。
            # バーの語が書き換え済みでも未実行ならそちらは使わない
            # （オプションを触っただけで未実行の語が実行されない）。
            # 別タブ抽出は抽出タブだけ描き直す（現在のタブが
            # 元タブでも、抽出タブ側の条件は更新する）
            self._rerender_for_extract()
        elif getattr(self, "_active_find", None) is not None:
            # 実行したスレが現在タブとは限らない（別タブ・分離
            # ウィンドウ側）ので全タブへ当て直す
            self._refresh_all_find_highlights()
        # 切替で実行済みの語が不正な正規表現になったときは理由を
        # 出す。当て直し（announce=False）と抽出再描画はどちらも
        # ハイライトを消すだけで、理由なしに消えるとモード変更が
        # 効いていないように見える。抽出中は現在タブの注記にも
        # 出るが、全タブ分離中は注記がステータスへ出ない
        active = getattr(self, "_active_find", None)
        if active is not None:
            matcher = self._find_matcher(active[0])
            if matcher.error:
                self.statusBar().showMessage(matcher.error)

    # --- 検索バー開閉・抽出 ---
    def toggle_find_bar(self) -> None:
        # 縦バー使用中（横非表示）は横バーを出し直さず、
        # 縦検索欄のスレ内検索へフォーカスする。縦欄に
        # フォーカスがある状態でもう一度押したら、横バーを
        # 閉じるときと同じく抽出・ハイライトを解除して
        # スレビューへ戻る（検索パネル自体は他の検索も
        # あるので閉じない）
        vertical_available = getattr(
            self, "_vertical_find_available", None)
        if vertical_available is not None \
                and vertical_available() \
                and self.find_bar.isHidden():
            from PySide6.QtWidgets import QApplication
            vertical = self.vertical_find_edit
            focus = QApplication.focusWidget()
            panel_open = self._vertical_panel_state()[1]
            # 縦欄だけでなく前へ／次へ・抽出・オプション等の
            # 操作部品にフォーカスがある間も、もう一度の
            # Ctrl+F で解除して戻る（縦一覧・過去ログ検索欄は
            # 別面なので除く）
            panel = getattr(self, "vertical_search_panel", None)
            in_vertical_find = focus is not None and (
                focus is vertical
                or vertical.isAncestorOf(focus)
                or (panel is not None
                    and panel.isAncestorOf(focus)
                    and not any(
                        other is not None and (
                            focus is other
                            or other.isAncestorOf(focus))
                        for other in (
                            getattr(self,
                                    "vertical_list_search",
                                    None),
                            getattr(self,
                                    "vertical_search_edit",
                                    None)))))
            if panel_open and in_vertical_find:
                if getattr(self, "find_extract_mode",
                           "none") != "none":
                    self.set_find_extract(
                        "none", rerender=True, global_only=True)
                self._clear_active_find()
                view = self.active_group.currentWidget()
                if view is not None:
                    view.setFocus()
                return
            self.show_pane_right_side("review")
            self.ensure_vertical_panel_open("search")
            vertical.setFocus()
            vertical.lineEdit().selectAll()
            return
        if self.find_bar.isVisible():
            self.find_bar.hide()
            # 抽出中まま閉じるとレスが隠れたままになるので解除する。
            # 別タブ抽出はタブ自体が「抽出: 語」表示で元タブも
            # 隠れないので、バーを閉じても抽出タブは残す
            if getattr(self, "find_extract_mode", "none") != "none":
                # 全タブ共通分だけ解除し、抽出タブは残す
                self.set_find_extract(
                    "none", rerender=True, global_only=True)
            # 現在タブだけでなく全タブのハイライトを消す。残すと
            # 次にそのタブを読み込んだとき旧位置が光ってしまう
            self._clear_active_find()
            view = self.active_group.currentWidget()
            if view is not None:
                view.setFocus()
        else:
            # 検索バーはスレビュー側。2ペインで一覧側のときは寄せる
            self.show_pane_right_side("review")
            self.find_bar.show()
            self.find_edit.setFocus()
            self.find_edit.lineEdit().selectAll()

    def _set_find_extract_in_tab(self, mode: str) -> None:
        """別タブ抽出: 元タブを書き換えず重複タブで抽出する。

        既に抽出タブならそのタブで再抽出／解除する（新しい
        タブを増やさない）。設定をオフに戻した後も、残った
        抽出タブではこの経路で解除・再抽出できる。
        """
        self._cancel_find_debounce()
        thread, view = self._current_extract_target()
        state = self._view_extract_state(view)
        if mode == "none":
            if state is None:
                self._sync_find_extract_buttons()
                self.statusBar().showMessage(
                    "このタブは抽出表示ではありません")
                return
            query = state[1]
            view._find_extract_state = None
            # 解除後はこのタブだけ全表示へ。同じ語のハイライトは
            # このタブだけに引き継ぐ（元タブへ漏らさない）
            self._set_active_find(query, thread=thread)
            self._active_find_view = view
            sync_title = getattr(self, "_sync_thread_tab_title",
                                 None)
            if sync_title is not None:
                sync_title(thread, view)
            self.render_thread_tab(thread)
            self._sync_find_extract_buttons()
            other_filter = bool(
                getattr(self, "media_only", False)
                or getattr(self, "link_only", False)
                or getattr(self, "popular_only", False)
                or (self._any_ref_tree()
                    if callable(getattr(
                        self, "_any_ref_tree", None))
                    else getattr(self, "_ref_tree", None)))
            self.statusBar().showMessage(
                "検索抽出を解除しました" if other_filter
                else "抽出を解除しました（全レス表示）")
            return
        query = self._find_box_query()
        if not query:
            # 失敗で既存の抽出タブを壊さない
            self._sync_find_extract_buttons()
            self.statusBar().showMessage(
                "抽出する検索語を入力してください")
            return
        matcher = self._find_matcher(query)
        if matcher.error:
            self._sync_find_extract_buttons()
            self.statusBar().showMessage(matcher.error)
            return
        if thread is None:
            self._sync_find_extract_buttons()
            self.statusBar().showMessage(
                "抽出するスレッドタブがありません")
            return
        self._record_search_history(query)
        # 全タブ共通抽出が残っていたら先に解除する（設定を
        # 途中でオンにした場合。元タブ含め全表示へ戻してから
        # 別タブで抽出し直す）
        if getattr(self, "find_extract_mode", "none") != "none":
            self.find_extract_mode = "none"
            self._clear_active_find()
            self._rerender_all_tabs()
            thread, view = self._current_extract_target()
            state = self._view_extract_state(view)
        if state is not None:
            # 抽出タブでの再抽出（モード切替含む）
            view._find_extract_state = (mode, query)
            target_thread, target_view = thread, view
        else:
            # 重複タブを開く。元タブは再描画しないので表示・
            # 閲覧位置はそのまま。分割時はジェスチャ元グループ、
            # 分離窓からはメイン側タブで開く（open_thread_new_tab）
            target_view = self.open_thread_new_tab(thread)
            target_thread = next(
                (t for t, v in getattr(self, "tabs", {}).values()
                 if v is target_view), thread)
            target_view._find_extract_state = (mode, query)
        self._set_active_find(query, thread=target_thread)
        self._active_find_view = target_view
        sync_title = getattr(self, "_sync_thread_tab_title", None)
        if sync_title is not None:
            sync_title(target_thread, target_view)
        self.render_thread_tab(target_thread)
        self._sync_find_extract_buttons()
        self._clear_find_boxes()

    def set_find_extract(self, mode: str, rerender: bool = True,
                         global_only: bool = False) -> None:
        """抽出 / 抽出＋ツリー / 解除（mode: none/extract/extract_tree）。"""
        if mode not in ("none", "extract", "extract_tree"):
            mode = "none"
        # 別タブ設定オン、または現在のタブが別タブ抽出タブ
        # （設定をオフに戻した後に残った分）はビュー単位で扱う。
        # ただし設定切替で全タブ共通抽出が残っている場合の
        # 解除は、ビュー単位経路だと「抽出表示ではありません」
        # で戻って解除不能になるため、全タブ共通側も消す
        _thread, _view = self._current_extract_target()
        view_state = self._view_extract_state(_view)
        global_on = getattr(
            self, "find_extract_mode", "none") != "none"
        if mode == "none" and global_on and not global_only \
                and view_state is not None:
            # 抽出タブ分を先に消してから全タブ共通分も消す
            # （片方だけ消すと再描画で抽出表示が残る）
            self._set_find_extract_in_tab("none")
        elif mode != "none" or not global_on:
            if self._extract_in_new_tab() \
                    or view_state is not None:
                self._set_find_extract_in_tab(mode)
                return
        # mode == "none" で全タブ共通抽出が残っている場合は
        # 設定オンでも下の全タブ共通解除へ進む
        # 入力デバウンス中の抽出再描画が、切替後に遅れて
        # もう一度全タブを描き直さないようにする
        self._cancel_find_debounce()
        if mode not in ("none", "extract", "extract_tree"):
            mode = "none"
        failed = False
        if mode != "none":
            query = self._find_box_query()
            if not query:
                self.statusBar().showMessage(
                    "抽出する検索語を入力してください")
                mode = "none"
                failed = True
            else:
                matcher = self._find_matcher(query)
                if matcher.error:
                    self.statusBar().showMessage(matcher.error)
                    mode = "none"
                    failed = True
                else:
                    self._record_search_history(query)
        prev_mode = getattr(self, "find_extract_mode", "none")
        self.find_extract_mode = mode
        if mode != "none":
            # 抽出は全タブ共通の実行済み検索として扱う
            self._set_active_find(query, global_scope=True)
        elif failed:
            # 空・不正な語で抽出できなかったら、前の抽出検索を
            # 現在スレのハイライトとして引き継がない（Enter失敗
            # 時と同じく実行済み検索ごと捨てる）
            self._clear_active_find()
        elif prev_mode != "none" and getattr(
                self, "_active_find", None) is not None \
                and self._active_find[0] == self._find_box_query():
            # 抽出を解除したら同じ検索語のハイライトを現在の
            # スレだけに引き継ぐ（全表示で一致箇所が見える）
            self._set_active_find(
                self._active_find[0],
                thread=getattr(self, "current_thread", None))
        else:
            self._clear_active_find()
        for key, button in self._find_extract_buttons():
            button.blockSignals(True)
            button.setChecked(mode == key)
            button.blockSignals(False)
        if rerender:
            # 抽出状態は全タブ共通。現在のタブだけ描き直すと
            # 他タブが旧表示のまま残り、そちらで▼▶を押した
            # ときに抽出文脈の折りたたみへ突然切り替わる
            self._rerender_all_tabs()
        if mode == "none" and prev_mode != "none" and rerender \
                and not failed:
            # 空・不正な語で抽出できなかったときの理由表示を
            # 「解除しました」で上書きしない。他の絞り込み
            # （メディア・人気・返信ツリー）が残っているときは
            # 「全レス表示」と言わない（再描画の注記が正）
            other_filter = bool(
                getattr(self, "media_only", False)
                or getattr(self, "link_only", False)
                or getattr(self, "popular_only", False)
                or (self._any_ref_tree()
                    if callable(getattr(
                        self, "_any_ref_tree", None))
                    else getattr(self, "_ref_tree", None)))
            self.statusBar().showMessage(
                "検索抽出を解除しました" if other_filter
                else "抽出を解除しました（全レス表示）")
        if mode != "none" and not failed:
            self._clear_find_boxes()

    def toggle_find_extract_from_menu(self, mode: str) -> None:
        # 別タブ抽出では現在のタブの状態で判定する（元タブで
        # 同じ項目を押したら解除でなく新しい抽出タブを開く）
        _thread, view = self._current_extract_target()
        if self._extract_state_for_view(view)[0] == mode:
            self.set_find_extract("none")
            return
        if not self.find_bar.isVisible():
            vertical_available = getattr(
                self, "_vertical_find_available", None)
            if vertical_available is not None \
                    and vertical_available():
                # 横バーを出し直さず縦検索欄を開く
                self.ensure_vertical_panel_open("search")
            else:
                self.toggle_find_bar()
        self.set_find_extract(mode)

    def _on_find_extract_toggled(self, mode: str, checked: bool) -> None:
        self.set_find_extract(mode if checked else "none")

    def _cancel_list_filter_debounce(self) -> None:
        timer = getattr(self, "_list_filter_debounce", None)
        if timer is not None:
            timer.stop()

    def _on_list_search_text_changed(self, text: str) -> None:
        if not getattr(self, "_clearing_search_box", False):
            # 手で書き換えたら実行済み語の引き継ぎは終わり
            self._list_query_cleared = False
        if not self.find_options().incremental:
            return
        # 過去ログ19万件の一覧では1キー入力ごとの全件走査が
        # 100ms超かかり、打鍵に追いつかなくなる。大きい一覧
        # だけ少し待って最後の語で絞り込む（通常の板一覧と
        # 語の消去は今まで通り即時）
        table = getattr(self, "thread_table", None)
        records = table.thread_model.records \
            if table is not None else []
        if not text.strip() or len(records) <= 20000:
            self._filter_thread_list(text, announce=True)
            return
        self._list_filter_pending_text = text
        timer = getattr(self, "_list_filter_debounce", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(
                lambda: self._filter_thread_list(
                    getattr(self, "_list_filter_pending_text", ""),
                    announce=True))
            self._list_filter_debounce = timer
        timer.start(150)

    def _on_list_search_committed(self) -> None:
        text = self.list_search.currentText()
        if not text.strip():
            # 空欄Enterは絞り込み解除として扱う（検索後に空に
            # した欄でEnterを押したら全件表示へ戻せる）
            self._list_query_cleared = False
        self._record_search_history(text)
        self._filter_thread_list(text, announce=True)
        if text.strip() and not self._find_matcher(text).error:
            self._clear_list_search_boxes()

    # --- 入力・ハイライト・次/前 ---
    def _on_find_text_changed(self, text: str) -> None:
        if not getattr(self, "_clearing_search_box", False):
            self._find_query_cleared = False
        # 別タブ抽出タブでは、入力がそのタブの再抽出になる
        _thread, _view = self._current_extract_target()
        _state = self._view_extract_state(_view)
        if _state is not None and self.find_options().incremental:
            query = text.strip()
            if query:
                _view._find_extract_state = (_state[0], query)
                self._set_active_find(query, thread=_thread)
                self._active_find_view = _view
                sync_title = getattr(
                    self, "_sync_thread_tab_title", None)
                if sync_title is not None:
                    sync_title(_thread, _view)
                self._apply_find_to_thread(debounce_extract=True)
            return
        if not self.find_options().incremental:
            # Enter/次へ/抽出ボタンで確定したときだけ検索する。
            # ただし実行済み検索と違う語になったら旧ハイライトは
            # 消す（違う語のまま前の一致が光り続けないように）
            active = getattr(self, "_active_find", None)
            if active is not None and text.strip() != active[0]:
                if getattr(self, "find_extract_mode",
                           "none") == "none" \
                        and _state is None:
                    self._clear_active_find()
            return
        # インクリメンタル入力はその場の実行として扱う
        query = text.strip()
        if not query:
            # 抽出中でも旧検索語のハイライトは残さない
            self._clear_active_find()
            if getattr(self, "find_extract_mode", "none") != "none":
                self._apply_find_to_thread(debounce_extract=True)
            return
        if getattr(self, "find_extract_mode", "none") != "none":
            self._set_active_find(query, global_scope=True)
        else:
            self._set_active_find(
                query, thread=getattr(self, "current_thread", None))
        self._apply_find_to_thread(debounce_extract=True)

    def _apply_find_to_thread(self, debounce_extract: bool = False) -> None:
        _thread, _view = self._current_extract_target()
        if getattr(self, "find_extract_mode", "none") != "none" \
                or self._view_extract_state(_view) is not None:
            # 別タブ抽出タブが他にあるだけでは、元タブの通常
            # 検索ハイライトを抽出再描画に化けさせない
            # 抽出は全タブ共通で現在のタブを必要としない。全タブ
            # 分離中（現在のタブなし）でも、入力・オプション変更・
            # 語の消去を分離側の抽出表示へ反映する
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
        view = self.active_group.currentWidget()
        if view is None:
            return
        active = getattr(self, "_active_find", None)
        if active is None:
            # 実行していない検索語では検索しない
            view.setExtraSelections([])
            return
        query = active[0]
        # 別スレへ移った後の当て直しでは検索を引き継がない
        _query, key = active
        thread = getattr(self, "current_thread", None)
        if key is not None and key != self._thread_key(thread):
            view.setExtraSelections([])
            return
        scoped = getattr(self, "_active_find_view", None)
        if scoped is not None and scoped is not view:
            # 別タブ抽出の語を元タブで光らせない
            view.setExtraSelections([])
            return
        if query:
            self._highlight_thread_matches(view, query)
        else:
            view.setExtraSelections([])

    def _rerender_for_extract(self) -> None:
        if getattr(self, "find_extract_mode", "none") == "none":
            # 別タブ抽出は抽出タブだけ描き直す（元タブの表示・
            # 閲覧位置を動かさない）
            for thread, _view in self._extract_views():
                self.render_thread_tab(thread)
            return
        # 抽出クエリは全タブ共通。現在タブだけ描くと分割・
        # 分離側が旧クエリの抽出結果のまま残り、非表示タブにも
        # 保留印が付かない（表示中＋現在だけ即時、他は表示時）
        self._rerender_all_tabs()

    def _fail_find_in_thread(self, message: str) -> None:
        """空・不正な語での実行失敗。旧検索を復活させない。

        現在タブのハイライトだけ消して実行済み検索を残すと、
        次の再描画（新着・設定反映）で前の語のハイライトが
        戻ってくる。抽出中は抽出表示もその場で理由表示へ
        寄せ、再描画のタイミングで突然全表示に戻らないように
        する。理由は最後に表示する（抽出注記で上書きしない）。
        """
        _thread, _view = self._current_extract_target()
        if self._view_extract_state(_view) is not None:
            # 別タブ抽出は空・不正な語の実行で壊さない
            self.statusBar().showMessage(message)
            return
        self._clear_active_find()
        if getattr(self, "find_extract_mode", "none") != "none":
            self._rerender_for_extract()
        self.statusBar().showMessage(message)

    @staticmethod
    def _center_find_cursor(view) -> None:
        """検索一致箇所をスレビューの真ん中に寄せる。

        ensureCursorVisible だけだと一致箇所が画面の上端／
        下端に張り付き、前後のレスが読めない（次へは下端、
        前へは上端に来る）。まず表示範囲へ入れてレイアウトと
        横位置を確定させてから、縦だけ中央へ寄せ直す。
        文書の先頭・末尾付近では可能な範囲まで。
        """
        view.ensureCursorVisible()
        try:
            viewport = view.viewport()
            bar = view.verticalScrollBar()
            rect = view.cursorRect()
            # 長い一致（正規表現等）ではカーソル端の末尾行で
            # なく一致全体を中央へ寄せる
            cursor = view.textCursor()
            if cursor.hasSelection():
                from PySide6.QtGui import QTextCursor
                start_cursor = QTextCursor(view.document())
                start_cursor.setPosition(cursor.selectionStart())
                start_rect = view.cursorRect(start_cursor)
                top = min(start_rect.top(), rect.top())
                height = max(rect.bottom(),
                             start_rect.bottom()) - top
            else:
                top, height = rect.top(), rect.height()
        except Exception:  # noqa: BLE001 - 測れなければ端寄せのまま
            return
        if viewport is None or viewport.height() <= 0:
            return
        bar.setValue(centered_scroll_value(
            bar.value(), top, height,
            viewport.height(), bar.minimum(), bar.maximum()))
        # サムネイル遅延適用で一致が中央からずれたら寄せ
        # 直せるよう記録する（note_scroll_position が保留
        # 取り消しで消すため、呼び出し側でもう一度記録する）
        note = getattr(view, "note_find_centered", None)
        if note is not None:
            note()

    def find_in_thread(self, forward: bool,
                       query: str | None = None) -> None:
        """F3/Shift+F3・Enter: 検索条件で次/前の一致へ移動する。"""
        # isVisible だと2ペインでスレビューが隠れている間に
        # バーが開いていても閉じている扱いになり、過去ログ
        # 検索欄の語で検索してしまう。バー自体の開閉で見る。
        # 縦検索欄が開いている間はそちらのスレ内検索語を
        # 優先する（横バー非表示でもF3が縦欄の語で動く）。
        # 欄が閉じているときは従来通り過去ログ検索欄の語
        query_source = "find"
        if query is None:
            vertical = getattr(self, "vertical_find_edit", None)
            panel_state = getattr(
                self, "_vertical_panel_state", None)
            if not self.find_bar.isHidden():
                query = self._find_box_query()
            elif vertical is not None \
                    and panel_state is not None \
                    and panel_state()[1] \
                    and vertical.currentText().strip():
                query = vertical.currentText().strip()
            elif getattr(self, "_find_query_cleared", False) \
                    and getattr(self, "_active_find", None) \
                    is not None:
                # 検索後に欄を空にした分は実行済みの語で次／前へ
                query = self._active_find[0]
            else:
                query = self.search_edit.currentText().strip()
                query_source = "past_log"
        # ジェスチャ元ビューがあればそちらで移動する（分離・
        # 分割の反対側で描いてもメイン側ビュー内をジャンプ
        # しない。実行済み検索の紐付け先も同じスレにする）
        context = getattr(self, "_gesture_context", None) or {}
        view = context.get("view") \
            or self.active_group.currentWidget()
        target_thread = context.get("thread") \
            or getattr(self, "current_thread", None)
        view_state = self._view_extract_state(view)
        extract = getattr(self, "find_extract_mode", "none") != "none" \
            or view_state is not None
        if view is None and not extract:
            self.statusBar().showMessage(
                "開いているスレッドタブはありません")
            return
        if not query:
            self._fail_find_in_thread(
                "検索語がありません（Ctrl+Fでスレ内検索を開いてください）")
            return
        matcher = self._find_matcher(query)
        if matcher.error:
            self._fail_find_in_thread(matcher.error)
            return
        if view is not None and self._group_of(view) is not None:
            self.show_pane_right_side("review")
        self._record_search_history(query)
        # Enter/次へ/前へ/F3 は実行。抽出中は全タブ共通、
        # それ以外はこのスレだけに紐付ける（別スレの読み込みで
        # 勝手に検索しない）
        if view_state is not None:
            # 抽出タブでのEnterはそのタブの再抽出
            view._find_extract_state = (view_state[0], query)
            self._set_active_find(query, thread=target_thread)
            self._active_find_view = view
            sync_title = getattr(self, "_sync_thread_tab_title",
                                 None)
            if sync_title is not None:
                sync_title(target_thread, view)
        elif getattr(self, "find_extract_mode", "none") != "none":
            self._set_active_find(query, global_scope=True)
        else:
            self._set_active_find(query, thread=target_thread)
        # 実行できたので欄だけ空にする（ハイライト・抽出・
        # 次へ／前へは実行済みの語で続く）。過去ログ検索欄の
        # 語で実行した場合はそちらも空にする
        if query_source == "past_log":
            self._clear_past_log_search_boxes()
            if self._clear_search_box_enabled():
                # 次へ／前へは実行済みの語で続けられるように
                self._find_query_cleared = True
        else:
            self._clear_find_boxes()
        if extract:
            # 抽出中は現在の検索語で抽出し直してから移動する。
            # 全タブ分離中は移動先が無いだけで、抽出自体は
            # 全タブ共通の実行として分離側へ反映する。
            # 別タブ抽出は対象タブだけ描き直す
            if view_state is not None:
                self.render_thread_tab(target_thread)
            else:
                self._rerender_for_extract()
            if view is None:
                view = self.active_group.currentWidget()
            if view is None:
                self.statusBar().showMessage(
                    f"抽出「{query}」を反映しました"
                    "（現在のタブがないため移動しません）")
                return
        text = view.document().toPlainText()
        # カーソル位置はUTF-16単位。Python文字列基準のままだと
        # 絵文字の数だけジャンプ先がずれる。上限を超えたら
        # 件数を「以上」と表示する（先頭100000件だけが対象）
        raw_spans = matcher.spans(text, cap=100001)
        capped = len(raw_spans) > 100000
        spans = to_utf16_spans(text, raw_spans[:100000])
        self._highlight_thread_matches(view, query, announce=False)
        if not spans:
            self.statusBar().showMessage(
                f"「{query}」に一致するレスはありません（0件）"
                + self._find_zero_hint(query))
            return
        cursor = view.textCursor()
        pos = cursor.selectionEnd() if forward \
            else cursor.selectionStart()
        if forward:
            found = next(((i, s) for i, s in enumerate(spans)
                          if s[0] >= pos), None)
            wrapped = found is None
            index, target = found if found is not None \
                else (0, spans[0])
        else:
            found = next(((i, s) for i, s in
                          reversed(list(enumerate(spans)))
                          if s[1] <= pos), None)
            wrapped = found is None
            index, target = found if found is not None \
                else (len(spans) - 1, spans[-1])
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
        # 検索ジャンプは前回閲覧位置への復元より優先する
        cancel = getattr(self, "_cancel_view_position_restore", None)
        if cancel is not None:
            cancel(view)
        self._center_find_cursor(view)
        if hasattr(view, "note_scroll_position"):
            view.note_scroll_position()
        # note_scroll_position の保留取り消しで消えた記録を
        # 戻す（末尾付近でも末尾固定に化けさせない）
        note_centered = getattr(view, "note_find_centered", None)
        if note_centered is not None:
            note_centered()
        note = "（先頭へ戻りました）" if wrapped and forward else \
            "（末尾へ戻りました）" if wrapped else ""
        total = f"{len(spans)}件以上" if capped else f"{len(spans)}"
        self.statusBar().showMessage(
            f"「{query}」{index + 1}/{total} 件目{note}")

    def _find_zero_hint(self, query: str) -> str:
        """0件のとき、モード取り違えに気づける一言を返す。"""
        if self.find_options().mode == "normal" \
                and ("|" in query or "｜" in query):
            return ("（通常モードでは|は文字そのものです。"
                    "選択として使うには正規表現モードへ）")
        return ""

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
        raw_spans = matcher.spans(text, cap=501)
        capped = len(raw_spans) > 500
        # QTextCursor の位置はUTF-16単位。絵文字などBMP外の文字が
        # 前にあると、その数だけずれて無関係な文字列が光る
        spans = to_utf16_spans(text, raw_spans[:500])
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
                count = f"{len(raw_spans)}件以上" if capped \
                    else f"{len(spans)}件"
                suffix = "（先頭500件をハイライト）" if capped else ""
                self.statusBar().showMessage(
                    f"「{query}」{count}{suffix}")
            elif query.strip():
                self.statusBar().showMessage(
                    f"「{query}」に一致する箇所はありません（0件）"
                    + self._find_zero_hint(query))
        return len(spans)
