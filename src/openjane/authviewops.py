"""ちょっと見ビューワー（外部板認証）の起動（MainWindowミックスイン）。"""

from __future__ import annotations

from .authview import needs_auth_viewer, validate_external_url


def initialize_webview() -> None:
    """QtWebView初期化（QApplication作成前に呼ぶ）。

    WindowsではWebView2。使えない環境でも起動は止めず、
    窓を開いたときに理由を表示する。
    """
    try:
        import os
        import sys
        if sys.platform.startswith("win"):
            # WindowsのQtWebViewはWebEngine／WebView2の両対応で、
            # 既定でWebEngine側プラグインを選ぶと、同梱して
            # いないQtWebEngineを探してネイティブ側で落ちる
            # ことがある（推定）。WebView2を明示する
            os.environ.setdefault("QT_WEBVIEW_PLUGIN", "webview2")
        from PySide6.QtWebView import QtWebView
        QtWebView.initialize()
    except Exception:  # noqa: BLE001
        pass


class AuthViewerOpsMixin:
    def maybe_show_auth_viewer_for_error(self, board, message,
                                         parent=None) -> bool:
        """認証要求エラーならちょっと見ビューワーを自動で開く。"""
        url = getattr(board, "url", "") or ""
        from .pastlog import real_board_url
        if not needs_auth_viewer(real_board_url(url), message):
            # 前回の起動失敗理由が今回の結果文面へ混ざらない
            self._auth_viewer_last_error = ""
            return False
        return self.show_auth_viewer_action(
            board=board, parent=parent)

    def _auth_viewer_status(self, message: str) -> None:
        try:
            self.statusBar().showMessage(message)
        except Exception:  # noqa: BLE001
            # 理由表示自体で落ちて呼び出し側を巻き込まない
            pass

    def _auth_viewer_failure_dialog(self, message: str) -> None:
        """手動起動の失敗理由をコピー可能な形で出す。

        ステータスバーだけだと見落とす・コピーできないため、
        ツール／右クリック／キーから開いたときはダイアログで
        理由を出し、「結果をコピー」でそのまま伝えられる。
        表示自体の失敗で呼び出し側を巻き込まない。
        """
        try:
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import (
                QApplication, QMessageBox)
            box = QMessageBox(self)
            box.setWindowTitle(
                "外部板認証（ちょっと見ビューワー）")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(message)
            box.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard)
            copy_btn = box.addButton(
                "結果をコピー",
                QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.exec()
            if box.clickedButton() is copy_btn:
                QApplication.clipboard().setText(message)
        except Exception:  # noqa: BLE001
            pass

    def _discard_auth_viewer(self, dialog) -> None:
        """既存窓を閉じて参照を捨てる。失敗しても先へ進める。"""
        if getattr(self, "_auth_viewer_dialog", None) is dialog:
            self._auth_viewer_dialog = None
        if dialog is None:
            return
        try:
            dialog.close()
        except Exception:  # noqa: BLE001
            # 閉じ損ねた窓が残っても、新しい窓を開く方を優先
            # （古い窓のCookie消去は表示中の窓がある間見送る）
            pass

    def show_auth_viewer_action(self, board=None,
                                parent=None,
                                notify_failure=False) -> bool:
        """外部板認証用のちょっと見ビューワーを開く。

        対象は引数の板、無ければ現在の板、それも外部板で
        なければ登録済み外部板の先頭。どれも無ければURLを
        聞く。5ch/bbspinkは対象外で理由を出す。失敗しても
        例外は投げ返さず、理由を _auth_viewer_last_error と
        ステータスバーへ出して False を返す（書き込み完了
        処理を巻き込んで下書きを送信中のまま固まらせない）。
        """
        self._auth_viewer_last_error = ""
        target_url = ""
        created = None
        try:
            candidates = []
            if board is not None:
                candidates.append(getattr(board, "url", ""))
            current = getattr(self, "current_board", None)
            if current is not None:
                candidates.append(getattr(current, "url", ""))
            external = getattr(self, "external_boards", None)
            for item in getattr(external, "boards", []) or []:
                candidates.append(getattr(item, "url", ""))
            for candidate in candidates:
                # 過去ログタブ等でも実板URLで判定する
                from .pastlog import real_board_url
                target_url = validate_external_url(
                    real_board_url(candidate or ""))
                if target_url:
                    break
            if not target_url:
                from PySide6.QtWidgets import QInputDialog
                text, ok = QInputDialog.getText(
                    self, "外部板認証（ちょっと見ビューワー）",
                    "認証したい外部板のURL（5ch・bbspink以外）:")
                if not ok:
                    return False
                target_url = validate_external_url(text)
                if not target_url:
                    message = (
                        "外部板（5ch・bbspink以外）のhttp/https "
                        "URLを入れてください")
                    self._auth_viewer_last_error = message
                    self._auth_viewer_status(message)
                    if notify_failure:
                        self._auth_viewer_failure_dialog(message)
                    return False
            # 親は常にメインウィンドウにする。書き込み画面
            # （非モーダル）の子だと、その画面を閉じたときに
            # 認証窓ごと破棄され（closeEvent の取り込み・
            # Cookie消去を通らない）、別宛先画面の認証エラー
            # でも認証中の窓が捨てられてしまう
            parent = self
            dialog = getattr(self, "_auth_viewer_dialog", None)
            try:
                if dialog is not None:
                    dialog.isVisible()
                    if getattr(dialog, "board_url", "") \
                            != target_url:
                        self._discard_auth_viewer(dialog)
                        dialog = None
            except RuntimeError:
                # 親（書き込み画面）と一緒に破棄済み
                dialog = self._auth_viewer_dialog = None
            if dialog is not None:
                try:
                    dialog.show()
                except Exception:  # noqa: BLE001
                    # 既存窓が壊れていたら捨てて作り直す
                    self._discard_auth_viewer(dialog)
                    dialog = None
            if dialog is None:
                from .authviewdialog import AuthViewerDialog
                dialog = AuthViewerDialog(
                    parent if parent is not None else self,
                    board_url=target_url, poster=self.poster,
                    open_external=self.open_external,
                    status_message=lambda m:
                    self._auth_viewer_status(m))
                created = dialog
                self._auth_viewer_dialog = dialog
                dialog.show()
            # 最小化したまま・画面外のままでは「開かない」
            # ように見える。前面化は最善努力で、ここで
            # 落ちても開いた窓を孤児にして次回もう1枚
            # 作らない
            try:
                if dialog.isMinimized():
                    dialog.showNormal()
            except Exception:  # noqa: BLE001
                pass
            try:
                from .dialogutil import ensure_dialog_on_screen
                ensure_dialog_on_screen(dialog)
            except Exception:  # noqa: BLE001
                pass
            for bring in ("raise_", "activateWindow"):
                try:
                    getattr(dialog, bring)()
                except Exception:  # noqa: BLE001
                    pass
            if not dialog.isVisible():
                raise RuntimeError("窓を表示できませんでした")
        except Exception as exc:  # noqa: BLE001
            # 起動失敗を呼び出し側（書き込み完了処理）へ
            # 投げ返すと、下書き側への完了通知まで落ちて
            # 「送信中…」のまま固まる。理由を出して False。
            # 今回作って表示し損ねた窓だけ参照ごと捨てる
            # （対象決定で落ちただけなら既存窓は閉じない）
            if created is not None:
                self._discard_auth_viewer(created)
            try:
                from .crashlog import append_current_exception
                append_current_exception(
                    getattr(self, "log_dir", None))
            except Exception:  # noqa: BLE001
                pass
            reason = (
                f"認証ビューワーを開けませんでした"
                f"（{type(exc).__name__}: {exc}）。")
            self._auth_viewer_last_error = reason
            message = (
                reason + "外部ブラウザで認証してください"
                + (f": {target_url}" if target_url else ""))
            self._auth_viewer_status(message)
            if notify_failure:
                self._auth_viewer_failure_dialog(message)
            return False
        return True
