"""ログ削除の確認ダイアログ表示／非表示設定。

単体（複数選択含む）ログ削除と datログ一括削除で設定を
分ける。一方を非表示にしても他方は従来通り確認する。
一括削除はダイアログで選んだ選択肢も覚え、非表示時は
最後に選んだ内容でそのまま実行する。
"""

from __future__ import annotations

LOG_DELETE_CONFIRM_FIELD = "log_delete_confirm"
LOG_DELETE_IMAGE_CACHE_FIELD = "log_delete_include_image_cache"
LOG_DELETE_IMAGE_CACHE_LABEL = (
    "そのスレの画像・サムネイルキャッシュも削除する")
LOG_CLEAN_CONFIRM_FIELD = "log_clean_confirm"

# 一括削除ダイアログの選択肢 -> Settings のフィールドと既定値
LOG_CLEAN_OPTION_FIELDS = {
    "include_cache": ("log_clean_include_cache", True),
    "clear_external": ("log_clean_clear_external", True),
    "clear_favorites": ("log_clean_clear_favorites", False),
    "close_tabs": ("log_clean_close_tabs", True),
}

DONT_SHOW_AGAIN_LABEL = (
    "次回から表示しない"
    "（設定→データと接続→ログ削除で再び表示できます）")


# QMessageBox.StandardButton.Yes の値（Qt公式の固定値）。
# clickedButton() と button(Yes) の Python ラッパー同一性
# （is）に頼ると、実機で「削除する」を押しても別オブジェクト
# 扱いになって常にキャンセル側へ落ちる経路があり得るため、
# exec() の戻り値と standardButton() の値で判定する
MESSAGE_BOX_YES = 0x4000


def message_box_yes(result, clicked_standard=None) -> bool:
    """確認ダイアログで「削除する」(Yes) が選ばれたか。

    result は box.exec() の戻り値（StandardButton でも int
    でもよい）、clicked_standard は
    box.standardButton(box.clickedButton()) の値。
    どちらかが Yes なら実行側に倒す（Esc・×・「やめる」は
    どちらも No/NoButton になる）。
    """
    for value in (result, clicked_standard):
        try:
            if int(value) == MESSAGE_BOX_YES:
                return True
        except (TypeError, ValueError):
            continue
    return False


def thread_identity(board_url, dat_name) -> tuple[str, str]:
    """同一スレ判定キー（板URL表記ゆれ・.dat有無を吸収）。

    一覧のスレと開いているタブで http/https・末尾スラッシュ・
    dat_name の ".dat" 有無が食い違うと、ログだけ消えて
    タブが残る（逆も）ため、削除とタブクローズはこのキーで
    照合する。
    """
    from .postguard import normalize_board_url
    key = (dat_name or "").strip()
    if key.lower().endswith(".dat"):
        key = key[:-4]
    return (normalize_board_url(board_url), key)


def thread_key_in(keys, board_url, dat_name) -> bool:
    """削除済み印・位置記録停止の集合に同じスレがあるか。

    集合へ入れた側と照合する側で板URL表記（http/https・
    末尾スラッシュ・ホスト大小）や ".dat" 有無が食い違うと、
    完全一致では印が効かず、オートリロード・取得完了・
    セッション保存・閉じる直前の位置記録で消したはずの
    ログ／既読／位置が復活する。正規化キー同士で比べ、
    旧経路が入れた生キーも正規化して拾う。
    """
    if not keys:
        return False
    target = thread_identity(board_url, dat_name)
    if target in keys or (board_url, dat_name) in keys:
        return True
    return any(
        isinstance(key, tuple) and len(key) == 2
        and thread_identity(key[0], key[1]) == target
        for key in keys)


def add_thread_key(keys, board_url, dat_name) -> None:
    """印の集合へ正規化キーと生キーの両方を入れる。"""
    keys.add(thread_identity(board_url, dat_name))
    keys.add((board_url, dat_name))


def discard_thread_key(keys, board_url, dat_name) -> None:
    """印の集合から同じスレの分を表記ゆれ含め全部外す。

    手動で開き直したときに生キーだけ外れて正規化キーが
    残ると、以後オートリロード等がずっと止まってしまう。
    """
    if not keys:
        return
    target = thread_identity(board_url, dat_name)
    for key in list(keys):
        if key == (board_url, dat_name) or (
                isinstance(key, tuple) and len(key) == 2
                and thread_identity(key[0], key[1]) == target):
            keys.discard(key)


def confirm_enabled(settings, field: str) -> bool:
    """明示的に False のときだけ非表示（壊れた値は表示へ）。"""
    return getattr(settings, field, True) is not False


def log_delete_image_cache_enabled(settings) -> bool:
    """ログ削除で画像キャッシュも消すか（明示 True のみ）。"""
    return getattr(
        settings, LOG_DELETE_IMAGE_CACHE_FIELD, False) is True


