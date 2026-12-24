"""設定バックアップの GUI 配線（MainWindow ミックスイン）。

- ツール→設定バックアップ: 今すぐ／復元／フォルダを開く
- 設定変更の自動検知: 設定系ファイルの指紋を定期チェックし、
  変更が落ち着いたら auto 世代を取る（間引き・上限あり）
- 日次・週次・月次: 起動時と日付が変わったときに判定
- 復元後はメモリ上の旧設定で上書きしないよう、終了時保存を
  止めて再起動を案内する

バックアップ本体は backup.py（表示なし）。失敗は理由を
ステータスバー／ダイアログに出し、本体は落とさない。
"""

from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                               QListWidget, QListWidgetItem,
                               QMessageBox, QVBoxLayout)

from .backup import (BackupError, backup_dir, create_backup,
                     ensure_periodic_backups,
                     legacy_plaintext_backups, list_backups,
                     period_key, prune_backups, restore_backup,
                     sanitize_keep, trigger_fingerprint)
from .dialogutil import make_dialog_resizable

# 変更検知の間隔と、変更が落ち着いたとみなす静止時間
_TICK_MS = 3000
_QUIET_SECONDS = 5.0


def _keep_map(settings) -> dict:
    return {
        "manual": sanitize_keep(
            getattr(settings, "backup_keep_manual", 20), "manual"),
        "auto": sanitize_keep(
            getattr(settings, "backup_keep_auto", 20), "auto"),
        "daily": sanitize_keep(
            getattr(settings, "backup_keep_daily", 7), "daily"),
        "weekly": sanitize_keep(
            getattr(settings, "backup_keep_weekly", 4), "weekly"),
        "monthly": sanitize_keep(
            getattr(settings, "backup_keep_monthly", 6), "monthly"),
        "pre-restore": sanitize_keep(None, "pre-restore"),
    }


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


