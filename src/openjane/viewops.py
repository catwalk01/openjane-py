"""表示まわりの操作（人気レス/タブ/表示モード）。MainWindowミックスイン。"""

from __future__ import annotations

from PySide6.QtWidgets import (QApplication, QDialog, QMessageBox,
                               QTreeWidgetItem)

from .dialogs import ExternalBoardDialog, set_window_on_top


class ViewOpsMixin:
    def toggle_popular(self, checked: bool) -> None:
        self.popular_only = checked
        # 人気レス抽出は全タブ共通の状態。現在のタブだけ描き直す
        # と他タブが旧表示のまま残り、そちらで▼▶を押したときに
        # 人気レス文脈の折りたたみへ突然切り替わる（閾値変更時と
        # 同じく全タブへ反映する）
        self._rerender_all_tabs()
        if checked:
            from .popular import stage_label
            stage = getattr(self.settings, "popular_stage", 2)
            threshold = self.settings.popular_extract_threshold() \
                if hasattr(self.settings,
                           "popular_extract_threshold") \
                else self.settings.popular_threshold
            self.statusBar().showMessage(
                f"人気レス抽出（{stage_label(stage)}）: "
                f"{threshold}アンカー以上")
        else:
            self.statusBar().showMessage("人気レス抽出: OFF")

    def clear_popular_on_reload(self) -> bool:
        """明示的なスレ更新で人気レス抽出だけを解除する。

        人気抽出は全タブ共通状態なので、分割・重複・分離タブも
        一緒に全表示へ戻る（非表示タブは表示時に描き直される）。
        段階設定（popular_stage）は保持し、検索・画像動画・
        リンク抽出には触らない（返信ツリーは呼び出し側で
        同じく解除する）。解除したら True。
        """
        if not getattr(self, "popular_only", False):
            return False
        self.popular_only = False
        action = getattr(self, "popular_action", None)
        if action is not None:
            action.setChecked(False)
        # 段階メニューのチェックは選択段階のまま（次回抽出用）
        self.sync_popular_menu()
        self._rerender_all_tabs()
        return True

    def toggle_popular_action(self) -> None:
        """人気レス抽出の切替（ジェスチャ／keyconf用）。

        メニューのチェック状態も実状態に合わせる。直接
        toggle_popular を接続すると QAction.triggered の
        checked=False が渡って常時OFFになるため分ける。
        """
        checked = not getattr(self, "popular_only", False)
        action = getattr(self, "popular_action", None)
        if action is not None:
            action.setChecked(checked)
        self.toggle_popular(checked)

    def set_popular_stage(self, stage: int) -> None:
        """人気レス抽出の段階（1〜3）を選び、抽出をオンにする。

        閾値は被アンカー色分けの同じ段階と共通。選択は保存され
        再起動後も残る。メニューのチェックも実状態へ合わせる。
        """
        from .popular import sanitize_stage, stage_label
        stage = sanitize_stage(stage)
        self.settings.popular_stage = stage
        try:
            self.settings.save(self.config_dir / "config.json")
        except Exception:
            self.statusBar().showMessage(
                "人気レス抽出の段階を保存できませんでした"
                "（再起動で戻る場合があります）")
        self.sync_popular_menu()
        if getattr(self, "popular_only", False):
            self._rerender_all_tabs()
            threshold = self.settings.popular_extract_threshold()
            self.statusBar().showMessage(
                f"人気レス抽出（{stage_label(stage)}）: "
                f"{threshold}アンカー以上")
        else:
            action = getattr(self, "popular_action", None)
            if action is not None:
                action.setChecked(True)
            self.toggle_popular(True)

    def cycle_popular_stage(self) -> None:
        """段階を1→2→3→1と送る（ジェスチャ／keyconf用）。"""
        from .popular import sanitize_stage
        current = sanitize_stage(
            getattr(self.settings, "popular_stage", 2))
        self.set_popular_stage(current % 3 + 1)

    def sync_popular_menu(self) -> None:
        """段階メニューのチェック・閾値表示を実設定へ合わせる。"""
        from .popular import sanitize_stage, sanitize_thresholds
        stage = sanitize_stage(
            getattr(self.settings, "popular_stage", 2))
        thresholds = sanitize_thresholds(
            getattr(self.settings, "anchor_color_thresholds", None))
        for i, action in enumerate(
                getattr(self, "popular_stage_actions", []) or []):
            action.setChecked(i + 1 == stage)
            action.setText(
                f"{i + 1}段階目以上（{thresholds[i]}アンカー以上）")

    def toggle_media(self, checked: bool) -> None:
        self.media_only = checked
        # 人気レス抽出と同じく全タブ共通の状態として全タブへ反映
        self._rerender_all_tabs()
        if not checked:
            self.statusBar().showMessage("画像・動画レス抽出: OFF")
            return
        # 件数は描画側の注記（全条件適用後の最終表示数）が正。
        # ここで単独条件の数を数え直して上書きすると、人気・
        # 検索抽出併用時に実表示と食い違う。ジェスチャ元が
        # 分離・分割の反対側なら、そのスレの注記を出す
        context = getattr(self, "_gesture_context", None) or {}
        # ジェスチャ元ビュー自身の注記が正（重複タブの片方は
        # 非表示で再描画が保留され、古い注記が残っているため、
        # 同じスレの先頭タブを拾うと件数が食い違う）
        gesture_view = context.get("view")
        if gesture_view is not None:
            note = getattr(gesture_view, "_filter_note", "")
            if note:
                self.statusBar().showMessage(note)
                return
            gesture_thread = context.get("thread")
            if gesture_thread is not None and (
                    not gesture_thread.res_list
                    or gesture_thread.notice):
                self.statusBar().showMessage(
                    "画像・動画レス抽出: ON"
                    "（スレを開くと絞り込みます）")
                return
        thread = self.current_thread
        if thread is None or not thread.res_list or thread.notice:
            self.statusBar().showMessage(
                "画像・動画レス抽出: ON（スレを開くと絞り込みます）")

    def toggle_media_action(self) -> None:
        """画像・動画レス抽出の切替（ジェスチャ／keyconf用）。"""
        checked = not getattr(self, "media_only", False)
        action = getattr(self, "media_action", None)
        if action is not None:
            action.setChecked(checked)
        self.toggle_media(checked)

    def toggle_link(self, checked: bool) -> None:
        self.link_only = checked
        # 人気・画像動画抽出と同じく全タブ共通の状態として
        # 全タブへ反映（分割・分離・重複タブも _rerender_all_tabs
        # が面倒を見る。非表示タブは表示時に描き直される）
        self._rerender_all_tabs()
        if not checked:
            self.statusBar().showMessage("リンクレス抽出: OFF")
            return
        # 件数は描画側の注記（全条件適用後の最終表示数）が正。
        # ジェスチャ元が分離・分割の反対側ならそのビューの注記
        context = getattr(self, "_gesture_context", None) or {}
        gesture_view = context.get("view")
        if gesture_view is not None:
            note = getattr(gesture_view, "_filter_note", "")
            if note:
                self.statusBar().showMessage(note)
                return
            gesture_thread = context.get("thread")
            if gesture_thread is not None and (
                    not gesture_thread.res_list
                    or gesture_thread.notice):
                self.statusBar().showMessage(
                    "リンクレス抽出: ON"
                    "（スレを開くと絞り込みます）")
                return
        thread = self.current_thread
        if thread is None or not thread.res_list or thread.notice:
            self.statusBar().showMessage(
                "リンクレス抽出: ON（スレを開くと絞り込みます）")

    def toggle_link_action(self) -> None:
        """リンクレス抽出の切替（ジェスチャ／keyconf用）。"""
        checked = not getattr(self, "link_only", False)
        action = getattr(self, "link_action", None)
        if action is not None:
            action.setChecked(checked)
        self.toggle_link(checked)

    def set_popular_threshold(self) -> None:
        """人気レス抽出・被アンカー色の三段階閾値を設定する。"""
        from PySide6.QtWidgets import QInputDialog

        from .popular import sanitize_thresholds
        thresholds = sanitize_thresholds(
            getattr(self.settings, "anchor_color_thresholds", None))
        values = []
        for i in range(3):
            value, ok = QInputDialog.getInt(
                self, "人気レス閾値（三段階）",
                f"{i + 1}段階目のアンカー数"
                "（被アンカー色分けと共通）",
                thresholds[i], 1, 1000)
            if not ok:
                return
            values.append(value)
        # 段階順が逆転しないよう昇順へ寄せる（色は段階に付随）
        values = sanitize_thresholds(values)
        self.settings.anchor_color_thresholds = values
        # 2段階目は popular_threshold と共通（タブ色の重要判定）
        self.settings.popular_threshold = values[1]
        self.settings.save(self.config_dir / "config.json")
        self.sync_popular_menu()
        # 色も変わるので抽出OFFでも再描画する。設定画面で
        # 変えた場合と揃え、現在のタブだけでなく開いている
        # 全タブへ反映する（他タブに古い色・抽出結果を残さない）
        self._rerender_all_tabs()
        self.refresh_tab_colors()

    def set_id_colors(self) -> None:
        from PySide6.QtWidgets import QColorDialog, QInputDialog
        from PySide6.QtGui import QColor
        thresholds = list(self.settings.id_color_thresholds)
        colors = list(self.settings.id_colors)
        for i in range(4):
            value, ok = QInputDialog.getInt(
                self, "ID色分け",
                f"{i + 1}段階目の書き込み数"
                + ("（1回だけのIDはグレー固定で、"
                   "色分けは2回以上から。既定では2〜4レスが"
                   "同じ色）" if i == 0 else ""),
                thresholds[i] if i < len(thresholds) else 2, 1, 1000)
            if not ok:
                return
            color = QColorDialog.getColor(
                QColor(colors[i] if i < len(colors) else "#000000"),
                self, f"{i + 1}段階目の色")
            if not color.isValid():
                return
            if i < len(thresholds):
                thresholds[i] = value
            else:
                thresholds.append(value)
            if i < len(colors):
                colors[i] = color.name()
            else:
                colors.append(color.name())
        self.settings.id_color_thresholds = thresholds
        self.settings.id_colors = colors
        self.settings.save(self.config_dir / "config.json")
        self._rerender_all_tabs()

    def _rerender_all_tabs(
            self, preserve_selection: bool = False) -> None:
        # 設定保存で段階・閾値が変わっても段階メニューの
        # チェック・閾値表示が古いまま残らないようにする
        if getattr(self, "popular_stage_actions", None):
            self.sync_popular_menu()
        """開いている全タブへ反映する（色等の設定を即反映）。

        表示中（分割の両側・分離ウィンドウ含む）と現在のタブ
        だけ今描き、非表示タブは表示されたときに描くよう
        印を付けて後回しにする（1000レス×タブ数ぶんを
        一度に描くと一瞬固まるため。Ctrl+ホイールの
        フォント再描画と同じ作法で、印はタブ切替・分離・
        ペイン再表示の経路で消費される）。
        renderはタブを切り替えるので、各グループの表示中タブと
        アクティブグループを戻す。
        """
        groups = [g for g in (getattr(self, "thread_tabs", None),
                              getattr(self, "thread_tabs_b", None))
                  if g is not None]
        current = [(g, g.currentWidget()) for g in groups]
        active = getattr(self, "active_group", None)
        current_thread = self.current_thread \
            if active is not None else None
        from .perfcache import split_render_targets
        pairs = []
        for thread, view in list(getattr(self, "tabs", {}).values()):
            # DAT落ち等の理由表示（res_list 無し・notice あり）も
            # 対象にする。外すと設定変更後も旧フォントのまま残る
            if not (thread.res_list or thread.notice):
                continue
            pairs.append((thread, view, view.isVisible()))
        now, later = split_render_targets(pairs, current_thread)
        for _thread, view in later:
            view._font_rerender_pending = True
            if preserve_selection:
                # 非表示タブは表示時の再描画まで選択を控える
                cursor = view.textCursor()
                if cursor.hasSelection():
                    view._preserve_selection = (
                        cursor.selectionStart(),
                        cursor.selectionEnd(),
                        cursor.selectedText())
        # 1タブの描画で例外が出ても残りのタブと現在タブの
        # 復元を止めない。失敗したタブは保留印を付けて
        # 表示時に描き直し、例外は最後に伝える（無言で
        # 古い表示のまま固定しない）
        errors: list[Exception] = []

        def render_one(thread, view):
            try:
                self.render_thread_tab(
                    thread,
                    preserve_selection=preserve_selection)
            except Exception as e:  # noqa: BLE001
                view._font_rerender_pending = True
                errors.append(e)

        try:
            for thread, view in now:
                if thread is not current_thread:
                    render_one(thread, view)
        finally:
            for group, widget in current:
                if widget is not None:
                    group.setCurrentWidget(widget)
            if active is not None:
                self.active_group = active
        # 表示中タブは最後に（抽出注記等のステータス表示が
        # そのタブのものになるように。was_current 判定も効く）
        for thread, view in now:
            if thread is current_thread:
                render_one(thread, view)
        if errors:
            raise errors[0]

    @staticmethod
    def set_always_on_top(window, on: bool) -> None:
        set_window_on_top(window, on)

    def set_tab_size(self, kind: str = "thread") -> None:
        # 幅・高さを1画面で設定する（以前は2回続けて聞き、
        # 高さでキャンセルすると幅の変更も捨てられていた）。
        # 設定→操作→タブとペインのスピンとも同じ値を共有する
        from PySide6.QtWidgets import (QComboBox, QDialog,
                                       QDialogButtonBox, QFormLayout,
                                       QLabel, QSpinBox, QVBoxLayout)
        from .tabsize import (MAX_TAB_HEIGHT, MAX_TAB_WIDTH,
                              TAB_WIDTH_PRESETS,
                              sanitize_tab_height,
                              sanitize_tab_width)
        label = "スレ一覧タブ" if kind == "board" else "スレ欄タブ"
        dialog = QDialog(self)
        dialog.setWindowTitle(f"タブ固定幅・サイズ（{label}）")
        from .dialogutil import make_dialog_resizable
        make_dialog_resizable(dialog, minimum=(320, 160))
        width_spin = QSpinBox(dialog)
        width_spin.setRange(0, MAX_TAB_WIDTH)
        width_spin.setSuffix(" px")
        width_spin.setSpecialValueText("自動")
        width_spin.setSingleStep(10)
        width_spin.setValue(sanitize_tab_width(
            getattr(self.settings, f"{kind}_tab_width", 0)))
        # 1〜39は指定として無効（40へ寄る）ので、入力確定時に
        # 表示も実効値へそろえる。入力途中では寄せない
        # （「40」と打つ途中の「4」で飛ばないように）
        width_spin.editingFinished.connect(
            lambda: width_spin.setValue(
                sanitize_tab_width(width_spin.value())))
        # 多段タブでそろえやすい固定幅プリセット。
        # 数値欄と双方向に同期し、任意値では「カスタム」になる
        width_preset = QComboBox(dialog)
        for preset in TAB_WIDTH_PRESETS:
            width_preset.addItem(
                "自動（固定しない）" if not preset
                else f"固定 {preset}px", preset)
        width_preset.addItem("カスタム（下の数値）", -1)

        def sync_preset(value):
            index = width_preset.findData(
                value if value in TAB_WIDTH_PRESETS else -1)
            width_preset.blockSignals(True)
            width_preset.setCurrentIndex(max(0, index))
            width_preset.blockSignals(False)

        def apply_preset(_index):
            preset = width_preset.currentData()
            if isinstance(preset, int) and preset >= 0:
                width_spin.setValue(preset)

        sync_preset(width_spin.value())
        width_preset.currentIndexChanged.connect(apply_preset)
        width_spin.valueChanged.connect(sync_preset)
        height_spin = QSpinBox(dialog)
        height_spin.setRange(0, MAX_TAB_HEIGHT)
        height_spin.setSuffix(" px")
        height_spin.setSpecialValueText("自動")
        height_spin.setValue(sanitize_tab_height(
            getattr(self.settings, f"{kind}_tab_height", 0)))
        height_spin.editingFinished.connect(
            lambda: height_spin.setValue(
                sanitize_tab_height(height_spin.value())))
        form = QFormLayout()
        form.addRow("固定幅プリセット", width_preset)
        form.addRow("固定幅（0=自動、指定は40〜400）", width_spin)
        form.addRow("高さ（0=自動、指定は18〜80）", height_spin)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(
            "固定幅にすると多段タブが同じ幅でそろい、"
            "長いタイトルは末尾が省略されます（全文は"
            "ツールチップ）。通常タブにも同じ外形で効きます",
            dialog))
        layout.addLayout(form)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        width = sanitize_tab_width(width_spin.value())
        height = sanitize_tab_height(height_spin.value())
        setattr(self.settings, f"{kind}_tab_width", width)
        setattr(self.settings, f"{kind}_tab_height", height)
        # 旧共通設定を残すと、両方0（自動）に戻したときに
        # apply_tab_size の移行で古い値が復活してしまう
        self.settings.tab_width = 0
        self.settings.tab_height = 0
        # 保存より先に表示へ反映する。保存に失敗しても
        # （読み取り専用・容量不足等）例外で適用ごと
        # 止まらず、理由を添えて知らせる
        self.apply_tab_size()
        save_error = ""
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            save_error = (f"／保存できませんでした: {e}"
                          "（再起動で戻ります）")
        self.statusBar().showMessage(
            f"{label}のサイズ: 固定幅"
            + (f"{width}px" if width else "自動")
            + "／高さ"
            + (f"{height}px" if height else "自動")
            + save_error)

    def _tab_bar_qss(self, kind: str, area_key: str) -> str:
        """タブバーの QSS（タブサイズ＋色・フォント領域の合成）。

        領域の文字色は入れない（QSS color が setTabTextColor の
        状態色を上書きしてしまうため。背景・フォントは効く）。
        """
        # 指定は外形サイズ。多段ボタン（固定サイズ）と揃うよう
        # テーマ padding 分を差し引いた内容サイズで当てる
        from .tabsize import tab_qss_rules
        rules = tab_qss_rules(
            getattr(self.settings, f"{kind}_tab_width", 0),
            getattr(self.settings, f"{kind}_tab_height", 0))
        from .colors import area_style, qss_rules
        style = dict(area_style(
            getattr(self.settings, "area_styles", {}), area_key))
        style["font_color"] = ""
        rules.extend(qss_rules(style))
        return ("QTabBar::tab{" + ";".join(rules) + "}"
                if rules else "")

    def _apply_tab_bar_font(self, widget, area_key: str,
                            kind: str) -> None:
        """タブバーへ実効フォント（領域指定＞表示サイズ）を当てる。

        タブバー QSS（タブサイズ・領域色）を setStyleSheet した
        後で呼ぶこと。QSS 適用の polish で setFont 済みの
        文字サイズがアプリ既定へ戻ることがあり、起動時は
        apply_font_sizes の後に apply_tab_size が QSS を当てる
        ため、再起動後にタブ文字だけ既定サイズへ戻って見えた。
        領域で種類だけ指定した場合は表示サイズを維持する。
        """
        from .colors import area_style, set_widget_font
        style = area_style(
            getattr(self.settings, "area_styles", {}), area_key)
        spin = getattr(self.settings,
                       f"font_size_{kind}_tab", 13)
        set_widget_font(widget, style["font_family"],
                        style["font_size"] or spin)

    def _board_tabs_height(self) -> int:
        """板タブ容器の最大高さ（明示高さ＞領域フォント＞表示設定）。"""
        from .colors import area_style, board_tab_container_height
        styles = getattr(self.settings, "area_styles", None)
        area_size = area_style(styles, "other")["font_size"] \
            if isinstance(styles, dict) else 0
        return board_tab_container_height(
            getattr(self.settings, "board_tab_height", 0),
            getattr(self.settings, "font_size_board_tab", 13),
            area_size)

    def apply_tab_size(self) -> None:
        # 手編集等で極端な値になっていてもタブが潰れないよう、
        # 適用前に下限へ寄せる（保存は次回保存時）
        from .tabsize import sanitize_tab_height, sanitize_tab_width
        for field_name in ("tab_width", "board_tab_width",
                           "thread_tab_width"):
            setattr(self.settings, field_name, sanitize_tab_width(
                getattr(self.settings, field_name, 0)))
        for field_name in ("tab_height", "board_tab_height",
                           "thread_tab_height"):
            setattr(self.settings, field_name, sanitize_tab_height(
                getattr(self.settings, field_name, 0)))
        # 旧共通設定からの移行
        if (self.settings.tab_width or self.settings.tab_height) and not (
                self.settings.board_tab_width
                or self.settings.board_tab_height
                or self.settings.thread_tab_width
                or self.settings.thread_tab_height):
            self.settings.board_tab_width = self.settings.tab_width
            self.settings.board_tab_height = self.settings.tab_height
            self.settings.thread_tab_width = self.settings.tab_width
            self.settings.thread_tab_height = self.settings.tab_height
        # 旧共通設定は移行後も、新設定が既にある場合
        # （手編集で両方書かれた等）も常に消す。残すと
        # 後で全て0（自動）へ戻したときに古い値が復活する。
        # 保存は終了時や次回設定保存時に行われる
        self.settings.tab_width = 0
        self.settings.tab_height = 0

        # タブバーのスタイルシートはタブサイズと色・フォント設定
        # （スレタイトル／その他）の両方が書く。どちらか一方で
        # setStyleSheet すると他方が消える（起動時は apply_tab_size
        # が後で領域フォントが消え、設定保存時は逆にタブサイズが
        # 消えていた）ので、常に合成して当てる
        self.board_tabs.tabBar().setStyleSheet(
            self._tab_bar_qss("board", "other"))
        self._apply_tab_bar_font(self.board_tabs.tabBar(),
                                 "other", "board")
        for tabs in (self.thread_tabs,
                     getattr(self, "thread_tabs_b", None)):
            if tabs is not None:
                tabs.tabBar().setStyleSheet(
                    self._tab_bar_qss("thread", "thread_title"))
                self._apply_tab_bar_font(tabs.tabBar(),
                                         "thread_title", "thread")
        # 高さを明示したらそちらを正とし、明示が無ければ
        # 実効フォントサイズに追随させる（固定40pxへ戻すと
        # 板タブ文字を大きくしたときに見切れる。起動時は
        # apply_font_sizes の後でここが上書きしていた）
        # 最小高さも同じにしないと、板タブ0件で帯が潰れて
        # 空き領域の中クリックで閉じた板を戻す場所が無くなる
        self.board_tabs.setMinimumHeight(self._board_tabs_height())
        self.board_tabs.setMaximumHeight(self._board_tabs_height())
        board_bar = getattr(self, "board_multi_bar", None)
        if board_bar is not None:
            board_bar.set_button_size(self.settings.board_tab_width,
                                      self.settings.board_tab_height)
        for bar in (getattr(self, "thread_multi_bar", None),
                    getattr(self, "thread_multi_bar_b", None)):
            if bar is not None:
                bar.set_button_size(self.settings.thread_tab_width,
                                    self.settings.thread_tab_height)

    def _sync_multi_row_actions(self) -> None:
        # 右クリックから切り替えたときや旧設定の移行後も、
        # 表示メニューのチェックが実状態とずれないようにする
        for attr, value in (
                ("multi_row_board_action",
                 self.settings.multi_row_board_tabs),
                ("multi_row_thread_action",
                 self.settings.multi_row_thread_tabs)):
            action = getattr(self, attr, None)
            if action is not None:
                action.setChecked(value)

    def set_multi_row_tabs(self, on: bool, kind: str = "both") -> None:
        if kind in ("both", "board"):
            self.settings.multi_row_board_tabs = on
        if kind in ("both", "thread"):
            self.settings.multi_row_thread_tabs = on
        self.settings.multi_row_tabs = (
            self.settings.multi_row_board_tabs
            and self.settings.multi_row_thread_tabs)
        self.settings.save(self.config_dir / "config.json")
        self.apply_multi_row_tabs()
        label = {"board": "多段タブ（スレ一覧）",
                 "thread": "多段タブ（スレ欄）"}.get(kind, "多段タブ")
        message = f"{label}: " + ("ON" if on else "OFF")
        if on:
            # 固定幅の場所が分からないと多段の見やすさが
            # 半分になるので、未設定のときだけ案内する
            kinds = ("board", "thread") if kind == "both" \
                else (kind,)
            if any(not getattr(self.settings,
                               f"{k}_tab_width", 0)
                   for k in kinds):
                message += ("（幅をそろえる固定幅はタブ右クリック"
                            "「タブ固定幅・サイズの設定…」）")
        self.statusBar().showMessage(message)

    def apply_multi_row_tabs(self) -> None:
        self.board_multi_bar.on_context_menu = \
            lambda index, pos: self._board_tab_menu_at(index, pos)
        self.board_multi_bar.on_gesture = \
            lambda seq, index: self.on_gesture(
                seq, source="board")
        self.board_multi_bar.is_locked = lambda index: \
            0 <= index < len(self.open_boards) and \
            self.open_boards[index].url in self.locked_boards
        self.board_multi_bar.on_double_click = lambda index: \
            self._on_board_tab_double_clicked(index, from_multi=True)
        self.board_multi_bar.on_current_tab_clicked = \
            lambda index: self.on_board_tab_clicked(
                index, already_current=True)
        self.board_multi_bar.tab_appearance = \
            self._board_tab_appearance
        self.board_multi_bar.on_tab_wheel = \
            lambda angle_y, pixel_y: self._handle_tab_wheel(
                self.board_tabs, "board", angle_y, pixel_y)
        self.board_multi_bar.on_middle_click_close = \
            lambda index: self._handle_tab_middle_close(
                self.board_tabs, "board", index)
        self.board_multi_bar.on_middle_click_restore = \
            lambda: self._handle_tab_middle_restore(
                self.board_tabs, "board")
        self.board_multi_bar.on_tab_move = \
            lambda from_index, to_index: self.move_board_tab(
                from_index, to_index)
        self.thread_multi_bar.on_context_menu = \
            lambda index, pos: self._thread_tab_menu_at(
                self.thread_tabs, index, pos)
        self.thread_multi_bar.on_gesture = \
            lambda seq, index: self._on_tab_bar_gesture(
                self.thread_tabs, seq, index)
        self.thread_multi_bar.is_locked = lambda index: \
            self.thread_tabs.widget(index) in self.locked_views
        self.thread_multi_bar.on_double_click = lambda index: \
            self._on_thread_tab_double_clicked(
                self.thread_tabs, index, from_multi=True)
        self.thread_multi_bar.on_current_tab_clicked = \
            lambda index: self.on_thread_tab_clicked(
                self.thread_tabs, index, already_current=True)
        self.thread_multi_bar.tab_appearance = lambda index: \
            self._thread_tab_appearance(self.thread_tabs, index)
        self.thread_multi_bar.on_tab_drag = lambda index: \
            self.start_tab_drag(
                self.thread_tabs.widget(index),
                self.thread_multi_bar)
        self.thread_multi_bar.on_tab_wheel = \
            lambda angle_y, pixel_y: self._handle_tab_wheel(
                self.thread_tabs, "thread", angle_y, pixel_y)
        self.thread_multi_bar.on_middle_click_close = \
            lambda index: self._handle_tab_middle_close(
                self.thread_tabs, "thread", index)
        self.thread_multi_bar.on_middle_click_restore = \
            lambda: self._handle_tab_middle_restore(
                self.thread_tabs, "thread")
        # 旧設定（両方共通）からの移行
        if self.settings.multi_row_tabs and not (
                self.settings.multi_row_board_tabs
                or self.settings.multi_row_thread_tabs):
            self.settings.multi_row_board_tabs = True
            self.settings.multi_row_thread_tabs = True
        on_board = self.settings.multi_row_board_tabs
        on_thread = self.settings.multi_row_thread_tabs
        self._sync_multi_row_actions()
        # 板タブ帯の自動非表示中は、ヘッダー上の線へホバーして
        # 一時表示している間だけ出す（多段・通常とも）
        from .pane_layout import board_tabs_strip_visible
        strip = board_tabs_strip_visible(
            getattr(self.settings, "board_tabs_auto_hide", False),
            getattr(self, "_board_tabs_hover_shown", False))
        self.board_multi_bar.setVisible(on_board and strip)
        self.thread_multi_bar.setVisible(on_thread)
        # 板タブはタブバーだけの入れ物なので、多段時は丸ごと隠して
        # 余白を残さない
        self.board_tabs.setVisible(not on_board and strip)
        self.thread_tabs.tabBar().setVisible(not on_thread)
        on = on_thread
        # 分割ビューの2つ目のグループにも多段・ロック表示を効かせる
        bar_b = getattr(self, "thread_multi_bar_b", None)
        group_b = getattr(self, "thread_tabs_b", None)
        if bar_b is not None and group_b is not None:
            bar_b.on_context_menu = lambda index, pos: \
                self._thread_tab_menu_at(group_b, index, pos)
            bar_b.on_gesture = lambda seq, index: \
                self._on_tab_bar_gesture(group_b, seq, index)
            bar_b.is_locked = lambda index: \
                group_b.widget(index) in self.locked_views
            bar_b.on_double_click = lambda index: \
                self._on_thread_tab_double_clicked(
                    group_b, index, from_multi=True)
            bar_b.on_current_tab_clicked = lambda index: \
                self.on_thread_tab_clicked(
                    group_b, index, already_current=True)
            bar_b.tab_appearance = lambda index: \
                self._thread_tab_appearance(group_b, index)
            bar_b.on_tab_drag = lambda index: \
                self.start_tab_drag(group_b.widget(index), bar_b)
            bar_b.on_tab_wheel = \
                lambda angle_y, pixel_y: self._handle_tab_wheel(
                    group_b, "thread", angle_y, pixel_y)
            bar_b.on_middle_click_close = \
                lambda index: self._handle_tab_middle_close(
                    group_b, "thread", index)
            bar_b.on_middle_click_restore = \
                lambda: self._handle_tab_middle_restore(
                    group_b, "thread")
            bar_b.setVisible(on)
            group_b.tabBar().setVisible(not on)
        if on_board:
            self.board_multi_bar.refresh()
        if on_thread:
            self.thread_multi_bar.refresh()
            if bar_b is not None:
                bar_b.refresh()

    def toggle_tab_lock(self, view=None, board=None) -> None:
        if view is not None:
            if view in self.locked_views:
                self.locked_views.discard(view)
                self.statusBar().showMessage("タブロック解除")
            else:
                self.locked_views.add(view)
                self.statusBar().showMessage("タブをロックしました")
        if board is not None:
            if board.url in self.locked_boards:
                self.locked_boards.discard(board.url)
                self.statusBar().showMessage("タブロック解除")
            else:
                self.locked_boards.add(board.url)
                self.statusBar().showMessage("タブをロックしました")
        # 多段表示の🔒表示を更新する（非表示中は表示時に作り直す）
        for bar in (getattr(self, "board_multi_bar", None),
                    getattr(self, "thread_multi_bar", None),
                    getattr(self, "thread_multi_bar_b", None)):
            if bar is not None:
                bar.refresh()

    def set_res_view_mode(self, mode: str) -> None:
        if mode not in ("normal", "outline", "tree"):
            mode = "normal"
        self.settings.res_view_mode = mode
        self.settings.save(self.config_dir / "config.json")
        for m, act in self.res_mode_actions.items():
            act.setChecked(m == mode)
        # 現在のタブだけ描き直すと、他タブ（分割・分離・重複含む）
        # が旧モードのまま残ってメニュー表示と食い違う
        self._rerender_all_tabs()
        label = {"normal": "通常表示",
                 "outline": "アウトライン表示（返信インデント）",
                 "tree": "ツリー表示（返信関係・折りたたみ）"}[mode]
        self.statusBar().showMessage(f"レス表示: {label}")

    def _search_surface_groups(self):
        """Ctrl+F の面判定用ルート。具体的な部品を先に置く。

        スレタブバー・多段タブはスレビュー側の入れ物の中に
        あるが、タブを触ったときは一覧検索を開くため一覧側
        として先に判定する。スレ表示本体はタブ群のページ
        なので、タブ群自体はルートにしない。
        """
        def tab_bar(tabs):
            return tabs.tabBar() if tabs is not None else None

        views = [view for _thread, view in
                 getattr(self, "tabs", {}).values()]
        return (
            ("vertical_list",
             (getattr(self, "vertical_list_search", None),)),
            ("past",
             (getattr(self, "vertical_search_edit", None),
              getattr(self, "search_edit", None))),
            ("vertical_find",
             (getattr(self, "vertical_find_edit", None),
              getattr(self, "vertical_find_prev_button", None),
              getattr(self, "vertical_find_next_button", None),
              getattr(self, "vertical_find_extract_button", None),
              getattr(self, "vertical_find_extract_tree_button",
                      None),
              # 残りの縦検索パネル内はスレ内検索の
              # オプション部品だけ
              getattr(self, "vertical_search_panel", None))),
            ("find", (getattr(self, "find_bar", None),)),
            ("address",
             (getattr(self, "url_edit", None),
              getattr(self, "vertical_url_edit", None),
              getattr(self, "vertical_address_panel", None))),
            ("editor", (getattr(self, "memo_dock", None),)),
            ("board_search",
             (getattr(self, "board_search_edit", None),)),
            ("fav_search",
             (getattr(self, "fav_search_edit", None),)),
            ("list",
             (getattr(self, "list_search_bar", None),
              tab_bar(getattr(self, "board_tabs", None)),
              getattr(self, "board_multi_bar", None),
              tab_bar(getattr(self, "thread_tabs", None)),
              tab_bar(getattr(self, "thread_tabs_b", None)),
              getattr(self, "thread_multi_bar", None),
              getattr(self, "thread_multi_bar_b", None),
              getattr(self, "list_dock", None),
              getattr(self, "list_pane", None),
              getattr(self, "thread_table", None))),
            ("board", (getattr(self, "board_tree", None),)),
            ("fav", (getattr(self, "fav_tree", None),)),
            ("left",
             (getattr(self, "left_tabs", None),
              getattr(self, "board_dock", None))),
            ("vertical",
             (getattr(self, "vertical_bars_dock", None),)),
            ("review",
             (getattr(self, "review_pane", None),
              getattr(self, "thread_splitter", None),
              *views)),
        )

    def _classify_search_surface(self, widget):
        from .searchfocus import classify_widget
        surface = classify_widget(
            widget, self._search_surface_groups())
        if surface == "left":
            # 左タブバー・ドックの見出し等は表示中のタブ側
            left_tabs = getattr(self, "left_tabs", None)
            surface = "fav" if left_tabs is not None and \
                left_tabs.currentIndex() == 1 else "board"
        return surface

    def _install_search_surface_tracking(self) -> None:
        """最後に触った面の記録を始める（Ctrl+F の振り分け用）。"""
        if getattr(self, "_search_surface_filter", None) is not None:
            return
        app = QApplication.instance()
        if app is None:
            return
        from .searchfocus import SearchSurfaceFilter
        surface_filter = SearchSurfaceFilter(
            self._note_search_surface_event, self)
        app.installEventFilter(surface_filter)
        self._search_surface_filter = surface_filter
        self._last_search_surface = None

    def _note_search_surface_event(self, obj, event) -> None:
        from PySide6.QtCore import QEvent
        if event.type() == QEvent.Type.KeyPress:
            # キーボードで面を移った場合はフォーカス面を
            # 最後に触った面にする（修飾キー付きはフィルタ側で
            # 除外済みなので Ctrl+F 自体では上書きしない）
            self._last_search_surface = \
                self._classify_search_surface(
                    QApplication.focusWidget())
        else:
            self._last_search_surface = \
                self._classify_search_surface(obj)

    def _toggle_list_search_surface(self) -> None:
        """スレ一覧検索を開閉する（縦バー使用中は縦欄へ）。"""
        vertical_list = getattr(
            self, "vertical_list_search", None)
        use_vertical = vertical_list is not None \
            and not self.list_search_bar.isVisible() \
            and getattr(self, "vertical_bars_dock", None) \
            is not None \
            and getattr(
                self.settings, "vertical_bars_enabled",
                False) is True \
            and getattr(
                self.settings, "vertical_hide_horizontal",
                True) is not False
        # 2ペインでスレビュー側表示中でも、開いた検索欄が
        # 見えるよう一覧側へ寄せる
        self.show_pane_right_side("list")
        if use_vertical:
            # 閉じた開閉式の欄は開いてからフォーカスする。
            # 縦バーがタブ化して裏へ回っていても ensure が
            # 前面へ出す（横バーを出し直さない）
            self.ensure_vertical_panel_open("search")
            vertical_list.setFocus()
            vertical_list.lineEdit().selectAll()
            return
        list_dock = getattr(self, "list_dock", None)
        if list_dock is not None and not list_dock.isVisible():
            # 手動で隠した一覧でも、明示的な Ctrl+F では
            # 検索欄が見えるよう一覧を出す
            list_dock.show()
            list_dock.raise_()
        set_visible = getattr(
            self, "_set_horizontal_bar_visible", None)
        if self.list_search_bar.isVisible():
            if set_visible is not None:
                set_visible("list_search", False)
            else:
                self.list_search_bar.hide()
            self.thread_table.setFocus()
        else:
            if set_visible is not None:
                set_visible("list_search", True)
            else:
                self.list_search_bar.show()
            self.list_search.setFocus()
            self.list_search.lineEdit().selectAll()

    def toggle_search_bar(self) -> None:
        """Ctrl+F: フォーカス面・最後に触った面で検索を開閉する。

        スレ一覧の見出し・空き領域やタブバーはフォーカスを
        受け取らず、クリック後もフォーカスがスレビューに
        残ることがあるため、最後に押した面も判定に使う。
        """
        from .searchfocus import choose_search_surface
        focus = QApplication.focusWidget()
        focus_surface = self._classify_search_surface(focus)
        cursor_surface = None
        if focus_surface is None:
            from PySide6.QtGui import QCursor
            cursor_surface = self._classify_search_surface(
                QApplication.widgetAt(QCursor.pos()))
        surface = choose_search_surface(
            focus_surface,
            getattr(self, "_last_search_surface", None),
            cursor_surface)
        if surface in ("board", "fav", "board_search",
                       "fav_search"):
            which = "fav" if surface.startswith("fav") else "board"
            edit = getattr(self, f"{which}_search_edit", None)
            if edit is None:
                self.toggle_find_bar()
                return
            board_dock = getattr(self, "board_dock", None)
            if board_dock is not None \
                    and not board_dock.isVisible():
                # 左端ホバーで閉じた後等でも、明示的な Ctrl+F
                # では検索窓が見えるよう板一覧を出す
                board_dock.show()
                board_dock.raise_()
            left_tabs = getattr(self, "left_tabs", None)
            if left_tabs is not None:
                left_tabs.setCurrentIndex(
                    1 if which == "fav" else 0)
            edit.setFocus()
            edit.selectAll()
            return
        if surface == "vertical_list":
            # 縦一覧検索にいる間の Ctrl+F は一覧へ戻る
            self.show_pane_right_side("list")
            list_dock = getattr(self, "list_dock", None)
            if list_dock is not None \
                    and not list_dock.isVisible():
                list_dock.show()
                list_dock.raise_()
            self.thread_table.setFocus()
            return
        if surface == "past":
            # 過去ログ検索欄にいる間はその欄のまま選び直す
            edit = focus
            while edit is not None and not hasattr(
                    edit, "lineEdit"):
                edit = edit.parentWidget()
            if edit is not None:
                edit.setFocus()
                edit.lineEdit().selectAll()
                return
        if surface == "list":
            self._toggle_list_search_surface()
            return
        # スレビュー・縦スレ内検索・検索バー内・その他は
        # スレ内検索の開閉（縦バー使用中は toggle_find_bar
        # 側で縦欄へ寄せる）
        self.toggle_find_bar()

    def focus_search(self) -> None:
        vertical = getattr(self, "vertical_search_edit", None)
        dock = getattr(self, "vertical_bars_dock", None)
        if vertical is not None and dock is not None \
                and dock.isVisible() \
                and not self.main_toolbar.isVisible():
            self.ensure_vertical_panel_open("search")
            vertical.setFocus()
            vertical.lineEdit().selectAll()
            return
        self.search_edit.setFocus()
        self.search_edit.lineEdit().selectAll()

    def refresh_favorites_tree(self) -> None:
        # 作り直しで選択・現在項目を失わないよう実体で控える
        # （追加・板一覧更新のたびに削除対象の選択が消えたり、
        # 現在項目が先頭へ飛んだりしないように）。同一項目が
        # 重複している場合は件数分だけ復元する
        selected = [it.data(0, 0x0100)
                    for it in self.fav_tree.selectedItems()]
        current_item = self.fav_tree.currentItem()
        current = current_item.data(0, 0x0100) \
            if current_item is not None else None
        self.fav_tree._wheel_scroll_remainder = 0.0
        self.fav_tree.clear()
        for fav in self.favorites.items:
            # 巡回結果の新着マーク付き表示（無ければ従来表示）
            label_fn = getattr(self, "fav_patrol_label", None)
            label = label_fn(fav) if label_fn is not None else (
                fav.name if fav.kind == "board" else f"★ {fav.name}")
            item = QTreeWidgetItem([label])
            item.setData(0, 0x0100, fav)
            tooltip_fn = getattr(self, "fav_patrol_tooltip", None)
            if tooltip_fn is not None:
                item.setToolTip(0, tooltip_fn(fav))
            if label.startswith("●"):
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
            self.fav_tree.addTopLevelItem(item)
        # 追加・削除で作り直しても絞り込みと件数を保つ
        apply_search = getattr(self, "apply_fav_search", None)
        if apply_search is not None:
            apply_search()
        remaining = list(selected)
        for i in range(self.fav_tree.topLevelItemCount()):
            item = self.fav_tree.topLevelItem(i)
            if item.isHidden():
                continue
            data = item.data(0, 0x0100)
            if data in remaining:
                remaining.remove(data)
                item.setSelected(True)
            if current is not None and data == current:
                self.fav_tree.setCurrentItem(item)
                current = None  # 重複時は最初の行だけ

    def refresh_external_tree(self) -> None:
        for i in range(self.board_tree.topLevelItemCount()):
            if self.board_tree.topLevelItem(i).text(0) == "外部板":
                self.board_tree.takeTopLevelItem(i)
                break
        if self.external_boards.boards:
            cat = QTreeWidgetItem(["外部板"])
            for board in self.external_boards.boards:
                item = QTreeWidgetItem([board.name])
                item.setData(0, 0x0100, board)
                cat.addChild(item)
            # お気に入りの直後に入れる
            index = 1 if (self.board_tree.topLevelItemCount() > 0
                          and self.board_tree.topLevelItem(0).text(0)
                          == "お気に入り") else 0
            self.board_tree.insertTopLevelItem(index, cat)
            cat.setExpanded(True)
        # 外部板カテゴリも板一覧検索の対象に含める
        # （カテゴリが消えた場合も件数を当て直す）
        apply_search = getattr(self, "apply_board_search", None)
        if apply_search is not None:
            apply_search()

    def add_external_board(self) -> None:
        dialog = ExternalBoardDialog(
            self, proxy_url=self.settings.proxy_url)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, url = dialog.values()
        board = self.external_boards.add(name, url)
        if board is None:
            QMessageBox.warning(self, "外部板登録",
                                "板名と板URL（スレURLでも可）を入力してください")
            return
        self.external_boards.save(self.config_dir / "external_boards.json")
        self.refresh_external_tree()
        self.statusBar().showMessage(f"外部板を登録: {board.name} ({board.url})")
        self.show_pane_right_side("list")
        self.load_board(board)

    def _widen_since_column(self) -> None:
        """since列幅を現在のスレ一覧フォントに合わせて広げる。

        分まで表示するようになった分、文字を大きくすると
        固定幅116pxでは「26/12/15 14:…」と見切れる。必要な
        幅に足りないときだけ広げる（ユーザーが広げた幅は
        縮めない）。色・フォント設定のスレ一覧フォントを
        当てた後にも呼ぶこと（表示設定のサイズだけで計算
        すると領域指定で大きくしたときに追随しない）。
        """
        table = getattr(self, "thread_table", None)
        if table is None:
            return
        from PySide6.QtGui import QFontMetrics
        needed = QFontMetrics(table.font()).horizontalAdvance(
            "99/99/99 99:99") + 8  # セル左右余白 4px×2
        if table.columnWidth(5) < needed:
            # フォント由来の自動拡大をユーザーのドラッグ幅として
            # 保存しない（sectionResized の保存予約を止める）。
            # 自動幅のタイトルは明示的に当て直す
            self._applying_column_widths = True
            try:
                table.setColumnWidth(5, needed)
            finally:
                self._applying_column_widths = False
            fit = getattr(self, "_fit_title_column", None)
            if fit is not None:
                fit()

    def apply_font_sizes(self) -> None:
        from PySide6.QtGui import QFont
        s = self.settings
        def set_font(widget, size):
            from .colors import smooth_text_font
            font = smooth_text_font(QFont(widget.font()))
            font.setPixelSize(size)
            widget.setFont(font)
            # アイテムビューは描画が viewport 側なのでそちらへも
            # 当てる（本体だけだと板一覧・スレ一覧の項目に効かない）
            viewport = getattr(widget, "viewport", None)
            if callable(viewport):
                try:
                    viewport().setFont(font)
                except Exception:  # noqa: BLE001
                    pass
        set_font(self.board_tree, s.font_size_board)
        set_font(self.fav_tree, s.font_size_board)
        set_font(self.thread_table, s.font_size_list)
        from .listcolumns import header_font_size
        set_font(self.thread_table.horizontalHeader(),
                 header_font_size(s.font_size_list))
        self._widen_since_column()
        # QTabWidget への setFont はタブバーへ伝わらないことがあるため
        # タブバー自体にも設定する
        set_font(self.board_tabs, s.font_size_board_tab)
        set_font(self.board_tabs.tabBar(), s.font_size_board_tab)
        # 板タブはタブバーだけの高さに固定しているので、
        # 文字を大きくしたら高さも追随させる（見切れ防止）。
        # ただしタブ高さを明示している場合はそちらを正とする
        # （設定画面で文字サイズを変えると高さ指定が上書きされていた）。
        # 色・フォント設定「その他」のサイズも実効値として見る
        # 最小高さも同じにしないと、板タブ0件で帯が潰れて
        # 空き領域の中クリックで閉じた板を戻す場所が無くなる
        self.board_tabs.setMinimumHeight(self._board_tabs_height())
        self.board_tabs.setMaximumHeight(self._board_tabs_height())
        # 多段タブのボタンにも各タブの文字サイズを効かせる
        for bar, size in (
                (getattr(self, "board_multi_bar", None),
                 s.font_size_board_tab),
                (getattr(self, "thread_multi_bar", None),
                 s.font_size_thread_tab),
                (getattr(self, "thread_multi_bar_b", None),
                 s.font_size_thread_tab)):
            if bar is not None:
                set_font(bar, size)
                bar.refresh()
        if getattr(self, "left_tabs", None) is not None:
            set_font(self.left_tabs, s.font_size_board_tab)
            set_font(self.left_tabs.tabBar(), s.font_size_board_tab)
        set_font(self.thread_tabs, s.font_size_thread_tab)
        set_font(self.thread_tabs.tabBar(), s.font_size_thread_tab)
        if self.thread_tabs_b is not None:
            set_font(self.thread_tabs_b, s.font_size_thread_tab)
            set_font(self.thread_tabs_b.tabBar(),
                     s.font_size_thread_tab)

        # 新着太字は表フォント基準で当て直す（サイズ変更に追随）
        refresh = getattr(self, "_refresh_thread_row_colors", None)
        if refresh is not None and \
                getattr(self, "thread_table", None) is not None:
            refresh()

    def apply_wheel_scroll_multiplier(self) -> None:
        """ホイールスクロール倍率を開いている全スレタブへ当てる。

        分離・分割・重複タブも tabs に居るのでまとめて効く。
        スレ一覧・板一覧／お気に入りは eventFilter 側が
        settings をその場で読むため当て直しは要らない。
        """
        value = getattr(self.settings, "wheel_scroll_multiplier", 1.0)
        for _thread, view in list(getattr(self, "tabs", {}).values()):
            setter = getattr(view, "set_wheel_scroll_multiplier", None)
            if callable(setter):
                setter(value)
        # 一覧側も倍率変更で端数繰り越しを捨てる（スレ欄だけ
        # 消えて一覧に残ると、変更直後の小さなスクロールで
        # 余分に1行動く）
        for widget in (getattr(self, "thread_table", None),
                       getattr(self, "board_tree", None),
                       getattr(self, "fav_tree", None)):
            if widget is not None:
                widget._wheel_scroll_remainder = 0.0

    def change_thread_font(self, delta: int, thread=None) -> None:
        """Ctrl+ホイールでスレ欄フォントサイズを変更する。

        thread はホイール操作したビューのスレ。current_thread
        基準だと分離ウィンドウ・分割の非アクティブ側で操作しても
        メイン側の別タブが再描画され、操作した画面が変わらない。
        実効サイズ（色・フォント設定のスレビュー行が優先）から
        増減する（領域で60px指定中にホイール1回で表示設定の
        16pxへ跳ばないように）。
        """
        from .colors import thread_view_font
        _family, effective = thread_view_font(
            getattr(self.settings, "area_styles", {}),
            self.settings.font_size)
        new_size = max(8, min(72, effective + delta))
        # 表示設定のスレ欄サイズは設定画面の範囲（8〜40）に収める
        self.settings.font_size = max(8, min(40, new_size))
        # 色・フォント設定のスレビュー行でサイズを指定している
        # 場合はそちらが優先されるので、Ctrl+ホイールが効かない
        # ように見えないよう同じ値へ同期する
        styles = getattr(self.settings, "area_styles", None) or {}
        thread_view = styles.get("thread_view")
        if isinstance(thread_view, dict) \
                and thread_view.get("font_size"):
            thread_view["font_size"] = new_size
        self.settings.save(self.config_dir / "config.json")
        self.statusBar().showMessage(
            f"スレ欄フォントサイズ: {new_size}px")
        source = thread if thread is not None \
            else self.current_thread
        self._rerender_font_change(source)

    def _rerender_font_change(self, source) -> None:
        """フォントサイズ変更を開いている全ビューへ反映する。

        表示中（分割の両側・分離ウィンドウ含む）と操作元は即
        再描画する（注入CSSが旧サイズのまま残るため文書既定
        フォントだけでは効かない）。非表示タブは切替時に
        再描画するよう印を付ける（ホイールのたびに全タブを
        再描画すると重いため）。
        """
        from .colors import thread_view_font
        family, size = thread_view_font(
            getattr(self.settings, "area_styles", {}),
            self.settings.font_size)
        groups = [g for g in (getattr(self, "thread_tabs", None),
                              getattr(self, "thread_tabs_b", None))
                  if g is not None]
        current = [(g, g.currentWidget()) for g in groups]
        active = getattr(self, "active_group", None)
        targets = []
        for thread, view in list(getattr(self, "tabs", {}).values()):
            if not (thread.res_list or thread.notice):
                continue
            if thread is source or view.isVisible():
                targets.append((thread, view))
            else:
                view._font_rerender_pending = True
                set_font = getattr(view, "set_thread_font", None)
                if callable(set_font):
                    set_font(family, size)
        # _rerender_all_tabs と同じく、1タブの例外で残りと
        # 復元を止めず、失敗タブは保留印で表示時に描き直す
        errors: list[Exception] = []

        def render_one(thread, view):
            try:
                self.render_thread_tab(
                    thread,
                    preserve_selection=True)
            except Exception as e:  # noqa: BLE001
                view._font_rerender_pending = True
                errors.append(e)

        try:
            for thread, view in targets:
                if thread is not source:
                    render_one(thread, view)
        finally:
            for group, widget in current:
                if widget is not None:
                    group.setCurrentWidget(widget)
            if active is not None:
                self.active_group = active
        for thread, view in targets:
            if thread is source:
                render_one(thread, view)
        if errors:
            raise errors[0]

    def _render_font_pending(self, thread, view) -> bool:
        """Ctrl+ホイール時に非表示だったタブが表示されたら描き直す。

        タブ切替（on_thread_tab_changed）以外でも表示される
        経路がある: 非表示タブを右クリックから分離ウィンドウで
        開く、2ペインでスレビューを再表示する等。そのままでは
        旧サイズの注入CSSが残る。表示中・登録済みのビューだけ
        対象にし、アクティブグループと表示中タブは戻す。
        再描画が要らない場合も、表示された時点で検索ハイライト
        を実行済み検索へ合わせる（重複タブの片方で検索して
        消えたままの側を分離・再表示しても光らないままに
        しない。再描画する場合は描画後の当て直しに任せる）。
        """
        if thread is None or view is None \
                or not view.isVisible() \
                or not any(v is view for _t, v in
                           getattr(self, "tabs", {}).values()):
            return False
        if not getattr(view, "_font_rerender_pending", False):
            refresh = getattr(self, "_refresh_find_highlight", None)
            if refresh is not None:
                refresh(view, thread)
            return False
        view._font_rerender_pending = False
        if not (thread.res_list or thread.notice):
            refresh = getattr(self, "_refresh_find_highlight", None)
            if refresh is not None:
                refresh(view, thread)
            return False
        groups = [g for g in (getattr(self, "thread_tabs", None),
                              getattr(self, "thread_tabs_b", None))
                  if g is not None]
        current = [(g, g.currentWidget()) for g in groups]
        active = getattr(self, "active_group", None)
        try:
            self.render_thread_tab(thread)
        except Exception:
            # 描画に失敗したら保留印を戻す（古い表示のまま
            # 固定されず、次に表示されたときに描き直せる）
            view._font_rerender_pending = True
            raise
        finally:
            for group, widget in current:
                if widget is not None:
                    group.setCurrentWidget(widget)
            if active is not None:
                self.active_group = active
        return True

    def reapply_fonts_after_startup(self) -> None:
        """起動直後にフォント設定を当て直す。

        起動時はウィジェット生成・セッション復元・多段ボタン
        生成・初回表示の polish が apply_font_sizes の後に
        起きる。polish や後から当てる QSS で setFont 済みの
        サイズがアプリ既定へ戻ったり、復元で作られた
        ウィジェットへ未適用のまま残ったりするため、復元完了後
        と表示直後（QTimer.singleShot(0)）にもう一度当てる。
        設定保存直後は既に表示済みでこの経路を通らない分、
        「保存直後は効くのに再起動すると戻る」に見えていた。
        """
        if getattr(self, "thread_table", None) is None:
            return
        self.apply_wheel_scroll_multiplier()
        self.apply_tab_size()
        self.apply_area_styles()
        self.refresh_tab_colors()

    def apply_theme(self, theme: str,
                    rerender: bool = True) -> None:
        from .theme import THEMES
        previous = getattr(self.settings, "theme", "light")
        self.settings.theme = theme if theme in THEMES else "light"
        theme_changed = self.settings.theme != previous
        # 既定スキンの色はテーマ別パレットで描画時に決まる。
        # スキン側へ伝え、開いているタブを描き直さないと
        # ウィジェットだけダークでスレビューがライトのまま残る
        skin = getattr(self, "skin", None)
        if skin is not None:
            skin.set_theme(self.settings.theme)
        QApplication.instance().setStyleSheet(THEMES[self.settings.theme])
        # 既定の種類・サイズは QSS の * ではなくアプリフォントで
        # 与える。QSS で font-family/font-size を指定すると各
        # ウィジェットの setFont（板一覧・スレ一覧等の文字
        # サイズ/種類設定）が上書きされて効かなくなるため
        from PySide6.QtGui import QFont
        app_font = QFont(QApplication.instance().font())
        try:
            # 日本語フォントを先頭にする。Segoe UI 先頭だと
            # 本文（日本語）は Yu Gothic UI へ落ちるのに
            # 日時・ID等の英数字だけ Segoe UI になり、小さい
            # サイズで描画の質感が揃わずギザギザに見えた
            app_font.setFamilies(
                ["Yu Gothic UI", "Segoe UI", "Hiragino Sans",
                 "sans-serif"])
        except Exception:  # noqa: BLE001 - 古い Qt では単一指定
            app_font.setFamily("Yu Gothic UI")
        app_font.setPixelSize(13)
        from .colors import smooth_text_font
        app_font = smooth_text_font(app_font)
        QApplication.instance().setFont(app_font)
        # テーマ切替でスレ一覧の選択色・グリッド線既定も追随させる
        # （起動直後はまだウィジェットが無いのでその場合は何もしない）
        if getattr(self, "thread_table", None) is not None:
            self.apply_area_styles()
        # おまかせのタブ色はテーマ既定なので切替に追随させる
        if getattr(self, "thread_tabs", None) is not None:
            self.refresh_tab_colors()
        # メニューアイコンはテーマで線色が変わる
        if getattr(self, "_main_menus", None):
            self.apply_menu_customization()
        if theme_changed and rerender \
                and getattr(self, "thread_tabs", None) is not None \
                and getattr(self, "tabs", None):
            # 古いテーマ色のポップアップを残さない
            close = getattr(self, "close_popups", None)
            if callable(close):
                close()
            # テーマ切替だけの再描画では選択範囲を消さない
            self._rerender_all_tabs(preserve_selection=True)

    def set_theme_action(self, theme: str) -> None:
        self.apply_theme(theme)
        self.settings.save(self.config_dir / "config.json")
        from .theme import THEME_LABELS
        self.statusBar().showMessage(
            "テーマ: " + THEME_LABELS.get(
                self.settings.theme, "ライト"))

    def toggle_theme_action(self) -> None:
        from .theme import next_theme
        self.set_theme_action(next_theme(self.settings.theme))

    def toggle_always_on_top_action(self) -> None:
        from PySide6.QtCore import Qt
        # 分離ウィンドウ上で描いたジェスチャはその窓が対象
        # （本体だけ最前面になって分離側が変わらない、を防ぐ）
        view = (getattr(self, "_gesture_context", None)
                or {}).get("view")
        window = view.window() if view is not None else self
        if window is None:
            window = self
        on = not bool(window.windowFlags()
                      & Qt.WindowType.WindowStaysOnTopHint)
        self.set_always_on_top(window, on)
        if window is self:
            action = getattr(self, "always_on_top_action", None)
        else:
            action = getattr(window, "_on_top", None)
        if action is not None:
            action.setChecked(on)
        self.statusBar().showMessage(
            "最前面に固定: " + ("ON" if on else "OFF"))

    def apply_area_styles(self) -> None:
        """色・フォント設定を各領域へ当てる（保存で即反映）。

        順序: 既存の文字サイズ設定（apply_font_sizes）を先に当て、
        領域でフォント種類/サイズが指定されていればそちらで上書き。
        未指定に戻した領域はスタイルシートを外してテーマへ戻す。
        スレビューは文字色だけスキン優先で、フォント（種類・
        サイズ）と背景色は設定が優先される（描画時に
        render_thread_tab が差し込む。開いているタブへはここでも
        文書既定フォントとして即当てる）。
        書き込み欄はダイアログ生成時に当てる。メモ欄パネルと
        非モーダルの書き込み画面は開きっぱなしで使うため、
        ここでも当て直す。
        """
        from .colors import (apply_style_to_widget, area_style,
                             sanitize_area_styles, set_widget_font)
        styles = sanitize_area_styles(self.settings.area_styles)
        self.settings.area_styles = styles
        # フォント種類を既定に戻したときに前回の setFont が
        # 残らないよう、管理ウィジェットをアプリフォントへ戻す
        # （サイズは直後の apply_font_sizes が領域別に当て直す）
        from PySide6.QtGui import QFont
        managed = [getattr(self, name, None) for name in (
            "board_tree", "fav_tree", "thread_table", "list_search",
            "board_search_edit", "fav_search_edit",
            "search_results", "popup", "image_popup", "url_edit",
            "find_edit", "search_edit", "vertical_url_edit",
            "vertical_search_edit", "vertical_list_search",
            "vertical_find_edit",
            "board_multi_bar", "thread_multi_bar",
            "thread_multi_bar_b", "status_info")]
        for tabs_name in ("board_tabs", "thread_tabs", "thread_tabs_b",
                          "left_tabs"):
            tabs = getattr(self, tabs_name, None)
            if tabs is not None:
                managed.append(tabs.tabBar())
        if getattr(self, "thread_table", None) is not None:
            managed.append(self.thread_table.horizontalHeader())
        managed.append(self.statusBar())
        for widget in managed:
            if widget is not None:
                font = QFont(QApplication.instance().font())
                widget.setFont(font)
                # viewport・コンボの入力欄/一覧側に前回の
                # 領域フォントを残さない
                for getter_name in ("viewport", "lineEdit", "view"):
                    getter = getattr(widget, getter_name, None)
                    if callable(getter):
                        try:
                            child = getter()
                            if child is not None:
                                child.setFont(font)
                        except Exception:  # noqa: BLE001
                            pass
        # 既存文字サイズを基準に戻してから領域指定で上書きする
        self.apply_font_sizes()

        def apply(widget, key, selector, extra=()):
            if widget is not None:
                apply_style_to_widget(
                    widget, area_style(styles, key), selector, extra,
                    theme=self.settings.theme)

        # 板ツリー（板一覧/お気に入り）
        for tree in (getattr(self, "board_tree", None),
                     getattr(self, "fav_tree", None)):
            apply(tree, "tree", "QTreeWidget",
                  ("QTreeWidget::item",))
        # スレ一覧（本体＋見出し）。本体は偶奇行色・グリッド線色・
        # 選択ハイライトを扱う専用適用（::item 背景で潰さない）
        table = getattr(self, "thread_table", None)
        if table is not None:
            from .colors import apply_thread_table_style
            apply_thread_table_style(
                table, area_style(styles, "list"), self.settings.theme)
            from .colors import apply_header_style
            apply_header_style(
                table.horizontalHeader(), area_style(styles, "list"),
                self.settings.theme, self.settings.font_size_list)
            # 表示順基準の偶奇色をセルへ当て直す
            refresh = getattr(self, "_refresh_thread_row_colors", None)
            if refresh is not None:
                refresh()
            # 領域フォントで大きくなった分、since列幅も追随させる
            self._widen_since_column()
        # 抽出（スレ一覧絞込み欄＋検索結果）
        apply(getattr(self, "list_search", None), "extract", "QComboBox")
        apply(getattr(self, "search_results", None), "extract",
              "QListWidget", ("QListWidget::item",))
        # スレタイトル（スレタブバー＋多段タブボタン）。
        # タブ文字色はタブ色設定（状態色）が正なので、領域の
        # 文字色はタブバーへは当てない（QSS color が
        # setTabTextColor を上書きして状態色が消えるため。
        # 背景色・フォントは従来通り効く）
        def apply_tab_bar(widget, key, kind):
            if widget is not None:
                # タブサイズQSSと合成する（一方で上書きしない）。
                # QSS の後で実効フォントを必ず当て直す（領域
                # フォント未指定でも表示サイズが既定へ戻らない）
                widget.setStyleSheet(self._tab_bar_qss(kind, key))
                self._apply_tab_bar_font(widget, key, kind)

        thread_tabs = getattr(self, "thread_tabs", None)
        if thread_tabs is not None:
            apply_tab_bar(thread_tabs.tabBar(), "thread_title",
                          "thread")
        if getattr(self, "thread_tabs_b", None) is not None:
            apply_tab_bar(self.thread_tabs_b.tabBar(),
                          "thread_title", "thread")
        for bar in (getattr(self, "thread_multi_bar", None),
                    getattr(self, "thread_multi_bar_b", None)):
            apply(bar, "thread_title", "QPushButton")
        # ヒント（ポップアップ。表示時の背景・文字色は
        # _show_popup がスキンと合成するので、ここではフォント。
        # 画像プレビューの「読み込み中…」等の文字も同じ扱い）
        hint = area_style(styles, "hint")
        # レスポップアップはヒント未指定分をスレビューの実効
        # フォントで補う（_show_popup と同じ解決。ここで
        # アプリ既定へ戻すと、表示中ポップアップがテーマ切替・
        # 設定保存で小さくなり、次回表示まで戻らない）
        from .colors import thread_view_font
        popup_family, popup_size = thread_view_font(
            styles, self.settings.font_size)
        if hint["font_family"]:
            popup_family = hint["font_family"]
        if hint["font_size"]:
            popup_size = hint["font_size"]
        popup = getattr(self, "popup", None)
        if popup is not None:
            set_widget_font(popup, popup_family, popup_size)
        # 重ねポップアップの全段（画像段の読み込み中・失敗文
        # 含む）にも同じフォントを当て、大きさと画面内位置を
        # 収め直す（setFont だけだと大きくした分が切れる）
        refit = getattr(self, "_refit_popup_widget", None)
        for entry in getattr(self, "_popup_stack", None) or []:
            # レス系ポップアップは自動縮小で決めたサイズを保つ
            # （通常サイズへ戻すと表示件数が収まらなくなる）
            compact_size = getattr(
                entry["widget"], "_popup_compact_font_size", None)
            set_widget_font(entry["widget"], popup_family,
                            compact_size or popup_size)
            if refit is not None:
                refit(entry["widget"])
        image_popup = getattr(self, "image_popup", None)
        if image_popup is not None:
            set_widget_font(image_popup, popup_family, popup_size)
            if refit is not None:
                refit(image_popup)
        if popup is not None and refit is not None:
            refit(popup)
        # その他（アドレスバー・検索欄・板タブ・ステータスバー）
        apply(getattr(self, "url_edit", None), "other", "QLineEdit")
        apply(getattr(self, "vertical_url_edit", None),
              "other", "QLineEdit")
        apply(getattr(self, "vertical_search_edit", None),
              "other", "QComboBox")
        apply(getattr(self, "vertical_list_search", None),
              "extract", "QComboBox")
        apply(getattr(self, "vertical_find_edit", None),
              "other", "QComboBox")
        # 板一覧／お気に入りの検索窓も「その他」扱い
        apply(getattr(self, "board_search_edit", None), "other",
              "QLineEdit")
        apply(getattr(self, "fav_search_edit", None), "other",
              "QLineEdit")
        apply(getattr(self, "find_edit", None), "other", "QComboBox")
        apply(getattr(self, "search_edit", None), "other",
              "QComboBox")
        board_tabs = getattr(self, "board_tabs", None)
        if board_tabs is not None:
            apply_tab_bar(board_tabs.tabBar(), "other", "board")
        if getattr(self, "left_tabs", None) is not None:
            apply(self.left_tabs.tabBar(), "other", "QTabBar::tab")
        apply(getattr(self, "board_multi_bar", None), "other",
              "QPushButton")
        # 多段タブボタンは領域フォントで文字幅が変わるので
        # 行詰めを当て直す（apply_font_sizes の refresh は
        # 領域適用前で、ポーリング署名にもフォントは入らない）
        for bar in (getattr(self, "board_multi_bar", None),
                    getattr(self, "thread_multi_bar", None),
                    getattr(self, "thread_multi_bar_b", None)):
            if bar is not None:
                bar.refresh()
        apply(self.statusBar(), "other", "QStatusBar")
        apply(getattr(self, "status_info", None), "other", "QLabel")
        # スレビュー背景・フォントの上書きは開いているタブへ
        # 即反映（文字色はスキンのまま。背景未指定ならスキン色に
        # 戻す。フォントは文書既定フォントとして当て、次回描画で
        # 注入CSSも同じ値になる）
        from .colors import thread_view_background, thread_view_font
        background = thread_view_background(styles)
        family, size = thread_view_font(
            styles, self.settings.font_size)
        for thread, view in list(getattr(self, "tabs", {}).values()):
            skin = getattr(view, "skin", None) or getattr(
                self, "skin", None)
            if skin is not None:
                skin_bg, skin_fg = skin.base_colors()
                view.set_skin_colors(background or skin_bg, skin_fg)
            # set_skin_colors の QSS 適用でフォントが既定へ
            # 戻らないよう、フォントはその後に当てる
            set_font = getattr(view, "set_thread_font", None)
            if callable(set_font):
                set_font(family, size)
        # メモ欄パネル（開いている場合）の色・フォントも即反映
        memo_editor = getattr(self, "memo_editor", None)
        if memo_editor is not None:
            memo_editor.apply_memo_style()
        memo_window = getattr(self, "_memo_window", None)
        if memo_window is not None:
            memo_window.apply_memo_style()
        # 開いている書き込み画面（非モーダル）の本文欄も即反映
        for dialog in list(
                getattr(self, "_open_write_dialogs", None) or []):
            apply(getattr(dialog, "message_edit", None),
                  "write", "QPlainTextEdit")

    def toggle_follow_latest(self) -> None:
        """新着チェックで新着があったら最新レスへ移動するか。

        既定オフ（見ていた位置を保持）。オンにすると途中を
        読んでいる最中でも最新レスへ移動して保持する。
        """
        self.settings.follow_latest_on_update = \
            self.settings.follow_latest_on_update is not True
        if hasattr(self, "follow_latest_action"):
            self.follow_latest_action.setChecked(
                self.settings.follow_latest_on_update)
        self.settings.save(self.config_dir / "config.json")
        self.statusBar().showMessage(
            "新着があったら最新レスへ移動: "
            + ("ON" if self.settings.follow_latest_on_update
               else "OFF（見ていた位置を保持）"))

    def _stop_auto_reload_if_terminal(self, thread=None) -> bool:
        """表示中スレが終端まで読み込まれていたら自動で切る。

        DAT落ち・過去ログ、5chの1000レス到達まで読み込んだ
        スレはこれ以上増えないので、間隔ごとに取り直し続け
        ない。対象はオートリロードが実際に更新する表示中
        スレだけ（全タブチェック等で非表示タブが終端でも、
        表示中の生きているスレのオートリロードは切らない）。
        切ったら True（理由はステータスバーに出す）。
        """
        if not getattr(self.settings, "auto_reload", False):
            return False
        if thread is None:
            thread = getattr(self, "current_thread", None)
        if thread is None:
            return False
        is_current = getattr(self, "_is_current_thread", None)
        if callable(is_current) and not is_current(thread):
            return False
        from .autoreload import terminal_reason
        reason = terminal_reason(thread)
        if not reason:
            return False
        self.settings.auto_reload = False
        save_error = ""
        try:
            self.settings.save(self.config_dir / "config.json")
        except Exception as e:  # noqa: BLE001
            # 保存できなくても今回のタイマーは止める。
            # 次回起動で戻る可能性があることは理由に添える
            save_error = f"（設定を保存できませんでした: {e}）"
        action = getattr(self, "auto_reload_action", None)
        if action is not None:
            action.setChecked(False)
        timer = getattr(self, "auto_reload_timer", None)
        if timer is not None:
            timer.stop()
        refresh = getattr(self, "refresh_tab_colors", None)
        if callable(refresh):
            refresh()
        self.statusBar().showMessage(
            f"オートリロードOFF（{reason}のため"
            f"これ以上増えません）{save_error}")
        return True

    def toggle_auto_reload(self) -> None:
        if not self.settings.auto_reload:
            # 終端スレでは有効にしても次で切れるだけなので、
            # ONにせず理由を出す（手動チェックは従来通り可）
            from .autoreload import terminal_reason
            thread = getattr(self, "current_thread", None)
            reason = terminal_reason(thread)
            if reason:
                action = getattr(self, "auto_reload_action", None)
                if action is not None:
                    action.setChecked(False)
                self.statusBar().showMessage(
                    f"オートリロードは有効にできません"
                    f"（{reason}のためこれ以上増えません）")
                return
        self.settings.auto_reload = not self.settings.auto_reload
        if hasattr(self, "auto_reload_action"):
            self.auto_reload_action.setChecked(self.settings.auto_reload)
        self.settings.save(self.config_dir / "config.json")
        self.refresh_tab_colors()
        if self.settings.auto_reload:
            self.auto_reload_timer.start(
                max(5, self.settings.auto_reload_interval) * 1000)
            self.statusBar().showMessage(
                f"オートリロードON（{self.settings.auto_reload_interval}秒間隔）")
        else:
            self.auto_reload_timer.stop()
            self.statusBar().showMessage("オートリロードOFF")

    def set_auto_reload_interval(self, seconds: int) -> None:
        self.settings.auto_reload_interval = seconds
        self.settings.save(self.config_dir / "config.json")
        if self.auto_reload_timer.isActive():
            self.auto_reload_timer.start(max(5, seconds) * 1000)
        self.statusBar().showMessage(f"オートリロード間隔: {seconds}秒")
