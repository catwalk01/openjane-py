"""レス/ID/画像ポップアップと画像ビューア・サムネイル（MainWindowミックスイン）。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QPixmap

from .asyncutil import _fail_reason, run_async
from .dialogs import ImageViewerDialog, ImageViewerWidget, ThreadView
from .image_viewer import clamp_geometry, image_cache_path
from .model import Thread
from .net import FetchResult, fetch
from .render import be_icon_urls, body_to_html, image_urls
from .video import (classify_video_url, is_youtube_thumbnail_url,
                    video_urls, youtube_thumbnail_url)
from .skin import (Skin, clamp_popup_pos, count_ids, id_ordinals,
                   id_popup_html)


class PopupOpsMixin:
    def show_res_popup(self, number: int, thread=None) -> None:
        """数字キー（Ctrl+数字）のレスポップアップ。

        PopupRes.html テンプレートで描く。NGは伏せる。
        thread はキー入力元ビューのスレ（分離・分割・重複タブで
        current_thread と食い違う場合に備える）。
        """
        if thread is None:
            thread = self.current_thread
        if thread is None:
            return
        skin = self._skin_for_thread(thread)
        for res in thread.res_list:
            if res.number == number:
                if self.ng_filter.matches(res):
                    text = skin.popup_wrap(
                        f"<b>{res.number}</b> あぼーん")
                else:
                    text = skin.render_popup(
                        res, body_to_html(
                            res.body,
                            link_color=self.settings.link_color,
                            anchor_link_color=(
                                self.settings.anchor_link_color)),
                        id_color_rules=self._id_color_rules(),
                        id_counts=count_ids(thread.res_list),
                        id_ordinals=id_ordinals(thread.res_list),
                        **self._res_color_kwargs(thread))
                self._popup_hover_key = None
                self._show_popup(text, 560, skin=skin)
                QTimer.singleShot(4000, self.popup.hide)
                return

    @staticmethod
    def _id_ordinals(thread: Thread) -> dict[int, int]:
        """レス番号 → そのIDの何回目の書き込みか。"""
        return id_ordinals(thread.res_list)

    def _popup_avail(self):
        """カーソルのある画面の表示可能領域（取れなければ None）。"""
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.screenAt(QCursor.pos()) \
            or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else None

    def _show_popup(self, text: str, max_width: int,
                    skin: Skin | None = None) -> None:
        """ポップアップを画面内に収めて表示する。

        最大幅は表示のたびに設定し直す（IDポップアップの720が
        アンカーポップアップに残らないように）。スキンに背景色・
        基本文字色（attrib.ini）があればラベル自体にも付け、
        暗い背景スキンで白地に白文字等にならないようにする
        （本文側の popup_wrap と二重に効いても問題ない）。
        色が無いスキンではスタイルシートを外して既定に戻す。
        """
        from .colors import (area_style, qss_rules,
                             strip_skin_font_attrs, thread_view_font)
        hint = area_style(self.settings.area_styles, "hint")
        # フォントはヒント指定が無ければスレビューの実効フォント
        # （種類・サイズ）に合わせる。表示のたびに当てるので、
        # 設定変更後も古いフォントが残らない
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication
        family, size = thread_view_font(
            self.settings.area_styles, self.settings.font_size)
        if hint["font_family"]:
            family = hint["font_family"]
        if hint["font_size"]:
            size = hint["font_size"]
        app = QApplication.instance()
        font = QFont(app.font()) if app is not None \
            else QFont(self.popup.font())
        if family:
            font.setFamily(family)
        if size:
            font.setPixelSize(size)
        if hint["background"] or hint["font_color"]:
            rules = qss_rules({**hint, "font_family": "",
                               "font_size": 0})
            rules.append("border:1px solid #888888")
            rules.append("padding:6px")
            self.popup.setStyleSheet(";".join(rules) + ";")
        else:
            self.popup.setStyleSheet(
                skin.popup_stylesheet() if skin else "")
        # QSS 適用の polish で setFont 済みのサイズが既定へ
        # 戻る経路に備え、フォントは QSS の後で当てる
        # （タブバー・領域 QSS と同じ順序。adjustSize より前）
        self.popup.setFont(font)
        # PopupRes.html の <font face=/size=> はラベルの setFont を
        # 上書きするので、設定フォントが優先されるよう外す
        # （color 等は残す）
        text = strip_skin_font_attrs(
            text, strip_family=bool(family),
            strip_size=bool(size))
        self.popup.setMaximumWidth(max_width)
        avail = self._popup_avail()
        if avail is not None:
            self.popup.setMaximumHeight(avail.height())
        self.popup.setText(text)
        self.popup.adjustSize()
        cursor = QCursor.pos()
        if avail is not None:
            x, y = clamp_popup_pos(
                cursor.x(), cursor.y(),
                self.popup.width(), self.popup.height(),
                avail.x(), avail.y(), avail.width(), avail.height())
            self.popup.move(x, y)
        else:
            self.popup.move(cursor.x() + 12, cursor.y() + 16)
        self.popup.show()

    def show_id_popup(self, thread: Thread, ident: str) -> None:
        """IDホバーでそのIDのレス一覧をポップアップする。

        各レスはそのスレのスキン（板別含む）の PopupRes.html で
        描く。NGは伏せ、件数は画面に収まるまで減らす。
        """
        skin = self._skin_for_thread(thread)
        avail = self._popup_avail()
        # 画面に収まる件数まで減らす（収まらないと末尾の
        # 「…他 n 件」ごと画面外へ消えてしまう）
        for limit in (20, 10, 5, 2, 1):
            text = id_popup_html(
                thread.res_list, ident,
                self._id_color_rules(),
                is_ng=self.ng_filter.matches,
                limit=limit, skin=skin,
                anchor_link_color=self.settings.anchor_link_color,
                **self._res_color_kwargs(thread))
            if text is None:
                self.popup.hide()
                return
            self._show_popup(text, 720, skin=skin)
            if avail is None or self.popup.height() <= avail.height() \
                    or limit == 1:
                break

    def show_refs_popup(self, thread: Thread, number: int,
                        announce: bool = False) -> None:
        """被アンカーされたレス番号のアンカー元をポップアップする。

        ホバーと左クリック共通。NGは伏せ、件数は画面に収まる
        まで減らす。アンカー元が無ければポップアップは出さず、
        左クリック時（announce）だけ理由をステータスバーに出す。
        """
        from .tree import anchor_sources
        source_numbers = anchor_sources(thread.res_list).get(number, [])
        if not source_numbers:
            self.popup.hide()
            if announce:
                self.statusBar().showMessage(
                    f">>{number} へのアンカーはありません")
            return
        by_number = {r.number: r for r in thread.res_list}
        skin = self._skin_for_thread(thread)
        avail = self._popup_avail()
        for limit in (20, 10, 5, 2, 1):
            parts = [f"<b>&gt;&gt;{number} へのアンカー元 "
                     f"({len(source_numbers)}件)</b>"]
            for src_number in source_numbers[:limit]:
                res = by_number[src_number]
                if self.ng_filter.matches(res):
                    parts.append(f"<b>{res.number}</b> あぼーん")
                    continue
                parts.append(skin.render_popup_res(
                    res, body_to_html(
                        res.body,
                        link_color=self.settings.link_color,
                        anchor_link_color=(
                            self.settings.anchor_link_color)),
                    id_color_rules=self._id_color_rules(),
                    id_counts=count_ids(thread.res_list),
                    id_ordinals=id_ordinals(thread.res_list),
                    **self._res_color_kwargs(thread)))
            if len(source_numbers) > limit:
                parts.append(
                    f"…他 {len(source_numbers) - limit} 件")
            self._show_popup(skin.popup_wrap("<br>".join(parts)),
                             720, skin=skin)
            if avail is None or self.popup.height() <= avail.height() \
                    or limit == 1:
                break

    def on_link_hovered(self, thread: Thread, url) -> None:
        """アンカー >>N はレス、IDはそのIDのレス一覧、
        画像リンクは画像をポップアップ表示。"""
        url_text = url.toString() if hasattr(url, "toString") else str(url)
        from .video import is_video_url
        if is_video_url(url_text):
            # 動画リンクのホバーでは何も再生・取得しない
            self.popup.hide()
            self.image_popup.hide()
            self._popup_hover_key = None
            self._popup_image_url = ""
            return
        if url_text.lower().split("?")[0].endswith(
                ThreadView.IMAGE_EXTS):
            self.popup.hide()
            self._popup_hover_key = None
            self.show_image_popup(url_text)
            return
        self.image_popup.hide()
        self._popup_image_url = ""
        # mouseMove のたびに呼ばれるので、同じリンク上では
        # 作り直さない（IDポップアップは最大20レス分の再生成になる）
        key = (id(thread), url_text, len(thread.res_list))
        if key == self._popup_hover_key and self.popup.isVisible():
            return
        if url_text.startswith("resnum:"):
            # レス番号ホバー: アンカー元ポップアップ
            # （被アンカー無しなら何も出さない）
            self._popup_hover_key = key
            try:
                self.show_refs_popup(thread, int(url_text[7:]))
            except ValueError:
                self.popup.hide()
            return
        if url_text.startswith("id:"):
            self._popup_hover_key = key
            self.show_id_popup(thread, url_text[3:])
            return
        fragment = url.fragment() if hasattr(url, "fragment") else ""
        if not fragment.startswith("res"):
            self.popup.hide()
            self._popup_hover_key = None
            return
        try:
            number = int(fragment[3:])
        except ValueError:
            self.popup.hide()
            self._popup_hover_key = None
            return
        res = next((r for r in thread.res_list if r.number == number), None)
        if res is None:
            self.popup.hide()
            self._popup_hover_key = None
            return
        self._popup_hover_key = key
        # そのスレのスキン（板別含む）の PopupRes.html で描く。
        # 名前のエスケープ・ID色分け・[何回目/総数] は
        # テンプレート描画側で行う（数はスレ全体で数える）
        skin = self._skin_for_thread(thread)
        if self.ng_filter.matches(res):
            self._show_popup(
                skin.popup_wrap(f"<b>{number}</b> あぼーん"),
                560, skin=skin)
            return
        self._show_popup(
            skin.render_popup(
                res, body_to_html(
                    res.body,
                    link_color=self.settings.link_color,
                    anchor_link_color=self.settings.anchor_link_color),
                id_color_rules=self._id_color_rules(),
                id_counts=count_ids(thread.res_list),
                id_ordinals=id_ordinals(thread.res_list),
                **self._res_color_kwargs(thread)),
            560, skin=skin)

    def show_image_popup(self, url: str) -> None:
        """画像リンクのホバーでポップアップビューアを表示する。"""
        if url == self._popup_image_url and self.image_popup.isVisible():
            return
        self._popup_image_url = url
        self.image_popup.setText("読み込み中…")
        self.image_popup.adjustSize()
        self.image_popup.move(QCursor.pos() + self._popup_offset())
        self.image_popup.show()
        cache_dir = self._image_cache_dir()
        proxy = self.settings.proxy_url
        run_async(
            self,
            lambda: self._fetch_image_cached(url, cache_dir, proxy),
            lambda r: self._on_popup_image(url, r, cache_dir))

    @staticmethod
    def _popup_offset():
        from PySide6.QtCore import QPoint
        return QPoint(16, 16)

    def _on_popup_image(self, url: str, packed,
                        cache_dir=None) -> None:
        if url != self._popup_image_url:
            return  # 既に別のリンクへ移動済み
        result, from_cache = packed
        pixmap = self.decode_image(url, result.body) \
            if result.status == 200 else None
        if pixmap is None:
            if from_cache and result.status == 200:
                # 壊れたキャッシュは捨てて取り直す（1回だけ）
                self._discard_image_cache(url, cache_dir)
                proxy = self.settings.proxy_url
                run_async(
                    self,
                    lambda: self._fetch_image_cached(
                        url, None, proxy),
                    lambda r: self._on_popup_image(url, r, cache_dir))
                return
            reason = _fail_reason(result) \
                if result.status != 200 else "画像として読めません"
            self.image_popup.setText(f"取得に失敗（{reason}）")
        else:
            if not from_cache:
                self._save_image_cache(url, result.body, cache_dir)
            scaled = pixmap.scaled(
                480, 360, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
            self.image_popup.setPixmap(scaled)
        self.image_popup.adjustSize()
        self.image_popup.move(QCursor.pos() + self._popup_offset())
        self.image_popup.show()

    def decode_image(self, url: str, body: bytes) -> QPixmap | None:
        """Qtで読めなければSusieプラグインでデコードする。"""
        pixmap = QPixmap()
        if pixmap.loadFromData(body):
            return pixmap
        filename = url.split("?")[0].rsplit("/", 1)[-1]
        bmp = self.susie.decode(filename, body)
        if bmp and pixmap.loadFromData(bmp):
            return pixmap
        return None

    def _ensure_image_viewer(self) -> ImageViewerWidget:
        """タブ式ビューアを1つだけ保持する（設定は config に保存）。"""
        if self._image_viewer is None:
            self._image_viewer = ImageViewerWidget(
                self,
                cache_dir=self._image_cache_dir(),
                proxy=self.settings.proxy_url,
                decode=lambda u, body: self.decode_image(u, body),
                open_external=self.open_external,
                two_page=self.settings.image_two_page,
                right_to_left=self.settings.image_right_to_left,
                fit=self.settings.image_fit,
                on_settings_changed=self._save_image_viewer_settings)
        return self._image_viewer

    def _save_image_viewer_settings(self, two_page: bool,
                                    right_to_left: bool,
                                    fit: bool) -> None:
        self.settings.image_two_page = two_page
        self.settings.image_right_to_left = right_to_left
        self.settings.image_fit = fit
        self.settings.save(self.log_dir / "config.json")

    def open_image_viewer(self, url: str) -> None:
        """画像をタブで開く。ビューアドック表示中はドックに、
        そうでなければビューア窓にタブ追加する。"""
        viewer = self._ensure_image_viewer()
        if self.viewer_dock.isVisible():
            # 窓へ移した後も dock.widget() が古い参照を返すことが
            # あるので、実際の親で判定して付け直す
            if viewer.parent() is not self.viewer_dock:
                self.viewer_dock.setWidget(viewer)
            # ビューア窓からドックへ移したら空の窓を残さない
            # （最大化・最前面・全画面のままだと本体を覆う）
            if self._image_dialog is not None:
                self._image_dialog.hide()
            viewer.open_image(url)
            viewer.setFocus()
            return
        if self._image_dialog is None:
            self._image_dialog = ImageViewerDialog(
                self, viewer=viewer)
            dialog = self._image_dialog
            from PySide6.QtGui import QGuiApplication
            screens = [(scr.availableGeometry().x(),
                        scr.availableGeometry().y(),
                        scr.availableGeometry().width(),
                        scr.availableGeometry().height())
                       for scr in QGuiApplication.screens()]
            geometry = clamp_geometry(
                self.settings.image_viewer_geometry, screens)
            if geometry is not None:
                dialog.setGeometry(*geometry)
            if self.settings.image_viewer_always_on_top:
                dialog.set_always_on_top(True)

            def save_geometry(values):
                self.settings.image_viewer_geometry = values
                self.settings.save(self.log_dir / "config.json")

            def save_top(on):
                self.settings.image_viewer_always_on_top = on
                self.settings.save(self.log_dir / "config.json")

            dialog._on_geometry_changed = save_geometry
            dialog._on_always_on_top_changed = save_top
        elif viewer.parent() is not self._image_dialog:
            # ドックへ移した後でも窓へ付け直す（同じオブジェクト
            # なので identity 判定では移し替えを検出できない）
            self._image_dialog.viewer = viewer
            self._image_dialog.layout().addWidget(viewer)
        self._image_dialog.open_image(url)

    def _image_cache_dir(self) -> Path | None:
        """VwCache フォルダ（設定で無効なら None）。"""
        if not self.settings.image_cache:
            return None
        if self.settings.image_cache_path:
            return Path(self.settings.image_cache_path)
        return self.log_dir / "VwCache"

    @staticmethod
    def _fetch_image_cached(url: str, cache_dir: Path | None,
                            proxy: str):
        """VwCache にあればそれを、無ければ取得する（ワーカースレッド用）。

        ファイルとネットワークだけ触り、GUI には触らない。
        戻り値は (FetchResult, キャッシュから読んだか)。
        """
        if cache_dir is not None:
            try:
                body = image_cache_path(cache_dir, url).read_bytes()
            except OSError:
                body = b""
            if body:
                return FetchResult(status=200, body=body), True
        return fetch(url, proxy=proxy), False

    def _save_image_cache(self, url: str, body: bytes,
                          cache_dir: Path | None) -> None:
        if cache_dir is None or not body:
            return
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            image_cache_path(cache_dir, url).write_bytes(body)
        except OSError as e:
            self.statusBar().showMessage(
                f"画像キャッシュを保存できません: {e}")

    @staticmethod
    def _discard_image_cache(url: str,
                             cache_dir: Path | None) -> None:
        if cache_dir is None:
            return
        try:
            image_cache_path(cache_dir, url).unlink(missing_ok=True)
        except OSError:
            pass

    def _load_inline_thumbnails(self, view, thread: Thread,
                                visible_numbers=None) -> None:
        """画像・動画サムネイルと BE アイコンを非同期取得する。

        BE アイコン（sssp:// → https 読み替え済み）は小さいので
        通常画像より優先し、上限も別枠にする（アイコンが多い
        スレで通常画像の枠を食わない／その逆も防ぐ）。
        取得は VwCache 経由で、同じアイコンは再取得しない。
        visible_numbers があれば表示中レス分だけ取る
        （NGあぼーん・抽出で隠れたレスの画像・動画を取りに
        行かない／勝手に再生しない）。
        YouTube は公式サムネイル画像を通常画像と同じ経路で、
        動画ファイルはフレーム取得（videoops）で取る。
        """
        icons: list[str] = []
        urls: list[str] = []
        videos: list[str] = []
        seen: set[str] = set()
        for res in thread.res_list:
            if visible_numbers is not None \
                    and res.number not in visible_numbers:
                continue
            for url in be_icon_urls(res.body):
                if url not in seen:
                    seen.add(url)
                    icons.append(url)
            for url in image_urls(res.body):
                if url not in seen:
                    seen.add(url)
                    urls.append(url)
            for url in video_urls(res.body):
                if url in seen:
                    continue
                seen.add(url)
                kind, video_id = classify_video_url(url)
                if kind == "youtube":
                    thumb = youtube_thumbnail_url(video_id)
                    if thumb not in seen:
                        seen.add(thumb)
                        urls.append(thumb)
                elif kind == "file":
                    videos.append(url)
        if videos:
            self._load_video_thumbnails(view, videos)
        cache_dir = self._image_cache_dir()
        proxy = self.settings.proxy_url
        for url in icons[:60] + urls[:30]:
            # デコード済みがあれば取得もデコードもやり直さない
            # （リロード・再描画のたびに最大90枚を読み直していた）
            pixmap = self._thumbnail_pixmap_cache().get(url)
            if pixmap is not None:
                self._queue_thumbnail(view, url, pixmap)
                continue
            run_async(
                self,
                lambda u=url: self._fetch_image_cached(
                    u, cache_dir, proxy),
                lambda r, u=url: self._on_thumbnail(
                    view, u, r, cache_dir))

    def _thumbnail_pixmap_cache(self):
        cache = getattr(self, "_thumb_pixmap_cache", None)
        if cache is None:
            from .perfcache import BoundedCache
            cache = self._thumb_pixmap_cache = BoundedCache(180)
        return cache

    def _queue_thumbnail(self, view, url: str, pixmap) -> None:
        """サムネイル表示を少し溜めてまとめて当てる。

        1枚ごとに文書全体を markContentsDirty して位置を
        戻すと、最大90枚で全再レイアウトが90回走り固まる。
        60ms 溜めて、位置保持も再レイアウトも1回で済ませる。
        """
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is None:
            pending = self._pending_thumbnails = {}
        entry = pending.get(id(view))
        if entry is None:
            entry = pending[id(view)] = [view, {}]
            QTimer.singleShot(
                60, lambda vid=id(view): self._flush_thumbnails(vid))
        entry[1][url] = pixmap

    def _flush_thumbnails(self, view_id: int) -> None:
        pending = getattr(self, "_pending_thumbnails", None) or {}
        entry = pending.pop(view_id, None)
        if entry is None:
            return
        view, pixmaps = entry
        # 溜め込み中にタブを閉じていたら、孤児ビューへ
        # サムネイルとスクロール復元を当てない
        tabs = getattr(self, "tabs", None)
        if tabs is not None and not any(
                v is view for _t, v in list(tabs.values())):
            return
        from PySide6.QtGui import QTextDocument
        try:
            # 画像が入ると上側の高さが増えて見ていたレスが
            # 下へずれるので、レス番号基準で位置を保持する
            anchor = view.capture_scroll_anchor() \
                if hasattr(view, "capture_scroll_anchor") else None
            document = view.document()
            for url, pixmap in pixmaps.items():
                document.addResource(
                    QTextDocument.ResourceType.ImageResource,
                    QUrl(url), pixmap)
            document.markContentsDirty(0, document.characterCount())
            if anchor is not None:
                # 理由表示・抽出0件の文書に古いサムネイルが
                # 届いても、保留中の位置を消さない
                view.restore_scroll_anchor(
                    anchor, defer_if_no_anchor=True)
        except RuntimeError:
            pass  # ビューが既に閉じられている

    @staticmethod
    def _thumbnail_failure_pixmap(reason: str,
                                  label: str = "画像") -> QPixmap:
        """取得失敗を理由付きで見せるプレースホルダ画像。"""
        from PySide6.QtGui import QColor, QPainter
        text = f"{label}取得失敗（{reason}）"
        if len(text) > 28:
            text = text[:27] + "…"
        pixmap = QPixmap(240, 28)
        pixmap.fill(QColor("#eeeeee"))
        painter = QPainter(pixmap)
        painter.setPen(QColor("#888888"))
        painter.drawRect(0, 0, pixmap.width() - 1,
                         pixmap.height() - 1)
        painter.setPen(QColor("#333333"))
        painter.drawText(6, 19, text)
        painter.end()
        return pixmap

    def _on_thumbnail(self, view, url: str, packed,
                      cache_dir: Path | None = None) -> None:
        result, from_cache = packed

        def show(pixmap) -> None:
            self._queue_thumbnail(view, url, pixmap)

        if result.status != 200:
            reason = _fail_reason(result)
            label = "動画サムネイル" \
                if is_youtube_thumbnail_url(url) else "画像"
            show(self._thumbnail_failure_pixmap(reason, label))
            self.statusBar().showMessage(
                f"{label}を取得できません（{reason}）: {url}")
            return
        pixmap = self.decode_image(url, result.body)
        if pixmap is None:
            if from_cache:
                # 壊れたキャッシュは捨てて取り直す（1回だけ。
                # 取り直し側は from_cache=False なのでループしない）
                self._discard_image_cache(url, cache_dir)
                proxy = self.settings.proxy_url
                run_async(
                    self,
                    lambda: self._fetch_image_cached(url, None, proxy),
                    lambda r: self._on_thumbnail(
                        view, url, r, cache_dir))
                return
            show(self._thumbnail_failure_pixmap(
                "画像として読めません"))
            self.statusBar().showMessage(
                f"画像として読めませんでした: {url}")
            return
        if not from_cache:
            self._save_image_cache(url, result.body, cache_dir)
        if pixmap.width() > 320 or pixmap.height() > 720:
            # 縦長画像を幅320のまま保持するとキャッシュ180枚で
            # メモリが膨らむので、高さも720で頭打ちにする
            # （縦横比は保つ）
            pixmap = pixmap.scaled(
                320, 720, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        if is_youtube_thumbnail_url(url):
            # クリックで再生できることが分かるよう▶を重ねる
            from .videoops import draw_play_badge
            pixmap = draw_play_badge(pixmap)
        self._thumbnail_pixmap_cache().put(url, pixmap)
        show(pixmap)
