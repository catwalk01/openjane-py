"""ちょっと見ビューワー（外部板認証用Webビュー、Qt側）。

QtWebView（WindowsではWebView2＝Edgeのエンジン）で認証
ページを表示する。Chromium同梱のQtWebEngineは配布サイズが
跳ね上がる（コアだけで約190MB）ため使わない。読み込みは
この窓を開くときだけの遅延importで、使えない環境では理由を
表示して外部ブラウザで開く導線だけ残す。

Cookieの取り込み判定は authview.py（対象板ドメインだけ）。
値はステータス・ログへ出さない。
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout, QWidget,
)

from .authview import (
    auth_url_for_board, extract_auth_token, import_cookies,
    is_importable_cookie, parse_document_cookie, seed_cookies,
    validate_external_url,
)


# 表示中の認証窓。WebView側Cookie保存場所は窓ごとに
# 分かれず共有され得るため、閉じた窓の遅延消去が、すぐ
# 開き直した窓（親・板の切替で作り直した窓含む）の
# 認証Cookieまで消さないよう、表示中は消去を見送る
_open_dialogs: set = set()


class AuthViewerDialog(QDialog):
    """外部板の認証ページを表示し、Cookieを取り込む窓。"""

    def __init__(self, parent, *, board_url: str, poster,
                 open_external=None, status_message=None):
        super().__init__(parent)
        from .dialogutil import make_dialog_resizable, \
            resize_dialog_clamped
        make_dialog_resizable(self, minimum=(480, 360),
                              size_grip=True)
        resize_dialog_clamped(self, [900, 700],
                              minimum=(480, 360))
        self.setWindowTitle("外部板認証（ちょっと見ビューワー）")
        self.board_url = board_url
        self.poster = poster
        self._open_external = open_external
        self._status = status_message or (lambda _m: None)
        self._token = ""
        self._view = None
        # _build_view の失敗（_fallback）時点でまだ作られて
        # いない部品を触らないよう先に None で用意する。
        # 以前は import_btn 作成前に _set_nav_enabled が
        # 触って AttributeError になり、窓自体が開かなかった
        self.back_btn = None
        self.forward_btn = None
        self.reload_btn = None
        self.go_btn = None
        self.import_btn = None
        self.token_btn = None
        self.external_btn = None
        self.status_label = None
        self._harvest_timer = QTimer(self)
        self._harvest_timer.setSingleShot(True)
        self._harvest_timer.timeout.connect(self.harvest)

        layout = QVBoxLayout(self)
        nav = QHBoxLayout()
        self.back_btn = QPushButton("戻る", self)
        self.forward_btn = QPushButton("進む", self)
        self.reload_btn = QPushButton("再読み込み", self)
        self.url_edit = QLineEdit(self)
        self.url_edit.setPlaceholderText("認証ページのURL")
        self.go_btn = QPushButton("開く", self)
        for widget in (self.back_btn, self.forward_btn,
                       self.reload_btn):
            nav.addWidget(widget)
        nav.addWidget(self.url_edit, 1)
        nav.addWidget(self.go_btn)
        layout.addLayout(nav)

        self.note = QLabel(
            "認証ページでCloudflare／reCAPTCHA等の確認と"
            "認証コード入力を済ませてください。終わったら"
            "「Cookieを取り込む」を押すと、対象板のCookieだけ"
            "保存します（HttpOnly Cookieは取り込めない場合が"
            "あります。そのときはページに表示される"
            "トークンをコピーしてメール欄へ貼ってください）。",
            self)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)

        self.view_host = QWidget(self)
        layout.addWidget(self.view_host, 1)
        # Webビュー構築はボタン・状態欄を作り終えてから。
        # 失敗時の _fallback がそれらを無効化・理由表示に
        # 使うため、先に作ると未作成部品を触って落ちる

        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        # 理由・案内をコピーできるように選択可能にする
        from PySide6.QtCore import Qt
        self.status_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        layout.addWidget(self.status_label)

        row = QHBoxLayout()
        self.import_btn = QPushButton("Cookieを取り込む", self)
        self.import_btn.clicked.connect(
            lambda _c=False: self.harvest(manual=True))
        self.token_btn = QPushButton("トークンをコピー", self)
        self.token_btn.setEnabled(False)
        self.token_btn.clicked.connect(
            lambda _c=False: self._copy_token())
        self.external_btn = QPushButton(
            "外部ブラウザで開く", self)
        self.external_btn.clicked.connect(
            lambda _c=False: self._open_in_external())
        close_btn = QPushButton("閉じる", self)
        close_btn.clicked.connect(self.close)
        row.addWidget(self.import_btn)
        row.addWidget(self.token_btn)
        row.addWidget(self.external_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        layout.addLayout(row)

        self.back_btn.clicked.connect(
            lambda _c=False: self._view and self._view.goBack())
        self.forward_btn.clicked.connect(
            lambda _c=False: self._view and self._view.goForward())
        self.reload_btn.clicked.connect(
            lambda _c=False: self._view and self._view.reload())
        self.go_btn.clicked.connect(
            lambda _c=False: self.open_url(self.url_edit.text()))
        self.url_edit.returnPressed.connect(
            lambda: self.open_url(self.url_edit.text()))

        self._build_view()

        self._initial_url = auth_url_for_board(board_url) \
            or board_url
        self._initial_loaded = False
        self._load_failed = False
        self.url_edit.setText(self._initial_url)
        # 初回読み込みは showEvent まで遅らせる。表示前に
        # setUrl すると、WebView2のネイティブ窓がまだ無く
        # 読み込みが捨てられて白紙のままになることがある
        # （推定。Windows実機で認証ページが出なかった）

    # --- ビュー構築 -------------------------------------------------
    def _fallback(self, reason: str) -> None:
        self._view = None
        message = (
            f"この環境ではWebビューを使えません（{reason}）。"
            "「外部ブラウザで開く」から認証してください。")
        label = QLabel(message, self.view_host)
        label.setWordWrap(True)
        # 理由をそのまま伝えられるよう選択可能にする
        from PySide6.QtCore import Qt
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        # 構築途中で失敗した場合、view_host には既に
        # レイアウトがある。二重に付けると表示されない
        box = self.view_host.layout()
        if box is None:
            box = QVBoxLayout(self.view_host)
        box.addWidget(label)
        box.addStretch(1)
        self._set_nav_enabled(False)
        if getattr(self, "status_label", None) is not None:
            self._show_status(message)

    def _plugin_available(self) -> bool:
        """WebViewプラグイン実体があるか事前に確かめる。

        プラグイン未同梱のまま QWebView を作ると、Python例外
        ではなくネイティブ側でプロセスごと落ちることがある
        （推定）ため、作る前に実体を確認する。Windowsでは
        WebView2プラグインだけを認める（WebEngine側は
        同梱していない）。
        """
        import sys
        from pathlib import Path
        from PySide6.QtCore import QCoreApplication
        roots = [Path(p) for p in
                 QCoreApplication.libraryPaths()]
        meipass = getattr(sys, "_MEIPASS", "")
        if meipass:
            roots += [Path(meipass) / "PySide6" / "Qt",
                      Path(meipass)]
        try:
            import PySide6
            roots.append(Path(PySide6.__file__).parent / "Qt")
        except Exception:  # noqa: BLE001
            pass
        try:
            exe_dir = Path(sys.executable).parent
            roots += [exe_dir, exe_dir / "_internal"]
        except Exception:  # noqa: BLE001
            pass
        windows = sys.platform.startswith("win")
        # libraryPaths が plugins 自体を指す形や、凍結時の
        # _internal 配下など、配置の揺れを吸収する
        plugin_dirs = []
        for root in roots:
            for candidate in (
                    root / "plugins" / "webview",
                    root / "webview",
                    root / "Qt" / "plugins" / "webview",
                    root / "PySide6" / "Qt" / "plugins"
                    / "webview"):
                if candidate not in plugin_dirs:
                    plugin_dirs.append(candidate)
        for plugin_dir in plugin_dirs:
            try:
                names = [p.name.lower()
                         for p in plugin_dir.iterdir()
                         if p.is_file()]
            except OSError:
                continue
            if windows:
                if any("webview2" in n for n in names):
                    return True
            elif names:
                return True
        return False

    def _build_view(self) -> None:
        try:
            from PySide6.QtWebView import QWebView, QWebViewSettings
        except Exception as e:  # noqa: BLE001
            self._fallback(type(e).__name__)
            return
        if not self._plugin_available():
            self._fallback("WebViewプラグインが同梱されていません")
            return
        try:
            view = QWebView()
            settings = view.settings()
            settings.setAttribute(
                QWebViewSettings.WebAttribute.JavaScriptEnabled,
                True)
            settings.setAttribute(
                QWebViewSettings.WebAttribute.LocalStorageEnabled,
                True)
            settings.setAttribute(
                QWebViewSettings.WebAttribute.AllowFileAccess,
                False)
            # 既存の認証Cookie（対象板分だけ）を渡してから開く
            for name, value, domain in seed_cookies(
                    self.poster, self.board_url):
                try:
                    view.setCookie(domain, name, value)
                except Exception:  # noqa: BLE001
                    pass
            container = QWidget.createWindowContainer(
                view, self.view_host)
            box = self.view_host.layout()
            if box is None:
                box = QVBoxLayout(self.view_host)
                box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(container)
            view.urlChanged.connect(self._on_url_changed)
            view.titleChanged.connect(self._on_title_changed)
            view.loadingChanged.connect(
                self._on_loading_changed)
            # cookieAdded は (domain, name) だけ。値は
            # harvest で取る
            view.cookieAdded.connect(self._on_cookie_added)
        except Exception as e:  # noqa: BLE001
            # 設定・埋め込み・シグナル接続の失敗でも窓自体は
            # 開き、理由と外部ブラウザ導線を残す
            self._fallback(f"{type(e).__name__}: {e}")
            return
        self._view = view

    def _set_nav_enabled(self, enabled: bool) -> None:
        for name in ("back_btn", "forward_btn", "reload_btn",
                     "go_btn", "import_btn"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(enabled)

    # --- 操作 -------------------------------------------------------
    def open_url(self, url: str) -> None:
        target = validate_external_url(url)
        if not target:
            self._show_status(
                "外部板（5ch・bbspink以外）のhttp/https URLを"
                "入れてください")
            return
        self.url_edit.setText(target)
        if self._view is None:
            self._show_status(
                "Webビューが使えないため開けません。"
                "「外部ブラウザで開く」を使ってください")
            return
        self._load_failed = False
        try:
            self._view.setUrl(QUrl(target))
        except Exception as e:  # noqa: BLE001
            self._load_failed = True
            self._show_status(
                f"ページを開けませんでした: {type(e).__name__}")

    def _open_in_external(self) -> None:
        url = validate_external_url(self.url_edit.text()) \
            or auth_url_for_board(self.board_url)
        if not url:
            self._show_status("開くURLがありません")
            return
        if self._open_external is not None:
            self._open_external(url)

    def _copy_token(self) -> None:
        if not self._token:
            self._show_status("トークンはまだ見つかっていません")
            return
        QApplication.clipboard().setText(self._token)
        self._show_status(
            "トークンをコピーしました。書き込みのメール欄へ"
            "貼ってください")

    def _show_status(self, message: str) -> None:
        try:
            self.status_label.setText(message)
        except RuntimeError:
            # 親と一緒に破棄済み（非同期取り込みの遅着）
            return
        try:
            self._status(message)
        except Exception:  # noqa: BLE001
            # メイン側の表示で落ちても窓側の理由表示は残す
            pass

    # --- ビューからの通知 -------------------------------------------
    def _on_url_changed(self, url) -> None:
        text = url.toString() if hasattr(url, "toString") \
            else str(url)
        if text:
            self.url_edit.setText(text)

    def _on_title_changed(self, title: str) -> None:
        if title:
            self.setWindowTitle(
                f"外部板認証（ちょっと見ビューワー） - {title}")

    def _on_loading_changed(self, info) -> None:
        try:
            status = info.status()
            error = info.errorString()
        except Exception:  # noqa: BLE001
            return
        name = getattr(status, "name", str(status))
        if name == "Failed":
            # 閉じて開き直したときに再読み込みできるよう覚える
            # （URLは認証ページのままなので白紙判定に掛からない）
            self._load_failed = True
            self._show_status(
                f"ページを読み込めませんでした: {error}")
        elif name == "Succeeded":
            self._load_failed = False
            self._schedule_harvest()

    def _on_cookie_added(self, domain: str, _name: str) -> None:
        # 対象板のCookieが増えたら取り込みを予約する。
        # 名前・値は表示しない
        if is_importable_cookie(self.board_url, domain):
            self._schedule_harvest()

    def _schedule_harvest(self) -> None:
        self._harvest_timer.start(800)

    # --- Cookie・トークン取り込み ------------------------------------
    def harvest(self, manual: bool = False) -> None:
        view = self._view
        if view is None:
            if manual:
                self._show_status(
                    "Webビューが使えないため取り込めません")
            return
        try:
            current = view.url().toString()
        except Exception:  # noqa: BLE001
            if manual:
                self._show_status("取り込みに失敗しました")
            return
        host = QUrl(current).host().lower()
        if not is_importable_cookie(self.board_url, host):
            if manual:
                self._show_status(
                    "今のページは対象板のドメインではないため"
                    "取り込みません。認証ページへ戻ってください")
            return

        def on_cookie(text) -> None:
            pairs = parse_document_cookie(
                text if isinstance(text, str) else "")
            try:
                count = import_cookies(
                    self.poster, self.board_url,
                    [(name, value, host)
                     for name, value in pairs])
            except Exception as e:  # noqa: BLE001
                # 非同期コールバックで落とすと理由が出ない
                if manual:
                    self._show_status(
                        f"取り込みに失敗しました: "
                        f"{type(e).__name__}: {e}")
                return
            if count < 0:
                # 書き込み中はCookie jarを触らない。終わって
                # から自動で取り込み直す
                self._schedule_harvest()
                if manual:
                    self._show_status(
                        "書き込み中なので、終わってから"
                        "自動で取り込みます")
            elif count:
                self._show_status(
                    f"対象板のCookieを{count}件取り込んで"
                    "保存しました。書き込みを試してください")
            elif manual:
                self._show_status(
                    "取り込めるCookieが見つかりませんでした"
                    "（HttpOnly Cookieは取り込めません。"
                    "トークンが表示されていればコピーして"
                    "メール欄へ貼ってください）")

        def on_text(text) -> None:
            token = extract_auth_token(
                text if isinstance(text, str) else "")
            if token and token != self._token:
                self._token = token
                try:
                    self.token_btn.setEnabled(True)
                except RuntimeError:
                    return
                self._show_status(
                    "認証トークンを見つけました。"
                    "「トークンをコピー」でメール欄へ貼れます")

        try:
            view.runJavaScript("document.cookie", on_cookie)
            view.runJavaScript(
                "document.body ? document.body.innerText : ''",
                on_text)
        except Exception as e:  # noqa: BLE001
            if manual:
                self._show_status(
                    f"取り込みに失敗しました: {type(e).__name__}")

    def showEvent(self, event) -> None:  # noqa: N802
        _open_dialogs.add(self)
        super().showEvent(event)
        if self._view is not None:
            current = ""
            try:
                current = self._view.url().toString()
            except Exception:  # noqa: BLE001
                pass
            if not self._initial_loaded or self._load_failed \
                    or not current or current == "about:blank":
                # 初回、白紙、読み込み失敗のまま開き直した
                # 場合はネイティブ窓の生成後に読み込む
                self._initial_loaded = True
                QTimer.singleShot(0, self._load_initial)

    def _load_initial(self) -> None:
        # 表示直後に閉じられた／破棄された場合は読み込まず、
        # 次に開いたときに改めて読み込む
        try:
            if not self.isVisible():
                self._initial_loaded = False
                return
            self.open_url(self._initial_url)
        except RuntimeError:
            pass

    def closeEvent(self, event) -> None:  # noqa: N802
        # 閉じる前に最後の取り込みを試みる（結果待ちはしない）。
        # WebView側のCookie保存場所は指定できない（ポータブル
        # 範囲外・プロファイル共有になり得る）ため、取り込み
        # 後に消して認証Cookieを残さない。再度開くときは
        # Poster側の保存分から種をまき直す。ただし遅延消去の
        # 間に窓が開き直された／作り直された場合は、共有
        # 保存場所の新しい認証Cookieを消さないよう見送る
        # （その窓を閉じるときに改めて消す）
        try:
            self.harvest()
        except Exception:  # noqa: BLE001
            # 取り込みで落ちても閉じる後始末は必ず行う
            pass
        finally:
            _open_dialogs.discard(self)
            view = self._view
            if view is not None:
                poster = self.poster
                def delete_cookies(view=view, poster=poster):
                    if _open_dialogs:
                        return
                    lock = getattr(poster, "post_lock", None)
                    if lock is not None and lock.locked():
                        # 書き込み中の取り込み待ち（harvestの
                        # 再試行）より先に消すと認証Cookieを
                        # 失う。終わるまで消去を遅らせる
                        QTimer.singleShot(1500, delete_cookies)
                        return
                    try:
                        view.deleteAllCookies()
                    except Exception:  # noqa: BLE001
                        # 親（書き込み画面）と一緒に破棄済み等
                        pass
                QTimer.singleShot(1500, delete_cookies)
            super().closeEvent(event)
