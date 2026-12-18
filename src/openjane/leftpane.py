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
                    if first_visible is None:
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
                if first_visible is None:
                    first_visible = item
        self._fix_hidden_current(tree, first_visible)
        label = getattr(self, "fav_search_count", None)
        if label is not None:
            label.setText(f"{visible}/{total}件" if query.strip()
                          else f"{total}件")

    @staticmethod
    def _fix_hidden_current(tree, first_visible) -> None:
        """現在項目が絞り込みで隠れたら見える項目へ寄せる。

        隠れた項目が現在項目のままだと Delete 等が画面に無い
        項目へ効いてしまう。選択も隠れた分は外す。
        """
        for item in tree.selectedItems():
            if item.isHidden():
                item.setSelected(False)
        current = tree.currentItem()
        if current is not None and current.isHidden():
            if first_visible is not None:
                tree.setCurrentItem(first_visible)
            else:
                # 一致ゼロ。現在項目は隠れたまま残るが、選択は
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
        self.on_board_chosen(item, 0)

    # --- お気に入り削除 ---
    def _selected_favorites(self) -> list[Favorite]:
        tree = getattr(self, "fav_tree", None)
        if tree is None:
            return []
        items = [it for it in tree.selectedItems() if not it.isHidden()]
        if not items:
            current = tree.currentItem()
            if current is not None and not current.isHidden():
                items = [current]
        favs: list[Favorite] = []
        for item in items:
            data = item.data(0, 0x0100)
            if isinstance(data, Favorite) and data not in favs:
                favs.append(data)
        return favs

    def delete_selected_favorites(self) -> None:
        self._delete_favorites(self._selected_favorites())

    def _delete_favorites(self, favs: list[Favorite]) -> None:
        # 既に消えている分は除く（絞り込み・二重操作でずれても
        # 別の項目を消さないよう、実体で照合する）
        targets = [f for f in favs if f in self.favorites.items]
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
        original = list(self.favorites.items)
        for fav in targets:
            self.favorites.remove(fav)
        try:
            self.favorites.save(self.log_dir / "favorites.json")
        except OSError as e:
            # 保存できないのに消えたように見せると再起動で復活する
            self.favorites.items = original
            self.refresh_favorites_tree()
            self.statusBar().showMessage(
                f"お気に入りを削除できませんでした（保存失敗）: {e}")
            return
        self.refresh_favorites_tree()
        remaining = [tree.topLevelItem(i)
                     for i in range(tree.topLevelItemCount())
                     if not tree.topLevelItem(i).isHidden()]
        if remaining:
            tree.setCurrentItem(
                remaining[min(index, len(remaining) - 1)])
        self.statusBar().showMessage(
            f"お気に入りから削除しました（{len(targets)}件）")

    def _fav_tree_menu(self, pos) -> None:
        from PySide6.QtWidgets import QMenu
        tree = self.fav_tree
        item = tree.itemAt(pos)
        menu = QMenu(self)
        if item is None or item.isHidden():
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
                menu.addAction(
                    "開く(&O)",
                    lambda: self.on_board_chosen(item, 0))
            label = ("お気に入りから削除(&D)" if len(favs) <= 1
                     else f"選択した{len(favs)}件をお気に入りから削除(&D)")
            act = menu.addAction(label, self.delete_selected_favorites)
            act.setEnabled(bool(favs))
        edit = getattr(self, "fav_search_edit", None)
        if edit is not None and edit.text():
            menu.addSeparator()
            menu.addAction("検索をクリア",
                           lambda: self._clear_left_search("fav"))
        menu.exec(tree.viewport().mapToGlobal(pos))