def multi_delete_summary(deleted: int, total: int,
                         stats: dict | None = None,
                         confirm_note: str = "") -> str:
    """複数選択ログ削除の最終表示。

    個別削除のステータス表示は最後の1件で上書きされるため、
    ロック中タブの残し・idx/履歴/既読保存の部分失敗を
    集計して最終表示に残す（非表示設定でも隠さない）。
    """
    stats = stats or {}
    notes = []
    if deleted < total:
        notes.append(f"{total - deleted}件は削除できませんでした")
    if stats.get("partial"):
        notes.append(
            f"{stats['partial']}件は一部保存できませんでした")
    if stats.get("closed_tabs"):
        notes.append(f"タブ{stats['closed_tabs']}件を閉じました")
    if stats.get("locked_tabs"):
        notes.append(
            f"ロック中タブ{stats['locked_tabs']}件は残しました")
    if stats.get("failed_tabs"):
        notes.append(
            f"タブ{stats['failed_tabs']}件は閉じられませんでした")
    if stats.get("image_cache_deleted"):
        notes.append(
            "画像キャッシュ"
            f"{stats['image_cache_deleted']}件も削除")
    note = "／".join(notes)
    return (f"{deleted}件のログを削除しました"
            + (f"（{note}）" if note else "")
            + confirm_note)


def log_clean_options(settings) -> dict:
    """一括削除の選択肢（覚えた値、壊れた値は既定）。"""
    options = {}
    for key, (field, default) in LOG_CLEAN_OPTION_FIELDS.items():
        value = getattr(settings, field, default)
        options[key] = value if isinstance(value, bool) else default
    return options


class LogDeleteConfirmMixin:
    def _save_confirm_setting(self, updates: dict) -> str:
        """設定を保存する。失敗したら元へ戻して注記を返す。

        保存できないのにメモリだけ非表示にすると、再起動で
        ダイアログが戻る理由が分からなくなるため、表示側へ
        戻して結果表示に理由を添える（削除自体は続行する）。
        """
        settings = getattr(self, "settings", None)
        if settings is None:
            return "（表示設定を保存できませんでした: 設定がありません）"
        previous = {field: getattr(settings, field, None)
                    for field in updates}
        for field, value in updates.items():
            setattr(settings, field, value)
        try:
            settings.save(self.config_dir / "config.json")
        except (OSError, AttributeError) as e:
            for field, value in previous.items():
                setattr(settings, field, value)
            return f"（表示設定を保存できませんでした: {e}）"
        return ""

    def _confirm_log_delete(
            self, text: str) -> tuple[bool, str, bool]:
        """単体／複数選択ログ削除の確認。

        (実行するか, 注記, 画像キャッシュも消すか)。
        非表示設定なら確認なしで True（画像キャッシュは
        設定の値）。表示時は既定「いいえ」で、「次回から
        表示しない」と画像キャッシュのチェックは、削除した
        場合だけ設定へ保存して次回へ覚える（やめた場合は
        保存しない）。
        """
        settings = getattr(self, "settings", None)
        include_cache = log_delete_image_cache_enabled(settings)
        if not confirm_enabled(settings, LOG_DELETE_CONFIRM_FIELD):
            return True, "", include_cache
        from PySide6.QtWidgets import QCheckBox, QMessageBox
        hide = getattr(self, "_hide_ng_popup", None)
        if hide is not None:
            hide()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("ログを削除")
        box.setText(text)
        box.setStandardButtons(
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No)
        yes_button = box.button(QMessageBox.StandardButton.Yes)
        no_button = box.button(QMessageBox.StandardButton.No)
        yes_button.setText("削除する")
        no_button.setText("やめる")
        box.setDefaultButton(no_button)
        box.setEscapeButton(no_button)
        dont_show = QCheckBox(DONT_SHOW_AGAIN_LABEL, box)
        # setCheckBox は QMessageBox の実在メソッド（スタブ確認済み）
        box.setCheckBox(dont_show)
        # 画像キャッシュ同時削除（既定は設定値＝初期オフ）。
        # QMessageBox のチェックは1つだけなので、本文下へ
        # 自前のチェックを足す
        from PySide6.QtWidgets import QVBoxLayout, QWidget
        cache_check = QCheckBox(
            LOG_DELETE_IMAGE_CACHE_LABEL, box)
        cache_check.setChecked(include_cache)
        holder = QWidget(box)
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        holder_layout.addWidget(cache_check)
        layout = box.layout()
        if layout is not None:
            layout.addWidget(
                holder, layout.rowCount(), 1, 1,
                max(1, layout.columnCount() - 1))
        result = box.exec()
        clicked = box.clickedButton()
        clicked_standard = (
            box.standardButton(clicked) if clicked is not None
            else None)
        if not message_box_yes(result, clicked_standard):
            return False, "", include_cache
        include_cache = cache_check.isChecked()
        updates = {}
        if dont_show.isChecked():
            updates[LOG_DELETE_CONFIRM_FIELD] = False
        if include_cache != log_delete_image_cache_enabled(
                settings):
            updates[LOG_DELETE_IMAGE_CACHE_FIELD] = include_cache
        note = self._save_confirm_setting(updates) \
            if updates else ""
        return True, note, include_cache

    def _remember_log_clean_choices(
            self, options: dict, dont_show_again: bool) -> str:
        """一括削除の選択肢（と非表示指定）を保存して注記を返す。"""
        updates = {
            LOG_CLEAN_OPTION_FIELDS[key][0]: bool(options[key])
            for key in LOG_CLEAN_OPTION_FIELDS if key in options}
        if dont_show_again:
            updates[LOG_CLEAN_CONFIRM_FIELD] = False
        return self._save_confirm_setting(updates)
