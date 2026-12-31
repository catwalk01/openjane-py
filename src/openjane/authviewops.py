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
            return False
        return self.show_auth_viewer_action(
            board=board, parent=parent)

    def show_auth_viewer_action(self, board=None,
                                parent=None) -> bool:
        """外部板認証用のちょっと見ビューワーを開く。

        対象は引数の板、無ければ現在の板、それも外部板で
        なければ登録済み外部板の先頭。どれも無ければURLを
        聞く。5ch/bbspinkは対象外で理由を出す。
        """
        target_url = ""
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
                self.statusBar().showMessage(
                    "外部板（5ch・bbspink以外）のhttp/https URLを"
                    "入れてください")
                return False
        # 非表示の親（直接投稿用の書き込み画面）の子にすると
        # Windowsで前面に出ないことがあるため（推定）、
        # その場合はメインウィンドウの子にする
        if parent is not None:
            try:
                if not parent.isVisible():
                    parent = self
            except RuntimeError:
                parent = self
        dialog = getattr(self, "_auth_viewer_dialog", None)
        try:
            if dialog is not None:
                dialog.isVisible()
        except RuntimeError:
            # 親（書き込み画面）と一緒に破棄済み
            dialog = self._auth_viewer_dialog = None
        if dialog is not None and parent is not None and \
                dialog.parent() is not parent:
            # 書き込み画面（モーダル）の子でないと操作できない
            # ため、親が違う既存窓は作り直す
            dialog.close()
            dialog = None
        if dialog is not None and \
                getattr(dialog, "board_url", "") != target_url:
            dialog.close()
            dialog = None
        try:
            if dialog is None:
                from .authviewdialog import AuthViewerDialog
                dialog = self._auth_viewer_dialog = \
                    AuthViewerDialog(
                        parent if parent is not None else self,
                        board_url=target_url, poster=self.poster,
                        open_external=self.open_external,
                        status_message=lambda m:
                        self.statusBar().showMessage(m))
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
        except Exception as exc:  # noqa: BLE001
            # 起動失敗を呼び出し側（書き込み完了処理）へ
            # 投げ返すと、下書き側への完了通知まで落ちて
            # 「送信中…」のまま固まる。理由を出して False
            self._auth_viewer_dialog = None
            from .crashlog import append_current_exception
            append_current_exception(
                getattr(self, "log_dir", None))
            self.statusBar().showMessage(
                f"認証ビューワーを開けませんでした"
                f"（{type(exc).__name__}: {exc}）。"
                f"外部ブラウザで認証してください: {target_url}")
            return False
        return True
