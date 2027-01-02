"""画像ビューア・画像キャッシュ・モザイク・GIF/サムネイル取得（MainWindowミックスイン）。

popupops.py から分割（2026-12-28 リファクタリング）。PopupOpsMixin が継承する。"""

from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QPixmap
from .asyncutil import _fail_reason, run_async
from .dialogs import ImageViewerDialog, ImageViewerWidget
from .image_viewer import clamp_geometry, delete_image_cache_files, image_cache_path
from .model import Thread
from .net import FetchResult, fetch
from .render import (
    body_media_urls, is_be_icon_https_url, selected_image_urls, selected_media_urls, selected_urls)
from .video import (
    classify_video_url, is_youtube_thumbnail_url, video_thumbnail_resource, youtube_thumbnail_url)
from .thumblimits import (thumbnail_fetch_allowed,
                          thumbnail_manual_fetch_enabled)


class ImageThumbnailOpsMixin:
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

    @staticmethod
    def _decode_qimage_worker(body: bytes, box,
                              upscale: bool = False):
        """ワーカースレッド用: デコードと縮小をGUI外で行う。

        QPixmap はGUIスレッド専用だが QImage はワーカーで
        作れる。大きい画像のデコード＋Smooth縮小をGUIで
        やると、その間スクロールが詰まる。Qtで読めない
        形式（Susieプラグイン分）は None を返し、呼び出し
        側がGUIで decode_image へフォールバックする。
        """
        if not body:
            return None
        from PySide6.QtGui import QImage
        image = QImage.fromData(body)
        if image.isNull():
            return None
        box_w, box_h = box
        if upscale or image.width() > box_w \
                or image.height() > box_h:
            image = image.scaled(
                box_w, box_h, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        return image

    def _fetch_with_decode(self, fetch_fn, box,
                           upscale: bool = False):
        """ワーカースレッド用: 取得結果へデコード済みを添える。

        戻り値は取得結果タプルの末尾に QImage（読めなければ
        None）を足したもの。取得失敗時はデコードしない。
        """
        packed = fetch_fn()
        result = packed[0]
        image = None
        if getattr(result, "status", None) == 200:
            image = self._decode_qimage_worker(
                result.body, box, upscale=upscale)
        # 取得経路でタプル長が違う（キャッシュ経路は2要素、
        # 補正経路は3要素）ので、末尾へ足す前に
        # (結果, キャッシュからか, 最終ターゲット, QImage)
        # へ揃える。揃えないと受け側が QImage を最終
        # ターゲットと取り違える
        normalized = tuple(packed) + (None,) * (3 - len(packed))
        return normalized[:3] + (image,)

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
                on_settings_changed=self._save_image_viewer_settings,
                replacer_provider=self.ensure_image_replacer,
                tab_wheel_provider=self.tab_wheel_provider,
                delete_cache_handler=self.delete_image_cache_urls,
                mosaic_provider=lambda urls:
                self._image_mosaic_needed(*urls),
                mosaic_revealed=self._image_mosaic_revealed(),
                ng_url_handler=lambda pattern:
                self._add_ng_rule("url", pattern),
                on_cache_saved=lambda key, url, size:
                self.record_image_cache(key, url, size))
        else:
            # 設定でキャッシュ先・プロキシを変えた後も旧い
            # フォルダへ読み書きしない
            self._image_viewer.cache_dir = self._image_cache_dir()
            self._image_viewer.proxy = self.settings.proxy_url
            self._image_viewer._delete_cache_handler = \
                self.delete_image_cache_urls
            self._image_viewer._mosaic_provider = \
                lambda urls: self._image_mosaic_needed(*urls)
            self._image_viewer._mosaic_revealed = \
                self._image_mosaic_revealed()
            self._image_viewer._ng_url_handler = \
                lambda pattern: self._add_ng_rule("url", pattern)
            self._image_viewer._on_cache_saved = \
                lambda key, url, size: \
                self.record_image_cache(key, url, size)
        self._wire_media_viewer_switch(self._image_viewer)
        return self._image_viewer

    def _save_image_viewer_settings(self, two_page: bool,
                                    right_to_left: bool,
                                    fit: bool) -> None:
        self.settings.image_two_page = two_page
        self.settings.image_right_to_left = right_to_left
        self.settings.image_fit = fit
        try:
            self.settings.save(self.config_dir / "config.json")
        except OSError as e:
            # 表示には反映済み。保存失敗で見開き切替自体を
            # 例外で止めない。一括オープンの成功表示に消され
            # ないよう呼び出し側へも残す
            self._image_settings_save_error = str(e)
            self.statusBar().showMessage(
                f"画像ビューア設定を保存できませんでした: {e}")

    # 選択からまとめて開く上限（全選択で数百タブ作らない）
    SELECTED_IMAGES_MAX = 100

    def _add_selected_images_menu_item(self, menu, selected: str) -> None:
        """右クリックメニューへ選択URL／画像の一括オープンを足す。"""
        all_urls = selected_urls(selected)
        if not all_urls:
            act = menu.addAction(
                "選択したURLをすべて開く（URLなし）")
            act.setEnabled(False)
            act = menu.addAction(
                "選択したURLをブラウザで開く（URLなし）")
            act.setEnabled(False)
        else:
            cap = getattr(self, "SELECTED_URLS_MAX", 100)
            label = f"選択したURLをすべて開く（{len(all_urls)}件）" \
                if len(all_urls) <= cap else \
                f"選択したURLをすべて開く（{cap}件まで／" \
                f"全{len(all_urls)}件）"
            menu.addAction(
                label,
                lambda _checked=False, t=selected:
                self.open_selected_urls(t))
            browser_label = \
                f"選択したURLをブラウザで開く（{len(all_urls)}件）" \
                if len(all_urls) <= cap else \
                f"選択したURLをブラウザで開く（{cap}件まで／" \
                f"全{len(all_urls)}件）"
            menu.addAction(
                browser_label,
                lambda _checked=False, t=selected:
                self.open_selected_urls_in_browser(t))
        urls = selected_image_urls(
            selected, classifier=self.image_classifier)
        if not urls:
            act = menu.addAction(
                "選択した画像を見開きで開く（画像URLなし）")
            act.setEnabled(False)
        elif len(urls) == 1:
            menu.addAction(
                # 見開き設定が既にオンなら次のタブと並ぶため
                # 「単画面」とは名乗らない（設定は変えない）
                "選択した画像を開く（1件）",
                lambda _checked=False, t=selected:
                self.open_selected_images_spread(t))
        else:
            menu.addAction(
                f"選択した画像を見開きで開く（{len(urls)}件）",
                lambda _checked=False, t=selected:
                self.open_selected_images_spread(t))
        media_urls = selected_media_urls(
            selected, classifier=self.image_classifier)
        if media_urls:
            menu.addAction(
                "選択した画像のキャッシュを削除"
                f"（{len(media_urls)}件）",
                lambda _checked=False, t=selected:
                self.delete_selected_image_cache(t))
        else:
            act = menu.addAction(
                "選択した画像のキャッシュを削除（画像URLなし）")
            act.setEnabled(False)

    def _image_cache_counter(self) -> int:
        return getattr(self, "_image_cache_delete_counter", 0)

    def delete_selected_image_cache(self, selected: str) -> None:
        """選択テキスト中の画像URLのキャッシュを削除する。"""
        if not (selected or "").strip():
            self.statusBar().showMessage(
                "画像URLを含む範囲が選択されていません")
            return
        urls = selected_media_urls(
            selected, classifier=self.image_classifier)
        if not urls:
            self.statusBar().showMessage(
                "選択範囲に画像URLがありません"
                "（画像・動画直リンク、YouTubeと "
                "ImageViewURLReplace.dat で画像扱いになる"
                "URLが対象）")
            return
        self.delete_image_cache_urls(urls)

    def _remember_image_cache_final(self, original, final) -> None:
        """$EXTRACT 等で確定した最終URLを元URLと対応付けて覚える。

        削除時に元URLから最終URLは引き直せない（抽出元ページの
        再取得が要る）ため、取得完了時に覚えた分も一緒に消す。
        覚えていない最終キーは、元URLキーを消せば次回抽出後に
        最終キー側の旧キャッシュが当たってしまうので重要。
        """
        if not original or not final or original == final:
            return
        finals = getattr(self, "_image_cache_final_urls", None)
        if finals is None:
            finals = self._image_cache_final_urls = {}
        finals.setdefault(original, set()).add(final)

    def _forced_thumbnail_urls(self) -> dict:
        forced = getattr(self, "_thumb_force_urls", None)
        if forced is None:
            forced = self._thumb_force_urls = {}
        return forced

    def delete_image_cache_urls(
            self, urls, announce: bool = True,
            force_refetch: bool = True,
            rerender: bool = True) -> dict:
        """指定画像URLの VwCache を削除し、再取得できる状態へ。

        補正後URL・元URLの両キー、サムネイルのファイル／
        デコード済み／GIF再生・保持本文／文書リソース、
        ビューア保持画像まで一緒に捨てる。補正後・抽出最終
        URLから消した場合も、元URLキーで保持している
        サムネイルまで辿って消す。取得中の旧結果が
        完了時に書き戻さないよう削除世代も進める。ファイル
        キャッシュ無効時もメモリ上の保持分は捨てる。
        force_refetch では対象を「上限を超えて取り直す分」に
        覚える。全選択してキャッシュ削除したのに上限表示の
        まま取り直せない、を防ぐため（ログ削除に伴う削除
        ではタブ自体が閉じるので覚えない）。
        戻り値は件数の辞書（呼び出し側の最終表示用）。
        """
        targets: list[str] = []
        for url in urls or []:
            if isinstance(url, str) and url.strip() \
                    and url.strip() not in targets:
                targets.append(url.strip())
        if not targets:
            if announce:
                self.statusBar().showMessage(
                    "キャッシュを削除する画像URLがありません")
            return {"deleted": 0, "targets": 0, "missing": 0}
        cache_dir = self._image_cache_dir()
        # 元URL→キャッシュキー候補（補正後・元・抽出最終・
        # 動画サムネイル）と $EXTRACACHE 判定。サムネイルは
        # スレ本文の元URLキーで保持されるため、ビューア／
        # ポップアップの補正後・最終URLから消すときは逆向き
        # （最終→元）にも辿らないとサムネイルだけ残る
        variants: dict[str, list[str]] = {}
        extracache = 0
        finals = getattr(self, "_image_cache_final_urls", {}) or {}
        reverse_finals: dict[str, set[str]] = {}
        for original, final_urls in finals.items():
            for final in final_urls or ():
                reverse_finals.setdefault(final, set()).add(
                    original)

        def expand(keys):
            """キー集合を補正・抽出・動画サムネイル分まで広げる。"""
            expanded = list(dict.fromkeys(
                key for key in keys if key))
            seen = set(expanded)
            is_extracache = False
            changed = True
            while changed:
                changed = False
                for key in list(expanded):
                    candidates = []
                    try:
                        target = self.resolve_image_target(
                            key, "open")
                    except Exception:  # noqa: BLE001
                        target = None
                    if target is not None:
                        candidates.extend(
                            (target.url, target.original_url))
                        if target.extracache:
                            is_extracache = True
                    candidates.extend(finals.get(key, ()))
                    candidates.extend(
                        reverse_finals.get(key, ()))
                    # 動画URLが対象なら動画サムネイル／YouTube
                    # サムネイルのキーも同じ対象として消す
                    kind, video_id = classify_video_url(key)
                    if kind == "youtube" and video_id:
                        candidates.append(
                            youtube_thumbnail_url(video_id))
                    elif kind == "file":
                        candidates.append(key + "#video-thumb")
                    for candidate in candidates:
                        if candidate and candidate not in seen:
                            seen.add(candidate)
                            expanded.append(candidate)
                            changed = True
            return expanded, is_extracache

        for url in targets:
            keys, is_extracache = expand([url])
            if is_extracache:
                extracache += 1
            variants[url] = keys
        # ビューアで開いている分は、抽出で確定した最終URLも
        # そのページから拾って一緒に消す。拾ったキーから
        # 元URL側へも改めて広げる
        viewer = getattr(self, "_image_viewer", None)
        if viewer is not None:
            for page in getattr(viewer, "pages", []) or []:
                page_keys = {getattr(page, "url", ""),
                             getattr(page, "fetch_url", ""),
                             getattr(page, "key", "")}
                for url, keys in list(variants.items()):
                    if page_keys & set(keys):
                        variants[url] = expand(
                            keys + [key for key in page_keys
                                    if key])[0]
        all_keys = list(dict.fromkeys(
            key for keys in variants.values() for key in keys))
        if cache_dir is None:
            deleted_keys, errors = set(), []
        else:
            deleted_keys, _missing_keys, errors = \
                delete_image_cache_files(cache_dir, all_keys)
        deleted = sum(1 for keys in variants.values()
                      if any(k in deleted_keys for k in keys))
        missing = len(targets) - deleted
        # 取得中分が完了時に書き戻さないよう世代を刻む
        counter = self._image_cache_counter() + 1
        self._image_cache_delete_counter = counter
        deleted_at = getattr(
            self, "_image_cache_deleted_at", None)
        if deleted_at is None:
            deleted_at = self._image_cache_deleted_at = {}
        for key in all_keys:
            deleted_at[key] = counter
        # メモリ上のデコード済みサムネイルも捨てる
        for attr in ("_thumb_pixmap_cache",
                     "_video_pixmap_cache"):
            thumbs = getattr(self, attr, None)
            if thumbs is not None:
                for key in all_keys:
                    thumbs.discard(key)
        # 溜めて表示待ちのサムネイルも捨てる（残すと
        # 削除直後の flush で古いピクスマップが文書へ戻る。
        # 動画フレームは専用資源キーで溜まる）
        resource_keys = set(all_keys) | {
            video_thumbnail_resource(key) for key in all_keys}
        pending = getattr(self, "_pending_thumbnails", None)
        if pending:
            for entry in list(pending.values()):
                if len(entry) > 1 and isinstance(entry[1], dict):
                    for key in resource_keys:
                        entry[1].pop(key, None)
        if rerender:
            # 文書リソースは setHtml 後も残るため、再描画だけ
            # では取り直し完了まで古いサムネイルが見え続ける。
            # 表示中・非表示を問わず対象分だけ空へ戻す
            tab_views = list(
                getattr(self, "tabs", {}).values())
            if tab_views:
                from PySide6.QtGui import QTextDocument
            seen_views = set()
            for _thread, view in tab_views:
                if id(view) in seen_views:
                    continue
                seen_views.add(id(view))
                try:
                    document = view.document()
                    for key in resource_keys:
                        document.addResource(
                            QTextDocument.ResourceType
                            .ImageResource,
                            QUrl(key), QPixmap())
                    document.markContentsDirty(
                        0, document.characterCount())
                except (AttributeError, RuntimeError):
                    continue
        # ビューア保持画像を捨てて表示分を取り直す
        # （ビューアが無ければ作らない）
        if viewer is not None:
            viewer.cache_dir = cache_dir
            viewer.forget_pages(all_keys)
        # GIFサムネイル再生・保持本文も一緒に捨てる
        _gif_player = getattr(self, "_gif_thumb_player", None)
        if _gif_player is not None:
            _gif_player.forget_urls(all_keys)
        # YouTube サムネイル取得中の動画ページも世代で捨てる
        player = getattr(self, "_video_player", None)
        forget_thumb = getattr(
            player, "forget_youtube_thumbs", None)
        if forget_thumb is not None:
            forget_thumb(all_keys)
        if force_refetch:
            from .thumblimits import remember_forced_thumbnails
            forced = self._forced_thumbnail_urls()
            # 対象だけでなく元URL・補正後・YouTubeサムネイル
            # URLまで覚える。補正後URLから消したときに元URL
            # キーのサムネイルが上限で取り直せない、を防ぐ
            remember_forced_thumbnails(forced, [
                key for key in all_keys
                if not key.endswith("#video-thumb")])
        # ポップアップの古い画像が残らないよう閉じ、
        # スレ表示のサムネイルは再描画で取り直す
        close_popups = getattr(self, "close_popups", None)
        if close_popups is not None:
            close_popups()
        if rerender:
            rerender_all = getattr(
                self, "_rerender_all_tabs", None)
            if rerender_all is not None:
                rerender_all()
        notes = ""
        if cache_dir is None:
            notes += ("（画像キャッシュが無効のためファイルは"
                      "対象外、保持中の画像だけ捨てました）")
        elif missing:
            notes += f"（キャッシュが無かった{missing}件）"
        if extracache:
            notes += (f"（$EXTRACACHE の{extracache}件は"
                      "サーバーへアクセスしないため"
                      "再取得できません）")
        if errors:
            notes += "（削除失敗: " + "／".join(errors[:3]) + "）"
        if announce:
            self.statusBar().showMessage(
                "画像・サムネイルキャッシュを削除しました: "
                f"{deleted}件（対象{len(targets)}件）{notes}")
        return {"deleted": deleted, "targets": len(targets),
                "missing": missing, "notes": notes}

    def open_selected_images_spread(self, selected: str) -> None:
        """選択テキスト中の画像URLをまとめて見開きで開く。

        0件は理由表示、1件は見開き設定を変えずに開く
        （設定がオンなら次のタブと見開き表示になる）。2件以上は見開きにし、右開き／左開きは
        既存設定を使う。既に開いている分は重複タブを作らず
        選択順に寄せる。
        """
        if not (selected or "").strip():
            self.statusBar().showMessage(
                "画像URLを含む範囲が選択されていません")
            return
        urls = selected_image_urls(
            selected, classifier=self.image_classifier)
        if not urls:
            self.statusBar().showMessage(
                "選択範囲に画像URLがありません"
                "（画像直リンクと ImageViewURLReplace.dat で"
                "画像扱いになるURLが対象）")
            return
        total = len(urls)
        urls = urls[:self.SELECTED_IMAGES_MAX]
        capped = len(urls)
        # 開く判定でブロック／FLASH／キャッシュ無しを除く
        targets = []
        skipped = 0
        for url in urls:
            target = self.resolve_image_target(url, "open")
            if target.blocked or target.flash or (
                    target.extracache and not
                    self._image_target_cached(target)):
                skipped += 1
                continue
            targets.append(target)
        if not targets:
            self.statusBar().showMessage(
                "選択した画像は開けませんでした"
                "（ImageViewURLReplace.dat の指定による）")
            return
        urls = targets
        # 最前面ポップアップがビューア窓／ドックを覆わないよう閉じる
        close_popups = getattr(self, "close_popups", None)
        if close_popups is not None:
            close_popups()
        self._image_settings_save_error = ""
        if len(urls) == 1:
            self._open_image_viewer_urls(urls)
            self.statusBar().showMessage(
                "画像URLが1件のため見開き設定は変えずに開きました")
            return
        _current, added, existing = self._open_image_viewer_urls(
            urls, two_page=True)
        direction = "右開き" if self.settings.image_right_to_left \
            else "左開き"
        note = f"（既に開いていた{existing}件はそのまま）" \
            if existing else ""
        if skipped:
            note += f"（開けない{skipped}件は除きました）"
        if total > capped:
            note += (f"（上限{self.SELECTED_IMAGES_MAX}件まで、"
                     f"残り{total - capped}件は開いていません）")
        save_error = getattr(
            self, "_image_settings_save_error", "")
        if save_error:
            note += f"（見開き設定を保存できませんでした: {save_error}）"
        self.statusBar().showMessage(
            f"選択した画像{len(urls)}件を見開き（{direction}）"
            f"で開きました{note}")

    def _show_existing_image_viewer(self) -> bool:
        """開いている画像ビューアを前面へ（切り替え用）。"""
        viewer = getattr(self, "_image_viewer", None)
        if viewer is None or not getattr(viewer, "pages", None):
            return False
        dialog = getattr(self, "_image_dialog", None)
        if dialog is not None and viewer.parent() is dialog:
            if dialog.isMinimized():
                dialog.setWindowState(
                    dialog.windowState()
                    & ~Qt.WindowState.WindowMinimized)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            viewer.show()
            viewer.setFocus()
            return True
        if viewer.parent() is not self.viewer_dock:
            self._park_viewer_dock_widget(keep=viewer)
            self.viewer_dock.setWidget(viewer)
        viewer.show()
        if dialog is not None and dialog.isVisible():
            dialog.hide()  # 空の窓枠だけ片付ける
        self.viewer_dock.show()
        self.viewer_dock.raise_()
        viewer.setFocus()
        return True

    def open_image_viewer(self, url: str) -> None:
        """画像をタブで開く。ビューアドック表示中はドックに、
        そうでなければビューア窓にタブ追加する。"""
        self._open_image_viewer_urls([url])

    def _open_image_viewer_urls(self, urls, *, two_page=None):
        """複数画像をドック／窓のビューアでまとめて開く。"""
        viewer = self._ensure_image_viewer()
        self._note_media_viewer_opened("image")
        if self.viewer_dock.isVisible():
            # 窓へ移した後も dock.widget() が古い参照を返すことが
            # あるので、実際の親で判定して付け直す
            if viewer.parent() is not self.viewer_dock:
                # 動画プレイヤーがドックにいれば一時停止して
                # 退避してから付け替える（裏で鳴らさない）。
                # 再生中だったら動画へ切り替えたとき続きから
                video = getattr(self, "_video_player", None)
                if video is not None and \
                        video.parent() is self.viewer_dock and \
                        video.current_is_playing():
                    self._video_resume_on_switch = True
                self._park_viewer_dock_widget(keep=viewer)
                self.viewer_dock.setWidget(viewer)
                viewer.show()  # 退避時の hide() を残さない
            # ビューア窓からドックへ移したら空の窓を残さない
            # （最大化・最前面・全画面のままだと本体を覆う）
            if self._image_dialog is not None:
                self._image_dialog.hide()
            result = viewer.open_images(urls, two_page=two_page)
            viewer.setFocus()
            self._refresh_media_viewer_switch_buttons()
            return result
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
            dialog._saved_geometry_values = \
                list(self.settings.image_viewer_geometry or [])
            dialog._shown_geometry_values = \
                list(geometry) if geometry is not None else None
            if self.settings.image_viewer_always_on_top:
                dialog.set_always_on_top(True)

            def save_geometry(values):
                self.settings.image_viewer_geometry = values
                try:
                    self.settings.save(self.config_dir / "config.json")
                except OSError as e:
                    self.statusBar().showMessage(
                        "画像ビューアの位置・サイズを"
                        f"保存できませんでした: {e}")

            def save_top(on):
                self.settings.image_viewer_always_on_top = on
                try:
                    self.settings.save(self.config_dir / "config.json")
                except OSError as e:
                    self.statusBar().showMessage(
                        "画像ビューアの最前面設定を"
                        f"保存できませんでした: {e}")

            dialog._on_geometry_changed = save_geometry
            dialog._on_always_on_top_changed = save_top
        elif viewer.parent() is not self._image_dialog:
            # ドックへ移した後でも窓へ付け直す（同じオブジェクト
            # なので identity 判定では移し替えを検出できない）
            self._image_dialog.viewer = viewer
            self._image_dialog.layout().addWidget(viewer)
            viewer.show()  # 退避時の hide() を残さない
        result = self._image_dialog.open_images(
            urls, two_page=two_page)
        self._refresh_media_viewer_switch_buttons()
        return result

    def _image_cache_dir(self) -> Path | None:
        """VwCache フォルダ（設定で無効なら None）。"""
        if not self.settings.image_cache:
            return None
        if self.settings.image_cache_path:
            # 明示設定は尊重。相対パスは作業フォルダではなく
            # exe直下基準
            from .paths import resolve_configured_path
            return resolve_configured_path(
                self.settings.image_cache_path,
                getattr(self, "app_dir", None))
        return self.log_dir / "VwCache"

    @staticmethod
    def _fetch_image_cached(url: str, cache_dir: Path | None,
                            proxy: str,
                            cache_only: bool = False):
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
        if cache_only:
            return FetchResult(
                status=0, body=b"",
                error="キャッシュがありません"), False
        return fetch(url, proxy=proxy), False

    def _save_image_cache(self, url: str, body: bytes,
                          cache_dir: Path | None,
                          epoch: int | None = None,
                          cache_counter: int | None = None) -> None:
        if cache_dir is None or not body:
            return
        if cache_counter is not None:
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {})
            if deleted_at.get(url, 0) > cache_counter:
                return  # 取得中に削除された分を書き戻さない
        if epoch is not None and epoch != getattr(
                self, "_log_clean_epoch", 0):
            return  # 一括削除前に始めた取得でキャッシュを戻さない
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            image_cache_path(cache_dir, url).write_bytes(body)
        except OSError as e:
            self.statusBar().showMessage(
                f"画像キャッシュを保存できません: {e}")
            return
        # キャッシュ履歴（URL・取得日時）へ記録する
        record = getattr(self, "record_image_cache", None)
        if record is not None:
            record(url, url, len(body))

    @staticmethod
    def _discard_image_cache(url: str,
                             cache_dir: Path | None) -> None:
        if cache_dir is None:
            return
        try:
            image_cache_path(cache_dir, url).unlink(missing_ok=True)
        except OSError:
            pass

    def _image_mosaic_revealed(self) -> set:
        revealed = getattr(self, "_mosaic_revealed_urls", None)
        if revealed is None:
            revealed = self._mosaic_revealed_urls = set()
        return revealed

    def _image_mosaic_needed(self, *urls) -> bool:
        candidates = [u for u in urls
                      if isinstance(u, str) and u
                      and not is_be_icon_https_url(u)]
        if not candidates:
            return False
        from .imagemask import image_mosaic_needed
        return image_mosaic_needed(
            getattr(self, "settings", None),
            getattr(self, "ng_filter", None), candidates,
            revealed=self._image_mosaic_revealed())

    def _mosaic_pixmap_for(self, url, pixmap, *extra_urls):
        if pixmap is None or not self._image_mosaic_needed(
                url, *extra_urls):
            return pixmap
        from .imagemask import mosaic_pixmap
        return mosaic_pixmap(pixmap)

    def _reveal_image_mosaic(self, *urls) -> bool:
        """モザイク中なら解除して True（開く操作を1回消費）。"""
        candidates = [u for u in urls
                      if isinstance(u, str) and u]
        if not candidates or not self._image_mosaic_needed(
                *candidates):
            return False
        self._image_mosaic_revealed().update(candidates)
        rerender = getattr(self, "_rerender_all_tabs", None)
        if rerender is not None:
            rerender()
        viewer = getattr(self, "_image_viewer", None)
        if viewer is not None:
            viewer._refresh()
        # 表示中の画像ポップアップもその場で素通しへ
        # （文脈スレが無いと再描画の閉じる経路に当たらない）
        refresh_popup = getattr(
            self, "_refresh_popup_mosaic", None)
        if refresh_popup is not None:
            refresh_popup()
        self.statusBar().showMessage(
            "モザイクを解除しました（もう一度クリックで開きます）")
        return True

    def _ng_url_patterns(self):
        return tuple(sorted(
            r.pattern for r in getattr(
                getattr(self, "ng_filter", None), "rules", [])
            if r.kind == "url"))

    def _sync_ng_url_rules(self, previous) -> None:
        if previous == self._ng_url_patterns():
            return
        # NG管理で追加／削除／取り込みしたら解除済みを持ち越さず、
        # 開いているビューアにも即反映する
        self._image_mosaic_revealed().clear()
        for attr in ("_image_viewer", "_image_dialog"):
            viewer = getattr(self, attr, None)
            inner = getattr(viewer, "viewer", viewer)
            refresh = getattr(inner, "_refresh", None)
            if refresh is not None:
                refresh()

    def _mosaic_settings_tuple(self):
        return (getattr(self.settings, "image_mosaic_all", False),
                getattr(self.settings, "image_mosaic_ng_url", True))

    def _sync_image_mosaic_settings(self, previous) -> None:
        if previous != self._mosaic_settings_tuple():
            self._image_mosaic_revealed().clear()
            close = getattr(self, "close_popups", None)
            if close is not None:
                close()  # 表示中ホバー画像を旧判定で残さない

    def _gif_thumbnails_enabled(self) -> bool:
        return bool(getattr(self.settings, "embed_images", True)
                    and getattr(self.settings,
                                "animate_gif_thumbnails", False)
                    is True)

    def _gif_thumbnail_player(self, create: bool = False):
        player = getattr(self, "_gif_thumb_player", None)
        if player is None and create:
            from .gifthumb import GifThumbnailPlayer
            player = self._gif_thumb_player = GifThumbnailPlayer(
                self,
                is_view_alive=lambda v: any(
                    view is v for _t, view in list(
                        getattr(self, "tabs", {}).values())))
        if player is not None:
            # 設定のサイズ上限を毎回同期する（設定OK後の再描画・
            # 取得完了のどちらから来ても新しい上限で判定する）
            from .thumblimits import sanitize_gif_thumb_max_mb
            player.set_max_bytes(sanitize_gif_thumb_max_mb(
                getattr(self.settings, "gif_thumbnail_max_mb",
                        32)) * 1024 * 1024)
        return player

    def _register_gif_thumbnail(self, view, url, body, pixmap,
                                generation,
                                mosaic_urls=()) -> None:
        if not self._gif_thumbnails_enabled():
            return
        if not self._thumbnail_generation_current(view, generation):
            return  # 再描画・上限変更前の旧世代結果は当てない
        if is_be_icon_https_url(url) or \
                is_youtube_thumbnail_url(url):
            return  # BEアイコン・YouTubeは静止画のまま
        if self._image_mosaic_needed(
                url, *[u for u in mosaic_urls if u]):
            return  # アニメGIFのフレームでモザイクをすり抜けない
        player = self._gif_thumbnail_player(create=True)
        if not player.register(view, url, body, pixmap, generation):
            # 上限超えで静止画のままになる分は理由を一度だけ出す
            # （理由なしの静止画は「設定が効いていない」に見える）
            reason = player.take_static_reason(url, body)
            if reason:
                self.statusBar().showMessage(reason)

    def _cached_gif_body(self, url, cache_dir):
        """再描画時にGIF本文を取り戻す（保持分→キャッシュファイル）。"""
        player = self._gif_thumbnail_player(create=True)
        body = player.body_for(url)
        if body is not None:
            return body
        # 知らないURLのキャッシュファイルを全部読まない。
        # GIFらしいURLか、過去にGIFと分かった分だけ読む
        if not player.is_known_gif(url) and \
                ".gif" not in url.lower().split("?")[0]:
            return None
        if cache_dir is None:
            return None
        try:
            path = image_cache_path(cache_dir, url)
            if not path.exists() or \
                    path.stat().st_size > player.max_bytes:
                return None
            return path.read_bytes()
        except OSError:
            return None

    def _load_inline_thumbnails(self, view, thread: Thread,
                                visible_res=None) -> None:
        """画像・動画サムネイルと BE アイコンを非同期取得する。

        スレ全体を描画しただけで全レス分を取りに行かない。
        ここでは表示対象レス（NG・抽出で隠れた分を除く）の
        候補だけを記録し、実際の取得は画面内＋前後1画面分
        （_load_thumbnail_window）だけ行う。スクロール・表示・
        リサイズで画面内へ入った分をその都度取得する。
        種類ごとの上限は1回の可視範囲取得で新たに取る件数。
        visible_res はレス番号ではなく表示用レス実体で渡すこと
        （非透明あぼーんは番号が表示側に残るため、元レスを
        番号で引くとあぼーん化したレスの画像を取りに行って
        しまう）。本文は ReplaceStr 適用後で見る。
        """
        # 再描画・上限変更のたびに世代を進める。旧世代の
        # 非同期結果が後から届いて、新しい上限を超えた分まで
        # 表示してしまわないため（キャッシュ保存は続ける）
        generation = self._next_thumbnail_generation(view)
        _gif_player = self._gif_thumbnail_player(
            create=self._gif_thumbnails_enabled())
        if _gif_player is not None:
            _gif_player.begin_view(
                view, generation, self._gif_thumbnails_enabled())
        records = []
        replacer = getattr(self, "replacer", None)
        for res in (thread.res_list if visible_res is None
                    else visible_res):
            body = replacer.apply(res.body) \
                if replacer is not None else res.body
            # BEアイコン・画像・動画の候補は本文1回走査で取る
            # （従来は3関数がそれぞれタグ除去＋URL走査をしていた）
            _icons, _images, _videos = body_media_urls(
                body, classifier=self.image_classifier)
            record = {
                "number": getattr(res, "number", None),
                "icons": list(dict.fromkeys(_icons)),
                "urls": [],
                "videos": [],
                "generated": set(),
                "direct": set(),
                "sources": {},
            }
            seen = set(record["icons"])
            for url in _images:
                record["direct"].add(url)
                if url not in seen:
                    seen.add(url)
                    record["urls"].append(url)
            for url in _videos:
                if url in seen:
                    continue
                seen.add(url)
                if self.image_classifier(url).matched:
                    continue
                kind, video_id = classify_video_url(url)
                if kind == "youtube":
                    thumb = youtube_thumbnail_url(video_id)
                    record["generated"].add(thumb)
                    # NG URL が視聴URL側に当たる場合も
                    # サムネイルを伏せるため元URLを覚える
                    record["sources"][thumb] = url
                    if thumb not in seen:
                        seen.add(thumb)
                        record["urls"].append(thumb)
                elif kind == "file":
                    record["videos"].append(url)
            records.append(record)
        # 窓判定のたびに records 全件から作り直さないよう
        # レス番号→index をここで1回だけ作る
        by_number = {}
        for index, record in enumerate(records):
            by_number.setdefault(record["number"], index)
        context = {
            "generation": generation,
            "records": records,
            "by_number": by_number,
            "windowed": set(),
            "attempted": set(),
            "attempted_videos": set(),
            # □クリック待ち。資源キー -> 取得情報
            "manual": {},
        }
        try:
            view._thumbnail_context = context
            view.on_viewport_changed = \
                lambda v=view: self._load_thumbnail_window(v)
        except (AttributeError, RuntimeError):
            pass
        self._load_thumbnail_window(view)

    def _thumbnail_window_indices(self, view, records,
                                  by_number=None) -> list:
        """画面内＋前後（通常1画面・高速モード3画面）分の
        レスindex。非表示なら空。"""
        from .thumblimits import (centered_res_indices,
                                  viewport_res_indices)
        try:
            if not view.isVisible():
                return []
            viewport = view.viewport()
            height = viewport.height() if viewport else 0
        except (AttributeError, RuntimeError):
            height = 0
        if height <= 0:
            return []
        scroll = 0
        try:
            scroll = view.verticalScrollBar().value()
        except (AttributeError, RuntimeError):
            pass
        from .fastmode import profile_from_settings
        profile = profile_from_settings(
            getattr(self, "settings", None))
        margin = height * profile.viewport_margin_screens
        positions = []
        anchor_positions = getattr(
            view, "_res_anchor_positions", None)
        if callable(anchor_positions):
            try:
                # 先読み分（通常画面1つ分・高速モード3つ分下）
                # までで走査を打ち切る
                positions = anchor_positions(
                    upto_y=scroll + height + margin)
            except (AttributeError, RuntimeError, TypeError):
                positions = []
        if positions:
            if by_number is None:
                by_number = {}
                for index, record in enumerate(records):
                    by_number.setdefault(record["number"], index)
            # アンカー位置は表示順。records側のindexへ写して
            # から可視判定する（ツリー表示でも順序が保たれる）
            mapped = [(number, y) for number, y in positions
                      if number in by_number]
            chosen = viewport_res_indices(
                mapped, scroll, height, margin=margin)
            indices = [by_number[mapped[i][0]] for i in chosen]
            if indices:
                # 画面中心に近いレスから上限枠を使う
                center = scroll + height / 2
                y_by_index = {by_number[n]: y for n, y in mapped}
                indices.sort(
                    key=lambda i: abs(y_by_index[i] - center))
                return indices
        # スキンにレス番号アンカーが無い等で位置が測れない
        # 場合は、見ていた位置（無ければ先頭／末尾固定なら
        # 末尾）の前後だけに絞る。全件取得には戻さない
        center_index = 0
        pending = getattr(view, "_pending_scroll_anchor", None)
        snapshot = getattr(view, "_scroll_snapshot", None)
        anchor = pending or snapshot
        if getattr(view, "_pinned_latest", False) or \
                getattr(anchor, "bottom", False):
            center_index = len(records) - 1
        elif getattr(anchor, "number", None) is not None:
            if by_number is not None:
                center_index = by_number.get(anchor.number, 0)
            else:
                for index, record in enumerate(records):
                    if record["number"] == anchor.number:
                        center_index = index
                        break
        return centered_res_indices(
            len(records), center_index,
            radius=profile.centered_radius)

    def _load_thumbnail_window(self, view) -> None:
        """画面内へ入ったレス分だけサムネイルを取得・表示する。"""
        context = getattr(view, "_thumbnail_context", None)
        if not context:
            return
        generation = context["generation"]
        if not self._thumbnail_generation_current(view, generation):
            return
        records = context["records"]
        indices = [i for i in
                   self._thumbnail_window_indices(
                       view, records,
                       by_number=context.get("by_number"))
                   if i not in context["windowed"]]
        if not indices:
            return
        context["windowed"].update(indices)
        icons: list[str] = []
        urls: list[str] = []
        videos: list[str] = []
        generated_thumbs: set[str] = set()
        direct_urls: set[str] = set()
        source_urls: dict[str, str] = {}
        seen: set[str] = set()
        for index in indices:
            record = records[index]
            generated_thumbs.update(record["generated"])
            direct_urls.update(record["direct"])
            source_urls.update(record.get("sources") or {})
            for url in record["icons"]:
                if url not in seen:
                    seen.add(url)
                    icons.append(url)
            for url in record["urls"]:
                if url not in seen:
                    seen.add(url)
                    urls.append(url)
            for url in record["videos"]:
                if url not in seen:
                    seen.add(url)
                    videos.append(url)
        attempted = context["attempted"]
        icons = [u for u in icons if u not in attempted]
        urls = [u for u in urls if u not in attempted]
        videos = [u for u in videos
                  if u not in context["attempted_videos"]]
        context["attempted_videos"].update(videos)
        fetch_allowed = thumbnail_fetch_allowed(
            getattr(self, "settings", None), "render")
        if videos:
            self._load_video_thumbnails(
                view, videos, generation=generation,
                fetch_allowed=fetch_allowed)
        cache_dir = self._image_cache_dir()
        proxy = self.settings.proxy_url
        epoch = getattr(self, "_log_clean_epoch", 0)
        icon_set = set(icons)
        from .thumblimits import (limits_from_settings,
                                  select_thumbnails)
        limits = limits_from_settings(self.settings)
        # キャッシュ済みは上限枠を消費しない。明示削除した分
        # （forced）は画面内へ入ったときに上限を超えて取り直す
        pixmap_cache = self._thumbnail_pixmap_cache()
        cached = set()
        for url in icons + urls:
            if url in pixmap_cache:
                cached.add(url)
            elif cache_dir is not None:
                try:
                    path = image_cache_path(cache_dir, url)
                    if path.exists() and path.stat().st_size > 0:
                        cached.add(url)
                except OSError:
                    pass
        forced = set(self._forced_thumbnail_urls())
        selected = select_thumbnails(
            icons, urls, limits, cached=cached,
            forced=forced if fetch_allowed else ())
        if not fetch_allowed:
            selected = [u for u in selected if u in cached]
            # 自動取得オフ時は取得失敗表示を出さない。
            # 手動取得オンなら画像・YouTubeだけ小さな□を出し、
            # クリックした分だけ取る。オフ／BEアイコンは
            # 透明な1pxを当ててリンクだけ残す
            manual = thumbnail_manual_fetch_enabled(
                getattr(self, "settings", None)) \
                and limits.image > 0
            for url in icons + urls:
                if url not in cached:
                    attempted.add(url)
                    if manual and url not in icon_set:
                        context.setdefault("manual", {})[url] = {
                            "kind": "image", "url": url,
                            "generated": url in generated_thumbs,
                            "direct": url in direct_urls,
                            "source": source_urls.get(url, ""),
                            "state": "pending"}
                        pixmap = \
                            self._manual_thumbnail_pixmap()
                    else:
                        pixmap = self._blank_thumbnail_pixmap()
                    self._queue_thumbnail(
                        view, url, pixmap,
                        generation=generation, mosaic=False)
        for url in selected:
            attempted.add(url)
            pixmap = self._thumbnail_pixmap_cache().get(url)
            if pixmap is not None:
                self._queue_thumbnail(
                    view, url, pixmap, generation=generation,
                    mosaic_urls=(source_urls.get(url, ""),))
                if url not in icon_set:
                    self._register_gif_thumbnail(
                        view, url,
                        self._cached_gif_body(url, cache_dir)
                        if self._gif_thumbnails_enabled() else None,
                        pixmap, generation)
                continue
            target = None if url in icon_set or (
                url in generated_thumbs
                and url not in direct_urls) else \
                self.resolve_image_target(url, "open")
            self._enqueue_thumbnail_fetch(
                view, url, target, cache_dir, cache_dir, proxy,
                epoch, generation,
                cache_only=not fetch_allowed,
                source_url=source_urls.get(url, ""))

    def _thumb_resized(
            self, previous) -> None:
        from .thumblimits import (
            sanitize_thumbnail_size_px,
            thumbnail_size_from_settings)
        if sanitize_thumbnail_size_px(previous) == \
                thumbnail_size_from_settings(self.settings):
            return
        """表示サイズ変更時に旧サイズの保持分を捨てる。

        旧サイズで縮小済みのピクスマップが残ると再描画しても
        表示サイズが変わらない。メモリキャッシュと表示待ち・
        GIF再生entryを捨て、再描画でファイルキャッシュ／
        再取得から新サイズで作り直す（GIF本文保持は残すため
        clear_all ではなく再生entryだけ捨てる）。
        """
        for attr in ("_thumb_pixmap_cache",
                     "_video_pixmap_cache"):
            cache = getattr(self, attr, None)
            if cache is not None:
                cache.clear()
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is not None:
            for entry in list(pending.values()):
                self._stop_pending_thumbnail_timer(entry)
            pending.clear()
        gif_player = getattr(self, "_gif_thumb_player", None)
        if gif_player is not None:
            gif_player.stop_all()
            for _thread, view in list(
                    getattr(self, "tabs", {}).values()):
                gif_player.discard_view(view)

    def _thumbnail_pixmap_cache(self):
        cache = getattr(self, "_thumb_pixmap_cache", None)
        from .fastmode import pixmap_bytes
        from .thumblimits import limits_from_settings
        limits = limits_from_settings(self.settings)
        capacity = limits.image_cache
        if cache is None:
            from .perfcache import BoundedCache
            cache = self._thumb_pixmap_cache = BoundedCache(
                capacity, byte_limit=limits.image_cache_bytes,
                value_size=pixmap_bytes)
        elif cache.limit != capacity or \
                cache.byte_limit != limits.image_cache_bytes:
            # 上限設定・高速モードの変更へ追随（下げたら
            # 古い分から捨てる）
            if cache._value_size is None:
                cache._value_size = pixmap_bytes
            cache.resize(
                capacity, byte_limit=limits.image_cache_bytes)
        return cache

    def _apply_fast_mode_settings(self) -> None:
        """高速モード切替を設定OK直後に即反映する。

        保持容量は各キャッシュの取得時に追随するが、オフへ
        戻したときに保持分が次回利用まで残らないよう、ここで
        縮める。同時取得枠を広げた場合は待ち行列も進める。
        """
        for getter in ("_thumbnail_pixmap_cache",
                       "_video_thumb_cache"):
            fn = getattr(self, getter, None)
            if fn is not None:
                try:
                    fn()
                except Exception:  # noqa: BLE001
                    pass
        body_cache = getattr(self, "_body_html_cache", None)
        if body_cache is not None:
            from .fastmode import profile_from_settings
            body_cache.resize(profile_from_settings(
                self.settings).body_html_cache)
        queue = getattr(self, "_thumb_fetch_queue", None)
        if queue is not None:
            self._thumbnail_fetch_queue()
            self._pump_thumbnail_fetches()

    def _thumbnail_fetch_queue(self):
        queue = getattr(self, "_thumb_fetch_queue", None)
        from .thumblimits import (ThumbnailFetchQueue,
                                  limits_from_settings)
        active = limits_from_settings(
            getattr(self, "settings", None)).fetch_active
        if queue is None:
            queue = self._thumb_fetch_queue = \
                ThumbnailFetchQueue(max_active=active)
        elif queue.max_active != active:
            # 高速モード切替へ追随。下げても実行中は止めず、
            # 次の開始から新しい枠になる
            queue.max_active = active
        return queue

    def _thumbnail_fetch_current(self, entry) -> bool:
        """待ち行列の entry がまだ要る取得か。

        旧世代（再描画・上限変更前）と閉じたタブ分は開始
        しない（上限を0／小さくした直後に旧世代分を取り
        続けて待ち行列を占めない）。待ちの間にキャッシュ
        削除された分も開始しない（開始時点で新しい取得と
        みなすと、削除したはずのサムネイルを勝手に取り直して
        キャッシュへ戻す。削除後の再描画で並べ直した分は
        削除世代以降の刻みで開始できる）。
        """
        view, generation = entry[0], entry[7]
        # 待ちの間に自動取得をオフにしたら開始しない
        # （thumbnail_fetch_allowed と同じ判定。抽出テストでも
        # 動くよう設定属性を直接見る）
        _settings = getattr(self, "settings", None)
        manual = len(entry) > 9 and bool(entry[9])
        cache_only = len(entry) > 10 and bool(entry[10])
        if getattr(_settings, "embed_images", True) is False:
            return False
        # □クリックの明示取得と、キャッシュ済み分の表示
        # （cache_only、ネットワークへは行かない）は
        # 自動取得オフでも開始する
        if not manual and not cache_only and (
                getattr(_settings, "thumbnail_auto_fetch",
                        True) is False or getattr(
                    _settings, "thumbnail_fetch_on_render",
                    True) is False):
            return False
        if not self._thumbnail_generation_current(
                view, generation):
            return False
        if len(entry) > 8 and entry[8] is not None:
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {}) or {}
            keys = [entry[1]]
            target = entry[2]
            if target is not None:
                keys.extend((getattr(target, "url", ""),
                             getattr(target,
                                     "original_url", "")))
            if any(deleted_at.get(key, 0) > entry[8]
                   for key in keys if key):
                return False
        tabs = getattr(self, "tabs", None)
        return tabs is None or any(
            v is view for _t, v in list(tabs.values()))

    def _enqueue_thumbnail_fetch(self, view, url, target,
                                 save_cache_dir, fetch_cache_dir,
                                 proxy, epoch, generation,
                                 manual: bool = False,
                                 cache_only: bool = False,
                                 source_url: str = "") -> None:
        # 削除世代は並べた時点で刻む（待ちの間の削除を
        # 開始時に無かったことにしないため）
        self._thumbnail_fetch_queue().enqueue((
            view, url, target, save_cache_dir, fetch_cache_dir,
            proxy, epoch, generation,
            self._image_cache_counter(), bool(manual),
            bool(cache_only), source_url or ""))
        self._pump_thumbnail_fetches()

    def _pump_thumbnail_fetches(self) -> None:
        self._start_thumbnail_fetches(
            self._thumbnail_fetch_queue().pump(
                self._thumbnail_fetch_current))

    def _start_thumbnail_fetches(self, entries) -> None:
        queue = self._thumbnail_fetch_queue()
        entries = list(entries)
        while entries:
            entry = entries.pop(0)
            try:
                self._start_thumbnail_fetch(entry)
            except Exception:  # noqa: BLE001
                # 開始できなかった分で同時実行枠を漏らさない
                entries.extend(queue.finish(
                    self._thumbnail_fetch_current))

    def _start_thumbnail_fetch(self, entry) -> None:
        (_view, url, target, _save_dir, fetch_cache_dir, proxy,
         _epoch, _generation) = entry[:8]
        if len(entry) <= 8:
            entry = entry[:8] + (self._image_cache_counter(),)
        if len(entry) <= 9:
            entry = entry + (False,)
        if len(entry) <= 10:
            entry = entry + (False,)
        if len(entry) <= 11:
            entry = entry + ("",)
        cache_only = bool(entry[10])
        from .thumblimits import (thumbnail_box,
                                  thumbnail_size_from_settings)
        box = thumbnail_box(
            thumbnail_size_from_settings(self.settings))
        run_async(
            self,
            lambda u=url, t=target, d=fetch_cache_dir, p=proxy,
            co=cache_only, b=box:
            self._fetch_with_decode(
                lambda: self.fetch_image_target(
                    t, d, p, cache_only=co)
                if t is not None else
                self._fetch_image_cached(u, d, p, cache_only=co),
                b),
            lambda r, e=entry: self._finish_thumbnail_fetch(e, r),
            on_error=lambda m, e=entry:
            self._fail_thumbnail_fetch(e, m))

    def _finish_thumbnail_fetch(self, entry, packed) -> None:
        view, url = entry[0], entry[1]
        save_cache_dir, epoch, generation = \
            entry[3], entry[6], entry[7]
        cache_counter = entry[8] if len(entry) > 8 else None
        try:
            self._on_thumbnail(
                view, url, packed, save_cache_dir, epoch=epoch,
                generation=generation,
                cache_counter=cache_counter,
                manual=len(entry) > 9 and bool(entry[9]),
                cache_only=len(entry) > 10 and bool(entry[10]),
                source_url=entry[11] if len(entry) > 11 else "")
        finally:
            # 壊れたキャッシュの取り直しを _on_thumbnail が
            # 待ち行列へ入れた場合も、ここで枠が空いて進む
            self._start_thumbnail_fetches(
                self._thumbnail_fetch_queue().finish(
                    self._thumbnail_fetch_current))

    def _fail_thumbnail_fetch(self, entry, message) -> None:
        try:
            if len(entry) > 9 and entry[9]:
                # □は残し、もう一度クリックで取り直せる
                self._set_manual_thumbnail_state(
                    entry[0], entry[1], entry[7], "pending")
            self.statusBar().showMessage(f"エラー: {message}")
        finally:
            self._start_thumbnail_fetches(
                self._thumbnail_fetch_queue().finish(
                    self._thumbnail_fetch_current))

    @staticmethod
    def _stop_pending_thumbnail_timer(entry) -> None:
        if entry is not None and len(entry) > 2 \
                and entry[2] is not None:
            try:
                entry[2].stop()
            except (AttributeError, RuntimeError):
                pass

    def _next_thumbnail_generation(self, view) -> int:
        generations = getattr(self, "_thumb_generations", None)
        if generations is None:
            generations = self._thumb_generations = {}
        entry = generations.get(id(view))
        generation = entry[1] + 1 if entry is not None \
            and entry[0] is view else 1
        generations[id(view)] = (view, generation)
        # 旧世代の溜め込みが新しい文書へ当たらないよう捨てる
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is not None:
            # タイマーを止めないと旧タイマーが再描画後の
            # 新バッチを早期フラッシュして溜め込みを崩す
            self._stop_pending_thumbnail_timer(
                pending.pop(id(view), None))
        return generation

    def _thumbnail_generation_current(self, view,
                                      generation) -> bool:
        if generation is None:
            return True
        entry = getattr(self, "_thumb_generations", {}).get(
            id(view))
        return entry is not None and entry[0] is view \
            and entry[1] == generation

    def _queue_thumbnail(self, view, url: str, pixmap,
                         generation=None, mosaic: bool = True,
                         mosaic_urls=()) -> None:
        """サムネイル表示を少し溜めてまとめて当てる。

        1枚ごとに文書全体を markContentsDirty して位置を
        戻すと、上限分だけ全再レイアウトが走り固まる。
        取得完了が静まるまで（最大600ms）溜めて、位置保持も
        再レイアウトもまとめて済ませる。タブ復帰時は前後
        数画面分が少しずつ届くため、60ms固定ではそのたび
        再レイアウトが走ってスクロールが詰まっていた。
        旧世代（再描画・上限変更前）の結果は当てない。
        """
        if not self._thumbnail_generation_current(
                view, generation):
            return
        if mosaic and pixmap is not None:
            # 動画フレームは専用資源キーなので元URLへ戻して判定。
            # プレースホルダは mosaic=False で理由文を残す
            target_url = url
            if url.startswith("ojvideo-thumb:"):
                from urllib.parse import unquote
                target_url = unquote(url[len("ojvideo-thumb:"):])
            pixmap = self._mosaic_pixmap_for(
                target_url, pixmap,
                *[u for u in mosaic_urls if u])
        pending = getattr(self, "_pending_thumbnails", None)
        if pending is None:
            pending = self._pending_thumbnails = {}
        import time
        from .perfcache import thumbnail_flush_delay_ms
        now = time.monotonic()
        entry = pending.get(id(view))
        if entry is None:
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(
                lambda: self._flush_thumbnails(id(view)))
            entry = pending[id(view)] = [view, {}, timer, now]
        elif len(entry) < 4:
            # 旧形式の溜め込み（テスト等の手組み）へ寄せる
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(
                lambda: self._flush_thumbnails(id(view)))
            entry.extend([timer, now])
        entry[1][url] = pixmap
        entry[2].start(thumbnail_flush_delay_ms(entry[3], now))

    def _image_fragment_positions(self, view, urls):
        """画像フラグメントの文字位置（URL→位置一覧）。

        文書全体の走査は1文書につき1回だけにし、結果を
        ビューへキャッシュする（setHtml で捨てられる）。
        見つからないURLが混ざる場合は None（呼び出し側が
        文書全体の再レイアウトへ戻す）。
        """
        cache = getattr(view, "_image_fragment_positions", None)
        if cache is None:
            cache = {}
            document = view.document()
            block = document.begin()
            while block.isValid():
                iterator = block.begin()
                while not iterator.atEnd():
                    fragment = iterator.fragment()
                    if fragment.isValid():
                        fmt = fragment.charFormat()
                        if fmt.isImageFormat():
                            name = fmt.toImageFormat().name()
                            if name:
                                cache.setdefault(name, []).append(
                                    fragment.position())
                    iterator += 1
                block = block.next()
            try:
                view._image_fragment_positions = cache
            except (AttributeError, RuntimeError):
                pass
        if any(url not in cache for url in urls):
            return None
        return {url: cache[url] for url in urls}

    def _flush_thumbnails(self, view_id: int) -> None:
        pending = getattr(self, "_pending_thumbnails", None) or {}
        entry = pending.pop(view_id, None)
        if entry is None:
            return
        view, pixmaps = entry[0], entry[1]
        if len(entry) > 2 and entry[2] is not None:
            try:
                entry[2].stop()
            except (AttributeError, RuntimeError):
                pass
        if not pixmaps:
            return
        # 溜め込み中にタブを閉じていたら、孤児ビューへ
        # サムネイルとスクロール復元を当てない
        tabs = getattr(self, "tabs", None)
        if tabs is not None and not any(
                v is view for _t, v in list(tabs.values())):
            return
        from PySide6.QtGui import QTextDocument
        try:
            document = view.document()
            positions = self._image_fragment_positions(
                view, list(pixmaps))
            # 画像が入ると上側の高さが増えて見ていたレスが
            # 下へずれるので、レス番号基準で位置を保持する。
            # ただし画面上端より下の画像だけなら上端は動かず、
            # 当て直し（文書全体のレイアウト確定＋アンカー
            # 走査）は省ける。タブ復帰直後はこれが大半で、
            # 毎回当て直すとスクロール入力が詰まっていた
            min_top = None
            if positions is not None:
                layout = document.documentLayout()
                tops = []
                for url_positions in positions.values():
                    for pos in url_positions:
                        block = document.findBlock(pos)
                        if block.isValid():
                            tops.append(
                                layout.blockBoundingRect(block).top())
                min_top = min(tops) if tops else None
            from .perfcache import thumbnail_needs_scroll_restore
            from .scroll_anchor import is_at_bottom
            bar = view.verticalScrollBar()
            # 検索一致を中央へ寄せた直後は、上端基準の当て直し
            # では一致が中央からずれる（画面上端〜一致の間の
            # 画像が伸びる分）。適用後に一致を寄せ直す
            find_centered = bool(
                getattr(view, "find_centered_active", None)
                and view.find_centered_active())
            had_pending_anchor = getattr(
                view, "_pending_scroll_anchor", None) is not None
            needs_restore = thumbnail_needs_scroll_restore(
                min_top, bar.value() if bar is not None else 0,
                pinned_latest=bool(
                    getattr(view, "_pinned_latest", False)),
                pending_anchor=had_pending_anchor,
                at_bottom=bool(bar is not None and is_at_bottom(
                    bar.value(), bar.maximum())))
            anchor = view.capture_scroll_anchor() \
                if needs_restore and not find_centered and hasattr(
                    view, "capture_scroll_anchor") else None
            for url, pixmap in pixmaps.items():
                document.addResource(
                    QTextDocument.ResourceType.ImageResource,
                    QUrl(url), pixmap)
            if positions is None:
                document.markContentsDirty(
                    0, document.characterCount())
            else:
                # 画像のある場所だけ再レイアウトする。文書全体を
                # dirtyにすると1000レス分が毎回レイアウトし直し
                # になり（VM計測で約100ms）、スクロールが詰まる
                for url_positions in positions.values():
                    for pos in url_positions:
                        document.markContentsDirty(pos, 1)
                view.viewport().update()
            # 総高さが同じまま分布だけ変わる差し替えでも
            # アンカー位置キャッシュが古いYを返さないよう捨てる
            view._anchor_positions_cache = None
            if find_centered:
                recenter = getattr(
                    view, "recenter_find_centered", None)
                if recenter is not None:
                    recenter()
            elif anchor is not None:
                # 理由表示・抽出0件の文書に古いサムネイルが
                # 届いても、保留中の位置を消さない。文書は
                # 既にレイアウト済みなので当て直しは即時＋
                # 次のイベントループの2回で足りる（setHtml直後の
                # ような未確定さは無い）。ただし再描画の当て直し
                # 保留中だった場合は、元のセトル（50/150/400ms）
                # を打ち切らないよう同じ間隔で当て直す
                view.restore_scroll_anchor(
                    anchor, defer_if_no_anchor=True,
                    settle_delays=(0, 50, 150, 400)
                    if had_pending_anchor else (0,))
        except RuntimeError:
            pass  # ビューが既に閉じられている

    @staticmethod
    def _blank_thumbnail_pixmap() -> QPixmap:
        """自動取得オフ時の未キャッシュ分を何も出さずに埋める。"""
        from PySide6.QtCore import Qt as _Qt
        pixmap = QPixmap(1, 1)
        pixmap.fill(_Qt.GlobalColor.transparent)
        return pixmap

    @staticmethod
    def _manual_thumbnail_pixmap() -> QPixmap:
        """手動取得待ちの小さな□。"""
        from PySide6.QtGui import QColor, QPainter
        pixmap = QPixmap(28, 28)
        pixmap.fill(QColor("#f5f5f5"))
        painter = QPainter(pixmap)
        painter.setPen(QColor("#888888"))
        painter.drawRect(1, 1, 25, 25)
        painter.setPen(QColor("#555555"))
        painter.drawText(9, 20, "□")
        painter.end()
        return pixmap

    def _manual_thumbnail_entry(self, view, resource,
                                generation=None):
        context = getattr(view, "_thumbnail_context", None)
        if not context:
            return None
        if generation is not None and \
                context.get("generation") != generation:
            return None
        return context.setdefault("manual", {}).get(resource)

    def _set_manual_thumbnail_state(self, view, resource,
                                    generation, state) -> None:
        entry = self._manual_thumbnail_entry(
            view, resource, generation)
        if entry is not None:
            entry["state"] = state

    def _clear_manual_thumbnail(self, view, resource,
                                generation=None) -> None:
        context = getattr(view, "_thumbnail_context", None)
        if context and (generation is None or
                        context.get("generation") == generation):
            context.setdefault("manual", {}).pop(resource, None)

    def _manual_thumbnail_click(self, view, resource) -> bool:
        """□クリックでそのサムネイルだけ取得する。

        大きな画像ビューア／動画プレイヤーは開かない。
        消費したら True（通常のリンククリックへ進めない）。
        """
        if not thumbnail_manual_fetch_enabled(
                getattr(self, "settings", None)):
            return False
        context = getattr(view, "_thumbnail_context", None)
        if not context:
            return False
        entry = context.setdefault("manual", {}).get(resource)
        if entry is None:
            return False
        if entry.get("state") == "fetching":
            self.statusBar().showMessage(
                "サムネイルを取得しています")
            return True
        generation = context["generation"]
        entry["state"] = "fetching"
        if entry.get("kind") == "video":
            started = self._enqueue_frame_capture(
                view, entry["url"], self._image_cache_dir(),
                generation=generation, manual=True)
            if not started:
                entry["state"] = "pending"
                self._queue_thumbnail(
                    view, resource,
                    self._manual_thumbnail_pixmap(),
                    generation=generation, mosaic=False)
                self.statusBar().showMessage(
                    "動画サムネイルの待ち行列が上限のため、"
                    "少し待って□をもう一度クリックしてください")
                return True
        else:
            url = entry["url"]
            target = None if (
                entry.get("generated")
                and not entry.get("direct")) else \
                self.resolve_image_target(url, "open")
            cache_dir = self._image_cache_dir()
            self._enqueue_thumbnail_fetch(
                view, url, target, cache_dir, cache_dir,
                self.settings.proxy_url,
                getattr(self, "_log_clean_epoch", 0),
                generation, manual=True,
                source_url=entry.get("source", ""))
        self.statusBar().showMessage(
            "サムネイルを取得しています")
        return True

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
                      cache_dir: Path | None = None,
                      epoch: int | None = None,
                      generation=None,
                      cache_counter: int | None = None,
                      manual: bool = False,
                      cache_only: bool = False,
                      source_url: str = "") -> None:
        result, from_cache = packed[:2]
        final = packed[2] if len(packed) > 2 else None
        if final is not None and result.status == 200:
            self._remember_image_cache_final(url, final.url)
            self._remember_image_cache_final(
                final.original_url, final.url)
        if cache_counter is not None:
            # 取得中に削除された分は、ファイルだけでなく
            # デコード済みメモリへも戻さない（戻すと再描画で
            # 削除したはずの画像が再取得なしに復活する）。
            # 壊れたキャッシュの取り直しも始めない
            deleted_at = getattr(
                self, "_image_cache_deleted_at", {}) or {}
            keys = [url]
            if final is not None:
                keys += [final.url, final.original_url]
            if any(deleted_at.get(key, 0) > cache_counter
                   for key in keys if key):
                if manual:
                    self._set_manual_thumbnail_state(
                        view, url, generation, "pending")
                return

        def show(pixmap, mosaic=True) -> None:
            extra = [source_url]
            if final is not None:
                extra += [final.url, final.original_url]
            self._queue_thumbnail(
                view, url, pixmap, generation=generation,
                mosaic=mosaic,
                mosaic_urls=tuple(u for u in extra if u))

        def show_manual_or_blank() -> None:
            # 自動取得オフでキャッシュが読めなかった分は
            # 失敗表示を出さず、□クリックで取り直せる状態へ
            context = getattr(view, "_thumbnail_context", None)
            if context is not None and \
                    context.get("generation") == generation and \
                    thumbnail_manual_fetch_enabled(
                        getattr(self, "settings", None)) and \
                    not is_be_icon_https_url(url):
                context.setdefault("manual", {})[url] = {
                    "kind": "image", "url": url,
                    "generated": is_youtube_thumbnail_url(url),
                    "direct": not is_youtube_thumbnail_url(url),
                    "state": "pending"}
                show(self._manual_thumbnail_pixmap(),
                     mosaic=False)
            else:
                show(self._blank_thumbnail_pixmap(),
                     mosaic=False)

        if result.status != 200:
            if cache_only:
                show_manual_or_blank()
                return
            reason = _fail_reason(result)
            label = "動画サムネイル" \
                if is_youtube_thumbnail_url(url) else "画像"
            if manual:
                self._set_manual_thumbnail_state(
                    view, url, generation, "pending")
            show(self._thumbnail_failure_pixmap(reason, label),
                 mosaic=False)
            self.statusBar().showMessage(
                f"{label}を取得できません（{reason}）: {url}")
            return
        # デコード＋縮小はワーカースレッド済み（packed末尾の
        # QImage）。Qtで読めなかった分だけGUIでSusie含め
        # フォールバックする
        predecoded = packed[3] if len(packed) > 3 else None
        if predecoded is not None:
            pixmap = QPixmap.fromImage(predecoded)
        else:
            pixmap = self.decode_image(
                final.url if final is not None else url,
                result.body)
        if pixmap is None:
            if from_cache:
                from .thumblimits import thumbnail_fetch_allowed
                if not manual and not thumbnail_fetch_allowed(
                        getattr(self, "settings", None), "render"):
                    # 自動取得オフでは取り直さず、失敗表示も出さない
                    self._discard_image_cache(url, cache_dir)
                    if final is not None:
                        self._discard_image_cache(
                            final.url, cache_dir)
                    show_manual_or_blank()
                    return
                # 壊れたキャッシュは捨てて取り直す（1回だけ。
                # 取り直し側は from_cache=False なのでループしない。
                # $EXTRACACHE は取り直しでもサーバーへ行かない）
                self._discard_image_cache(url, cache_dir)
                if final is not None:
                    self._discard_image_cache(final.url, cache_dir)
                proxy = self.settings.proxy_url
                # 取り直しも同時実行の枠内（壊れたキャッシュが
                # 多いときに枠外で一斉取得しない）。取得側は
                # キャッシュ無し、保存先は元の cache_dir
                self._enqueue_thumbnail_fetch(
                    view, url, final, cache_dir, None, proxy,
                    epoch, generation, manual=manual,
                    source_url=source_url)
                return
            if manual:
                self._set_manual_thumbnail_state(
                    view, url, generation, "pending")
            show(self._thumbnail_failure_pixmap(
                "画像として読めません"), mosaic=False)
            self.statusBar().showMessage(
                f"画像として読めませんでした: {url}")
            return
        if not from_cache:
            if final is not None and final.url != url:
                self._save_image_cache(
                    final.url, result.body, cache_dir, epoch=epoch,
                    cache_counter=cache_counter)
                if getattr(final, "via_extract", False):
                    self._save_image_cache(
                        url, result.body, cache_dir, epoch=epoch,
                        cache_counter=cache_counter)
            else:
                self._save_image_cache(
                    url, result.body, cache_dir, epoch=epoch,
                    cache_counter=cache_counter)
        from .thumblimits import (thumbnail_box,
                                  thumbnail_size_from_settings)
        box_w, box_h = thumbnail_box(
            thumbnail_size_from_settings(self.settings))
        if pixmap.width() > box_w or pixmap.height() > box_h:
            # 縦長画像を表示幅のまま保持するとキャッシュで
            # メモリが膨らむので、高さも従来比で頭打ちにする
            # （縦横比は保つ。小さい原寸は拡大しない）
            pixmap = pixmap.scaled(
                box_w, box_h, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation)
        if is_youtube_thumbnail_url(url):
            # クリックで再生できることが分かるよう▶を重ねる
            from .videoops import draw_play_badge
            pixmap = draw_play_badge(pixmap)
        self._thumbnail_pixmap_cache().put(url, pixmap)
        if manual:
            self._clear_manual_thumbnail(view, url, generation)
        show(pixmap)
        # GIF本文は設定オフでも候補分だけ保持し、後からオンへ
        # 変えた再描画でキャッシュ読み直しなしに再生できるように
        if not is_be_icon_https_url(url) and \
                not is_youtube_thumbnail_url(url):
            player = self._gif_thumbnail_player(create=True)
            player.remember_body(url, result.body)
            self._register_gif_thumbnail(
                view, url, result.body, pixmap, generation,
                mosaic_urls=tuple(u for u in (
                    source_url,
                    final.url if final is not None else "",
                    final.original_url
                    if final is not None else "") if u))

