"""スレ内GIFサムネイルのアニメ再生（設定でオンのときだけ）。

QTextBrowser の文書リソース（静止画サムネイル）を QMovie の
フレームで差し替える。重くならないよう、既定オフのオプトイン
前提で、表示中ビューポート内のものだけ・同時再生上限つき・
フレーム更新間引きつきで回す。スクロールで外れた／タブを
切り替えた／窓が隠れた分は止め、戻ったら続きから再生する。
ループ指定の扱いは画像ビューアと共通（gif_loop_count /
gif_should_repeat）。ループしないGIFは最終フレームで止め、
エラー表示にはしない。再生エラー時は静止画へ戻す。
"""

from __future__ import annotations

import time
from collections import OrderedDict

from PySide6.QtCore import (QBuffer, QByteArray, QIODevice, QObject,
                            QSize, QTimer, QUrl, Slot)
from PySide6.QtGui import QImageReader, QMovie, QTextCursor, QTextDocument

from .image_viewer import (gif_error_is_fatal, gif_info,
                           gif_loop_count, gif_should_repeat,
                           gif_stopped_unexpectedly,
                           restart_gif_movie)

# 同時にアニメ再生するサムネイルの上限（分割両側・全タブ合計）
MAX_ANIMATED_THUMBNAILS = 8
# サムネイル再生してよいGIFのサイズ上限は設定で変更できる
# （既定32MB。以前の固定16MBでは17.1MB級が理由も出ず静止画
# のままだった）。画素上限はビューアと同等。重さは同時再生
# の総量（バイト・画素）でも抑える
DEFAULT_THUMB_GIF_MAX_BYTES = 32 * 1024 * 1024
MAX_THUMB_GIF_PIXELS = 16 * 1024 * 1024  # ビューアと同等
# 同時再生するGIF本文・画素の合計上限。大きいGIFが表示中に
# 複数あっても、合計がこれを超える分は静止画で待つ。サイズ
# 上限を設定でこれより上げた場合は、1件は必ず再生できるよう
# 合計上限もその値まで追随する
MAX_ANIMATED_THUMB_TOTAL_BYTES = 64 * 1024 * 1024
MAX_ANIMATED_THUMB_TOTAL_PIXELS = 16 * 1024 * 1024
# 保持するGIF本文の上限（件数と合計バイト。再描画時に
# キャッシュファイルを読まず再生を再開するため）
MAX_THUMB_GIF_BODIES = 24
MAX_THUMB_GIF_BODY_BYTES = 64 * 1024 * 1024
# フレーム差し替えの最小間隔（約20fpsで頭打ち。再レイアウトが
# フレームごとに走るため、速いGIFでもここで間引く）
MIN_FRAME_UPDATE_SECONDS = 0.05
# 表示判定の周期（スクロール・タブ切替・窓の表示変化へ追随）
EVALUATE_INTERVAL_MS = 400


def gif_thumbnail_candidate(body_len, info,
                            max_bytes=DEFAULT_THUMB_GIF_MAX_BYTES) -> bool:
    """サムネイル再生してよいアニメーションGIFか。

    info は gif_info の (幅, 高さ, フレーム数[2で打ち切り])。
    静止画GIF・大きすぎるGIFは静止画表示のままにする。
    """
    if not info or len(info) < 3 or info[2] < 2:
        return False
    width, height = info[0], info[1]
    if width <= 0 or height <= 0:
        return False
    if not isinstance(body_len, int) or body_len <= 0:
        return False
    return body_len <= max_bytes and \
        width * height <= MAX_THUMB_GIF_PIXELS


def gif_thumbnail_static_reason(body_len, info,
                                max_bytes=DEFAULT_THUMB_GIF_MAX_BYTES) -> str:
    """上限で静止画になるアニメーションGIFの理由（無ければ空）。

    静止画GIFやGIFでないものは理由なし（通常の静止画表示）。
    """
    if not info or len(info) < 3 or info[2] < 2:
        return ""
    if not isinstance(body_len, int) or body_len <= 0:
        return ""
    if body_len > max_bytes:
        return ("大きなGIFのためサムネイルは静止画表示"
                f"（{body_len / 1024 / 1024:.1f}MB、"
                f"上限{max_bytes // 1024 // 1024}MB）")
    if info[0] * info[1] > MAX_THUMB_GIF_PIXELS:
        return ("大きなGIFのためサムネイルは静止画表示"
                f"（{info[0]}×{info[1]}、上限約"
                f"{MAX_THUMB_GIF_PIXELS // 10000 // 100}万画素）")
    return ""


