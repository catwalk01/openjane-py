"""ImageViewURLReplace.dat の読み込みとリンク判定（MainWindowミックスイン）。

config/ImageViewURLReplace.dat を読み、ファイル更新・設定OKで
再読込する。ビューアへ送るURL（サムネイル・ホバー・クリック・
選択画像・アドレスバー等）はここを通して補正する。
"""

from __future__ import annotations

import time
from pathlib import Path

from .image_url_replace import ImageTarget, ImageURLReplacer
from .image_viewer import image_cache_path
from .render import (is_be_icon_https_url,
                     is_be_icon_url, is_image_url)
from .video import is_video_url, youtube_video_id


class ImageReplaceOpsMixin:
    def ensure_image_replacer(
            self, force: bool = False,
            rerender_on_change: bool = True) -> ImageURLReplacer:
        """現在のルールを返す（更新されていれば再読込）。"""
        now = time.monotonic()
        checked = getattr(self, "_image_replacer_checked", 0.0)
        current = getattr(self, "_image_replacer", None)
        if current is not None and not force \
                and now - checked < 1.0:
            return current
        self._image_replacer_checked = now
        config_dir = getattr(self, "config_dir", None)
        path = Path(config_dir) / "ImageViewURLReplace.dat" \
            if config_dir is not None else None
        stamp = None
        if path is not None:
            try:
                stat = path.stat()
                stamp = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                stamp = None
        if current is not None and not force and \
                stamp == getattr(self, "_image_replacer_stamp",
                                 None):
            return current
        replacer = ImageURLReplacer.load(path) \
            if path is not None else ImageURLReplacer()
        changed = current is None \
            or replacer.version != current.version
        self._image_replacer = replacer
        self._image_replacer_stamp = stamp
        if changed:
            # 本文HTML・サムネイルの判定が変わるので捨てる
            cache = getattr(self, "_body_html_cache", None)
            if cache is not None:
                cache.clear()
            thumbs = getattr(self, "_thumb_pixmap_cache", None)
            if thumbs is not None:
                thumbs.clear()
            video_thumbs = getattr(
                self, "_video_pixmap_cache", None)
            if video_thumbs is not None:
                video_thumbs.clear()
            _gif_player = getattr(self, "_gif_thumb_player", None)
            if _gif_player is not None:
                _gif_player.clear_all()
            # 開いているビューアの未取得ページも新しい補正で
            # 引き直す（旧補正のまま取得しない）
            for attr in ("_image_viewer", "_image_dialog"):
                viewer = getattr(self, attr, None)
                refresh = getattr(
                    viewer, "refresh_targets", None)
                if refresh is not None:
                    refresh(replacer)
            if replacer.errors:
                status = getattr(self, "statusBar", None)
                if status is not None:
                    status().showMessage(
                        "ImageViewURLReplace.dat: "
                        + "／".join(replacer.errors[:3]))
            if current is not None and rerender_on_change:
                # ファイル更新を再起動なしで表示へ反映する。
                # 描画の最中に呼ばれても再帰しないよう遅らせる
                self._schedule_image_replacer_rerender()
        return replacer

    def _schedule_image_replacer_rerender(self) -> None:
        if getattr(self, "_image_replacer_rerender_pending",
                   False):
            return
        rerender = getattr(self, "_rerender_all_tabs", None)
        if rerender is None:
            return
        self._image_replacer_rerender_pending = True
        try:
            from PySide6.QtCore import QTimer
        except ImportError:
            self._image_replacer_rerender_pending = False
            return

        def run():
            self._image_replacer_rerender_pending = False
            rerender()

        QTimer.singleShot(0, run)

    def reload_image_replacer(self) -> ImageURLReplacer:
        """設定OK等で強制再読込し、開いているタブへ反映する。"""
        before = getattr(self, "_image_replacer", None)
        replacer = self.ensure_image_replacer(force=True)
        if before is None or replacer.version != before.version:
            rerender = getattr(self, "_rerender_all_tabs", None)
            if rerender is not None:
                rerender()
        return replacer

    def resolve_image_target(self, url: str,
                             purpose: str = "open") -> ImageTarget:
        return self.ensure_image_replacer().resolve(url, purpose)

    def image_classifier(self, url: str) -> ImageTarget:
        """render 系へ渡す分類器（サムネイル・全て開く系判定）。"""
        return self.resolve_image_target(url, "classify")

    def _image_target_cached(self, target: ImageTarget) -> bool:
        cache_dir = self._image_cache_dir() \
            if hasattr(self, "_image_cache_dir") else None
        if cache_dir is None:
            return False
        # 実際に読むキーだけ見る（通常補正で元URLだけ
        # キャッシュがあると、補正先を取りに行ってしまう）
        urls = [target.url]
        if target.extracache or target.via_extract \
                or target.needs_extract:
            urls.append(target.original_url)
        for url in urls:
            try:
                path = image_cache_path(cache_dir, url)
                if path.exists() and path.stat().st_size > 0:
                    return True
            except OSError:
                continue
        return False

    def open_image_target(self, target: ImageTarget) -> bool:
        """補正済みターゲットを開く。処理したら True。"""
        if target.blocked:
            self.statusBar().showMessage(target.reason)
            return True
        if target.flash:
            # 現代環境では FLASH を再生できない。理由を出して
            # 外部ブラウザへ渡す（ビューアで壊れた画像にしない）
            self.statusBar().showMessage(
                "FLASHはビューアで再生できないため"
                "外部ブラウザで開きます: " + target.url)
            self.open_external(
                target.external_url or target.url)
            return True
        if target.extracache and not self._image_target_cached(
                target):
            self.statusBar().showMessage(
                "キャッシュが無いため外部ブラウザで開きます"
                "（$EXTRACACHE）: "
                + (target.external_url or target.original_url))
            self.open_external(
                target.external_url or target.original_url)
            return True
        if target.opens_in_viewer():
            self._open_image_viewer_urls([target])
            return True
        return False

    def open_link_url(self, url: str, *,
                      reveal_mosaic: bool = True,
                      background_thread: bool | None = None) -> bool:
        """本文リンク等を開く共通経路。処理したら True。

        ImageViewURLReplace.dat にマッチしたURLは補正結果で
        開き、マッチしなければ画像直リンクだけビューアで
        開く（動画・スレ・外部は呼び出し側の従来経路）。
        BEアイコン（sssp://）は対象外。

        reveal_mosaic=False は「選択したURLをすべて開く」等の
        明示的な一括オープン用で、サムネイルのモザイク解除
        クリックとしては扱わずビューアで開く。
        background_thread は補正後がスレURLだった場合に
        open_thread_link へそのまま渡す（None=設定に従う）。
        """
        text = (url or "").strip()
        if not text or is_be_icon_url(text) \
                or is_be_icon_https_url(text):
            return False
        if not text.lower().startswith(("http://", "https://")):
            return False
        target = self.resolve_image_target(text, "open")
        # 画像・動画サムネイルだけ1回目のクリックでモザイク解除。
        # 通常リンクは全画像モザイク／NG URLでも開く操作を奪わない
        media = is_image_url(text) or is_video_url(text) \
            or bool(youtube_video_id(text)) \
            or (target.matched and target.opens_in_viewer())
        if reveal_mosaic and media and getattr(
                self.settings, "embed_images", True):
            reveal = getattr(
                self, "_reveal_image_mosaic", None)
            if reveal is not None and reveal(text, target.url):
                return True
        if target.matched:
            if self.open_image_target(target):
                return True
            # 補正後は非画像: URLExec→スレ→動画→外部の順
            corrected = target.url
            if self.ensure_commands().run_url_exec(corrected):
                return True
            if self.open_thread_link(
                    corrected, background=background_thread):
                return True
            if is_video_url(corrected):
                self.open_video_player(corrected)
            else:
                self.open_external(corrected)
            return True
        if is_image_url(text):
            self._open_image_viewer_urls([target])
            return True
        return False

    def fetch_image_target(self, target: ImageTarget,
                           cache_dir, proxy: str,
                           cache_only: bool = False):
        """ワーカースレッド用: 補正・抽出・リファラ付き取得。

        戻り値は (FetchResult, キャッシュからか, 最終ターゲット)。
        キャッシュ保存はデコード成功後に呼び出し側が行う
        （壊れたレスポンスを残さないため）。
        """
        from .image_url_replace import fetch_target_image
        from .net import fetch
        # ワーカースレッドから呼ばれるので、再読込・ステータス
        # 表示等のGUI操作はしない（現在のルールをそのまま使う）
        replacer = getattr(self, "_image_replacer", None) \
            or ImageURLReplacer()
        return fetch_target_image(
            target, cache_dir, proxy, fetch, image_cache_path,
            replacer=replacer, allow_cache_write=False,
            cache_only=cache_only)
