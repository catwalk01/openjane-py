"""左ペイン（板一覧／お気に入り）の検索とお気に入り削除。

板一覧の検索は単純な部分一致（大小文字を区別しない）だけ。
正規表現や migemo は使わない。お気に入り側にも同じ検索窓を
置く（表示名はそれぞれ「板一覧を検索」「お気に入りを検索」）。

お気に入りの削除は右クリックメニューと Delete キーの両方から
同じ経路を通る。絞り込み中でも対象は項目に紐づいた Favorite
そのもので決めるので、表示位置がずれても別の項目を消さない。
"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication, QMessageBox

from .favorites import Favorite
from .leftsearch import (board_matches, favorite_matches,
                         simple_match)
from .model import Board


class LeftPaneMixin:
    # --- 検索窓の組み立て ---
    def _make_search_pane(self, tree, placeholder: str, on_changed):
        """検索窓＋件数＋ツリーを縦に並べたタブ中身を作る。

        戻り値は (ペイン, 検索欄, 件数ラベル)。
        """
        from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit,
                                       QVBoxLayout, QWidget)
        pane = QWidget(self)
        # 検索窓の中身が左ドックの最小幅を押し広げないように
        pane.setMinimumWidth(0)
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        edit = QLineEdit(pane)
        edit.setMinimumWidth(0)
        edit.setPlaceholderText(placeholder)
        # 右端の×でクリアできる（textChanged 経由で絞り込み解除）
        edit.setClearButtonEnabled(True)
        edit.textChanged.connect(lambda _t: on_changed())
        # Esc でクリア／↓・Enter で一覧へ移る（inputops 側で判定）
        edit.installEventFilter(self)
        count = QLabel("", pane)
        row.addWidget(edit, 1)
        row.addWidget(count)
        layout.addLayout(row)
        layout.addWidget(tree, 1)
        return pane, edit, count

    # --- 板一覧の絞り込み ---
    def apply_board_search(self) -> None:
        tree = getattr(self, "board_tree", None)
        if tree is None:
            return
        edit = getattr(self, "board_search_edit", None)
        query = edit.text() if edit is not None else ""
        searching = bool(query.strip())
        # 検索を始めた時点のカテゴリ開閉を覚え、クリアで戻す
        # （検索中は一致カテゴリを展開して見せるため）
        if searching and getattr(self, "_board_search_saved", None) is None:
            self._board_search_saved = {
                tree.topLevelItem(i).text(0):
                    tree.topLevelItem(i).isExpanded()
                for i in range(tree.topLevelItemCount())}
        total = visible = 0
        first_visible = None
        for i in range(tree.topLevelItemCount()):
            cat = tree.topLevelItem(i)
            cat_match = simple_match(query, cat.text(0))
            cat_visible = 0
            for j in range(cat.childCount()):
                item = cat.child(j)
                total += 1
                data = item.data(0, 0x0100)
                if isinstance(data, Board):
                    hit = cat_match or board_matches(
                        query, data, cat.text(0))
                else:
                    hit = cat_match or simple_match(query, item.text(0))
                item.setHidden(not hit)
                if hit:
                    visible += 1
                    cat_visible += 1
                    # 検索中だけ現在項目の寄せ先にする（非検索時は
                    # 折りたたみカテゴリ配下の見えない板を指さない）
                    if searching and first_visible is None:
                        first_visible = item
            # 子の無いカテゴリは名前が当たれば残す
            cat.setHidden(cat_visible == 0
                          and not (cat.childCount() == 0 and cat_match))
            if searching and cat_visible:
                cat.setExpanded(True)
        if not searching:
            saved = getattr(self, "_board_search_saved", None)
            if saved is not None:
                for i in range(tree.topLevelItemCount()):
                    cat = tree.topLevelItem(i)
                    if cat.text(0) in saved:
                        cat.setExpanded(saved[cat.text(0)])
                self._board_search_saved = None
                # 開閉を戻した結果、現在項目が折りたたみ配下に
                # 入ったらカテゴリ自体へ寄せる（見えない板を
                # Enter で開いてしまわないように）
                current = tree.currentItem()
                parent = current.parent() if current is not None \
                    else None
                if parent is not None and not parent.isExpanded():
                    tree.clearSelection()
                    parent.setSelected(True)
                    tree.setCurrentItem(parent)
        self._fix_hidden_current(tree, first_visible)
        label = getattr(self, "board_search_count", None)
        if label is not None:
            label.setText(f"{visible}/{total}件" if searching
                          else f"{total}件")

    # --- お気に入りの絞り込み ---
    def apply_fav_search(self) -> None:
        tree = getattr(self, "fav_tree", None)
        if tree is None:
            return
        edit = getattr(self, "fav_search_edit", None)
        query = edit.text() if edit is not None else ""
        total = visible = 0
        first_visible = None
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            total += 1
            data = item.data(0, 0x0100)
            if isinstance(data, Favorite):
                hit = favorite_matches(query, data)
            else:
                hit = simple_match(query, item.text(0))
            item.setHidden(not hit)
            if hit:
                visible += 1
                if query.strip() and first_visible is None:
                    first_visible = item
        self._fix_hidden_current(tree, first_visible)
        label = getattr(self, "fav_search_count", None)
        if label is not None:
            label.setText(f"{visible}/{total}件" if query.strip()
                          else f"{total}件")

    @staticmethod
    def _item_effectively_hidden(item) -> bool:
        """絞り込みで隠れている、または折りたたみ配下か。"""
        node = item
        while node is not None:
            if node.isHidden():
                return True
            parent = node.parent()
            if parent is not None and not parent.isExpanded():
                return True
            node = parent
        return False

    @classmethod
    def _fix_hidden_current(cls, tree, first_visible) -> None:
        """現在項目が絞り込みで隠れたら見える項目へ寄せる。

        隠れた項目が現在項目のままだと Delete 等が画面に無い
        項目へ効いてしまう。選択も隠れた分は外す。寄せ先は
        現在項目にするだけで選択はしない（setCurrentItem は
        選択を変えない）。勝手に選択まで付けると、検索語を
        打っただけで先頭一致が削除対象になってしまう。
        """
        for item in tree.selectedItems():
            if cls._item_effectively_hidden(item):
                item.setSelected(False)
        current = tree.currentItem()
        if current is None:
            # 作り直し（板一覧更新・外部板・お気に入り追加/削除）
            # で現在項目が消えた場合も、検索中は先頭一致へ寄せる
            if first_visible is not None:
                tree.setCurrentItem(first_visible)
        elif cls._item_effectively_hidden(current):
            if first_visible is not None:
                tree.setCurrentItem(first_visible)
            else:
                # 一致ゼロ等。現在項目は隠れたまま残るが、選択は
                # 外し、Delete／Enter 側でも隠れた項目を対象に
                # しない（_selected_favorites／キー判定）
                tree.clearSelection()

    def _clear_left_search(self, which: str) -> None:
        edit = getattr(self, f"{which}_search_edit", None)
        if edit is not None and edit.text():
            edit.clear()  # textChanged で絞り込み解除まで走る

    # --- クリック（右クリック・複数選択では開かない） ---
    def _on_left_tree_clicked(self, item, _col: int) -> None:
        from PySide6.QtCore import Qt
        # itemClicked は右クリックや Shift/Ctrl 選択でも出る。
        # 右クリックはメニュー、Shift/Ctrl は複数選択（削除用）
        # なので、どちらでも板／スレを開かない
        buttons = QApplication.mouseButtons()
        mods = QApplication.keyboardModifiers()
        if buttons & Qt.MouseButton.RightButton:
            return
        if mods & (Qt.KeyboardModifier.ShiftModifier
                   | Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.MetaModifier):
            return
        if self._item_effectively_hidden(item):
            return
        self.on_board_chosen(item, 0)

    # --- お気に入り削除 ---
    def _selected_favorites(self) -> list[Favorite]:
        """削除対象は選択されている行だけ（重複行も件数分）。

        現在項目へのフォールバックはしない。Esc や Ctrl+クリック
        で選択を外した直後に Delete を押すと、外したはずの
        現在項目が削除対象に復活してしまうため。検索窓から
        ↓・Enter で移った行は inputops 側で選択も付ける。
        """
        tree = getattr(self, "fav_tree", None)
        if tree is None:
            return []
        favs: list[Favorite] = []
        for item in tree.selectedItems():
            if self._item_effectively_hidden(item):
                continue
            data = item.data(0, 0x0100)
            if isinstance(data, Favorite):
                favs.append(data)
        return favs

    def delete_selected_favorites(self) -> None:
        self._delete_favorites(self._selected_favorites())

    def _delete_favorites(self, favs: list[Favorite]) -> None:
        # 既に消えている分は除く（絞り込み・二重操作でずれても
        # 別の項目を消さないよう、実体で照合する）。同一項目が
        # 重複している場合は選択した行数分だけ対象にする
        targets = self.favorites.existing(favs)
        if not targets:
            self.statusBar().showMessage(
                "削除するお気に入りを選択してください")
            return
        names = "\n".join(f"・{f.name}" for f in targets[:5])
        if len(targets) > 5:
            names += f"\n…他{len(targets) - 5}件"
        answer = QMessageBox.question(
            self, "お気に入りから削除",
            f"お気に入り{len(targets)}件を削除しますか？\n{names}",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        # 削除後の現在位置（見えている項目の並び）へ寄せる材料
        tree = self.fav_tree
        visible_items = [tree.topLevelItem(i)
                         for i in range(tree.topLevelItemCount())
                         if not tree.topLevelItem(i).isHidden()]
        current = tree.currentItem()
        index = (visible_items.index(current)
                 if current in visible_items else 0)
        current_data = current.data(0, 0x0100) \
            if current is not None else None
        current_fav = current_data \
            if isinstance(current_data, Favorite) else None
        original = list(self.favorites.items)
        # 確認ダイアログ中に一覧が変わっていても、実在する分
        # だけ消す（件数表示も実際に消えた分に合わせる）
        removed = self.favorites.remove_many(targets)
        if not removed:
            self.refresh_favorites_tree()
            self.statusBar().showMessage(
                "削除するお気に入りが既にありません")
            return
        try:
            self.favorites.save(self.config_dir / "favorites.json")
        except OSError as e:
            # 保存できないのに消えたように見せると再起動で復活する
            self.favorites.items = original
            self.refresh_favorites_tree()
            self.statusBar().showMessage(
                f"お気に入りを削除できませんでした（保存失敗）: {e}")
            return
        # 削除した分の巡回状態も落とす（再登録で古い新着
        # マークが復活しないように）
        prune = getattr(self, "_fav_patrol_prune", None)
        if prune is not None:
            prune()
        self.refresh_favorites_tree()
        # 現在項目が残っている場合は refresh 側の復元に任せる
        # （位置で寄せると、現在項目より前を消したときに
        # 別の項目が現在項目＋選択になってしまう）。現在項目
        # 自体を消した場合だけ、同じ位置の次の項目へ寄せて
        # 選択も付ける（見た目と Delete 対象を一致させる）
        if current_fav is None \
                or current_fav not in self.favorites.items:
            remaining = [tree.topLevelItem(i)
                         for i in range(tree.topLevelItemCount())
                         if not tree.topLevelItem(i).isHidden()]
            if remaining:
                nxt = remaining[min(index, len(remaining) - 1)]
                tree.clearSelection()
                nxt.setSelected(True)
                tree.setCurrentItem(nxt)
        self.statusBar().showMessage(
            f"お気に入りから削除しました（{len(removed)}件）")

    def _open_favorite(self, fav: Favorite) -> None:
        """Favorite 実体から現在の行を探して開く。"""
        tree = self.fav_tree
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            if item.data(0, 0x0100) == fav \
                    and not self._item_effectively_hidden(item):
                self.on_board_chosen(item, 0)
                return
        self.statusBar().showMessage(
            "そのお気に入りは既にありません"
            "（検索で絞り込まれている場合はクリアしてください）")

    def _add_favorite_safely(self, add, label: str) -> bool:
        """お気に入り追加＋保存。失敗したら戻して理由を出す。

        追加経路（メニュー・右クリック・Aキー）で保存失敗を
        素通しすると、メモリ上だけ増えて一覧と食い違い、
        次の保存で突然現れたり再起動で消えたりする。
        """
        original = list(self.favorites.items)
        add()
        if self.favorites.items == original:
            self.statusBar().showMessage(
                f"既にお気に入りにあります: {label}")
            return False
        try:
            self.favorites.save(self.config_dir / "favorites.json")
        except OSError as e:
            self.favorites.items = original
            self.refresh_favorites_tree()
            self.statusBar().showMessage(
                f"お気に入りに追加できませんでした（保存失敗）: {e}")
            return False
        self.refresh_favorites_tree()
        message = f"お気に入りに追加: {label}"
        edit = getattr(self, "fav_search_edit", None)
        added = self.favorites.items[-1]
        if edit is not None and edit.text().strip() \
                and not favorite_matches(edit.text(), added):
            message += "（検索の絞り込み中は一覧に表示されません）"
        self.statusBar().showMessage(message)
        return True

    def _delete_favorite_logs(self) -> None:
        """選択中のお気に入りスレのログを削除（登録は残す）。"""
        self._gesture_context = {"source": "fav"}
        try:
            self.delete_log_action()
        finally:
            self._gesture_context = None

    def _fav_tree_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        tree = self.fav_tree
        item = tree.itemAt(pos)
        menu = QMenu(self)
        if item is None or self._item_effectively_hidden(item):
            act = menu.addAction("削除するお気に入りを選択してください")
            act.setEnabled(False)
        else:
            # 右クリックした項目が選択外ならそれだけを対象にする
            if not item.isSelected():
                tree.clearSelection()
                item.setSelected(True)
                tree.setCurrentItem(item)
            favs = self._selected_favorites()
            if len(favs) == 1:
                # メニュー表示中に一覧が作り直されると item は
                # 消えるので、Favorite 実体で開き直す
                fav = favs[0]
                menu.addAction(
                    "開く(&O)", lambda _checked=False, f=fav: self._open_favorite(f))
            label = ("お気に入りから削除(&D)" if len(favs) <= 1
                     else f"選択した{len(favs)}件をお気に入りから削除(&D)")
            act = menu.addAction(label, self.delete_selected_favorites)
            act.setEnabled(bool(favs))
            # スレお気に入りはログ削除もできる（お気に入り
            # 自体は残る。板お気に入りだけなら理由表示）
            thread_favs = [f for f in favs
                           if getattr(f, "kind", "") == "thread"
                           and f.board_url and f.dat_name]
            log_label = (
                "このログ削除(&L)" if len(thread_favs) <= 1
                else f"選択した{len(thread_favs)}件のログ削除(&L)")
            log_act = menu.addAction(
                log_label,
                lambda _checked=False:
                self._delete_favorite_logs())
            log_act.setEnabled(bool(thread_favs))
        # 巡回は選択・絞り込みによらず全お気に入りが対象
        menu.addSeparator()
        running = bool(getattr(self, "_fav_patrol_running", False))
        check_act = menu.addAction(
            "お気に入り巡回（更新チェック）(&C)",
            lambda _checked=False: self.check_favorites())
        check_act.setEnabled(not running)
        if running:
            menu.addAction(
                "巡回をキャンセル",
                lambda _checked=False:
                    self.cancel_favorites_check())
        menu.addAction(
            "新着のあるお気に入りを1件開く(&N)",
            lambda _checked=False: self.open_next_new_favorite())
        edit = getattr(self, "fav_search_edit", None)
        if edit is not None and edit.text():
            menu.addSeparator()
            menu.addAction("検索をクリア",
                           lambda: self._clear_left_search("fav"))
        self.customize_context_menu(menu, "context.favorite")
        menu.exec(tree.viewport().mapToGlobal(pos))