class BackupRestoreDialog(QDialog):
    """世代一覧から選んで復元するダイアログ。"""

    def __init__(self, parent, config_dir):
        super().__init__(parent)
        self.setWindowTitle("設定バックアップから復元")
        self._config_dir = config_dir
        self.selected = None
        layout = QVBoxLayout(self)
        legacy = legacy_plaintext_backups(config_dir)
        warning = (
            f"\n※平文の認証情報を含む可能性がある旧世代が"
            f"{len(legacy)}件あります。不要ならフォルダを開いて"
            "削除し、認証情報除外で作り直してください。"
            if legacy else "")
        layout.addWidget(QLabel(
            "復元する世代を選んでください。復元前に現在の設定を"
            "「復元前の退避」として自動で残します。復元後は"
            "再起動が必要です。\n"
            "既定の世代は認証情報を除外しています。保存先は "
            "config/backups/（ポータブル範囲内）です。" + warning,
            self))
        self.list_widget = QListWidget(self)
        layout.addWidget(self.list_widget)
        self._reload()
        buttons = QDialogButtonBox(self)
        self.restore_button = buttons.addButton(
            "この世代へ復元", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list_widget.itemDoubleClicked.connect(
            lambda _item: self._accept_selected())
        self.list_widget.currentItemChanged.connect(
            lambda *_args: self._sync_button())
        self._sync_button()
        make_dialog_resizable(self, minimum=(560, 360))

    def _reload(self) -> None:
        self.list_widget.clear()
        infos = list_backups(self._config_dir)
        if not infos:
            item = QListWidgetItem(
                "バックアップはまだありません"
                "（ツール→設定バックアップ→今すぐバックアップ）")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list_widget.addItem(item)
            return
        for info in infos:
            when = info.created_at.strftime("%Y-%m-%d %H:%M:%S") \
                if info.created_at else "日時不明"
            text = f"{when}  [{info.label}]  {_format_size(info.size)}"
            if info.file_count is not None:
                text += f"  {info.file_count}ファイル"
            mode_labels = {
                "excluded": "認証情報: 除外",
                "encrypted": "認証情報: 暗号化済み",
                "plain": "認証情報: 平文（非推奨）",
                "legacy-plain": "認証情報: 旧形式（平文の可能性）",
            }
            if info.credential_mode in mode_labels:
                text += f"  {mode_labels[info.credential_mode]}"
            if info.broken_reason:
                text += f"  ※壊れています: {info.broken_reason}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, info)
            if info.broken_reason:
                item.setFlags(item.flags()
                              & ~Qt.ItemFlag.ItemIsEnabled)
            self.list_widget.addItem(item)
        # 最初の有効な世代を選択しておく
        for row in range(self.list_widget.count()):
            item = self.list_widget.item(row)
            if item.flags() & Qt.ItemFlag.ItemIsEnabled:
                self.list_widget.setCurrentRow(row)
                break

    def _sync_button(self) -> None:
        item = self.list_widget.currentItem()
        info = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.restore_button.setEnabled(
            bool(info) and not info.broken_reason)

    def _accept_selected(self) -> None:
        item = self.list_widget.currentItem()
        info = item.data(Qt.ItemDataRole.UserRole) if item else None
        if info is None or info.broken_reason:
            return
        self.selected = info
        self.accept()


class BackupOpsMixin:
    # --- 初期化・定期判定 ---
    def _init_config_backup(self) -> None:
        self._backup_restored_pending = False
        self._backup_baseline = trigger_fingerprint(self.config_dir)
        self._backup_seen = self._backup_baseline
        self._backup_changed_at = 0.0
        self._backup_last_auto_at = 0.0
        self._backup_last_attempt_at = 0.0
        self._backup_periods_seen = self._current_periods()
        self._backup_timer = QTimer(self)
        self._backup_timer.timeout.connect(self._backup_tick)
        self._backup_timer.start(_TICK_MS)
        # 起動時に日次・週次・月次の不足分を作る
        self._check_periodic_backups()
        legacy = legacy_plaintext_backups(self.config_dir)
        if legacy:
            self.statusBar().showMessage(
                f"平文の認証情報を含む可能性がある旧バックアップが"
                f"{len(legacy)}件あります（ツール→設定バックアップ"
                "→フォルダを開く、で整理できます）")
        status = getattr(self.settings, "_credential_status", "")
        if status.startswith("decrypt_failed"):
            self.statusBar().showMessage(
                "認証情報を復号できなかったため未設定です"
                "（再入力してください）。他の設定は読み込めています")
        elif getattr(self.settings,
                     "_legacy_plaintext_credentials", False) \
                and getattr(self.settings, "credential_storage",
                            "session") != "plain":
            self.statusBar().showMessage(
                "旧形式の平文認証情報を読み込みました。次回保存で"
                "保存ポリシーに従って取り除かれます")

    def _current_periods(self) -> tuple:
        now = datetime.now()
        return tuple(period_key(kind, now)
                     for kind in ("daily", "weekly", "monthly"))

    def _backup_auto_enabled(self) -> bool:
        return getattr(self.settings, "backup_auto_enabled", True) \
            is not False

    def _backup_periodic_enabled(self) -> bool:
        return getattr(self.settings,
                       "backup_periodic_enabled", True) is not False

    def _check_periodic_backups(self) -> None:
        if getattr(self, "_backup_restored_pending", False):
            return
        if not self._backup_periodic_enabled():
            return
        try:
            created = ensure_periodic_backups(
                self.config_dir, keep=_keep_map(self.settings),
                credential_policy=getattr(
                    self.settings, "backup_credential_policy",
                    "exclude"))
        except BackupError as e:
            self.statusBar().showMessage(
                f"期間バックアップを作れませんでした: {e}")
            return
        if created:
            labels = "・".join(info.label for info in created)
            self.statusBar().showMessage(
                f"設定の期間バックアップを作成しました（{labels}）")

    def _backup_tick(self) -> None:
        if getattr(self, "_backup_restored_pending", False):
            return
        # 日付・週・月が変わったら期間世代を判定する
        periods = self._current_periods()
        if periods != getattr(self, "_backup_periods_seen", periods):
            self._backup_periods_seen = periods
            self._check_periodic_backups()
        if not self._backup_auto_enabled():
            # オフの間の変更は基準へ取り込み、オンに戻した
            # 瞬間に古い変更で発火しない
            self._backup_baseline = trigger_fingerprint(
                self.config_dir)
            self._backup_seen = self._backup_baseline
            return
        current = trigger_fingerprint(self.config_dir)
        now = time.monotonic()
        if current != self._backup_seen:
            self._backup_seen = current
            self._backup_changed_at = now
            return
        if current == self._backup_baseline:
            return
        if now - self._backup_changed_at < _QUIET_SECONDS:
            return
        raw_interval = getattr(
            self.settings, "backup_auto_interval_minutes", 1)
        interval = raw_interval if isinstance(raw_interval, int) \
            and not isinstance(raw_interval, bool) \
            and 0 <= raw_interval <= 1440 else 1
        last = max(self._backup_last_auto_at,
                   self._backup_last_attempt_at)
        # 失敗時の再試行は間引き0分でも最低60秒空ける
        # （3秒ごとに全config読み＋zip書きを繰り返さない）
        wait = interval * 60
        if self._backup_last_attempt_at > \
                self._backup_last_auto_at:
            wait = max(wait, 60)
        if last and now - last < wait:
            return
        self._run_auto_backup(current)

    def _run_auto_backup(self, fingerprint=None) -> bool:
        self._backup_last_attempt_at = time.monotonic()
        try:
            create_backup(
                self.config_dir, "auto",
                credential_policy=getattr(
                    self.settings, "backup_credential_policy",
                    "exclude"))
            prune_backups(self.config_dir,
                          _keep_map(self.settings))
        except BackupError as e:
            self.statusBar().showMessage(
                f"設定の自動バックアップに失敗しました: {e}")
            return False
        self._backup_last_auto_at = time.monotonic()
        self._backup_baseline = fingerprint \
            if fingerprint is not None else trigger_fingerprint(
                self.config_dir)
        self._backup_seen = self._backup_baseline
        self.statusBar().showMessage("設定を自動バックアップしました")
        return True

    def flush_pending_auto_backup(self) -> None:
        """終了時: 静止待ちの変更があれば最後に1世代取る。"""
        if getattr(self, "_backup_restored_pending", False):
            return
        if not self._backup_auto_enabled():
            return
        current = trigger_fingerprint(self.config_dir)
        if current != getattr(self, "_backup_baseline", current):
            self._run_auto_backup(current)

    def note_backup_settings_changed(self) -> None:
        """設定画面でバックアップ設定を変えた直後の反映。"""
        self._backup_periods_seen = self._current_periods()
        self._check_periodic_backups()

    # --- メニュー操作 ---
    def config_backup_now_action(self) -> None:
        if getattr(self, "_backup_restored_pending", False):
            self.statusBar().showMessage(
                "復元済みです。再起動してからバックアップして"
                "ください")
            return
        policy = getattr(self.settings,
                         "backup_credential_policy", "exclude")
        allow_plain = False
        if policy == "plain":
            confirm = QMessageBox(self)
            confirm.setWindowTitle("設定バックアップ")
            confirm.setText(
                "平文の認証情報（パスワード・メール・Cookie等）を"
                "含むバックアップを作成しますか？（非推奨）\n"
                "このzipを渡したり同期したりすると漏洩します。")
            confirm.setStandardButtons(
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No)
            confirm.setDefaultButton(QMessageBox.StandardButton.No)
            if confirm.exec() != QMessageBox.StandardButton.Yes:
                return
            allow_plain = True
        try:
            info = create_backup(
                self.config_dir, "manual",
                credential_policy=policy, allow_plain=allow_plain)
            prune_backups(self.config_dir,
                          _keep_map(self.settings))
        except BackupError as e:
            QMessageBox.warning(
                self, "設定バックアップ",
                f"バックアップできませんでした: {e}")
            return
        # 手動で取った分は自動の基準にもする（二重に取らない）
        self._backup_baseline = trigger_fingerprint(self.config_dir)
        self._backup_seen = self._backup_baseline
        self.statusBar().showMessage(
            f"設定をバックアップしました: {info.path.name}"
            f"（{info.file_count}ファイル、"
            f"{_format_size(info.size)}）")

    def config_backup_restore_action(self) -> None:
        if getattr(self, "_backup_restored_pending", False):
            self.statusBar().showMessage(
                "復元済みです。再起動してから操作してください")
            return
        dialog = BackupRestoreDialog(self, self.config_dir)
        if dialog.exec() != QDialog.DialogCode.Accepted \
                or dialog.selected is None:
            return
        info = dialog.selected
        when = info.created_at.strftime("%Y-%m-%d %H:%M:%S") \
            if info.created_at else "日時不明"
        confirm = QMessageBox(self)
        confirm.setWindowTitle("設定バックアップから復元")
        confirm.setText(
            f"{when} [{info.label}] の世代へ復元しますか？\n"
            "現在の設定は「復元前の退避」として残ります。"
            "復元後は再起動が必要です（再起動するまで設定変更は"
            "保存されません）。")
        confirm.setStandardButtons(
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No)
        confirm.setDefaultButton(QMessageBox.StandardButton.No)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        # 復元中に自動バックアップが割り込まないよう止める
        timer = getattr(self, "_backup_timer", None)
        if timer is not None:
            timer.stop()
        try:
            result = restore_backup(
                self.config_dir, info.path,
                keep=_keep_map(self.settings),
                credential_policy=getattr(
                    self.settings, "backup_credential_policy",
                    "exclude"))
        except BackupError as e:
            if timer is not None:
                timer.start(_TICK_MS)
            QMessageBox.warning(
                self, "設定バックアップから復元",
                f"復元できませんでした: {e}")
            return
        # メモリ上の旧設定を終了時に書き戻さない
        self._backup_restored_pending = True
        # 設定保存の全経路（設定画面・ビューア位置・列幅等の
        # デバウンス）を止める。終了時・セッションだけの
        # ガードでは「後で再起動」後の操作で復元が上書きされた
        self.settings._save_frozen = True
        self._backup_baseline = trigger_fingerprint(self.config_dir)
        self._backup_seen = self._backup_baseline
        done = QMessageBox(self)
        done.setWindowTitle("設定バックアップから復元")
        done.setText(
            f"{when} [{info.label}] の世代へ復元しました"
            f"（退避: {result.pre_restore.path.name}）。\n"
            + (result.credential_message + "\n"
               if result.credential_message else "")
            +
            "反映には再起動が必要です。今すぐ終了しますか？\n"
            "（後で再起動する場合も、操作を続けると一部が"
            "旧状態で上書きされ得るので速やかに再起動して"
            "ください）")
        exit_button = done.addButton(
            "今すぐ終了する", QMessageBox.ButtonRole.AcceptRole)
        done.addButton("後で再起動する",
                       QMessageBox.ButtonRole.RejectRole)
        done.exec()
        if done.clickedButton() is exit_button:
            self.close()
        else:
            self.statusBar().showMessage(
                "復元済みです。再起動するまで設定変更は保存"
                "されません")

    def open_backup_folder_action(self) -> None:
        folder = backup_dir(self.config_dir)
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.statusBar().showMessage(
                f"バックアップフォルダを開けませんでした: {e}")
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if not QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(folder))):
            self.statusBar().showMessage(
                f"バックアップフォルダ: {folder}")
