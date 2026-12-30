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
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressDialog,
    QPushButton,
    QSlider,
    QStackedWidget,
    QStyle,
    QStyleOptionSlider,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import _fail_reason, run_async
from .image_viewer import image_cache_path, reorder
from .viewerswitch import switch_button_label, switch_button_state
from .net import download, fetch
from .video import (GIF_FPS_CHOICES, GIF_WIDTH_CHOICES,
                    PLAYBACK_RATES, ab_loop_target,
                    classify_video_url, format_time,
                    gif_export_problem, gif_filename,
                    gif_frame_timestamps, normalize_ab,
                    sanitize_gif_fps, sanitize_gif_width,
                    sanitize_rate, sanitize_repeat, sanitize_volume,
                    save_filename, scaled_gif_size,
                    should_repeat_on_end, video_title,
                    youtube_thumbnail_url)
from .videonorm import (VolumeNormalizeController,
                        level_from_pcm,
                        sanitize_volume_normalize)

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

try:
    # Qt 6.8+ / FFmpegバックエンドのみ。無い環境では
    # ノーマライズだけ無効にし、再生自体は従来通り
    from PySide6.QtMultimedia import QAudioBufferOutput
except Exception:  # noqa: BLE001
    QAudioBufferOutput = None  # type: ignore


class _SeekSlider(QSlider):
    """A-B区間をシークバー上に帯で表示するスライダー。"""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.ab_a = None
        self.ab_b = None

    def set_ab(self, a, b) -> None:
        self.ab_a, self.ab_b = a, b
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        ab = normalize_ab(self.ab_a, self.ab_b, self.maximum())
        if ab is None or self.maximum() <= 0:
            return
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        groove = self.style().subControlRect(
            QStyle.ComplexControl.CC_Slider, option,
            QStyle.SubControl.SC_SliderGroove, self)
        if groove.width() <= 0:
            return
        x1 = groove.x() + groove.width() * ab[0] // self.maximum()
        x2 = groove.x() + groove.width() * ab[1] // self.maximum()
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(33, 150, 243, 110))
        painter.drawRect(x1, groove.y(), max(2, x2 - x1),
                         groove.height())
        painter.setBrush(QColor(33, 150, 243, 230))
        painter.drawRect(x1, groove.y() - 2, 2, groove.height() + 4)
        painter.drawRect(max(x1, x2 - 2), groove.y() - 2, 2,
                         groove.height() + 4)
        painter.end()


