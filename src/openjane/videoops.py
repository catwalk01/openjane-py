"""動画プレイヤー起動と動画サムネイル取得（MainWindowミックスイン）。

サムネイル:
- YouTube は公式サムネイル画像を画像サムネイルと同じ経路
  （非同期・VwCache・上限）で取る（popupops 側）。
- 動画ファイルは QMediaPlayer をミュート（音量0＋ミュート）で
  使い、最初のフレームだけ取って止める。表示中のレス分だけ・
  同時2件まで・全体で待ち行列上限あり。取得できなければ
  理由付きプレースホルダを出す（空白にしない）。
  フレームは VwCache に PNG で残し、次回は取得しない。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QPainter, QPixmap, QPolygon

from .image_viewer import clamp_geometry, image_cache_path
from .video import video_thumbnail_resource, video_title
from .video_player import (VideoPlayerDialog, VideoPlayerWidget,
                           apply_media_proxy)

# 動画サムネイル上限の既定（設定 thumbnail_video_limit で変更可）
from .thumblimits import DEFAULT_VIDEO_LIMIT

MAX_VIDEO_THUMBS = DEFAULT_VIDEO_LIMIT
# 同時に走らせるフレーム取得（プレイヤー生成）の上限
MAX_CAPTURE_ACTIVE = 2
# 待ち行列の上限の下限（動画上限が大きいときはそちらへ追随。
# 超えた分はプレースホルダ表示）
from .thumblimits import MIN_VIDEO_QUEUE

MAX_CAPTURE_QUEUE = MIN_VIDEO_QUEUE
CAPTURE_TIMEOUT_MS = 10000


def draw_play_badge(pixmap: QPixmap) -> QPixmap:
    """サムネイル中央に再生ボタン（▶）を重ねる。"""
    if pixmap.isNull():
        return pixmap
    result = QPixmap(pixmap)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    cx, cy = result.width() // 2, result.height() // 2
    radius = max(14, min(30, min(result.width(),
                                 result.height()) // 5))
    painter.setBrush(QColor(0, 0, 0, 140))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(cx - radius, cy - radius,
                        radius * 2, radius * 2)
    painter.setBrush(QColor(255, 255, 255, 235))
    painter.drawPolygon(QPolygon([
        QPoint(cx - radius // 3, cy - radius // 2),
        QPoint(cx - radius // 3, cy + radius // 2),
        QPoint(cx + radius * 2 // 3, cy),
    ]))
    painter.end()
    return result


class VideoOpsMixin:
    # --- プレイヤー起動 ------------------------------------------------

    def _ensure_video_player(self) -> VideoPlayerWidget:
        player = getattr(self, "_video_player", None)
        if player is None:
            player = self._video_player = VideoPlayerWidget(
                self,
                proxy=self.settings.proxy_url,
                cache_dir=self._image_cache_dir(),
                open_external=self.open_external,
                volume=self.settings.video_volume,
                rate=self.settings.video_rate,
                repeat=self.settings.video_repeat,
                volume_normalize=getattr(
                    self.settings, "video_volume_normalize", False),
                gif_fps=self.settings.video_gif_fps,
                gif_width=self.settings.video_gif_width,
                on_settings_changed=self._save_video_settings,
                on_gif_settings_changed=self._save_gif_settings,
                notify=lambda msg: self.statusBar().showMessage(msg),
                tab_wheel_provider=self.tab_wheel_provider,
                favorite_provider=lambda url:
                    self._video_favorites_store().contains(url),
                on_toggle_favorite=self._toggle_video_favorite)
        return player

    def _save_video_config(self, what: str) -> bool:
        """config 保存。失敗しても例外で操作自体を止めない。

        値は settings 上に残るので、次の保存（位置・音量・
        終了時）で一緒に書かれる。成功メッセージで失敗を
        上書きしないよう、呼び出し側は戻り値で文面を分ける。
        """
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            self.statusBar().showMessage(
                f"{what}を保存できませんでした: {e}")
            return False
        return True

    def _sync_video_repeat_action(self) -> None:
        action = getattr(self, "video_repeat_action", None)
        if action is not None:
            action.setChecked(self.settings.video_repeat is True)

    def _sync_video_volume_normalize_action(self) -> None:
        action = getattr(
            self, "video_volume_normalize_action", None)
        if action is not None:
            action.setChecked(
                getattr(self.settings,
                        "video_volume_normalize", False) is True)

    def _save_video_settings(self, volume: float,
                             rate: float,
                             repeat: bool = False,
                             volume_normalize: bool = False) -> None:
        self.settings.video_volume = volume
        self.settings.video_rate = rate
        self.settings.video_repeat = repeat is True
        self.settings.video_volume_normalize = \
            volume_normalize is True
        self._sync_video_repeat_action()
        self._sync_video_volume_normalize_action()
        # 音量スライダーのドラッグで config を書き続けない
        timer = getattr(self, "_video_settings_timer", None)
        if timer is None:
            timer = self._video_settings_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(500)
            timer.timeout.connect(
                lambda: self._save_video_config(
                    "動画プレイヤー設定（音量・速度・リピート・音量均一化）"))
        timer.start()

    def toggle_video_repeat_action(self) -> None:
        """表示メニュー／keyconf／ジェスチャ用リピート切替。

        プレイヤーが無くても設定として切り替えて保存する
        （次に動画を開いたときから効く）。開いていれば
        全タブのボタンと同期し、終端で止まっている表示中
        タブはオンにした時点で頭から再生する。
        """
        player = getattr(self, "_video_player", None)
        if player is not None:
            on = player.toggle_repeat()
            # 保存は _save_video_settings の遅延保存に乗る。
            # 終了直前でも取りこぼさないよう即時保存もする
            saved = self._save_video_config("動画リピート設定")
        else:
            on = not (self.settings.video_repeat is True)
            self.settings.video_repeat = on
            self._sync_video_repeat_action()
            saved = self._save_video_config("動画リピート設定")
        if saved:
            self.statusBar().showMessage(
                "動画リピート再生をオンにしました"
                "（終了したら頭から自動再生）" if on else
                "動画リピート再生をオフにしました")

    def toggle_video_volume_normalize_action(self) -> None:
        """表示メニュー／keyconf／ジェスチャ用切替。

        プレイヤーが無くても設定として切り替えて保存する
        （次に動画を開いたときから効く）。
        """
        player = getattr(self, "_video_player", None)
        if player is not None:
            on = player.toggle_volume_normalize()
            saved = self._save_video_config("動画音量均一化設定")
        else:
            on = not (getattr(
                self.settings, "video_volume_normalize", False)
                is True)
            self.settings.video_volume_normalize = on
            self._sync_video_volume_normalize_action()
            saved = self._save_video_config("動画音量均一化設定")
        if saved:
            self.statusBar().showMessage(
                "動画の音量均一化をオンにしました"
                "（再生しながら緩やかに調整します）" if on else
                "動画の音量均一化をオフにしました"
                "（手動音量に戻ります）")

    def _save_gif_settings(self, fps: int, width: int) -> None:
        self.settings.video_gif_fps = fps
        self.settings.video_gif_width = width
        self._save_video_config("GIF切り出し設定")

    def _video_ab_action(self, method: str) -> None:
        player = getattr(self, "_video_player", None)
        if player is None or not player.pages:
            self.statusBar().showMessage(
                "動画タブを開いてからA-B区間を操作してください")
            return
        if not player.isVisible():
            # 隠れたプレイヤーへキー/ジェスチャで区間を設定
            # すると、覚えのない区間リピートが後で効く
            self.statusBar().showMessage(
                "動画プレイヤーを表示してからA-B区間を"
                "操作してください")
            return
        getattr(player, method)()

    def video_ab_set_a_action(self) -> None:
        self._video_ab_action("set_ab_point_a")

    def video_ab_set_b_action(self) -> None:
        self._video_ab_action("set_ab_point_b")

    def video_ab_repeat_toggle_action(self) -> None:
        self._video_ab_action("toggle_ab_repeat")

    def video_ab_clear_action(self) -> None:
        self._video_ab_action("clear_ab")

    def video_gif_export_action(self) -> None:
        self._video_ab_action("export_gif")

    def video_stop_action(self) -> None:
        player = getattr(self, "_video_player", None)
        if player is None or not player.pages:
            self.statusBar().showMessage(
                "動画タブを開いてから停止してください")
            return
        if not player.isVisible():
            self.statusBar().showMessage(
                "動画プレイヤーを表示してから停止してください")
            return
        player.stop_playback()

    def apply_video_repeat_setting(self) -> None:
        """設定画面OK後の反映（保存は設定側で済んでいる）。

        終端で止まっている動画を勝手に再生し直さない
        （次に終わったときからリピートする）。
        """
        self._sync_video_repeat_action()
        self._sync_video_volume_normalize_action()
        player = getattr(self, "_video_player", None)
        if player is not None:
            player.set_repeat(
                self.settings.video_repeat is True,
                restart_if_ended=False, report=False)
            player.set_volume_normalize(
                getattr(self.settings,
                        "video_volume_normalize", False) is True,
                report=False)
            player.set_gif_settings(
                self.settings.video_gif_fps,
                self.settings.video_gif_width)

    def _ensure_video_dialog(self, player):
        dialog = getattr(self, "_video_dialog", None)
        if dialog is None:
            dialog = self._video_dialog = VideoPlayerDialog(
                self, viewer=player)
            from PySide6.QtGui import QGuiApplication
            screens = [(scr.availableGeometry().x(),
                        scr.availableGeometry().y(),
                        scr.availableGeometry().width(),
                        scr.availableGeometry().height())
                       for scr in QGuiApplication.screens()]
            geometry = clamp_geometry(
                self.settings.video_viewer_geometry, screens)
            if geometry is not None:
                dialog.setGeometry(*geometry)
            dialog._saved_geometry_values = \
                list(self.settings.video_viewer_geometry or [])
            dialog._shown_geometry_values = \
                list(geometry) if geometry is not None else None
            if self.settings.video_viewer_always_on_top:
                dialog.set_always_on_top(True)

            def save_geometry(values):
                self.settings.video_viewer_geometry = values
                self._save_video_config("動画プレイヤーの位置・サイズ")

            def save_top(on):
                self.settings.video_viewer_always_on_top = on
                self._save_video_config("動画プレイヤーの最前面設定")

            dialog._on_geometry_changed = save_geometry
            dialog._on_always_on_top_changed = save_top
        elif player.parent() is not dialog:
            dialog.viewer = player
            dialog.layout().addWidget(player)
        return dialog


    # --- 動画お気に入り --------------------------------------------
    def _video_favorites_store(self):
        store = getattr(self, "_video_favorites", None)
        if store is None:
            from .videofavorites import VideoFavoritesStore
            store = self._video_favorites = VideoFavoritesStore(
                getattr(self, "config_dir", None))
        return store

    def _toggle_video_favorite(self, url, title="", kind="external"):
        store = self._video_favorites_store()
        try:
            registered = store.toggle(url, title=title, kind=kind)
        except ValueError as e:
            self.statusBar().showMessage(str(e))
            return store.contains(url)
        error = store.save()
        if error:
            self.statusBar().showMessage(
                f"動画お気に入りを保存できませんでした: {error}")
        else:
            self.statusBar().showMessage(
                "この動画をお気に入りに入れました" if registered
                else "この動画をお気に入りから外しました")
        dialog = getattr(self, "_video_favorites_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.reload()
        if registered and not error:
            # タイトル・サムネイルを補完する（取得できなくても
            # 登録自体は成立し、一覧ではプレースホルダ表示）
            self._backfill_video_favorite_metadata([url])
        return registered

    # --- 動画お気に入りのタイトル・サムネイル補完 ----------------
    def _favorite_pixmap_png(self, pixmap) -> bytes:
        if pixmap is None or pixmap.isNull():
            return b""
        # お気に入り保存用は表示サイズ設定と独立した固定上限
        max_w, max_h = 320, 180
        if pixmap.width() > max_w or pixmap.height() > max_h:
            pixmap = pixmap.scaled(
                max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        from PySide6.QtCore import QBuffer, QIODevice
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if not pixmap.save(buffer, "PNG"):
            return b""
        return bytes(buffer.data())

    def _save_favorite_metadata(self, url, title="", pixmap=None,
                                body=b"") -> None:
        store = self._video_favorites_store()
        if store.get(url) is None:
            return  # 取得中に解除された分を復活させない
        changed = False
        if title:
            changed = store.set_title(url, title) or changed
        data = body or self._favorite_pixmap_png(pixmap)
        if data:
            # 画像として読めるものだけ保存する
            probe = QPixmap()
            if probe.loadFromData(data):
                changed = store.set_thumbnail(
                    url, self._favorite_pixmap_png(probe)) or changed
        if changed:
            error = store.save()
            if error:
                self.statusBar().showMessage(
                    f"動画お気に入りを保存できませんでした: {error}")
                return
            dialog = getattr(
                self, "_video_favorites_dialog", None)
            if dialog is not None and dialog.isVisible():
                dialog.reload()

    def _favorite_needs_metadata(self, entry) -> bool:
        if entry is None:
            return False
        if not entry.thumb:
            return True
        from .video import classify_video_url
        kind, video_id = classify_video_url(entry.url)
        return kind == "youtube" and entry.title in (
            "", f"YouTube {video_id}")

    def _backfill_video_favorite_metadata(self, urls=None) -> None:
        store = self._video_favorites_store()
        attempted = getattr(self, "_fav_meta_attempted", None)
        if attempted is None:
            attempted = self._fav_meta_attempted = set()
        if urls is None:
            # 失敗した補完を一覧を開くたび再試行しない
            # （次回起動・再登録で再試行する）
            targets = [e.url for e in store.entries()
                       if self._favorite_needs_metadata(e)
                       and e.url not in attempted]
        else:
            targets = [u for u in urls
                       if self._favorite_needs_metadata(
                           store.get(u))]
        queue = getattr(self, "_fav_meta_queue", None)
        if queue is None:
            queue = self._fav_meta_queue = []
            self._fav_meta_active = set()
        if urls is not None:
            attempted.difference_update(targets)
        for url in targets:
            if url not in queue and \
                    url not in self._fav_meta_active:
                queue.append(url)
        self._pump_favorite_metadata()

    def _pump_favorite_metadata(self) -> None:
        # 同期完了（キャッシュ命中・外部動画・同期例外）の
        # _finish から再入する。件数分だけ再帰が深くならない
        # よう、実行中なら外側のループに任せる
        if getattr(self, "_fav_meta_pumping", False):
            return
        self._fav_meta_pumping = True
        try:
            queue = getattr(self, "_fav_meta_queue", None) or []
            active = getattr(self, "_fav_meta_active", None)
            if active is None:
                active = self._fav_meta_active = set()
            while queue and len(active) < 2:
                url = queue.pop(0)
                entry = self._video_favorites_store().get(url)
                if not self._favorite_needs_metadata(entry):
                    continue
                active.add(url)
                try:
                    self._fetch_favorite_metadata(url, entry.kind)
                except Exception:  # noqa: BLE001
                    # 同期例外で同時実行枠を漏らすと以後の補完が
                    # 全部止まる。失敗として枠を返して次へ進む
                    self._finish_favorite_metadata(url)
        finally:
            self._fav_meta_pumping = False

    def _finish_favorite_metadata(self, url) -> None:
        attempted = getattr(self, "_fav_meta_attempted", None)
        if attempted is None:
            attempted = self._fav_meta_attempted = set()
        attempted.add(url)
        active = getattr(self, "_fav_meta_active", None)
        if active is not None:
            active.discard(url)
        self._pump_favorite_metadata()

    def _fetch_favorite_metadata(self, url, kind) -> None:
        from .video import classify_video_url, youtube_thumbnail_url
        real_kind, video_id = classify_video_url(url)
        kind = real_kind or kind
        cache_dir = self._image_cache_dir() \
            if hasattr(self, "_image_cache_dir") else None
        # 既存キャッシュがあれば通信・再生なしで取り込む
        if cache_dir is not None:
            cache_key = youtube_thumbnail_url(video_id) \
                if kind == "youtube" else url + "#video-thumb"
            try:
                body = image_cache_path(
                    cache_dir, cache_key).read_bytes()
            except OSError:
                body = b""
            if body:
                self._save_favorite_metadata(url, body=body)
                entry = self._video_favorites_store().get(url)
                if not self._favorite_needs_metadata(entry):
                    self._finish_favorite_metadata(url)
                    return
                if kind != "youtube":
                    self._finish_favorite_metadata(url)
                    return
                # YouTubeはタイトルだけ続けて取る
        if kind == "youtube" and video_id:
            from urllib.parse import quote
            from .asyncutil import run_async
            from .net import fetch
            proxy = getattr(self.settings, "proxy_url", "")
            thumb_url = youtube_thumbnail_url(video_id)
            oembed = ("https://www.youtube.com/oembed?url="
                      + quote(url, safe="") + "&format=json")

            def work():
                title = ""
                result = fetch(oembed, proxy=proxy, timeout=15)
                if result.status == 200:
                    try:
                        import json
                        title = str(json.loads(
                            result.body.decode("utf-8"))
                            .get("title") or "")
                    except (ValueError, UnicodeDecodeError,
                            AttributeError):
                        title = ""
                thumb = fetch(thumb_url, proxy=proxy, timeout=15)
                return title, thumb.body \
                    if thumb.status == 200 else b""

            def done(result):
                title, body = result
                self._save_favorite_metadata(
                    url, title=title, body=body)
                self._finish_favorite_metadata(url)

            run_async(self, work, done,
                      on_error=lambda _e:
                      self._finish_favorite_metadata(url))
            return
        if kind == "file":
            self._capture_favorite_frame(url)
            return
        self._finish_favorite_metadata(url)

    def _capture_favorite_frame(self, url) -> None:
        """ミュートで1フレームだけ取り、お気に入りへ保存する。"""
        try:
            from PySide6.QtMultimedia import (
                QAudioOutput, QMediaPlayer, QVideoSink)
        except Exception:  # noqa: BLE001
            self._finish_favorite_metadata(url)
            return
        apply_media_proxy(self.settings.proxy_url)
        player = QMediaPlayer(self)
        audio = QAudioOutput(player)
        audio.setMuted(True)
        audio.setVolume(0.0)
        player.setAudioOutput(audio)
        sink = QVideoSink(player)
        player.setVideoSink(sink)
        state = {"done": False}

        def finish(pixmap=None):
            if state["done"]:
                return
            state["done"] = True
            try:
                player.stop()
                player.setSource(QUrl())
            except RuntimeError:
                pass
            player.deleteLater()
            if pixmap is not None:
                self._save_favorite_metadata(url, pixmap=pixmap)
            self._finish_favorite_metadata(url)

        def on_frame(frame):
            try:
                image = frame.toImage()
            except Exception:  # noqa: BLE001
                return
            if not image.isNull():
                finish(QPixmap.fromImage(image))

        def on_status(status):
            if status == QMediaPlayer.MediaStatus.LoadedMedia:
                duration = player.duration()
                if duration > 2000:
                    player.setPosition(min(1000, duration // 10))
                player.play()
            elif status == QMediaPlayer.MediaStatus.InvalidMedia:
                finish()

        sink.videoFrameChanged.connect(on_frame)
        player.errorOccurred.connect(
            lambda _e, _m: finish())
        player.mediaStatusChanged.connect(on_status)
        QTimer.singleShot(CAPTURE_TIMEOUT_MS, lambda: finish())
        player.setSource(QUrl(url))

    def toggle_current_video_favorite_action(self) -> None:
        player = getattr(self, "_video_player", None)
        if player is None or not getattr(player, "pages", None):
            self.statusBar().showMessage(
                "動画タブを開いてからお気に入りに入れてください")
            return
        self._wire_video_player(player)
        player.toggle_current_favorite()

    def show_video_favorites_action(self) -> None:
        dialog = getattr(self, "_video_favorites_dialog", None)
        if dialog is None:
            from .videofavdialog import VideoFavoritesDialog
            def _changed():
                player = getattr(self, "_video_player", None)
                if player is not None and hasattr(
                        player, "refresh_favorite_button"):
                    player.refresh_favorite_button()
            dialog = self._video_favorites_dialog = \
                VideoFavoritesDialog(
                    self, store=self._video_favorites_store(),
                    open_url=self.open_video_player,
                    on_changed=_changed,
                    status_message=lambda m:
                    self.statusBar().showMessage(m),
                    mosaic_needed=lambda url:
                    self._image_mosaic_needed(url)
                    if hasattr(self, "_image_mosaic_needed")
                    else False,
                    reveal_mosaic=lambda url:
                    self._reveal_image_mosaic(url)
                    if hasattr(self, "_reveal_image_mosaic")
                    else False)
        # 既存登録分もタイトル・サムネイルを可能な範囲で補完
        self._backfill_video_favorite_metadata()
        dialog.reload()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _wire_video_player(self, player) -> None:
        def close_player():
            # 実体のいる場所だけを閉じる。空の別窓が残って
            # いても、ドックの動画を閉じずに空窓だけ閉じて
            # 「閉じた」ことにはしない
            dialog = getattr(self, "_video_dialog", None)
            if dialog is not None and dialog.isVisible() and \
                    player.parent() is dialog:
                dialog.close()
            elif self.viewer_dock.isVisible() and \
                    player.parent() is self.viewer_dock:
                self.viewer_dock.hide()
            elif dialog is not None and dialog.isVisible() and \
                    player.parent() is not dialog:
                dialog.hide()  # 空の窓枠だけ片付ける

        if hasattr(player, "set_favorite_handlers"):
            player.set_favorite_handlers(
                lambda url:
                    self._video_favorites_store().contains(url),
                self._toggle_video_favorite)
        player.on_close_requested = close_player
        player.on_window_toggle_requested = \
            self.toggle_video_window
        self._wire_media_viewer_switch(player)

    def _show_video_in_window(self, player, *, resume=False):
        was_in_dock = player.parent() is self.viewer_dock
        dialog = self._ensure_video_dialog(player)
        player.show()  # 退避時の hide() を残さない
        player.set_window_mode(True)
        if was_in_dock and self.viewer_dock.isVisible():
            # ドック側に空のビューア枠を残さない。画像ビューアが
            # ドックにいる場合はそちらを隠さない（was_in_dock判定）
            self.viewer_dock.hide()
        dialog.show_player()
        player.setFocus()
        if resume:
            player.resume_current()
        return dialog

    def _show_video_in_dock(self, player, *, resume=False):
        if player.parent() is not self.viewer_dock:
            # 画像ビューアがドックにいれば退避してから付け替える
            self._park_viewer_dock_widget(keep=player)
            self.viewer_dock.setWidget(player)
            player.show()  # 退避時の hide() を残さない
        dialog = getattr(self, "_video_dialog", None)
        if dialog is not None:
            dialog.hide()
            if dialog.isFullScreen():
                # 全画面は一時的な表示。次に別窓へ戻したとき
                # 全画面で復活しないよう落としておく
                dialog.setWindowState(
                    dialog.windowState()
                    & ~Qt.WindowState.WindowFullScreen)
        player.set_window_mode(False)
        self.viewer_dock.show()
        self.viewer_dock.raise_()
        player.setFocus()
        if resume:
            player.resume_current()

    def toggle_video_window(self) -> None:
        """ドック⇔別ウィンドウ切替。好みを覚え次回も同じ置き方。"""
        player = self._ensure_video_player()
        self._wire_video_player(player)
        dialog = getattr(self, "_video_dialog", None)
        in_window = dialog is not None and dialog.isVisible() \
            and player.parent() is dialog
        # 付け替えで hideEvent が一時停止するので、再生中
        # だったら移した先で続きを再生する
        resume = player.current_is_playing()
        # 先に付け替えてから好みを保存する。保存失敗で切替
        # 自体が止まったり、成功メッセージで失敗が消えたり
        # しないようにする（値は settings に残り次の保存で書く）
        if in_window:
            self.settings.video_viewer_in_window = False
            self._show_video_in_dock(player, resume=resume)
            if self._save_video_config("動画プレイヤーの置き方"):
                self.statusBar().showMessage(
                    "動画プレイヤーをドックに戻しました")
        else:
            self.settings.video_viewer_in_window = True
            self._show_video_in_window(player, resume=resume)
            if self._save_video_config("動画プレイヤーの置き方"):
                self.statusBar().showMessage(
                    "動画プレイヤーを別ウィンドウにしました"
                    "（移動・サイズ変更できます）")

    def toggle_video_window_action(self) -> None:
        """表示メニュー／keyconf／ジェスチャ用。

        プレイヤーが開いていないときに空の窓やドックを
        勝手に作らず、理由を出して好みも変えない。
        """
        player = getattr(self, "_video_player", None)
        dialog = getattr(self, "_video_dialog", None)
        in_window = player is not None and dialog is not None \
            and dialog.isVisible() and player.parent() is dialog
        in_dock = player is not None \
            and self.viewer_dock.isVisible() \
            and player.parent() is self.viewer_dock
        if not in_window and not in_dock:
            self.statusBar().showMessage(
                "動画プレイヤーは開いていません"
                "（動画を開いてから別ウィンドウ／ドックを"
                "切り替えてください）")
            return
        self.toggle_video_window()

    def _show_existing_video_viewer(self) -> bool:
        """開いている動画ビューアを前面へ（切り替え用）。"""
        player = getattr(self, "_video_player", None)
        if player is None or not getattr(player, "pages", None):
            return False
        self._wire_video_player(player)
        resume = bool(getattr(
            self, "_video_resume_on_switch", False))
        self._video_resume_on_switch = False
        dialog = getattr(self, "_video_dialog", None)
        if (dialog is not None and player.parent() is dialog) or \
                self.settings.video_viewer_in_window:
            self._show_video_in_window(player, resume=resume)
        else:
            self._show_video_in_dock(player, resume=resume)
        return True

    def open_video_player(self, url: str) -> None:
        """動画を内部プレイヤーで開く。別ウィンドウ設定なら窓、
        ビューアドック表示中はドック、そうでなければ窓に
        タブ追加する（画像ビューアと同じ置き方＋分離記憶）。"""
        player = self._ensure_video_player()
        self._wire_video_player(player)
        self._note_media_viewer_opened("video")
        if not self.settings.video_viewer_in_window and \
                self.viewer_dock.isVisible():
            self._show_video_in_dock(player)
            player.open_video(url)
            player.setFocus()
            self._refresh_media_viewer_switch_buttons()
            return
        dialog = self._show_video_in_window(player)
        dialog.open_video(url)
        self._refresh_media_viewer_switch_buttons()

    # --- 動画ファイルのフレームサムネイル ------------------------------

    def _video_placeholder_pixmap(self, url: str,
                                  reason: str = "") -> QPixmap:
        """フレーム取得前・失敗時のプレースホルダ（▶付き）。

        表示サイズ設定に追随する（取得完了で差し替わるときに
        高さが跳ねないよう、従来比 320x180 を保つ）。
        """
        from .thumblimits import thumbnail_size_from_settings
        width = thumbnail_size_from_settings(
            getattr(self, "settings", None))
        height = max(1, round(width * 180 / 320))
        pixmap = QPixmap(width, height)
        pixmap.fill(QColor("#20242b"))
        painter = QPainter(pixmap)
        painter.setPen(QColor("#cfd6df"))
        title = video_title(url, limit=36)
        painter.drawText(10, max(14, height - 20), title)
        if reason:
            painter.setPen(QColor("#ffab91"))
            text = f"サムネイル取得失敗（{reason}）"
            if len(text) > 34:
                text = text[:33] + "…"
            painter.drawText(10, 24, text)
        painter.end()
        return draw_play_badge(pixmap)

    def _video_thumb_cache(self):
        cache = getattr(self, "_video_pixmap_cache", None)
        from .fastmode import pixmap_bytes
        from .thumblimits import limits_from_settings
        limits = limits_from_settings(self.settings)
        capacity = limits.video_cache
        if cache is None:
            from .perfcache import BoundedCache
            cache = self._video_pixmap_cache = BoundedCache(
                capacity, byte_limit=limits.video_cache_bytes,
                value_size=pixmap_bytes)
        elif cache.limit != capacity or \
                cache.byte_limit != limits.video_cache_bytes:
            if cache._value_size is None:
                cache._value_size = pixmap_bytes
            cache.resize(
                capacity, byte_limit=limits.video_cache_bytes)
        return cache

    def _load_video_thumbnails(self, view, urls: list[str],
                               generation=None,
                               fetch_allowed: bool = True) -> None:
        """表示中レスの動画ファイル分、フレーム取得を仕込む。

        まずプレースホルダ（またはキャッシュ済みフレーム）を
        即表示し、取得できたら差し替える。上限を超えた分は
        プレースホルダのまま理由を出す。
        """
        cache_dir = self._image_cache_dir()
        from .thumblimits import (limits_from_settings,
                                  select_video_thumbnails)
        video_limit = limits_from_settings(self.settings).video
        # キャッシュ済みは上限枠を消費しない（画像側と同じ。
        # 先頭分で枠が埋まると後方が再取得でも上限表示のまま
        # になる）。明示削除した分は上限を超えて取り直す。
        # 0=動画サムネイルを出さない（明示削除分を除く）
        thumb_cache = self._video_thumb_cache()
        cached = set()
        for url in urls:
            if url in thumb_cache:
                cached.add(url)
            elif cache_dir is not None:
                try:
                    path = image_cache_path(
                        cache_dir, url + "#video-thumb")
                    if path.exists() and path.stat().st_size > 0:
                        cached.add(url)
                except OSError:
                    pass
        forced = set(self._forced_thumbnail_urls()) \
            if hasattr(self, "_forced_thumbnail_urls") else set()
        selected = set(select_video_thumbnails(
            urls, video_limit, cached=cached,
            forced=forced if fetch_allowed else ()))
        if not fetch_allowed:
            # 描画時自動取得オフ: キャッシュ済みフレームだけ
            selected &= cached
        for url in urls:
            key = video_thumbnail_resource(url)
            if url not in selected:
                if not fetch_allowed and url not in cached:
                    # 自動取得オフ時は取得失敗表示を出さない。
                    # 手動取得オンなら小さな□を出し、クリック
                    # した分だけフレームを取る（再生はしない）
                    from .thumblimits import \
                        thumbnail_manual_fetch_enabled
                    context = getattr(
                        view, "_thumbnail_context", None)
                    if video_limit > 0 and context and \
                            thumbnail_manual_fetch_enabled(
                                getattr(self, "settings", None)):
                        context.setdefault("manual", {})[key] = {
                            "kind": "video", "url": url,
                            "state": "pending"}
                        pixmap = \
                            self._manual_thumbnail_pixmap()
                    else:
                        pixmap = self._blank_thumbnail_pixmap()
                    self._queue_thumbnail(
                        view, key, pixmap,
                        generation=generation, mosaic=False)
                    continue
                self._queue_thumbnail(
                    view, key, self._video_placeholder_pixmap(
                        url, "上限のため省略"),
                    generation=generation, mosaic=False)
                continue
            pixmap = self._video_thumb_cache().get(url)
            if pixmap is not None:
                self._queue_thumbnail(
                    view, key, pixmap, generation=generation)
                continue
            if cache_dir is not None:
                cached_pixmap = QPixmap(str(image_cache_path(
                    cache_dir, url + "#video-thumb")))
                if cached_pixmap.isNull() and not fetch_allowed:
                    # 壊れた動画サムネイルキャッシュ: 自動取得
                    # オフではフレーム取得を始めず、捨てて
                    # □／透明へ戻す（失敗表示も出さない）
                    try:
                        image_cache_path(
                            cache_dir,
                            url + "#video-thumb").unlink(
                                missing_ok=True)
                    except OSError:
                        pass
                    from .thumblimits import \
                        thumbnail_manual_fetch_enabled
                    context = getattr(
                        view, "_thumbnail_context", None)
                    if video_limit > 0 and context and \
                            thumbnail_manual_fetch_enabled(
                                getattr(self, "settings", None)):
                        context.setdefault("manual", {})[key] = {
                            "kind": "video", "url": url,
                            "state": "pending"}
                        pixmap = \
                            self._manual_thumbnail_pixmap()
                    else:
                        pixmap = self._blank_thumbnail_pixmap()
                    self._queue_thumbnail(
                        view, key, pixmap,
                        generation=generation, mosaic=False)
                    continue
                if not cached_pixmap.isNull():
                    # ファイルキャッシュは取得時のサイズで保存
                    # されている。表示サイズを下げた場合は枠へ
                    # 縮小して合わせる（上げた場合は原寸情報が
                    # 無いため拡大せず、そのまま出す）
                    from .thumblimits import (
                        thumbnail_box,
                        thumbnail_size_from_settings)
                    box_w, box_h = thumbnail_box(
                        thumbnail_size_from_settings(
                            self.settings), "video")
                    if cached_pixmap.width() > box_w \
                            or cached_pixmap.height() > box_h:
                        cached_pixmap = cached_pixmap.scaled(
                            box_w, box_h,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode
                            .SmoothTransformation)
                    cached_pixmap = draw_play_badge(cached_pixmap)
                    self._video_thumb_cache().put(
                        url, cached_pixmap)
                    self._queue_thumbnail(
                        view, key, cached_pixmap,
                        generation=generation)
                    continue
            self._queue_thumbnail(
                view, key, self._video_placeholder_pixmap(url),
                generation=generation, mosaic=False)
            self._enqueue_frame_capture(
                view, url, cache_dir, generation=generation)

    def _enqueue_frame_capture(self, view, url: str,
                               cache_dir: Path | None,
                               generation=None,
                               manual: bool = False) -> bool:
        queue = getattr(self, "_video_capture_queue", None)
        if queue is None:
            queue = self._video_capture_queue = []
            self._video_capture_active = 0
            self._video_capture_keys = set()
        if url in self._video_capture_keys:
            # 同じ動画を二重に取りに行かず、結果を待つビューへ配る
            waiters = getattr(self, "_video_capture_waiters", None)
            if waiters is None:
                waiters = self._video_capture_waiters = {}
            waiters.setdefault(url, []).append(
                (view, generation,
                 self._image_cache_counter()
                 if hasattr(self, "_image_cache_counter")
                 else 0, bool(manual)))
            return True
        # 上限変更・再描画で旧世代になった待ち分は先に捨てる
        # （残すと新しい上限分の取得が「待ち行列上限」で
        # 弾かれ、不要な取得が枠を占め続ける）
        self._prune_stale_frame_captures()
        from .thumblimits import limits_from_settings
        if len(queue) >= limits_from_settings(
                self.settings).video_queue:
            if not manual:
                self._queue_thumbnail(
                    view, video_thumbnail_resource(url),
                    self._video_placeholder_pixmap(
                        url, "待ち行列上限"),
                    generation=generation, mosaic=False)
            return False
        self._video_capture_keys.add(url)
        queue.append((view, url, cache_dir,
                      getattr(self, "_log_clean_epoch", 0),
                      generation,
                      self._image_cache_counter()
                      if hasattr(self, "_image_cache_counter")
                      else 0))
        self._pump_frame_captures()
        return True

    def _prune_stale_frame_captures(self) -> None:
        """旧世代だけが待つ動画取得を待ち行列から捨てる。

        同じ動画を現行世代のビューが待っていれば残す
        （partition_video_queue）。捨てた分は keys／waiters
        からも消し、後から同じ動画を新規に並べ直せるように
        する。取得中（active）の分は対象外で、結果は
        世代判定で表示側が捨てる。
        """
        queue = getattr(self, "_video_capture_queue", None)
        if not queue:
            return
        waiters = getattr(self, "_video_capture_waiters", None) \
            or {}
        from .thumblimits import partition_video_queue
        kept, dropped = partition_video_queue(
            queue, waiters,
            lambda v, g: self._thumbnail_generation_current(v, g))
        if not dropped:
            return
        queue[:] = kept
        keys = getattr(self, "_video_capture_keys", None)
        for url in dropped:
            if keys is not None:
                keys.discard(url)
            waiters.pop(url, None)

    def _pump_frame_captures(self) -> None:
        self._prune_stale_frame_captures()
        queue = getattr(self, "_video_capture_queue", None) or []
        while queue and self._video_capture_active < MAX_CAPTURE_ACTIVE:
            entry = queue.pop(0)
            view, url, cache_dir, epoch, generation = entry[:5]
            cache_counter = entry[5] if len(entry) > 5 else None
            if cache_counter is not None:
                # 待ちの間にキャッシュ削除された分は開始しない
                # （開始時点で新しい取得とみなすと、削除した
                # 動画サムネイルを勝手に取り直して戻す。削除後
                # に並べ直した待ち手は finish 側で拾う）
                deleted_at = getattr(
                    self, "_image_cache_deleted_at", {}) or {}
                if max(deleted_at.get(url, 0),
                       deleted_at.get(
                           url + "#video-thumb", 0)) \
                        > cache_counter:
                    self._finish_frame_capture(
                        view, url, None, "", cache_dir,
                        announce=False, generation=generation,
                        cache_counter=cache_counter)
                    continue
            # 待ちの間にタブを閉じていたら取得しない
            tabs = getattr(self, "tabs", None)
            if tabs is not None and not any(
                    v is view for _t, v in list(tabs.values())):
                # 同じ動画を待つ別ビューがいればそちらで取る
                waiters = getattr(
                    self, "_video_capture_waiters", {}).get(url, [])
                alive = [(w[0], w[1]) for w in waiters if any(
                    w[0] is t for _th, t in list(tabs.values()))]
                if not alive:
                    self._finish_frame_capture(
                        view, url, None, "タブを閉じたため省略",
                        cache_dir, announce=False,
                        generation=generation)
                    continue
                view, generation = alive[0]
            self._video_capture_active += 1
            self._capture_video_frame(
                view, url, cache_dir, epoch=epoch,
                generation=generation,
                cache_counter=cache_counter)

    def _capture_video_frame(self, view, url: str,
                             cache_dir: Path | None,
                             epoch: int | None = None,
                             generation=None,
                             cache_counter=None) -> None:
        """ミュートで最初のフレームだけ取って止める。"""
        try:
            from PySide6.QtMultimedia import (QAudioOutput,
                                              QMediaPlayer,
                                              QVideoSink)
        except Exception as e:  # noqa: BLE001
            self._finish_frame_capture(
                view, url, None, f"QtMultimedia不可: {e}",
                generation=generation,
                cache_counter=cache_counter)
            return
        apply_media_proxy(self.settings.proxy_url)
        player = QMediaPlayer(self)
        audio = QAudioOutput(player)
        audio.setMuted(True)
        audio.setVolume(0.0)  # 音が勝手に出ないよう二重に切る
        player.setAudioOutput(audio)
        sink = QVideoSink(player)
        player.setVideoSink(sink)
        state = {"done": False}

        def finish(pixmap, reason=""):
            if state["done"]:
                return
            state["done"] = True
            try:
                player.stop()
                player.setSource(QUrl())
            except RuntimeError:
                pass
            player.deleteLater()
            self._finish_frame_capture(
                view, url, pixmap, reason, cache_dir,
                epoch=epoch, generation=generation,
                cache_counter=cache_counter)

        def on_frame(frame):
            try:
                image = frame.toImage()
            except Exception:  # noqa: BLE001
                return
            if image.isNull():
                return
            pixmap = QPixmap.fromImage(image)
            from .thumblimits import (
                thumbnail_box, thumbnail_size_from_settings)
            box_w, box_h = thumbnail_box(
                thumbnail_size_from_settings(self.settings),
                "video")
            if pixmap.width() > box_w \
                    or pixmap.height() > box_h:
                pixmap = pixmap.scaled(
                    box_w, box_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation)
            finish(pixmap)

        def on_error(_error, message):
            finish(None, message or "再生できません")

        def on_status(status):
            # 読み込めたら少し進めた位置のフレームを狙う
            if status == QMediaPlayer.MediaStatus.LoadedMedia:
                duration = player.duration()
                if duration > 2000:
                    player.setPosition(min(1000, duration // 10))
                player.play()  # ミュート済み。フレーム取得用
            elif status == QMediaPlayer.MediaStatus.InvalidMedia:
                finish(None, "形式未対応か取得失敗")

        sink.videoFrameChanged.connect(on_frame)
        player.errorOccurred.connect(on_error)
        player.mediaStatusChanged.connect(on_status)
        QTimer.singleShot(
            CAPTURE_TIMEOUT_MS,
            lambda: finish(None, "タイムアウト"))
        player.setSource(QUrl(url))

    def _finish_frame_capture(self, view, url: str, pixmap,
                              reason: str = "",
                              cache_dir: Path | None = None,
                              announce: bool = True,
                              epoch: int | None = None,
                              generation=None,
                              cache_counter=None) -> None:
        # pump 側で省略した分は active に数えていない
        if announce:
            self._video_capture_active = max(
                0, getattr(self, "_video_capture_active", 1) - 1)
        keys = getattr(self, "_video_capture_keys", None)
        if keys is not None:
            keys.discard(url)
        waiters = getattr(self, "_video_capture_waiters", {}) \
            .pop(url, [])
        deleted_at = getattr(
            self, "_image_cache_deleted_at", {}) or {}
        if cache_counter is not None and max(
                deleted_at.get(url, 0),
                deleted_at.get(url + "#video-thumb", 0)) \
                > cache_counter:
            # 取得中に削除された旧フレームはファイル・メモリ・
            # 表示へ戻さない。削除後の再描画で待ち直した分は
            # 新しく取り直す
            fresh = [w for w in waiters
                     if len(w) > 2 and w[2] >= max(
                         deleted_at.get(url, 0),
                         deleted_at.get(
                             url + "#video-thumb", 0))]
            if hasattr(self, "_set_manual_thumbnail_state"):
                self._set_manual_thumbnail_state(
                    view, video_thumbnail_resource(url),
                    generation, "pending")
            if fresh:
                first, rest = fresh[0], fresh[1:]
                started = self._enqueue_frame_capture(
                    first[0], url, cache_dir,
                    generation=first[1],
                    manual=len(first) > 3 and bool(first[3]))
                if not started:
                    # 待ち行列上限で再投入できなかった分は
                    # fetching のまま固めず、□へ戻して
                    # クリックで取り直せるようにする
                    for waiter in fresh:
                        if hasattr(
                                self,
                                "_set_manual_thumbnail_state"):
                            self._set_manual_thumbnail_state(
                                waiter[0],
                                video_thumbnail_resource(url),
                                waiter[1], "pending")
                        if len(waiter) > 3 and waiter[3] and \
                                hasattr(
                                    self,
                                    "_manual_thumbnail_pixmap"):
                            self._queue_thumbnail(
                                waiter[0],
                                video_thumbnail_resource(url),
                                self._manual_thumbnail_pixmap(),
                                generation=waiter[1],
                                mosaic=False)
                elif rest:
                    pending = getattr(
                        self, "_video_capture_waiters", None)
                    if pending is None:
                        pending = \
                            self._video_capture_waiters = {}
                    pending.setdefault(url, []).extend(rest)
            self._pump_frame_captures()
            return
        # 同じビューが新世代で待ち直している場合も配る
        # （旧世代分は _queue_thumbnail 側で捨てられる）
        views = [(view, generation)] + [
            (w[0], w[1]) for w in waiters]
        key = video_thumbnail_resource(url)
        if pixmap is not None and not pixmap.isNull():
            if cache_dir is not None and (epoch is None or epoch
                    == getattr(self, "_log_clean_epoch", 0)):
                try:
                    cache_dir.mkdir(parents=True, exist_ok=True)
                    frame_path = image_cache_path(
                        cache_dir, url + "#video-thumb")
                    if pixmap.save(str(frame_path), "PNG"):
                        record = getattr(
                            self, "record_image_cache", None)
                        if record is not None:
                            record(url + "#video-thumb", url,
                                   frame_path.stat().st_size,
                                   kind="video_frame")
                except Exception:  # noqa: BLE001 - 保存失敗は表示優先
                    pass
            badged = draw_play_badge(pixmap)
            self._video_thumb_cache().put(url, badged)
            for target, gen in views:
                if hasattr(self, "_clear_manual_thumbnail"):
                    self._clear_manual_thumbnail(
                        target, key, gen)
                self._queue_thumbnail(
                    target, key, badged, generation=gen)
        else:
            for target, gen in views:
                if hasattr(self, "_set_manual_thumbnail_state"):
                    self._set_manual_thumbnail_state(
                        target, key, gen, "pending")
                self._queue_thumbnail(
                    target, key,
                    self._video_placeholder_pixmap(url, reason),
                    generation=gen, mosaic=False)
            if announce:
                self.statusBar().showMessage(
                    f"動画サムネイルを取得できません（{reason}）: {url}")
        self._pump_frame_captures()