def rect_intersects(a, b) -> bool:
    """(x, y, w, h) 同士が重なるか（端が触れるだけは重ならない）。"""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and \
        a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def select_animation_slots(visible_flags, limit=MAX_ANIMATED_THUMBNAILS,
                           weights=None, total_byte_budget=None):
    """表示中のうち同時再生上限までを選ぶ（登録順を優先）。

    weights は各件の (本文バイト, 画素)。合計上限を超える分は
    静止画で待ち、後ろの小さいGIFが入る余地があればそちらを
    再生する。先頭の表示中GIFは合計上限内（候補上限＝合計
    上限）なので必ず選ばれる。
    """
    if total_byte_budget is None:
        total_byte_budget = MAX_ANIMATED_THUMB_TOTAL_BYTES
    selected = []
    total_bytes = 0
    total_pixels = 0
    for index, visible in enumerate(visible_flags):
        if not visible or len(selected) >= max(int(limit), 0):
            continue
        size, pixels = (weights[index] if weights is not None
                        and index < len(weights) else (0, 0))
        if selected and (
                total_bytes + size > total_byte_budget
                or total_pixels + pixels
                > MAX_ANIMATED_THUMB_TOTAL_PIXELS):
            continue
        selected.append(index)
        total_bytes += size
        total_pixels += pixels
    return selected


def should_update_frame(last_update, now,
                        min_interval=MIN_FRAME_UPDATE_SECONDS) -> bool:
    """フレーム差し替えを間引くか（初回は必ず当てる）。"""
    if last_update is None:
        return True
    return now - last_update >= min_interval


class _ThumbEntry:
    """サムネイル1件分の再生状態。"""

    def __init__(self, view, url, body, static_pixmap, generation):
        self.view = view
        self.url = url
        self.body = body
        self.static_pixmap = static_pixmap
        self.generation = generation
        info = gif_info(body)
        self.pixels = info[0] * info[1] if info else 0
        self.loop_count = gif_loop_count(body)
        self.repeats_done = 0
        self.prev_frame = 0
        self.last_frame = 0
        self.frame = 0
        self.finished = False
        self.failed = False
        self.started = False
        self.restarting = False
        self.positions = None  # 文書内の画像位置（文字オフセット）
        self.last_update = None
        self.movie = None
        self.buffer = None
        self.data = None  # QBufferの元データ（寿命を保持）