class _VideoPage(QWidget):
    """タブ1枚分（動画ファイル再生 or YouTube案内）。"""

    def __init__(self, parent, url: str, *, proxy: str = "",
                 cache_dir: Path | None = None, open_external=None,
                 volume: float = 0.8, rate: float = 1.0,
                 repeat: bool = False,
                 volume_normalize: bool = False,
                 gif_fps: int = 10, gif_width: int = 480,
                 on_settings_changed=None,
                 on_gif_settings_changed=None, notify=None):
        super().__init__(parent)
        self.url = url
        self.repeat = sanitize_repeat(repeat)
        self.volume_normalize = sanitize_volume_normalize(
            volume_normalize)
        # 手動音量（スライダー／保存値）。ノーマライズ時の
        # 実効音量とは分けて保持し、自動調整分を保存しない
        self.manual_volume = sanitize_volume(volume)
        self._normalize = VolumeNormalizeController()
        self._audio_buffer_output = None
        self.gif_fps = sanitize_gif_fps(gif_fps)
        self.gif_width = sanitize_gif_width(gif_width)
        self._on_gif_settings_changed = on_gif_settings_changed
        # A-B区間はタブ（動画）ごとに保持する。ドック／別窓の
        # 付け替えでは同じウィジェットなので区間もそのまま。
        # 再起動後は残さない（再生位置自体を覚えていないため）
        self.ab_a = None
        self.ab_b = None
        self.ab_repeat = False
        # positionChanged の粒度はバックエンド次第で粗いことが
        # あるため、A-Bリピート中はタイマーでも位置を見る
        self._ab_timer = QTimer(self)
        self._ab_timer.setInterval(100)
        self._ab_timer.timeout.connect(self._ab_timer_tick)
        self._gif_export = None
        self._ended = False
        self.kind, self.video_id = classify_video_url(url)
        self.proxy = proxy
        self.cache_dir = cache_dir
        self._open_external = open_external
        self._on_settings_changed = on_settings_changed
        self._notify = notify or (lambda _msg: None)
        self.player = None
        self.audio = None
        self._thumb_generation = 0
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
            ext_btn = QPushButton("動画をブラウザで開く", self)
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
        self.audio.setVolume(self.manual_volume)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video_widget)
        self.player.setPlaybackRate(sanitize_rate(rate))
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(self._on_duration)
        self.player.playbackStateChanged.connect(self._on_state)
        self.player.errorOccurred.connect(self._on_error)
        self.player.mediaStatusChanged.connect(self._on_media_status)
        self._sync_volume_normalize_output()

        controls = QHBoxLayout()
        self.play_btn = QPushButton("一時停止", self)
        self.play_btn.clicked.connect(self.toggle_play)
        controls.addWidget(self.play_btn)
        self.stop_btn = QPushButton("停止", self)
        self.stop_btn.setToolTip(
            "再生を止めて先頭に戻す（プレイヤー内で S キー）。"
            "一時停止と違い位置も戻る。"
            "A-B区間・リピート設定は保持する")
        self.stop_btn.clicked.connect(
            lambda _checked=False: self.stop_playback())
        self.stop_btn.setAutoDefault(False)
        self.stop_btn.setDefault(False)
        # フォーカスを残すとSpace（再生のつもり）で再び
        # 停止が押される誤爆になる
        self.stop_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        controls.addWidget(self.stop_btn)
        self.seek = _SeekSlider(self)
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
        # フォーカスが残るとSpace（再生のつもり）でリピートが反転する
        self.repeat_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.repeat_btn.toggled.connect(self._repeat_toggled)
        controls.addWidget(self.repeat_btn)
        controls.addWidget(QLabel("音量", self))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(
            round(sanitize_volume(volume) * 100))
        self.volume_slider.setFixedWidth(90)
        self.volume_slider.setToolTip(
            "手動音量。音量均一化がオンのときは目標の大きさに"
            "なり、実効音量は自動で緩やかに調整されます")
        self.volume_slider.valueChanged.connect(self._volume_changed)
        controls.addWidget(self.volume_slider)
        self.normalize_btn = QPushButton(
            "均一化中" if self.volume_normalize else "音量均一化",
            self)
        self.normalize_btn.setCheckable(True)
        self.normalize_btn.setChecked(self.volume_normalize)
        self.normalize_btn.setToolTip(
            "動画ごとの音量差を均す（ボリュームノーマライズ）。"
            "再生中のレベルを監視して緩やかに調整します。"
            "冒頭数秒や瞬間的な大音量は完全には均せず、"
            "極端に小さい動画も等倍までしか上げられません")
        self.normalize_btn.setAutoDefault(False)
        self.normalize_btn.setDefault(False)
        self.normalize_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if QAudioBufferOutput is None:
            self.normalize_btn.setEnabled(False)
            self.normalize_btn.setToolTip(
                "この環境では音声レベル監視が使えないため"
                "音量均一化は効きません（手動音量のままです）")
        self.normalize_btn.toggled.connect(
            self._volume_normalize_toggled)
        controls.addWidget(self.normalize_btn)
        self.save_btn = QPushButton("保存", self)
        self.save_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.save_btn.clicked.connect(self.save_video)
        controls.addWidget(self.save_btn)
        ext_btn = QPushButton("外部で開く", self)
        ext_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        ext_btn.clicked.connect(self._external)
        controls.addWidget(ext_btn)
        layout.addLayout(controls)

        ab_row = QHBoxLayout()
        self.ab_a_btn = QPushButton("A点", self)
        self.ab_a_btn.setToolTip(
            "現在位置をA点にする（プレイヤー内で I キー）")
        self.ab_a_btn.clicked.connect(
            lambda _checked=False: self.set_ab_point("a"))
        ab_row.addWidget(self.ab_a_btn)
        self.ab_b_btn = QPushButton("B点", self)
        self.ab_b_btn.setToolTip(
            "現在位置をB点にする（プレイヤー内で O キー）。"
            "A点とそろうとA-Bリピートがオンになる")
        self.ab_b_btn.clicked.connect(
            lambda _checked=False: self.set_ab_point("b"))
        ab_row.addWidget(self.ab_b_btn)
        self.ab_repeat_btn = QPushButton("A-Bリピート", self)
        self.ab_repeat_btn.setCheckable(True)
        self.ab_repeat_btn.setToolTip(
            "B点に来たらA点へ戻って再生する"
            "（全体リピートより優先）")
        self.ab_repeat_btn.toggled.connect(
            self._ab_repeat_toggled)
        ab_row.addWidget(self.ab_repeat_btn)
        self.ab_clear_btn = QPushButton("区間解除", self)
        self.ab_clear_btn.clicked.connect(
            lambda _checked=False: self.clear_ab())
        ab_row.addWidget(self.ab_clear_btn)
        self.ab_label = QLabel("A-B区間: 未設定", self)
        ab_row.addWidget(self.ab_label)
        ab_row.addStretch(1)
        self.gif_btn = QPushButton("GIF切り出し", self)
        self.gif_btn.setToolTip(
            "A-B区間（未設定なら全体）をアニメーションGIFに"
            "切り出す")
        self.gif_btn.clicked.connect(
            lambda _checked=False: self.export_gif())
        ab_row.addWidget(self.gif_btn)
        for btn in (self.ab_a_btn, self.ab_b_btn,
                    self.ab_repeat_btn, self.ab_clear_btn,
                    self.gif_btn):
            btn.setAutoDefault(False)
            btn.setDefault(False)
            # フォーカスを残すとSpace（再生/一時停止のつもり）で
            # A点が再設定される等、誤爆する
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        layout.addLayout(ab_row)
        self._sync_ab_ui()

    # --- 共通 ---------------------------------------------------------

    def _external(self) -> None:
        if self._open_external is not None:
            self._open_external(self.url)

    def _settings_changed(self) -> None:
        if self._on_settings_changed is not None and self.audio:
            # 保存するのは手動音量。ノーマライズの実効音量を
            # 保存すると、次回その動画基準の音量になってしまう
            self._on_settings_changed(
                self.manual_volume, self.player.playbackRate(),
                self.repeat, self.volume_normalize)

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

    # --- ボリュームノーマライズ ------------------------------------

    def set_volume_normalize(self, enabled: bool) -> None:
        """他タブ／メニュー／設定からの同期（再通知しない）。"""
        self.volume_normalize = sanitize_volume_normalize(enabled)
        btn = getattr(self, "normalize_btn", None)
        if btn is not None:
            btn.setText(
                "均一化中" if self.volume_normalize else "音量均一化")
            if btn.isChecked() != self.volume_normalize:
                btn.blockSignals(True)
                btn.setChecked(self.volume_normalize)
                btn.blockSignals(False)
        self._sync_volume_normalize_output()

    def _volume_normalize_toggled(self, checked: bool) -> None:
        self.volume_normalize = bool(checked)
        self.normalize_btn.setText(
            "均一化中" if self.volume_normalize else "音量均一化")
        self._sync_volume_normalize_output()
        self._settings_changed()
        if self.volume_normalize and QAudioBufferOutput is None:
            self._notify(
                "この環境では音声レベル監視が使えないため"
                "音量均一化は効きません（手動音量のままです）")
        else:
            self._notify(
                "動画の音量均一化をオンにしました"
                "（再生しながら緩やかに調整します）"
                if self.volume_normalize else
                "動画の音量均一化をオフにしました"
                "（手動音量に戻ります）")

    def _sync_volume_normalize_output(self) -> None:
        """レベル監視の付け外しと実効音量の反映。"""
        if self.player is None or self.audio is None:
            return
        if self.volume_normalize and QAudioBufferOutput is not None:
            if self._audio_buffer_output is None:
                output = QAudioBufferOutput(self)
                output.audioBufferReceived.connect(
                    self._on_audio_buffer)
                self._audio_buffer_output = output
            try:
                self.player.setAudioBufferOutput(
                    self._audio_buffer_output)
            except Exception:  # noqa: BLE001 - 旧Qt等
                self._audio_buffer_output = None
            self.audio.setVolume(
                self._normalize.effective_volume(
                    self.manual_volume))
        else:
            if self._audio_buffer_output is not None:
                try:
                    self.player.setAudioBufferOutput(None)
                except Exception:  # noqa: BLE001
                    pass
            self._normalize = VolumeNormalizeController()
            self.audio.setVolume(self.manual_volume)

    def _on_audio_buffer(self, buffer) -> None:
        if not self.volume_normalize or self.audio is None:
            return
        try:
            if buffer is None or not buffer.isValid() \
                    or buffer.frameCount() <= 0:
                return
            fmt = buffer.format()
            sample_format = fmt.sampleFormat()
            name = getattr(sample_format, "name", str(sample_format))
            level = level_from_pcm(buffer.constData(), name)
            duration_ms = buffer.duration() / 1000.0
        except Exception:  # noqa: BLE001 - 監視失敗で再生を止めない
            return
        rate = self.player.playbackRate() if self.player else 1.0
        if rate and rate > 0:
            duration_ms /= rate
        self.audio.setVolume(self._normalize.update(
            level, manual_volume=self.manual_volume,
            duration_ms=duration_ms))

    # --- A-B区間 ------------------------------------------------------

    def ab_range(self):
        duration = self.player.duration() if self.player else 0
        return normalize_ab(self.ab_a, self.ab_b, duration)

    def _sync_ab_ui(self) -> None:
        seek = getattr(self, "seek", None)
        if seek is not None and hasattr(seek, "set_ab"):
            seek.set_ab(self.ab_a, self.ab_b)
        label = getattr(self, "ab_label", None)
        if label is not None:
            if self.ab_a is None and self.ab_b is None:
                text = "A-B区間: 未設定"
            else:
                a = format_time(self.ab_a) \
                    if self.ab_a is not None else "--:--"
                b = format_time(self.ab_b) \
                    if self.ab_b is not None else "--:--"
                text = f"A-B区間: {a} - {b}"
                if self.ab_range() is not None:
                    text += f"（{format_time(self.ab_b - self.ab_a)}）"
            label.setText(text)
        btn = getattr(self, "ab_repeat_btn", None)
        if btn is not None:
            btn.setText("A-Bリピート中" if self.ab_repeat
                        else "A-Bリピート")
            if btn.isChecked() != self.ab_repeat:
                btn.blockSignals(True)
                btn.setChecked(self.ab_repeat)
                btn.blockSignals(False)
            btn.setEnabled(self.ab_range() is not None)
        timer = getattr(self, "_ab_timer", None)
        if timer is not None:
            if self.ab_repeat and self.ab_range() is not None \
                    and self.player is not None:
                if not timer.isActive():
                    timer.start()
            elif timer.isActive():
                timer.stop()

    def set_ab_point(self, which: str) -> None:
        if self.player is None:
            self._notify("このタブではA-B区間を設定できません")
            return
        position = max(0, self.player.position())
        # 100ms未満の区間は normalize_ab で無効になり、表示は
        # 区間ありなのにGIFが全体切り出しになるため弾く
        other = self.ab_b if which == "a" else self.ab_a
        if other is not None and 0 < abs(other - position) < 100:
            self._notify(
                "A-B区間が短すぎます（0.1秒以上空けてください）")
            return
        if which == "a":
            self.ab_a = position
            if self.ab_b is not None and self.ab_b <= position:
                # AがBを追い越したらBは無効。黙って逆転させない
                self.ab_b = None
                self.ab_repeat = False
                self._notify(
                    f"A点を {format_time(position)} にしました"
                    "（B点より後ろだったためB点を解除）")
            else:
                self._notify(
                    f"A点を {format_time(position)} にしました")
        else:
            if self.ab_a is not None and position <= self.ab_a:
                self._notify(
                    "B点はA点より後ろで設定してください"
                    f"（A点 {format_time(self.ab_a)}）")
                return
            self.ab_b = position
            self._notify(
                f"B点を {format_time(position)} にしました")
        if self.ab_range() is not None and not self.ab_repeat:
            # 区間がそろったらそのままリピートを始める
            self.ab_repeat = True
            self._notify(
                f"A-B区間 {format_time(self.ab_a)} - "
                f"{format_time(self.ab_b)} でリピートします"
                "（全体リピートより優先）")
        self._sync_ab_ui()
        if self.player is not None:
            # 既にB点より先で再生中なら次を待たずに戻す
            self._ab_loop_if_needed(self.player.position())

    def _ab_repeat_toggled(self, checked: bool) -> None:
        if checked and self.ab_range() is None:
            self.ab_repeat = False
            self._sync_ab_ui()
            self._notify(
                "A点とB点を設定してからA-Bリピートを"
                "オンにしてください")
            return
        self.ab_repeat = bool(checked)
        self._sync_ab_ui()
        if self.ab_repeat and self.player is not None:
            self._ab_loop_if_needed(self.player.position())
        self._notify("A-B区間リピートをオンにしました"
                     if self.ab_repeat else
                     "A-B区間リピートをオフにしました")

    def toggle_ab_repeat(self) -> None:
        self._ab_repeat_toggled(not self.ab_repeat)

    def clear_ab(self) -> None:
        if self.ab_a is None and self.ab_b is None:
            self._notify("A-B区間は設定されていません")
            return
        self.ab_a = self.ab_b = None
        self.ab_repeat = False
        self._sync_ab_ui()
        self._notify("A-B区間を解除しました")

    def _ab_loop_if_needed(self, position: int) -> bool:
        """B点到達でA点へ。全体リピートより優先。"""
        if self.player is None or not self.is_playing() \
                or getattr(self, "_seeking", False):
            # シークバードラッグ中は割り込まない（Bより後ろへ
            # ドラッグしてもA点へ戻され続けてしまう）
            return False
        target = ab_loop_target(
            position, self.ab_a, self.ab_b,
            enabled=self.ab_repeat,
            is_current=self._is_current_visible(),
            is_visible=self.isVisible())
        if target is None:
            return False
        self._ended = False
        self.player.setPosition(target)
        return True

    def _is_current_visible(self) -> bool:
        # ページは QStackedWidget へ入れると親がスタックへ
        # 付け替わるため、直接の親ではなく祖先からビューア
        # （current_page を持つもの）を探す。直接の親だけ見ると
        # 常に「表示中タブではない」になり、A-Bリピートも
        # 全体リピートの再開も一切効かなかった
        ancestor = self.parent()
        while ancestor is not None:
            if hasattr(ancestor, "current_page"):
                return ancestor.current_page() is self \
                    and self.isVisible() \
                    and ancestor.isVisible()
            ancestor = ancestor.parent()
        return False

    def _ab_timer_tick(self) -> None:
        if self.player is not None and self.is_playing():
            self._ab_loop_if_needed(self.player.position())

    def _restart_if_ended(self) -> bool:
        # EndOfMedia 時点で playbackState がまだ Playing の
        # バックエンドでも取りこぼさないよう状態では弾かない
        if self.player is None or getattr(self, "_seeking", False):
            return False
        duration = self.player.duration()
        if duration <= 0 or self.player.position() < duration:
            return False
        # A-B区間リピートが全体リピートより優先
        ab = self.ab_range() if self.ab_repeat else None
        if ab is not None:
            if not should_repeat_on_end(
                    True, is_current=self._is_current_visible(),
                    is_visible=self.isVisible()):
                return False
            start = ab[0]
        elif not should_repeat_on_end(
                self.repeat, is_current=self._is_current_visible(),
                is_visible=self.isVisible()):
            return False
        else:
            start = 0
        self._ended = False
        self.status.setText("")
        self.player.setPosition(start)
        self.player.play()
        return True

    def pause(self) -> None:
        if self.player is not None:
            self.player.pause()

    def stop_playback(self) -> bool:
        """停止: 再生を止めて先頭へ戻す（一時停止との違い）。

        A-B区間・全体リピートの設定は保持する（次に再生
        すると先頭から始まり、B点に来ればA-Bリピートが
        効く）。タブを閉じる stop() とは別で、ソースは
        解放しないので再生ボタンですぐ頭から再生できる。
        """
        if self.player is None:
            self._notify(
                "このタブでは停止できません"
                "（YouTube・再生不可の動画）")
            return False
        if self._gif_export is not None:
            # 切り出し終了時に「元の再生状態へ戻す」で
            # 勝手に再生が再開しないようにする
            self._gif_export["was_playing"] = False
        self.player.pause()
        self.player.setPosition(0)
        self._normalize.reset()
        self._ended = False
        # positionChanged が来ないバックエンドでも表示を
        # 先頭へそろえる
        seek = getattr(self, "seek", None)
        if seek is not None:
            seek.blockSignals(True)
            seek.setValue(0)
            seek.blockSignals(False)
        time_label = getattr(self, "time_label", None)
        if time_label is not None:
            time_label.setText(
                f"0:00 / {format_time(self.player.duration())}")
        play_btn = getattr(self, "play_btn", None)
        if play_btn is not None:
            play_btn.setText("再生")
        self.status.setText("停止しました（先頭に戻りました）")
        self._notify("動画を停止して先頭に戻しました")
        return True

    def is_playing(self) -> bool:
        return self.player is not None and \
            self.player.playbackState() == \
            QMediaPlayer.PlaybackState.PlayingState

    def stop(self) -> None:
        timer = getattr(self, "_ab_timer", None)
        if timer is not None:
            timer.stop()
        self._cancel_gif_export("タブを閉じたため")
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

    def forget_youtube_thumb(self, urls) -> bool:
        """キャッシュ削除に合わせて保持・取得中サムネイルを捨てる。"""
        if self.kind != "youtube" or not self.video_id:
            return False
        thumb_url = youtube_thumbnail_url(self.video_id)
        if thumb_url not in (urls or ()) and \
                self.url not in (urls or ()):
            return False
        self._thumb_generation += 1
        label = getattr(self, "thumb_label", None)
        if label is not None:
            label.clear()
            label.setText("サムネイル読み込み中…")
        self._load_youtube_thumb()
        return True

    def _load_youtube_thumb(self) -> None:
        thumb_url = youtube_thumbnail_url(self.video_id)
        generation = self._thumb_generation
        if self.cache_dir is not None:
            cached = image_cache_path(self.cache_dir, thumb_url)
            try:
                body = cached.read_bytes()
            except OSError:
                body = b""
            if body and self._set_thumb(body):
                return
        run_async(
            self, lambda: fetch(thumb_url, proxy=self.proxy),
            lambda r, g=generation: self._on_youtube_thumb(
                thumb_url, r, generation=g))

    def _set_thumb(self, body: bytes) -> bool:
        pixmap = QPixmap()
        if not body or not pixmap.loadFromData(body):
            return False
        self.thumb_label.setPixmap(pixmap.scaled(
            480, 360, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))
        return True

    def _on_youtube_thumb(self, thumb_url: str, result,
                          generation=None) -> None:
        if generation is not None and \
                generation != self._thumb_generation:
            return  # 取得中にキャッシュ削除で無効化された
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
            # （A-Bリピート中はA点から。終端のまま play しても
            # バックエンド次第で再生が始まらないことがある）
            ab = self.ab_range() if self.ab_repeat else None
            self.player.setPosition(ab[0] if ab else 0)
        self._ended = False
        self.player.play()

    def toggle_play(self) -> None:
        if self.player is None:
            return
        if self.player.playbackState() == \
                QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            # 終端で止まっていたら頭から（A-Bリピート中はA点）
            if self.player.duration() > 0 and \
                    self.player.position() >= self.player.duration():
                ab = self.ab_range() if self.ab_repeat else None
                self.player.setPosition(ab[0] if ab else 0)
            self.play()

    def _on_state(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_btn.setText("一時停止" if playing else "再生")

    def _on_position(self, position: int) -> None:
        if self._ab_loop_if_needed(position):
            position = self.ab_a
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
            # 飛んだ先の音量は別物なので推定を捨てる
            # （実効音量は保持し、そこから寄せ直す）
            self._normalize.reset()

    def _seek_value_changed(self, value: int) -> None:
        if not self._seeking and self.player is not None:
            self.player.setPosition(value)

    def _rate_changed(self, _index: int) -> None:
        rate = sanitize_rate(self.rate_combo.currentData())
        if self.player is not None:
            self.player.setPlaybackRate(rate)
        self._settings_changed()

    def _volume_changed(self, value: int) -> None:
        self.manual_volume = max(0.0, min(1.0, value / 100))
        if self.audio is not None:
            if self.volume_normalize:
                self.audio.setVolume(
                    self._normalize.manual_changed(
                        self.manual_volume))
            else:
                self.audio.setVolume(self.manual_volume)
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
                looping = self.repeat or (
                    self.ab_repeat and self.ab_range() is not None)
                self.status.setText(
                    "再生が終わりました" if not looping else
                    "再生が終わりました（リピートは表示中の"
                    "タブでのみ再開します）")

    def _on_error(self, _error, message: str) -> None:
        self.status.setText(
            f"再生エラー: {message or '不明'}"
            "（外部ブラウザで開くか保存して確認してください）")

    # --- GIF切り出し --------------------------------------------------
    # ffmpeg実行ファイルは同梱していない（QtMultimediaの
    # FFmpegプラグインはデコード専用）ため、別プレイヤーを
    # ミュートで回してQVideoSinkでフレームを取り、Pillowで
    # アニメーションGIFへ書く。

    def export_gif(self) -> None:
        if self.player is None:
            self._notify(
                "このタブではGIF切り出しできません"
                "（YouTube・再生不可の動画）")
            return
        if self._gif_export is not None:
            self._notify("GIF切り出し中です")
            return
        duration = self.player.duration()
        if duration <= 0:
            self._notify(
                "動画の長さがまだ分からないため切り出せません"
                "（読み込み完了後に試してください）")
            return
        ab = self.ab_range()
        start, end = ab if ab else (0, duration)
        dialog = QDialog(self)
        dialog.setWindowTitle("GIF切り出し")
        from .dialogutil import make_dialog_resizable
        make_dialog_resizable(dialog, minimum=(360, 200))
        form = QFormLayout(dialog)
        range_label = QLabel(
            f"{'A-B区間' if ab else '全体'} "
            f"{format_time(start)} - {format_time(end)}"
            f"（{format_time(end - start)}）", dialog)
        form.addRow("区間", range_label)
        fps_combo = QComboBox(dialog)
        for fps in GIF_FPS_CHOICES:
            fps_combo.addItem(f"{fps} fps", fps)
        fps_combo.setCurrentIndex(
            GIF_FPS_CHOICES.index(sanitize_gif_fps(self.gif_fps)))
        form.addRow("フレームレート", fps_combo)
        width_combo = QComboBox(dialog)
        for width in GIF_WIDTH_CHOICES:
            width_combo.addItem(
                "原寸（最大800px）" if width == 0
                else f"幅 {width}px", width)
        width_combo.setCurrentIndex(GIF_WIDTH_CHOICES.index(
            sanitize_gif_width(self.gif_width)))
        form.addRow("幅", width_combo)
        estimate = QLabel("", dialog)
        form.addRow("見込み", estimate)
        path_edit = QLineEdit(
            gif_filename(self.url, start, end), dialog)
        browse = QPushButton("参照…", dialog)
        browse.setAutoDefault(False)
        path_row = QHBoxLayout()
        path_row.addWidget(path_edit, 1)
        path_row.addWidget(browse)
        form.addRow("保存先", path_row)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.button(
            QDialogButtonBox.StandardButton.Ok).setText("切り出す")
        form.addRow(buttons)

        def refresh_estimate():
            fps = fps_combo.currentData()
            problem = gif_export_problem(start, end, fps)
            frames = len(gif_frame_timestamps(start, end, fps))
            estimate.setText(problem or f"{frames}フレーム")
            buttons.button(
                QDialogButtonBox.StandardButton.Ok).setEnabled(
                    not problem)

        fps_combo.currentIndexChanged.connect(
            lambda _i: refresh_estimate())
        refresh_estimate()

        def choose_path():
            path, _ = QFileDialog.getSaveFileName(
                dialog, "GIFを保存", path_edit.text(),
                "GIF画像 (*.gif)")
            if path:
                path_edit.setText(path)

        browse.clicked.connect(
            lambda _checked=False: choose_path())
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        path = path_edit.text().strip()
        if not path:
            self._notify("保存先が空のためGIF切り出しを中止しました")
            return
        if not path.lower().endswith(".gif"):
            path += ".gif"
        fps = sanitize_gif_fps(fps_combo.currentData())
        width = sanitize_gif_width(width_combo.currentData())
        self.gif_fps, self.gif_width = fps, width
        if self._on_gif_settings_changed is not None:
            self._on_gif_settings_changed(fps, width)
        problem = gif_export_problem(start, end, fps)
        if problem:
            self._notify(problem)
            return
        self._start_gif_export(
            path, gif_frame_timestamps(start, end, fps),
            fps, width)

    def _start_gif_export(self, path, timestamps, fps, width):
        try:
            from PySide6.QtMultimedia import (QAudioOutput,
                                              QVideoSink)
        except Exception as e:  # noqa: BLE001
            self._notify(f"GIF切り出しできません: {e}")
            return
        apply_media_proxy(self.proxy)
        player = QMediaPlayer(self)
        audio = QAudioOutput(player)
        audio.setMuted(True)
        audio.setVolume(0.0)  # 切り出しで音を出さない
        player.setAudioOutput(audio)
        sink = QVideoSink(player)
        player.setVideoSink(sink)
        progress = QProgressDialog(
            "GIF切り出し中…", "キャンセル", 0,
            len(timestamps), self)
        progress.setWindowTitle("GIF切り出し")
        progress.setWindowModality(
            Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        was_playing = self.is_playing()
        self.pause()
        state = {
            "player": player, "sink": sink,
            "progress": progress, "path": path,
            "timestamps": timestamps, "fps": fps,
            "width": width, "index": 0, "frames": [],
            "waiting": False, "done": False,
            "was_playing": was_playing, "size": None,
        }
        self._gif_export = state
        self.gif_btn.setEnabled(False)
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(8000)
        timer.timeout.connect(lambda: self._finish_gif_export(
            "フレーム取得がタイムアウトしました"))
        state["timer"] = timer
        sink.videoFrameChanged.connect(self._on_gif_frame)
        player.errorOccurred.connect(
            lambda _e, message: self._finish_gif_export(
                f"再生エラー: {message or '不明'}"))
        player.mediaStatusChanged.connect(
            self._on_gif_media_status)
        progress.canceled.connect(
            lambda: self._cancel_gif_export("キャンセルしました"))
        progress.show()
        timer.start()
        player.setSource(QUrl(self.url))

    def _on_gif_media_status(self, status) -> None:
        state = self._gif_export
        if state is None or state["done"]:
            return
        if status == QMediaPlayer.MediaStatus.LoadedMedia:
            self._seek_gif_frame()
        elif status == QMediaPlayer.MediaStatus.InvalidMedia:
            self._finish_gif_export(
                "この動画は読み込めませんでした"
                "（形式未対応か取得失敗）")

    def _seek_gif_frame(self) -> None:
        state = self._gif_export
        if state is None or state["done"]:
            return
        if state["index"] >= len(state["timestamps"]):
            self._write_gif()
            return
        state["waiting"] = True
        state["timer"].start()
        state["progress"].setValue(state["index"])
        state["progress"].setLabelText(
            f"GIF切り出し中… {state['index'] + 1} / "
            f"{len(state['timestamps'])} フレーム")
        state["player"].setPosition(
            state["timestamps"][state["index"]])
        state["player"].play()  # ミュート済み。フレーム取得用

    def _on_gif_frame(self, frame) -> None:
        state = self._gif_export
        if state is None or state["done"] or not state["waiting"]:
            return
        target = state["timestamps"][state["index"]]
        # シーク前の古いフレームを掴まないよう、時刻が
        # 目標付近まで進んだフレームだけ採用する
        frame_ms = frame.startTime() // 1000 \
            if frame.startTime() >= 0 else -1
        position = state["player"].position()
        if target > 0 and frame_ms < target - 250 \
                and position < target - 250:
            return
        try:
            image = frame.toImage()
        except Exception:  # noqa: BLE001
            return
        if image.isNull():
            return
        state["waiting"] = False
        state["player"].pause()
        if state["size"] is None:
            state["size"] = scaled_gif_size(
                image.width(), image.height(), state["width"])
        out_w, out_h = state["size"]
        if len(state["timestamps"]) * out_w * out_h > 60_000_000:
            self._finish_gif_export(
                "フレームの総量が大きすぎます"
                "（fpsか幅を下げてください）")
            return
        if (image.width(), image.height()) != (out_w, out_h):
            image = image.scaled(
                out_w, out_h,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(
            image.Format.Format_RGB888)
        rgb = bytes(image.constBits())[:out_w * out_h * 3] \
            if image.bytesPerLine() == out_w * 3 else b"".join(
                bytes(image.constBits())[
                    y * image.bytesPerLine():
                    y * image.bytesPerLine() + out_w * 3]
                for y in range(out_h))
        state["frames"].append((out_w, out_h, rgb))
        state["index"] += 1
        self._seek_gif_frame()

    def _write_gif(self) -> None:
        state = self._gif_export
        if state is None or state["done"]:
            return
        state["timer"].stop()
        state["writing"] = True
        # 書き出し自体は止められないのでキャンセルを消す
        # （中止と言ってファイルが残る食い違いを防ぐ）
        state["progress"].setCancelButton(None)
        state["progress"].setLabelText("GIFを書き出し中…")
        frames, fps, path = (state["frames"], state["fps"],
                             state["path"])
        from .videogif import write_gif
        run_async(
            self, lambda: write_gif(path, frames, fps),
            lambda size: self._finish_gif_export(
                "", saved=(path, size, len(frames))),
            on_error=lambda message: self._finish_gif_export(
                message))

    def _cancel_gif_export(self, reason: str) -> None:
        state = self._gif_export
        if state is None:
            return
        if state.get("writing"):
            # 書き出しフェーズは止められない。ここで「中止」
            # 表示にすると、後からファイルが完成するのに
            # 成功表示が出ず、同じ保存先へ二重書き出しもできる
            self._notify("GIFを書き出し中です（完了までお待ちください）")
            return
        self._finish_gif_export(reason)

    def _finish_gif_export(self, error: str,
                           saved=None) -> None:
        state = self._gif_export
        if state is None or state["done"]:
            return
        state["done"] = True
        self._gif_export = None
        state["timer"].stop()
        try:
            state["player"].stop()
            state["player"].setSource(QUrl())
        except RuntimeError:
            pass
        state["player"].deleteLater()
        state["progress"].close()
        gif_btn = getattr(self, "gif_btn", None)
        if gif_btn is not None:
            gif_btn.setEnabled(True)
        if saved is not None:
            path, size, count = saved
            message = (f"GIFを保存しました: {path}"
                       f"（{count}フレーム、{size:,}バイト）")
        else:
            message = f"GIF切り出しを中止しました（{error}）"
        self.status.setText(message)
        self._notify(message)
        if state["was_playing"] and self._is_current_visible():
            self.play()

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
                 volume_normalize: bool = False,
                 gif_fps: int = 10, gif_width: int = 480,
                 on_settings_changed=None,
                 on_gif_settings_changed=None, notify=None,
                 tab_wheel_provider=None, on_switch_viewer=None,
                 switch_target_available=None,
                 on_pages_changed=None, favorite_provider=None,
                 on_toggle_favorite=None):
        super().__init__(parent)
        self.proxy = proxy
        self.cache_dir = cache_dir
        self._open_external = open_external
        self.volume = sanitize_volume(volume)
        self.rate = sanitize_rate(rate)
        self.repeat = sanitize_repeat(repeat)
        self.volume_normalize = sanitize_volume_normalize(
            volume_normalize)
        self.gif_fps = sanitize_gif_fps(gif_fps)
        self.gif_width = sanitize_gif_width(gif_width)
        self._on_settings_changed = on_settings_changed
        self._on_gif_settings_changed = on_gif_settings_changed
        self._notify = notify
        # タブホイール設定（切替・方向反転・中クリック閉じ）
        self._tab_wheel_provider = tab_wheel_provider
        # 画像ビューアへの切り替え（本体が show_media_viewer を
        # 渡す）。単独利用では切り替え先が無いので無効表示
        self._on_switch_viewer = on_switch_viewer
        self._switch_target_available = switch_target_available
        self._on_pages_changed = on_pages_changed
        self._favorite_provider = favorite_provider
        self._on_toggle_favorite = on_toggle_favorite
        self._tab_wheel_remainder = 0.0
        self._tab_middle_candidate = None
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
        self.tabs.installEventFilter(self)
        self.stack = QStackedWidget(self)
        self.empty_label = QLabel(
            "動画サムネイルをクリックするとここで再生", self)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stack.addWidget(self.empty_label)

        self._in_window = False
        # 画像ビューアへの切り替えボタン（タブ行の右端側）。
        # フォーカスを持たせない（Space の再生/一時停止を
        # ボタンが奪わない。閉じるボタンと同じ作法）
        self.favorite_btn = QPushButton("☆ お気に入り", self)
        self.favorite_btn.setToolTip(
            "この動画をお気に入りに入れる／外す")
        self.favorite_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.favorite_btn.setAutoDefault(False)
        self.favorite_btn.setDefault(False)
        self.favorite_btn.clicked.connect(
            lambda _checked=False: self.toggle_current_favorite())
        self.switch_btn = QPushButton(
            switch_button_label("image"), self)
        self.switch_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.switch_btn.setAutoDefault(False)
        self.switch_btn.setDefault(False)
        self.switch_btn.clicked.connect(
            lambda _checked=False: self.request_switch_viewer())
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
        tab_row.addWidget(self.favorite_btn)
        tab_row.addWidget(self.switch_btn)
        tab_row.addWidget(self.window_btn)
        tab_row.addWidget(self.close_btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(tab_row)
        layout.addWidget(self.stack, 1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.refresh_switch_button()
        self.refresh_favorite_button()

    # --- 動画お気に入り ------------------------------------------
    def set_favorite_handlers(self, provider, on_toggle) -> None:
        self._favorite_provider = provider
        self._on_toggle_favorite = on_toggle
        self.refresh_favorite_button()

    def refresh_favorite_button(self) -> None:
        page = self.current_page() if hasattr(self, "tabs") else None
        if page is None:
            self.favorite_btn.setText("☆ お気に入り")
            self.favorite_btn.setEnabled(False)
            self.favorite_btn.setToolTip(
                "動画タブを開くとお気に入りに入れられます")
            return
        registered = False
        if self._favorite_provider is not None:
            try:
                registered = bool(self._favorite_provider(page.url))
            except Exception:  # noqa: BLE001
                registered = False
        self.favorite_btn.setEnabled(
            self._on_toggle_favorite is not None)
        self.favorite_btn.setText(
            "★ お気に入り済み" if registered else "☆ お気に入り")
        self.favorite_btn.setToolTip(
            "この動画をお気に入りから外す" if registered
            else "この動画をお気に入りに入れる")

    def toggle_current_favorite(self) -> bool | None:
        page = self.current_page()
        if page is None:
            if self._notify is not None:
                self._notify(
                    "動画タブを開いてからお気に入りに入れてください")
            return None
        if self._on_toggle_favorite is None:
            if self._notify is not None:
                self._notify("動画お気に入りは利用できません")
            return None
        result = self._on_toggle_favorite(
            page.url, video_title(page.url, limit=300),
            page.kind or "external")
        self.refresh_favorite_button()
        return result

    # --- 画像ビューアへの切り替えボタン --------------------------
    def set_switch_viewer_handler(self, handler, available=None,
                                  on_pages_changed=None) -> None:
        self._on_switch_viewer = handler
        self._switch_target_available = available
        if on_pages_changed is not None:
            self._on_pages_changed = on_pages_changed
        self.refresh_switch_button()

    def refresh_switch_button(self) -> None:
        available = True
        if self._switch_target_available is not None:
            try:
                available = bool(
                    self._switch_target_available("image"))
            except Exception:  # noqa: BLE001 — 判定失敗で落とさない
                available = False
        enabled, tooltip = switch_button_state(
            "image", available,
            has_handler=self._on_switch_viewer is not None)
        self.switch_btn.setEnabled(enabled)
        self.switch_btn.setToolTip(tooltip)

    def request_switch_viewer(self) -> bool:
        if self._on_switch_viewer is None:
            self.refresh_switch_button()
            return False
        shown = bool(self._on_switch_viewer("image"))
        self.refresh_switch_button()
        return shown

    def _notify_pages_changed(self) -> None:
        # 自分のボタンと、もう一方のビューアのボタン（こちらが
        # 切り替え先になる）の有効状態をそろえる
        self.refresh_switch_button()
        if self._on_pages_changed is not None:
            self._on_pages_changed()

    def forget_youtube_thumbs(self, urls) -> int:
        return sum(1 for page in self.pages
                   if page.forget_youtube_thumb(urls))

    def open_video(self, url: str) -> int:
        """動画をタブで開く（クリック起点なのでファイルは再生開始）。"""
        for i, page in enumerate(self.pages):
            if page.url == url:
                self.tabs.setCurrentIndex(i)
                page.play()
                self.refresh_favorite_button()
                self._notify_pages_changed()
                return i
        page = _VideoPage(
            self, url, proxy=self.proxy, cache_dir=self.cache_dir,
            open_external=self._open_external, volume=self.volume,
            rate=self.rate, repeat=self.repeat,
            volume_normalize=self.volume_normalize,
            gif_fps=self.gif_fps, gif_width=self.gif_width,
            on_settings_changed=self._page_settings_changed,
            on_gif_settings_changed=self._gif_settings_changed,
            notify=self._notify)
        self.pages.append(page)
        self.stack.addWidget(page)
        index = self.tabs.addTab(video_title(url))
        self.tabs.setTabToolTip(index, url)
        self.tabs.setCurrentIndex(index)
        self.stack.setCurrentWidget(page)
        page.play()
        self.refresh_favorite_button()
        self._notify_pages_changed()
        return index

    def _page_settings_changed(self, volume: float,
                               rate: float,
                               repeat: bool = False,
                               volume_normalize: bool = False) -> None:
        self.volume = sanitize_volume(volume)
        self.rate = sanitize_rate(rate)
        repeat = sanitize_repeat(repeat)
        volume_normalize = sanitize_volume_normalize(
            volume_normalize)
        if repeat != self.repeat:
            self.repeat = repeat
            # 全タブのボタン表示をそろえる（ドック／別窓／
            # タブ切替でも同じ設定）。再通知はしない
            for page in self.pages:
                page.set_repeat(repeat)
        if volume_normalize != self.volume_normalize:
            self.volume_normalize = volume_normalize
            for page in self.pages:
                page.set_volume_normalize(volume_normalize)
        if self._on_settings_changed is not None:
            self._on_settings_changed(
                self.volume, self.rate, self.repeat,
                self.volume_normalize)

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
                self.volume, self.rate, self.repeat,
                self.volume_normalize)
        return self.repeat

    def toggle_repeat(self) -> bool:
        return self.set_repeat(not self.repeat)

    def set_volume_normalize(self, enabled: bool, *,
                             report: bool = True) -> bool:
        """メニュー／keyconf／設定からの切替。全タブへ同期。"""
        enabled = sanitize_volume_normalize(enabled)
        changed = enabled != self.volume_normalize
        self.volume_normalize = enabled
        for page in self.pages:
            page.set_volume_normalize(enabled)
        if changed and report and \
                self._on_settings_changed is not None:
            self._on_settings_changed(
                self.volume, self.rate, self.repeat,
                self.volume_normalize)
        return self.volume_normalize

    def toggle_volume_normalize(self) -> bool:
        return self.set_volume_normalize(
            not self.volume_normalize)

    def _gif_settings_changed(self, fps: int, width: int) -> None:
        self.gif_fps = sanitize_gif_fps(fps)
        self.gif_width = sanitize_gif_width(width)
        for page in self.pages:
            page.gif_fps, page.gif_width = \
                self.gif_fps, self.gif_width
        if self._on_gif_settings_changed is not None:
            self._on_gif_settings_changed(
                self.gif_fps, self.gif_width)

    def set_gif_settings(self, fps: int, width: int) -> None:
        """設定画面OK後の反映（保存は設定側で済んでいる）。"""
        self.gif_fps = sanitize_gif_fps(fps)
        self.gif_width = sanitize_gif_width(width)
        for page in self.pages:
            page.gif_fps, page.gif_width = \
                self.gif_fps, self.gif_width

    def _ab_page(self):
        page = self.current_page()
        if page is None or page.player is None:
            if self._notify is not None:
                self._notify(
                    "動画タブを開いてからA-B区間を"
                    "操作してください")
            return None
        return page

    def set_ab_point(self, which: str) -> None:
        page = self._ab_page()
        if page is not None:
            page.set_ab_point(which)

    def set_ab_point_a(self) -> None:
        self.set_ab_point("a")

    def set_ab_point_b(self) -> None:
        self.set_ab_point("b")

    def toggle_ab_repeat(self) -> None:
        page = self._ab_page()
        if page is not None:
            page.toggle_ab_repeat()

    def clear_ab(self) -> None:
        page = self._ab_page()
        if page is not None:
            page.clear_ab()

    def export_gif(self) -> None:
        page = self._ab_page()
        if page is not None:
            page.export_gif()

    def stop_playback(self) -> None:
        page = self.current_page()
        if page is None:
            if self._notify is not None:
                self._notify(
                    "動画タブを開いてから停止してください")
            return
        page.stop_playback()

    def _on_tab_changed(self, index: int) -> None:
        # 見ていないタブの音を出さない
        for i, page in enumerate(self.pages):
            if i != index:
                page.pause()
        if 0 <= index < len(self.pages):
            self.stack.setCurrentWidget(self.pages[index])
        else:
            self.stack.setCurrentWidget(self.empty_label)
        if hasattr(self, "favorite_btn"):
            self.refresh_favorite_button()

    def _on_tab_moved(self, from_index: int, to_index: int) -> None:
        self.pages = reorder(self.pages, from_index, to_index)

    def _tab_wheel(self) -> tuple[bool, bool, bool]:
        if self._tab_wheel_provider is not None:
            try:
                enabled, reverse, middle = \
                    self._tab_wheel_provider()
                return bool(enabled), bool(reverse), bool(middle)
            except Exception:  # noqa: BLE001
                pass
        return True, False, True

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        # タブバー上のホイール切替・中クリックで閉じる
        # （画像ビューア・本体タブと揃える。設定オフでも
        # 中クリックは消費して Qt 既定の閉じを止める）
        if obj is self.tabs:
            if event.type() == QEvent.Type.MouseMove \
                    and not event.buttons() & \
                    Qt.MouseButton.MiddleButton:
                # バー外で解放済みの古い中クリック候補を捨てる
                self._tab_middle_candidate = None
            if event.type() == QEvent.Type.Wheel:
                if event.modifiers() & (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.ShiftModifier
                        | Qt.KeyboardModifier.MetaModifier
                        | Qt.KeyboardModifier.AltModifier):
                    return False
                angle = event.angleDelta()
                pixel = event.pixelDelta()
                if abs(angle.x()) > abs(angle.y()) or \
                        abs(pixel.x()) > abs(pixel.y()):
                    return False
                enabled, reverse, _middle = self._tab_wheel()
                if not enabled:
                    return False
                from .tabwheel import wheel_tab_steps
                steps, self._tab_wheel_remainder = wheel_tab_steps(
                    angle.y(), pixel.y(),
                    self._tab_wheel_remainder, reverse=reverse)
                if steps and self.pages:
                    index = max(0, min(
                        len(self.pages) - 1,
                        self.tabs.currentIndex() + steps))
                    self.tabs.setCurrentIndex(index)
                return True
            # Resize/Paint 等では button() が無い（起動時クラッシュ）
            if event.type() in (QEvent.Type.MouseButtonPress,
                                QEvent.Type.MouseButtonRelease,
                                QEvent.Type.MouseButtonDblClick) and \
                    event.button() == Qt.MouseButton.MiddleButton:
                index = self.tabs.tabAt(
                    event.position().toPoint())
                if event.type() == QEvent.Type.MouseButtonPress:
                    if index < 0:
                        return False
                    self._tab_middle_candidate = \
                        self.pages[index] \
                        if 0 <= index < len(self.pages) else None
                    return True
                if event.type() == QEvent.Type.MouseButtonRelease:
                    candidate = self._tab_middle_candidate
                    self._tab_middle_candidate = None
                    if index < 0:
                        return candidate is not None
                    if candidate is not None and \
                            index < len(self.pages) and \
                            self.pages[index] is candidate and \
                            self._tab_wheel()[2]:
                        self.close_tab(index)
                    return True
                if event.type() == QEvent.Type.MouseButtonDblClick:
                    return index >= 0
        return super().eventFilter(obj, event)

    def close_tab(self, index: int) -> None:
        if not 0 <= index < len(self.pages):
            return
        page = self.pages.pop(index)
        page.stop()
        self.stack.removeWidget(page)
        page.deleteLater()
        self.tabs.removeTab(index)
        self._on_tab_changed(self.tabs.currentIndex())
        self._notify_pages_changed()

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

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        # 隠れている間に画像タブが増減していたらボタンの
        # 有効状態を合わせ直す
        self.refresh_switch_button()
        self.refresh_favorite_button()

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
        if event.key() == Qt.Key.Key_S and not event.modifiers():
            # 速度コンボの頭文字選択等を奪わない
            from PySide6.QtWidgets import QApplication
            if not isinstance(QApplication.focusWidget(),
                              QComboBox):
                self.stop_playback()
                return
        if event.key() in (Qt.Key.Key_I, Qt.Key.Key_O) \
                and not event.modifiers():
            from PySide6.QtWidgets import QApplication
            if not isinstance(QApplication.focusWidget(),
                              QComboBox):
                self.set_ab_point(
                    "a" if event.key() == Qt.Key.Key_I else "b")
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
            menu.addAction("動画をブラウザで開く", page._external)
            menu.addAction(
                "URLをコピー",
                lambda: QGuiApplication.clipboard().setText(page.url))
            fav_act = menu.addAction("この動画をお気に入りに入れる")
            fav_act.setCheckable(True)
            registered = False
            if self._favorite_provider is not None:
                try:
                    registered = bool(
                        self._favorite_provider(page.url))
                except Exception:  # noqa: BLE001
                    registered = False
            fav_act.setChecked(registered)
            fav_act.setEnabled(self._on_toggle_favorite is not None)
            fav_act.triggered.connect(
                lambda _checked=False:
                self.toggle_current_favorite())
            if page.kind != "youtube":
                menu.addAction("動画を保存…", page.save_video)
            repeat_act = menu.addAction("リピート再生")
            repeat_act.setCheckable(True)
            repeat_act.setChecked(self.repeat)
            repeat_act.triggered.connect(
                lambda checked=False: self.set_repeat(checked))
            if page.kind != "youtube":
                normalize_act = menu.addAction(
                    "音量差を均す（ボリュームノーマライズ）")
                normalize_act.setCheckable(True)
                normalize_act.setChecked(self.volume_normalize)
                normalize_act.setEnabled(
                    QAudioBufferOutput is not None)
                if QAudioBufferOutput is None:
                    normalize_act.setToolTip(
                        "この環境では音声レベル監視が使えないため"
                        "効きません（手動音量のままです）")
                normalize_act.triggered.connect(
                    lambda checked=False:
                    self.set_volume_normalize(checked))
            if page.kind != "youtube":
                menu.addAction(
                    "停止（先頭に戻す） (S)",
                    lambda _c=False: page.stop_playback())
                menu.addSeparator()
                menu.addAction(
                    "A点を設定 (I)",
                    lambda _c=False: page.set_ab_point("a"))
                menu.addAction(
                    "B点を設定 (O)",
                    lambda _c=False: page.set_ab_point("b"))
                ab_act = menu.addAction("A-B区間リピート")
                ab_act.setCheckable(True)
                ab_act.setChecked(page.ab_repeat)
                ab_act.setEnabled(page.ab_range() is not None)
                ab_act.triggered.connect(
                    lambda checked=False:
                    page._ab_repeat_toggled(checked))
                menu.addAction(
                    "A-B区間を解除",
                    lambda _c=False: page.clear_ab())
                menu.addAction(
                    "A-B区間をGIFに切り出し…",
                    lambda _c=False: page.export_gif())
            menu.addSeparator()
        switch = menu.addAction(
            f"{switch_button_label('image')}切り替え",
            lambda _checked=False: self.request_switch_viewer())
        switch.setEnabled(self.switch_btn.isEnabled())
        switch.setToolTip(self.switch_btn.toolTip())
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
