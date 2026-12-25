"""BE欄の共通部品（書き込み画面・下書き／メモ欄）。

アカウント一覧の読み込み、ホイール切替コンボ、選択の記憶を
一か所に集める。画面ごとに読み込み順や記憶方法がずれると、
下書きで選んだアカウントと書き込み画面で書くアカウントが
食い違ってしまうため。
"""

from __future__ import annotations

try:
    from PySide6.QtWidgets import QComboBox
except ImportError:  # GUI無し環境でも純粋ロジックをテストできる
    QComboBox = object  # type: ignore[assignment,misc]


class BEWheelComboBox(QComboBox):
    """BEアカウント欄。カーソルを乗せてホイールで切り替える。

    下向きで次、上向きで前、端では反対側へ回る。
    ドロップダウンを開いている間は一覧のスクロールを優先し、
    Ctrl/Alt/Shift 付き・横ホイールでは切り替えない
    （文字サイズ変更等の修飾ホイールを奪わない）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._wheel_remainder = 0

    def wheelEvent(self, event) -> None:  # noqa: N802
        from PySide6.QtCore import Qt
        if self.view() is not None and self.view().isVisible():
            super().wheelEvent(event)
            return
        modifiers = event.modifiers()
        if modifiers & (Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.AltModifier
                        | Qt.KeyboardModifier.ShiftModifier
                        | Qt.KeyboardModifier.MetaModifier):
            event.ignore()
            return
        from .bewheel import (accumulate_steps, cycled_index,
                              wheel_units)
        units = wheel_units(event.angleDelta().y(),
                            event.pixelDelta().y())
        if not units:
            event.ignore()
            return
        # BE欄の上でのホイールは本文スクロールへ流さない
        event.accept()
        if self.count() <= 1:
            self._wheel_remainder = 0
            if self.count() == 1 and self.currentIndex() < 0:
                # 選んだアカウントが見つからず未選択のときは、
                # ホイールで唯一のアカウントへ戻れるようにする
                self.setCurrentIndex(0)
            return
        steps, self._wheel_remainder = accumulate_steps(
            units, self._wheel_remainder)
        if steps:
            self.setCurrentIndex(cycled_index(
                self.currentIndex(), self.count(), steps))


def load_be_accounts(window, settings) -> list:
    """BEアカウント一覧を読み込む（書き込み画面・下書き共通）。

    インポート済み／OS保護ストアのアカウントを先に置き、
    BEIDList.txt は手動配置・インポート元として読む。
    設定のBEメールは一覧に無ければ先頭へ入れる（従来動作）。
    """
    from .be import BEAccount, find_be_list, load_be_list
    accounts = []
    be_path = find_be_list(
        getattr(window, "config_dir", None) if window else None,
        log_dir=getattr(window, "log_dir", None) if window else None,
        app_dir=getattr(window, "app_dir", None)
        if window else None)
    for item in getattr(settings, "_session_be_accounts",
                        []) or []:
        if isinstance(item, dict) and item.get("mail"):
            accounts.append(BEAccount(
                item["mail"], item.get("password", "")))
    if be_path is not None:
        for account in load_be_list(be_path):
            if all(a.mail != account.mail
                   or a.password != account.password
                   for a in accounts):
                accounts.append(account)
    be_mail = getattr(settings, "be_mail", "")
    if be_mail and all(a.mail != be_mail for a in accounts):
        accounts.insert(0, BEAccount(
            be_mail, getattr(settings, "be_password", "")))
    return accounts


def be_selection_index(accounts, draft, settings) -> tuple[int, bool]:
    """最初に選ぶアカウント位置と「選んだ先が無い」かどうか。

    下書きで選んだアカウント（セッション中だけ保持する
    be_mail／be_occurrence）があればそれを最優先する。
    見つからない場合は別アカウントへ勝手に寄せず未選択
    （-1）にして、呼び出し側が理由を出せるようにする。
    下書き指定が無ければ前回選択（be_last_mail）へ戻る。
    """
    from .bewheel import initial_index
    mails = [a.mail for a in accounts]
    draft_mail = (getattr(draft, "be_mail", "") or "").strip() \
        if draft is not None else ""
    if draft_mail:
        if draft_mail not in mails:
            return -1, True
        return initial_index(
            mails, draft_mail,
            getattr(draft, "be_occurrence", 0)), False
    return initial_index(
        mails, getattr(settings, "be_last_mail", ""),
        getattr(settings, "be_last_occurrence", 0)), False


def remember_be_selection(window, accounts, index: int,
                          on_error=None) -> None:
    """選んだBEアカウントを覚える（メアドと同名行の順番だけ）。

    パスワードは覚えない。保存ポリシーがセッションのみなら
    config.json へは残らない（Settings.save 側で除外される）。
    """
    if window is None or not (0 <= index < len(accounts)):
        return
    from .bewheel import occurrence_of
    mail = accounts[index].mail
    occurrence = occurrence_of([a.mail for a in accounts], index)
    settings = window.settings
    if getattr(settings, "be_last_mail", "") == mail \
            and getattr(settings, "be_last_occurrence",
                        0) == occurrence:
        return
    settings.be_last_mail = mail
    settings.be_last_occurrence = occurrence
    try:
        settings.save(window.config_dir / "config.json")
    except Exception as exc:  # noqa: BLE001
        # 保存できなくても今回の切替自体は効く。無言で
        # 次回戻るのではなく理由を出す
        if on_error is not None:
            on_error(f"BEアカウントの記憶に失敗しました: {exc}")


def copy_be_selection_to_draft(draft, dialog) -> None:
    """書き込み画面のBE指定を下書きへ書き戻す。

    アカウントが選べなかった画面（アカウント無し・外部板）
    では、下書きに残っていた選択意図を消さない。
    """
    draft.be_on = dialog.be_check.isChecked()
    accounts = getattr(dialog, "be_accounts", []) or []
    index = dialog.be_combo.currentIndex()
    if 0 <= index < len(accounts):
        from .bewheel import occurrence_of
        draft.be_mail = accounts[index].mail
        draft.be_occurrence = occurrence_of(
            [a.mail for a in accounts], index)
    if getattr(dialog, "_be_touched", False):
        draft.be_affirmed = True