class GifThumbnailPlayer(QObject):
    """表示中GIFサムネイルだけを上限つきで再生する管理役。"""

    def __init__(self, parent=None, is_view_alive=None):
        super().__init__(parent)
        self.enabled = False
        self.max_bytes = DEFAULT_THUMB_GIF_MAX_BYTES
        self._is_view_alive = is_view_alive
        self._entries: dict = {}
        self._bodies: OrderedDict = OrderedDict()
        self._known_gifs: set = set()
        self._static_reason_notified: set = set()
        self._timer = QTimer(self)
        self._timer.setInterval(EVALUATE_INTERVAL_MS)
        self._timer.timeout.connect(self._evaluate_slot)

    # --- 本文の保持 ---------------------------------------------------

    def remember_body(self, url: str, body) -> bool:
        """再生候補のGIF本文だけ保持する（再描画時の再開用）。"""
        if not url or not isinstance(body, (bytes, bytearray)):
            return False
        if not gif_thumbnail_candidate(
                len(body), gif_info(body), self.max_bytes):
            return False
        self._known_gifs.add(url)
        self._bodies[url] = bytes(body)
        self._bodies.move_to_end(url)
        total = sum(len(b) for b in self._bodies.values())
        while len(self._bodies) > MAX_THUMB_GIF_BODIES or \
                total > max(MAX_THUMB_GIF_BODY_BYTES,
                            self.max_bytes):
            _old_url, old_body = self._bodies.popitem(last=False)
            total -= len(old_body)
        return True

    def body_for(self, url: str):
        body = self._bodies.get(url)
        if body is not None:
            self._bodies.move_to_end(url)
        return body

    def is_known_gif(self, url: str) -> bool:
        return url in self._known_gifs

    def take_static_reason(self, url: str, body) -> str:
        """上限で静止画になる理由をURLごとに一度だけ返す。"""
        if not url or url in self._static_reason_notified:
            return ""
        if not isinstance(body, (bytes, bytearray)):
            return ""
        reason = gif_thumbnail_static_reason(
            len(body), gif_info(body), self.max_bytes)
        if reason:
            self._static_reason_notified.add(url)
        return reason

    # --- 登録・破棄 ---------------------------------------------------

    def set_max_bytes(self, max_bytes) -> None:
        """設定のサイズ上限を反映する（変更時のみ掃除する）。

        下げたら上限超えの再生・保持本文を捨てて静止画へ戻し、
        上げたら理由通知を消して再描画で再生候補に戻す。
        """
        try:
            max_bytes = int(max_bytes)
        except (TypeError, ValueError):
            return
        if max_bytes <= 0 or max_bytes == self.max_bytes:
            return
        self.max_bytes = max_bytes
        self._static_reason_notified.clear()
        for url, body in list(self._bodies.items()):
            if len(body) > max_bytes:
                del self._bodies[url]
                self._known_gifs.discard(url)
        for key, entry in list(self._entries.items()):
            if len(entry.body) > max_bytes:
                self._show_pixmap(entry, entry.static_pixmap)
                self._discard(entry)
                del self._entries[key]
        self._sync_timer()

    def discard_view(self, view) -> None:
        """そのビューの再生だけ捨てる（全体の設定は変えない）。

        理由表示（DAT落ち等）へ文書を差し替える経路用。捨てないと
        旧文書の画像位置を当て続けて、見えていないGIFを裏で
        回し続ける（位置が新しい文書の範囲外でも判定が残る）。
        """
        for key, entry in list(self._entries.items()):
            if entry.view is view:
                self._discard(entry)
                del self._entries[key]
        self._sync_timer()

    def begin_view(self, view, generation, enabled: bool) -> None:
        """再描画の世代交代。旧世代の再生を止めて捨てる。"""
        self.enabled = bool(enabled)
        if not self.enabled:
            # 設定オフは全体に効く。止めるだけだと entry が
            # 閉じたタブのビュー・文書やGIF本文を保持し続け、
            # タイマーも止まるので掃除の機会が無くなる。
            # 本文保持（上限つき）は再オン時の再開用に残す
            for entry in list(self._entries.values()):
                self._discard(entry)
            self._entries.clear()
        else:
            self.discard_view(view)
        self._sync_timer()

    def register(self, view, url: str, body, static_pixmap,
                 generation) -> bool:
        if not self.enabled or static_pixmap is None:
            return False
        if not self.remember_body(url, body):
            return False
        key = (id(view), url)
        old = self._entries.pop(key, None)
        if old is not None:
            self._discard(old)
        self._entries[key] = _ThumbEntry(
            view, url, self._bodies[url], static_pixmap, generation)
        self._sync_timer()
        QTimer.singleShot(80, self._evaluate_slot)
        return True

    def forget_urls(self, urls) -> None:
        """キャッシュ削除分を止めて捨てる（本文保持も含む）。"""
        targets = {u for u in urls or [] if isinstance(u, str)}
        if not targets:
            return
        for url in targets:
            self._bodies.pop(url, None)
            self._known_gifs.discard(url)
            self._static_reason_notified.discard(url)
        for key, entry in list(self._entries.items()):
            if entry.url in targets:
                self._discard(entry)
                del self._entries[key]
        self._sync_timer()

    def clear_all(self) -> None:
        """まっさら化・補正変更などで保持分を全部捨てる。"""
        for entry in list(self._entries.values()):
            self._discard(entry)
        self._entries.clear()
        self._bodies.clear()
        self._known_gifs.clear()
        self._static_reason_notified.clear()
        self._sync_timer()

    def stop_all(self) -> None:
        for entry in list(self._entries.values()):
            self._stop(entry)

    def _sync_timer(self) -> None:
        if self.enabled and self._entries:
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def _discard(self, entry: _ThumbEntry) -> None:
        entry.started = False
        entry.restarting = False
        if entry.movie is not None:
            entry.movie.stop()
            # バッファは movie の子。先に close すると
            # deleteLater 待ちの movie が閉じたデバイスを
            # 読んで警告を出すため、破棄は一緒に任せる
            entry.movie.deleteLater()
            entry.movie = None
        entry.buffer = None
        entry.data = None

    def _stop(self, entry: _ThumbEntry) -> None:
        """表示外になった分を止める（戻ったら続きから）。

        stop() すると CacheNone の再開で入力位置が戻らず
        静止画へ落ちるため、一時停止で保持する（ビューアと
        同じ。restart_gif_movie の注記参照）。
        """
        movie = entry.movie
        if movie is not None and \
                movie.state() == QMovie.MovieState.Running:
            if not entry.finished:
                entry.frame = max(movie.currentFrameNumber(), 0)
            movie.setPaused(True)

    # --- 表示判定と再生 -----------------------------------------------

    @Slot()
    def _evaluate_slot(self) -> None:
        self.evaluate()

    def evaluate(self) -> None:
        if not self.enabled:
            # begin_view を経ずに無効化されても entry を残さない
            # （理由は begin_view の設定オフと同じ）
            for entry in list(self._entries.values()):
                self._discard(entry)
            self._entries.clear()
            self._sync_timer()
            return
        entries = list(self._entries.values())
        visible_flags = []
        for entry in entries:
            visible = self._entry_visible(entry)
            if visible is None:
                # 閉じたタブ・壊れたビューは捨てる
                self._discard(entry)
                self._entries.pop((id(entry.view), entry.url), None)
                visible = False
            visible_flags.append(
                visible and not entry.finished and not entry.failed)
        selected = set(select_animation_slots(
            visible_flags,
            weights=[(len(entry.body), entry.pixels)
                     for entry in entries],
            total_byte_budget=max(
                MAX_ANIMATED_THUMB_TOTAL_BYTES, self.max_bytes)))
        for index, entry in enumerate(entries):
            if index in selected:
                self._start(entry)
            else:
                self._stop(entry)
        # 一時停止で保持する表示外movieがスクロールした分だけ
        # 溜まらないよう、古い分から捨てる（本文は残るので
        # 戻ったときに最初から作り直して再生できる）
        paused = [entry for index, entry in enumerate(entries)
                  if index not in selected
                  and entry.movie is not None
                  and entry.movie.state()
                  == QMovie.MovieState.Paused]
        for entry in paused[:-16]:
            self._discard(entry)
            entry.frame = 0
        self._sync_timer()

    def _entry_visible(self, entry: _ThumbEntry):
        """ビューポート内に画像があるか。ビューが死んでいれば None。"""
        view = entry.view
        try:
            if self._is_view_alive is not None and \
                    not self._is_view_alive(view):
                return None
            if not view.isVisible():
                return False
            window = view.window()
            if window is not None and window.isMinimized():
                return False
            positions = self._positions(entry)
            if not positions:
                return False
            viewport = view.viewport().rect()
            bounds = (viewport.x(), viewport.y(),
                      viewport.width(), viewport.height())
            height = max(entry.static_pixmap.height(), 1)
            width = max(entry.static_pixmap.width(), 1)
            document = view.document()
            for pos in positions:
                cursor = QTextCursor(document)
                cursor.setPosition(pos)
                rect = view.cursorRect(cursor)
                if rect_intersects(
                        (rect.x(), rect.y(), width, height), bounds):
                    return True
            return False
        except RuntimeError:
            return None

    def _positions(self, entry: _ThumbEntry) -> list:
        if entry.positions is not None:
            return entry.positions
        positions = []
        document = entry.view.document()
        block = document.begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.isValid():
                    fmt = fragment.charFormat()
                    if fmt.isImageFormat() and \
                            fmt.toImageFormat().name() == entry.url:
                        positions.append(fragment.position())
                iterator += 1
            block = block.next()
        entry.positions = positions
        return positions

    def _movie_for(self, entry: _ThumbEntry):
        if entry.movie is not None:
            return entry.movie
        data = QByteArray(entry.body)
        buffer = QBuffer(data, self)
        if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
            buffer.deleteLater()
            self._fail(entry)
            return None
        movie = QMovie(buffer, b"gif", self)
        buffer.setParent(movie)
        # 全フレームをメモリへ溜めない（大きなGIF対策）。
        # CacheNone ではループ巻き戻りごとに UnknownError が
        # 出るが再生は続くので、エラー判定側で無視する
        movie.setCacheMode(QMovie.CacheMode.CacheNone)
        movie.setScaledSize(QSize(
            max(entry.static_pixmap.width(), 1),
            max(entry.static_pixmap.height(), 1)))
        # error(QImageReader::ImageReaderError) は型宣言スロットで
        # 受ける（素のlambdaでは実機で列挙型を変換できなかった）
        movie.error.connect(self._movie_error_slot)
        movie.finished.connect(self._movie_finished_slot)
        movie.frameChanged.connect(self._movie_frame_slot)
        entry.data = data
        entry.buffer = buffer
        entry.movie = movie
        return movie

    def _entry_for_movie(self, movie):
        for entry in self._entries.values():
            if entry.movie is movie:
                return entry
        return None

    def _start(self, entry: _ThumbEntry) -> None:
        existing = entry.movie
        if existing is not None and gif_stopped_unexpectedly(
                entry.started,
                existing.state() == QMovie.MovieState.NotRunning,
                False, entry.finished):
            # 開始済みなのに正常終了でも意図的な停止でもなく
            # 止まっている（途中で切れたGIF等で、巻き戻りの
            # UnknownError として無視した分を含む）。そのまま
            # 再開すると表示判定のたびに最初から再生し直して
            # 繰り返すため、ビューアと同じく静止画へ縮退する
            self._fail(entry)
            return
        movie = self._movie_for(entry)
        if movie is None or entry.failed:
            return
        if movie.state() != QMovie.MovieState.NotRunning:
            # 表示外で一時停止していた分は続きから再生する
            entry.started = True
            movie.setPaused(False)
            return
        if entry.finished:
            return
        entry.started = True
        # 止まったmovieはバッファを先頭へ戻して最初から
        # 始める。開始後の jumpToFrame は CacheNone 再生を
        # 壊すため使わない（ビューアと同じ）
        entry.frame = 0
        entry.prev_frame = 0
        entry.restarting = True
        try:
            restarted = restart_gif_movie(movie, entry.buffer)
        finally:
            entry.restarting = False
        if not restarted:
            self._fail(entry)
            return
        entry.prev_frame = max(movie.currentFrameNumber(), 0)
        if entry.movie is not movie or entry.failed:
            return  # 開始直後のエラーで静止画へ縮退済み
        if not movie.isValid():
            self._fail(entry)
            return
        movie.setPaused(False)

    def _fail(self, entry: _ThumbEntry) -> None:
        """再生エラー時は静止画へ戻して繰り返さない。"""
        entry.failed = True
        entry.started = False
        self._discard(entry)
        self._show_pixmap(entry, entry.static_pixmap)

    def _show_pixmap(self, entry: _ThumbEntry, pixmap) -> None:
        try:
            document = entry.view.document()
            document.addResource(
                QTextDocument.ResourceType.ImageResource,
                QUrl(entry.url), pixmap)
            for pos in self._positions(entry):
                document.markContentsDirty(pos, 1)
            entry.view.viewport().update()
        except RuntimeError:
            pass  # ビューが既に閉じられている

    @Slot(QImageReader.ImageReaderError)
    def _movie_error_slot(self, error) -> None:
        movie = self.sender()
        entry = self._entry_for_movie(movie)
        if entry is None:
            return
        if not gif_error_is_fatal(
                error == QImageReader.ImageReaderError.UnknownError,
                movie.isValid()):
            # ループ巻き戻り時の見かけのエラー（ビューアと
            # 同じ）。再生は続いているので失敗にしない。
            # これを失敗にすると1周で静止画へ戻ってしまう
            return
        self._fail(entry)

    @Slot()
    def _movie_finished_slot(self) -> None:
        entry = self._entry_for_movie(self.sender())
        if entry is None or entry.failed:
            return
        movie = entry.movie
        if movie is not None:
            entry.last_frame = max(
                entry.last_frame, movie.currentFrameNumber(), 0)
            # フレーム差し替えの間引きで最終フレームが落ちると、
            # ループしないGIFが1つ前のフレームで止まって見える。
            # 終端だけは間引かずに当てる（繰り返す場合も同じ）
            pixmap = movie.currentPixmap()
            if not pixmap.isNull():
                entry.last_update = time.monotonic()
                self._show_pixmap(entry, pixmap)
        if movie is not None and gif_should_repeat(
                entry.loop_count, entry.repeats_done):
            # QMovieが内部で回さなかった分を手動で繰り返す
            entry.repeats_done += 1
            entry.finished = False
            entry.frame = 0
            entry.prev_frame = 0
            entry.started = True
            entry.restarting = True
            try:
                restarted = restart_gif_movie(
                    movie, entry.buffer)
            finally:
                entry.restarting = False
            if not restarted:
                self._fail(entry)
                return
            if entry.movie is not movie or entry.failed:
                return
            if not movie.isValid():
                self._fail(entry)
                return
            movie.setPaused(False)
            return
        # ループしないGIFは正常終了。最終フレームで止め、
        # エラー表示にはしない
        entry.finished = True
        entry.started = False
        entry.frame = entry.last_frame

    @Slot(int)
    def _movie_frame_slot(self, frame: int) -> None:
        entry = self._entry_for_movie(self.sender())
        if entry is None or entry.failed:
            return
        frame = max(int(frame), 0)
        if not entry.restarting and frame < entry.prev_frame:
            entry.repeats_done += 1
        entry.prev_frame = frame
        entry.last_frame = max(entry.last_frame, frame)
        if not self.enabled:
            self._stop(entry)
            return
        now = time.monotonic()
        if not should_update_frame(entry.last_update, now):
            return
        pixmap = entry.movie.currentPixmap()
        if pixmap.isNull():
            return
        entry.last_update = now
        self._show_pixmap(entry, pixmap)
