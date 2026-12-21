"""内部動画プレイヤー（タブ式、画像ビューアと同型）。

- .mp4 / .webm / .mov 等は QtMultimedia（FFmpegバックエンド）で
  再生する。再生/一時停止・シーク・速度0.5〜2倍・音量・保存。
- YouTube は内部再生しない。QtWebEngine は exe 環境で
  ネイティブクラッシュした経緯があり使わず、動画ストリームの
  抽出は規約に触れるためしない。サムネイルと理由を表示し、
  外部ブラウザで開くボタンを出す。
- QtMultimedia が無い環境でも起動は壊さず、理由を表示して
  外部ブラウザへ誘導する（import は遅延させる）。
- 開くのはサムネイル/リンクのクリック時だけ。タブ切替・
  窓を閉じる・ドックを隠すと一時停止し、音が勝手に出ない。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSlider,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import _fail_reason, run_async
from .image_viewer import image_cache_path, reorder
from .net import download, fetch
from .video import (PLAYBACK_RATES, classify_video_url, format_time,
                    sanitize_rate, sanitize_repeat, sanitize_volume,
                    save_filename, should_repeat_on_end,
                    video_title, youtube_thumbnail_url)

def apply_media_proxy(proxy: str) -> None:
    """QtMultimedia の取得にも設定プロキシを効かせる。

    QMediaPlayer は urllib 経路と違いアプリ全体の
    QNetworkProxy を見る。プロキシ未設定なら直接接続に戻す。
    """
    try:
        from PySide6.QtNetwork import QNetworkProxy
    except Exception:  # noqa: BLE001
        return
    if proxy:
        url = QUrl(proxy)
        if url.host():
            QNetworkProxy.setApplicationProxy(QNetworkProxy(
                QNetworkProxy.ProxyType.HttpProxy,
                url.host(), url.port(8080),
                url.userName(), url.password()))
            return
    QNetworkProxy.setApplicationProxy(
        QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))


try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    _MULTIMEDIA_ERROR = ""
except Exception as e:  # noqa: BLE001 - 無くてもアプリは起動させる
    QAudioOutput = QMediaPlayer = QVideoWidget = None  # type: ignore
    _MULTIMEDIA_ERROR = str(e)


class _VideoPage(QWidget):
    """タブ1枚分（動画ファイル再生 or YouTube案内）。"""

    def __init__(self, parent, url: str, *, proxy: str = "",
                 cache_dir: Path | None = None, open_external=None,
                 volume: float = 0.8, rate: float = 1.0,
                 repeat: bool = False,
                 on_settings_changed=None, notify=None):
        super().__init__(parent)
        self.url = url
        self.repeat = sanitize_repeat(repeat)
        self._ended = False
        self.kind, self.video_id = classify_video_url(url)
        self.proxy = proxy
        self.cache_dir = cache_dir
        self._open_external = open_external
        self._on_settings_changed = on_settings_changed
        self._notify = notify or (lambda _msg: None)
        self.player = None
        self.audio = None
        self._seeking = False
        self._saving = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("", self)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setWordWrap(True)

        if self.kind == "youtube":
            self.thumb_label = QLabel("サムネイル読み込み中…", self)
            self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(self.thumb_label, 1)
            self.status.setText(
                "YouTube は内部再生できません"
                "（埋め込み用ブラウザ部品が exe 環境で不安定なため）。"
                "外部ブラウザで再生してください。")
            layout.addWidget(self.status)
            row = QHBoxLayout()
            play_btn = QPushButton("外部ブラウザで再生", self)
            play_btn.clicked.connect(self._external)
            copy_btn = QPushButton("URLをコピー", self)
            copy_btn.clicked.connect(
                lambda: QGuiApplication.clipboard().setText(self.url))
            row.addStretch(1)
            row.addWidget(play_btn)
            row.addWidget(copy_btn)
            row.addStretch(1)
            layout.addLayout(row)
            self._load_youtube_thumb()
            return

        if QMediaPlayer is None:
            layout.addWidget(self.status, 1)
            self.status.setText(
                "QtMultimedia が使えないため内部再生できません"
                f"（{_MULTIMEDIA_ERROR}）。"
                "外部ブラウザで開いてください。")
            row = QHBoxLayout()
            ext_btn = QPushButton("外部ブラウザで開く", self)
            ext_btn.clicked.connect(self._external)
            row.addStretch(1)
            row.addWidget(ext_btn)
            row.addStretch(1)
            layout.addLayout(row)
            return

        self.video_widget = QVideoWidget(self)
        self.video_widget.setMinimumSize(320, 180)
        self.video_widget.installEventFilter(self)
        layout.addWidget(self.video_widget, 1)
        layout.addWidget(self.status)

        apply_media_proxy(proxy)
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(sanitize_volume(volume))
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video_widget)
        self.player.setPlaybackRate(sanitize_rate(rate))
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)
        self.player.mediaStatusChanged.connect(self._on_media_status)

        controls = QHBoxLayout()
        self.play_btn = QPushButton("一時停止", self)
        self.play_btn.clicked.connect(self.toggle_play)
        controls.addWidget(self.play_btn)
        self.seek = QSlider(Qt.Orientation.Horizontal, self)
        self.seek.setRange(0, 0)
        self.seek.sliderPressed.connect(
            lambda: setattr(self, "_seeking", True))
        self.seek.sliderReleased.connect(self._seek_released)
        # キーボード矢印等（ドラッグ以外）の変更もシークに反映
        self.seek.valueChanged.connect(self._seek_value_changed)
        controls.addWidget(self.seek, 1)
        self.time_label = QLabel("0:00 / 0:00", self)
        controls.addWidget(self.time_label)
        self.rate_combo = QComboBox(self)
        # ホイールが乗っただけで再生速度が変わらないように
        self.rate_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        for choice in PLAYBACK_RATES:
            self.rate_combo.addItem(f"{choice:g}倍", choice)
        self.rate_combo.setCurrentIndex(
            PLAYBACK_RATES.index(sanitize_rate(rate)))
        self.rate_combo.currentIndexChanged.connect(self._rate_changed)
        controls.addWidget(self.rate_combo)
        self.repeat_btn = QPushButton(
            "リピート中" if self.repeat else "リピート", self)
        self.repeat_btn.setCheckable(True)
        self.repeat_btn.setChecked(self.repeat)
        self.repeat_btn.setToolTip(
            "リピート再生（終了したら頭から自動再生）")
        self.repeat_btn.setAutoDefault(False)
        self.repeat_btn.setDefault(False)
        self.repeat_btn.toggled.connect(self._repeat_toggled)
        controls.addWidget(self.repeat_btn)
        controls.addWidget(QLabel("音量", self))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(
            round(sanitize_volume(volume) * 100))
        self.volume_slider.setFixedWidth(90)
        self.volume_slider.valueChanged.connect(self._volume_changed)
        controls.addWidget(self.volume_slider)
        self.save_btn = QPushButton("保存", self)
        self.save_btn.clicked.connect(self.save_video)
        controls.addWidget(self.save_btn)
        ext_btn = QPushButton("外部で開く", self)
        ext_btn.clicked.connect(self._external)
        controls.addWidget(ext_btn)
        layout.addLayout(controls)

    # --- 共通 ---------------------------------------------------------

    def _external(self) -> None:
        if self._open_external is not None:
            self._open_external(self.url)

    def _settings_changed(self) -> None:
        if self._on_settings_changed is not None and self.audio:
            self._on_settings_changed(
                self.audio.volume(), self.player.playbackRate(),
                self.repeat)

    def set_repeat(self, repeat: bool, *,
                   restart_if_ended: bool = False) -> None:
        """他タブ／メニュー／設定からの同期（再通知しない）。"""
        self.repeat = sanitize_repeat(repeat)
        btn = getattr(self, "repeat_btn", None)
        if btn is not None:
            btn.setText("リピート中" if self.repeat else "リピート")
            if btn.isChecked() != self.repeat:
                btn.blockSignals(True)
                btn.setChecked(self.repeat)
                btn.blockSignals(False)
        if restart_if_ended and self.repeat:
            self._restart_if_ended()

    def _repeat_toggled(self, checked: bool) -> None:
        self.repeat = bool(checked)
        self.repeat_btn.setText(
            "リピート中" if self.repeat else "リピート")
        self._settings_changed()
        self._notify("動画リピート再生をオンにしました"
                     if self.repeat else
                     "動画リピート再生をオフにしました")
        if self.repeat:
            # 終端で止まっているところでオンにしたら頭から
            self._restart_if_ended()

    def _is_current_visible(self) -> bool:
        parent = self.parent()
        current = parent.current_page() \
            if hasattr(parent, "current_page") else None
        return current is self and self.isVisible()

    def _restart_if_ended(self) -> bool:
        # EndOfMedia 時点で playbackState がまだ Playing の
        # バックエンドでも取りこぼさないよう状態では弾かない
        if self.player is None:
            return False
        duration = self.player.duration()
        if duration <= 0 or self.player.position() < duration:
            return False
        if not should_repeat_on_end(
                self.repeat, is_current=self._is_current_visible(),
                is_visible=self.isVisible()):
            return False
        self._ended = False
        self.status.setText("")
        self.player.setPosition(0)
        self.player.play()
        return True

    def pause(self) -> None:
        if self.player is not None:
            self.player.pause()

    def is_playing(self) -> bool:
        return self.player is not None and \
            self.player.playbackState() == \
            QMediaPlayer.PlaybackState.PlayingState

    def stop(self) -> None:
        self._ended = False
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # 動画のダブルクリックで全画面（窓側が対応していれば）
        if event.type() == QEvent.Type.MouseButtonDblClick:
            window = self.window()
            if hasattr(window, "toggle_fullscreen"):
                window.toggle_fullscreen()
                return True
        return super().eventFilter(obj, event)

    # --- YouTube サムネイル -------------------------------------------

    def _load_youtube_thumb(self) -> None:
        thumb_url = youtube_thumbnail_url(self.video_id)
        if self.cache_dir is not None:
            cached = image_cache_path(self.cache_dir, thumb_url)
            try:
                body = cached.read_bytes()
            except OSError:
                body = b""
            if body and self._set_thumb(body):
                return
        run_async(self, lambda: fetch(thumb_url, proxy=self.proxy),
                  lambda r: self._on_youtube_thumb(thumb_url, r))

    def _set_thumb(self, body: bytes) -> bool:
        pixmap = QPixmap()
        if not body or not pixmap.loadFromData(body):
            return False
        self.thumb_label.setPixmap(pixmap.scaled(
            480, 360, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        return True

    def _on_youtube_thumb(self, thumb_url: str, result) -> None:
        if result.status == 200 and self._set_thumb(result.body):
            if self.cache_dir is not None:
                try:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                    image_cache_path(
                        self.cache_dir, thumb_url).write_bytes(
                            result.body)
                except OSError:
                    pass
            return
        reason = _fail_reason(result) if result.status != 200 \
            else "画像として読めません"
        self.thumb_label.setText(
            f"サムネイル取得に失敗（{reason}）")

    # --- 再生 ---------------------------------------------------------

    def play(self) -> None:
        if self.player is None:
            return
        if not self.player.source().isValid() \
                or self.player.source().isEmpty():
            self.status.setText("読み込み中…")
            self.player.setSource(QUrl(self.url))
        elif self.player.duration() > 0 and \
                self.player.position() >= self.player.duration():
            # 終端まで見て閉じた動画を開き直したら頭から
            # （toggle_play と同じ扱い。終端のまま play しても
            # バックエンド次第で再生が始まらないことがある）
            self.player.setPosition(0)
        self._ended = False
        self.player.play()

    def toggle_play(self) -> None:
        if self.player is None:
            return
        if self.player.playbackState() == \
                QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            # 終端で止まっていたら頭から
            if self.player.duration() > 0 and \
                    self.player.position() >= self.player.duration():
                self.player.setPosition(0)
            self.play()

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("一時停止" if playing else "再生")

    def _on_position(self, position: int) -> None:
        if self.player is not None and \
                position < self.player.duration():
            self._ended = False
        if not self._seeking:
            # 自分の setValue でシークし直さない
            self.seek.blockSignals(True)
            self.seek.setValue(position)
            self.seek.blockSignals(False)
        self.time_label.setText(
            f"{format_time(position)} / "
            f"{format_time(self.player.duration())}")

    def _on_duration(self, duration: int) -> None:
        self.seek.setRange(0, max(0, duration))
        self.time_label.setText(
            f"{format_time(self.player.position())} / "
            f"{format_time(duration)}")

    def _seek_released(self) -> None:
        self._seeking = False
        if self.player is not None:
            self.player.setPosition(self.seek.value())

    def _seek_value_changed(self, value: int) -> None:
        if not self._seeking and self.player is not None:
            self.player.setPosition(value)

    def _rate_changed(self, _index: int) -> None:
        rate = sanitize_rate(self.rate_combo.currentData())
        if self.player is not None:
            self.player.setPlaybackRate(rate)
        self._settings_changed()

    def _volume_changed(self, value: int) -> None:
        if self.audio is not None:
            self.audio.setVolume(max(0.0, min(1.0, value / 100)))
        self._settings_changed()

    def _on_media_status(self, status) -> None:
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            self.status.setText("")
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self.status.setText(
                "この動画は再生できませんでした（形式未対応か"
                "取得失敗）。外部ブラウザで開くか保存して"
                "確認してください。")
        elif status == QMediaPlayer.MediaStatus.BufferingMedia:
            self.status.setText("バッファリング中…")
        elif status == QMediaPlayer.MediaStatus.BufferedMedia:
            self.status.setText("")
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._ended = True
            # リピート時は表示中タブだけ頭から自動再生。
            # 見ていないタブ・隠れた窓では音を出さない
            if not self._restart_if_ended():
                self.status.setText(
                    "再生が終わりました" if not self.repeat else
                    "再生が終わりました（リピートは表示中の"
                    "タブでのみ頭から再生します）")

    def _on_error(self, _error, message: str) -> None:
        self.status.setText(
            f"再生エラー: {message or '不明'}"
            "（外部ブラウザで開くか保存して確認してください）")

    # --- 保存 ---------------------------------------------------------

    def save_video(self) -> None:
        if self._saving:
            self._notify("保存中です")
            return
        name = save_filename(self.url)
        path, _ = QFileDialog.getSaveFileName(
            self, "動画を保存", name,
            "動画 (*.mp4 *.webm *.mov *.m4v *.ogv);;すべて (*)")
        if not path:
            return
        self._saving = True
        self.save_btn.setEnabled(False)
        self.status.setText(f"保存中… {path}")
        run_async(
            self,
            lambda: download(self.url, path, proxy=self.proxy),
            lambda r: self._on_saved(path, r))

    def _on_saved(self, path: str, result) -> None:
        self._saving = False
        self.save_btn.setEnabled(True)
        if result.status == 200:
            message = f"保存しました: {path}（{result.size:,}バイト）"
        else:
            reason = result.error or f"HTTP {result.status}"
            message = f"保存に失敗しました（{reason}）: {self.url}"
        self.status.setText(message)
        self._notify(message)


class VideoPlayerWidget(QWidget):
    """タブ式動画プレイヤー本体（ダイアログにもドックにも置ける）。"""

    def __init__(self, parent=None, *, proxy: str = "",
                 cache_dir: Path | None = None, open_external=None,
                 volume: float = 0.8, rate: float = 1.0,
                 repeat: bool = False,
                 on_settings_changed=None, notify=None):
        super().__init__(parent)
        self.proxy = proxy
        self.cache_dir = cache_dir
        self._open_external = open_external
        self.volume = sanitize_volume(volume)
        self.rate = sanitize_rate(rate)
        self.repeat = sanitize_repeat(repeat)
        self._on_settings_changed = on_settings_changed
        self._notify = notify
        self.pages: list[_VideoPage] = []

        self.tabs = QTabBar(self)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.tabMoved.connect(self._on_tab_moved)
        self.tabs.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(
            self._tab_context_menu)
        self.stack = QStackedWidget(self)
        self.empty_label = QLabel(
            "動画サムネイルをクリックするとここで再生", self)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty_label)

        self._in_window = False
        self.window_btn = QPushButton("別ウィンドウ", self)
        self.window_btn.setToolTip(
            "独立ウィンドウにして移動・サイズ変更できるようにする")
        self.window_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.window_btn.setAutoDefault(False)
        self.window_btn.setDefault(False)
        self.window_btn.clicked.connect(
            lambda _checked=False: self.request_window_toggle())
        self.close_btn = QPushButton("閉じる", self)
        self.close_btn.setToolTip("プレイヤーを閉じる")
        # フォーカスを持たせない: 閉じた後に開き直したとき
        # フォーカスがこのボタンに残っていると、Space（再生/
        # 一時停止のつもり）でプレイヤーがまた閉じてしまう。
        # ダイアログの既定ボタン（Enterで発火）にもしない
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.setAutoDefault(False)
        self.close_btn.setDefault(False)
        self.close_btn.clicked.connect(self.request_close)
        tab_row = QHBoxLayout()
        tab_row.setContentsMargins(0, 0, 0, 0)
        tab_row.addWidget(self.tabs, 1)
        tab_row.addWidget(self.window_btn)
        tab_row.addWidget(self.close_btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(tab_row)
        layout.addWidget(self.stack, 1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def open_video(self, url: str) -> int:
        """動画をタブで開く（クリック起点なのでファイルは再生開始）。"""
        for i, page in enumerate(self.pages):
            if page.url == url:
                self.tabs.setCurrentIndex(i)
                page.play()
                return i
        page = _VideoPage(
            self, url, proxy=self.proxy, cache_dir=self.cache_dir,
            open_external=self._open_external, volume=self.volume,
            rate=self.rate, repeat=self.repeat,
            on_settings_changed=self._page_settings_changed,
            notify=self._notify)
        self.pages.append(page)
        self.stack.addWidget(page)
        index = self.tabs.addTab(video_title(url))
        self.tabs.setTabToolTip(index, url)
        self.tabs.setCurrentIndex(index)
        self.stack.setCurrentWidget(page)
        page.play()
        return index

    def _page_settings_changed(self, volume: float,
                               rate: float,
                               repeat: bool = False) -> None:
        self.volume = sanitize_volume(volume)
        self.rate = sanitize_rate(rate)
        repeat = sanitize_repeat(repeat)
        if repeat != self.repeat:
            self.repeat = repeat
            # 全タブのボタン表示をそろえる（ドック／別窓／
            # タブ切替でも同じ設定）。再通知はしない
            for page in self.pages:
                page.set_repeat(repeat)
        if self._on_settings_changed is not None:
            self._on_settings_changed(
                self.volume, self.rate, self.repeat)

    def set_repeat(self, repeat: bool, *,
                   restart_if_ended: bool = True,
                   report: bool = True) -> bool:
        """メニュー／keyconf／設定からの切替。全タブへ同期。"""
        repeat = sanitize_repeat(repeat)
        changed = repeat != self.repeat
        self.repeat = repeat
        current = self.current_page()
        for page in self.pages:
            page.set_repeat(
                repeat,
                restart_if_ended=restart_if_ended
                and page is current)
        if changed and report and \
                self._on_settings_changed is not None:
            self._on_settings_changed(
                self.volume, self.rate, self.repeat)
        return self.repeat

    def toggle_repeat(self) -> bool:
        return self.set_repeat(not self.repeat)

    def _on_tab_changed(self, index: int) -> None:
        # 見ていないタブの音を出さない
        for i, page in enumerate(self.pages):
            if i != index:
                page.pause()
        if 0 <= index < len(self.pages):
            self.stack.setCurrentWidget(self.pages[index])
        else:
            self.stack.setCurrentWidget(self.empty_label)

    def _on_tab_moved(self, from_index: int, to_index: int) -> None:
        self.pages = reorder(self.pages, from_index, to_index)

    def close_tab(self, index: int) -> None:
        if not 0 <= index < len(self.pages):
            return
        page = self.pages.pop(index)
        page.stop()
        self.stack.removeWidget(page)
        page.deleteLater()
        self.tabs.removeTab(index)
        self._on_tab_changed(self.tabs.currentIndex())

    def close_other_tabs(self, keep: int) -> None:
        for i in range(len(self.pages) - 1, -1, -1):
            if i != keep:
                self.close_tab(i)

    def current_page(self) -> _VideoPage | None:
        index = self.tabs.currentIndex()
        return self.pages[index] if 0 <= index < len(self.pages) \
            else None

    def set_window_mode(self, in_window: bool) -> None:
        self._in_window = bool(in_window)
        self.window_btn.setText(
            "ドックに戻す" if in_window else "別ウィンドウ")
        self.window_btn.setToolTip(
            "ビューアドックへ戻す" if in_window else
            "独立ウィンドウにして移動・サイズ変更できるようにする")

    def request_window_toggle(self) -> None:
        callback = getattr(self, "on_window_toggle_requested", None)
        if callback is not None:
            callback()

    def current_is_playing(self) -> bool:
        page = self.current_page()
        return page is not None and page.is_playing()

    def resume_current(self) -> None:
        page = self.current_page()
        if page is not None:
            page.play()

    def request_close(self) -> None:
        """閉じるボタン: 再生を止めて窓を閉じる／ドックを隠す。"""
        self.pause_all()
        callback = getattr(self, "on_close_requested", None)
        if callback is not None:
            callback()
            return
        window = self.window()
        if window is not self:
            window.close()

    def pause_all(self) -> None:
        for page in self.pages:
            page.pause()

    def hideEvent(self, event) -> None:  # noqa: N802
        # 窓を閉じる・ドックを隠す・付け替えで音が残らないように
        self.pause_all()
        super().hideEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        window = self.window()
        if hasattr(window, "toggle_fullscreen") and (
                event.key() == Qt.Key.Key_F11 or (
                    event.key() == Qt.Key.Key_Escape
                    and window.isFullScreen())):
            window.toggle_fullscreen(
                False if event.key() == Qt.Key.Key_Escape else None)
            return
        if event.key() == Qt.Key.Key_Space:
            page = self.current_page()
            if page is not None:
                page.toggle_play()
                return
        if event.key() == Qt.Key.Key_L and not event.modifiers():
            # 速度コンボの頭文字選択等を奪わない
            from PySide6.QtWidgets import QApplication
            focus = QApplication.focusWidget()
            if not isinstance(focus, QComboBox):
                on = self.toggle_repeat()
                if self._notify is not None:
                    self._notify(
                        "動画リピート再生をオンにしました" if on
                        else "動画リピート再生をオフにしました")
                return
        if event.key() == Qt.Key.Key_W and event.modifiers() \
                & Qt.KeyboardModifier.ControlModifier:
            self.close_tab(self.tabs.currentIndex())
            return
        super().keyPressEvent(event)

    def _tab_context_menu(self, pos) -> None:
        index = self.tabs.tabAt(pos)
        if index >= 0:
            self.tabs.setCurrentIndex(index)
        page = self.current_page()
        menu = QMenu(self)
        if page is not None:
            menu.addAction("外部ブラウザで開く", page._external)
            menu.addAction(
                "URLをコピー",
                lambda: QGuiApplication.clipboard().setText(page.url))
            if page.kind != "youtube":
                menu.addAction("動画を保存…", page.save_video)
            repeat_act = menu.addAction("リピート再生")
            repeat_act.setCheckable(True)
            repeat_act.setChecked(self.repeat)
            repeat_act.triggered.connect(
                lambda checked=False: self.set_repeat(checked))
            menu.addSeparator()
        menu.addAction(
            "ドックに戻す" if self._in_window else "別ウィンドウで開く",
            lambda _checked=False: self.request_window_toggle())
        window = self.window()
        if hasattr(window, "toggle_fullscreen"):
            full = menu.addAction("全画面表示 (F11)")
            full.setCheckable(True)
            full.setChecked(window.isFullScreen())
            full.triggered.connect(window.toggle_fullscreen)
            top = menu.addAction("最前面に固定")
            top.setCheckable(True)
            top.setChecked(bool(window.windowFlags()
                                & Qt.WindowType.WindowStaysOnTopHint))
            top.triggered.connect(window.set_always_on_top)
            menu.addSeparator()
        menu.addAction("このタブを閉じる",
                       lambda: self.close_tab(self.tabs.currentIndex()))
        menu.addAction("他のタブを全て閉じる",
                       lambda: self.close_other_tabs(
                           self.tabs.currentIndex()))
        menu.exec(self.tabs.mapToGlobal(pos))


class VideoPlayerDialog(QDialog):
    """動画プレイヤー窓（画像ビューア窓と同型）。"""

    def __init__(self, parent, *, viewer: VideoPlayerWidget):
        super().__init__(parent)
        # 画像ビューア窓と同型（リサイズ可・初回も画面内）
        from .dialogutil import (make_dialog_resizable,
                                 resize_dialog_clamped)
        make_dialog_resizable(self, minimum=(200, 150),
                                size_grip=True)
        # 親に張り付いたダイアログでなく、移動・リサイズできる
        # 独立ウィンドウとして明示する
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.Window)
        self.setWindowTitle("動画プレイヤー")
        resize_dialog_clamped(self, [880, 620],
                              minimum=(200, 150))
        self.viewer = viewer
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(viewer)
        self._on_geometry_changed = None
        # 小さい画面でクランプされて開いたまま閉じても、
        # 元の保存ジオメトリを浸食しないための基準
        self._saved_geometry_values = None
        self._shown_geometry_values = None
        self._on_always_on_top_changed = None
        self._normal_geometry = None
        self._was_maximized = False
        self._geometry_timer = QTimer(self)
        self._geometry_timer.setSingleShot(True)
        self._geometry_timer.setInterval(500)
        self._geometry_timer.timeout.connect(self._save_geometry)
        self.viewer.tabs.currentChanged.connect(
            lambda _i: self._sync_title())

    def _sync_title(self) -> None:
        page = self.viewer.current_page()
        self.setWindowTitle(page.url if page is not None
                            else "動画プレイヤー")

    def toggle_fullscreen(self, on: bool | None = None) -> None:
        if on is None:
            on = not self.isFullScreen()
        if on:
            self._was_maximized = self.isMaximized()
            self._normal_geometry = None if self._was_maximized \
                else self.geometry()
            self.showFullScreen()
        else:
            self.showNormal()
            if self._was_maximized:
                self.showMaximized()
            elif self._normal_geometry is not None:
                self.setGeometry(self._normal_geometry)

    def set_always_on_top(self, on: bool) -> None:
        flags = self.windowFlags()
        if on:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        else:
            flags &= ~Qt.WindowType.WindowStaysOnTopHint
        was_visible = self.isVisible()
        state = self.windowState()
        geometry = self.normalGeometry() if state & (
            Qt.WindowState.WindowMaximized
            | Qt.WindowState.WindowFullScreen
            | Qt.WindowState.WindowMinimized) else self.geometry()
        self.setWindowFlags(flags)
        if was_visible:
            self.setGeometry(geometry)
            self.show()
            if state & (Qt.WindowState.WindowMaximized
                        | Qt.WindowState.WindowFullScreen):
                self.setWindowState(state)
        if self._on_always_on_top_changed is not None:
            self._on_always_on_top_changed(on)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_F11:
            self.toggle_fullscreen()
            return
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen(False)
            return
        super().keyPressEvent(event)

    def _save_geometry(self) -> None:
        if self._on_geometry_changed is None:
            return
        if self.isFullScreen() or self.isMaximized() \
                or self.isMinimized():
            geo = self.normalGeometry()
            if not geo.isValid() or geo.width() <= 0 \
                    or geo.height() <= 0:
                return
        else:
            geo = self.geometry()
        values = [geo.x(), geo.y(), geo.width(), geo.height()]
        saved = getattr(self, "_saved_geometry_values", None)
        shown = getattr(self, "_shown_geometry_values", None)
        if shown is not None and values == list(shown) \
                and saved and list(saved) != list(shown):
            return  # クランプ表示のまま未変更: 保存値を守る
        self._saved_geometry_values = values
        self._shown_geometry_values = values
        self._on_geometry_changed(values)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self._geometry_timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.isVisible():
            self._geometry_timer.start()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._geometry_timer.stop()
        self._save_geometry()
        self.viewer.pause_all()  # 閉じたら音を止める
        super().closeEvent(event)

    def show_player(self) -> None:
        # 最小化中は show() だけでは戻らないことがある
        if self.isMinimized():
            self.setWindowState(
                self.windowState()
                & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self._sync_title()

    def open_video(self, url: str) -> None:
        self.show_player()
        self.viewer.open_video(url)
        self._sync_title()
