"""板一覧・スレ一覧まわり（MainWindowミックスイン）。"""

from __future__ import annotations


from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QSignalBlocker,
    Qt,
    QTimer,
)
from PySide6.QtWidgets import (
    QDialog,
    QMessageBox,
    QPlainTextEdit,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .asyncutil import _fail_reason, run_async
from .dat import (
    decode,
    parse_bbsmenu,
    parse_relocation,
    parse_setting_txt,
    parse_subject,
)
from .favorites import Favorite
from .list_order import current_then_past, has_fetched_unread
from .listcolumns import (ListMetaStore, format_epoch,
                          is_new_mark,
                          sanitize_momentum_color,
                          sanitize_momentum_threshold)
from .loglayout import (BoardLog, find_board_folder,
                        merge_split_board_logs)
from .model import Board, Thread, resolve_board
from .net import fetch
from .pastlog import is_past_board, real_board_url
from .threadlist import ThreadListRow

BBSMENU_URL = "https://menu.5ch.io/bbsmenu.html"


class BoardOpsMixin:

    # --- セッション・板一覧キャッシュ ---
    def _load_board_cache(self) -> None:
        boards, custom = self.brd_store.load()
        self.custom_categories = custom
        if not boards:
            boards = self.bbsmenu_store.load_boards()
        if boards:
            self._fill_board_tree(boards)

    def _open_startup_favorites(self) -> None:
        """お気に入りの「スタートアップ/」配下を起動時に開く（Jane FAQ）。

        起動を軽くするため、スレはタブ枠だけ作って最後の1件
        （表示されるタブ）だけ即時ロードし、残りは表示時に
        読み込む遅延タブにする。板は従来どおり開く（非選択の
        板タブは選んだ時点で取得される）。
        """
        favs = [fav for fav in self.favorites.items
                if fav.name.startswith("スタートアップ/")]
        thread_favs = [fav for fav in favs if fav.kind != "board"]
        for fav in favs:
            if fav.kind == "board":
                self.load_board(Board(name=fav.name.split("/", 1)[1],
                                      url=fav.board_url))
            else:
                thread = Thread(
                    board_url=fav.board_url, dat_name=fav.dat_name,
                    title=fav.name.split("/", 1)[1])
                if fav is thread_favs[-1]:
                    self.load_thread(thread)
                else:
                    view = self.open_tab(thread, activate=False)
                    if view is not None and not (
                            thread.res_list or thread.notice):
                        # 未読込の文言は出さない（表示時に
                        # 読み込み、取得中はステータスバーで知らせる）
                        view._lazy_pending = True

    def reload_bbsmenu(self) -> None:
        self.statusBar().showMessage("板一覧を取得中…")
        self._fetch_bbsmenu()

    def _fetch_bbsmenu(self) -> None:
        ims = self.bbsmenu_store.last_modified()
        epoch = getattr(self, "_log_clean_epoch", 0)
        run_async(self,
                  lambda: fetch(BBSMENU_URL, if_modified_since=ims,
                                proxy=self.settings.proxy_url),
                  lambda r: self.on_bbsmenu(r, epoch=epoch))

    # --- 板一覧 ---
    def on_bbsmenu(self, result, epoch: int | None = None) -> None:
        if epoch is not None and epoch != getattr(
                self, "_log_clean_epoch", 0):
            # datログ一括削除前に始めた取得。完了で bbsmenu や
            # 外部板登録を書き戻さない
            return
        if result.status == 304:
            self.refresh_favorites_tree()
            self.refresh_external_tree()
            self.statusBar().showMessage("板一覧は最新です（304）")
            return
        if result.status != 200:
            self.refresh_favorites_tree()
            self.refresh_external_tree()
            self.statusBar().showMessage(
                f"板一覧の取得に失敗（{_fail_reason(result)}）。"
                "bbsmenu.dat を表示しています")
            return
        boards = parse_bbsmenu(result.body)
        self.bbsmenu_store.save(result.body, result.last_modified)
        # ユーザー追加カテゴリ（外部板等）は更新で消さない
        custom_boards, _ = self.brd_store.load()
        kept = [b for b in custom_boards
                if b.category in self.custom_categories]
        self.brd_store.save(kept + boards, self.custom_categories)
        self._fill_board_tree(kept + boards)
        self.statusBar().showMessage(f"板 {len(boards)} 件")

    def _resolve_board(self, board: Board) -> Board:
        """カテゴリ無しの仮Boardで既知の板を上書きしない。

        お気に入り・アドレスバー・ドロップ・スタートアップ
        経由でも、登録済み／開いている板のカテゴリ・正式名を
        保つ（ログフォルダが外部板側へずれないように）。
        """
        # 外部板も候補に含める（含めないと再起動後、お気に入り
        # 経由の仮Boardでログフォルダが板名違いにずれる）
        external = getattr(
            getattr(self, "external_boards", None), "boards", [])
        return resolve_board(board, [
            self.board_registry.get(board.url),
            *getattr(self, "open_boards", []),
            *(external or []),
            self.current_board])

    def board_log(self, board_url: str) -> BoardLog:
        board = self.board_registry.get(board_url)
        if board is None:
            # http/https・www表記ゆれで別フォルダに割らない
            from .postguard import normalize_board_url
            wanted = normalize_board_url(board_url)
            board = next(
                (b for b in self.board_registry.values()
                 if not b.url.endswith("#past-log")
                 and normalize_board_url(b.url) == wanted), None)
        if board is None or not board.category:
            # 登録側がカテゴリ無しの仮Boardでも、開いている
            # 板タブ側にカテゴリがあればそちらでフォルダを決める
            external = getattr(
                getattr(self, "external_boards", None),
                "boards", [])
            board = resolve_board(
                board or Board(name="", url=board_url),
                [*getattr(self, "open_boards", []),
                 *(external or []),
                 self.current_board])
        category = board.category if board else ""
        name = board.name if board else ""
        # 既存Janeのログフォルダ指定ではカテゴリ名違い等で
        # 正規の場所が空のことがある。指定フォルダ内の実配置を
        # 探し、結果は板ごとに覚える（毎回カテゴリを列挙しない）
        cache = getattr(self, "_board_folder_cache", None)
        if not isinstance(cache, dict):
            cache = self._board_folder_cache = {}
        cache_key = (str(self.log_dir), board_url, category, name)
        folder = cache.get(cache_key)
        if folder is None:
            folder = find_board_folder(
                self.log_dir, category, name, board_url)
            # 仮名フォルダと正式名フォルダにdatが割れていたら
            # 正式側へ寄せる（取得済みなのに一覧に出ない防止）
            try:
                merge_split_board_logs(
                    self.log_dir, category, name,
                    board_url, folder)
            except OSError:
                pass
            cache[cache_key] = folder
        return BoardLog(folder, board_name=name, board_url=board_url)

    def _fill_board_tree(self, boards: list[Board]) -> None:
        for b in boards:
            self.board_registry[b.url] = b
        self.board_tree.clear()
        cats: dict[str, QTreeWidgetItem] = {}
        for board in boards:
            cat = cats.get(board.category)
            if cat is None:
                cat = QTreeWidgetItem([board.category or "その他"])
                cats[board.category] = cat
                self.board_tree.addTopLevelItem(cat)
            item = QTreeWidgetItem([board.name])
            item.setData(0, 0x0100, board)  # Qt.UserRole
            cat.addChild(item)
        self.refresh_favorites_tree()
        self.refresh_external_tree()
        # 板一覧を作り直しても検索の絞り込みと件数を保つ
        apply_search = getattr(self, "apply_board_search", None)
        if apply_search is not None:
            apply_search()

    def on_board_chosen(self, item: QTreeWidgetItem, _col: int) -> None:
        data = item.data(0, 0x0100)
        if isinstance(data, Board):
            # 2ペイン時は右側をスレ一覧へ寄せる（Jane式）。
            # 一覧ペインを隠していた場合も明示選択では出す
            self.ensure_thread_list_visible()
            self.load_board(data)
        elif isinstance(data, Favorite):
            # スレお気に入りでは data.name はスレタイ。板名として
            # 使うとログフォルダ・セッションの板名がスレタイに
            # 化けるので、既知の板（カテゴリ・正式名）へ寄せる
            board = self._resolve_board(Board(
                name=data.name if data.kind == "board" else "",
                url=data.board_url))
            if not board.name:
                board = Board(
                    name=data.board_url.rstrip("/").rsplit("/", 1)[-1],
                    url=data.board_url, category=board.category)
            self.current_board = board
            self.board_registry[board.url] = board
            if data.kind == "thread":
                self.show_pane_right_side("review")
                self.load_thread(Thread(board_url=data.board_url,
                                        dat_name=data.dat_name,
                                        title=data.name))
            else:
                self.ensure_thread_list_visible()
                self.load_board(board)

    def open_board_url(self) -> None:
        """アドレスバー／URLジャンプの入力を開く。

        スレURLを板として扱わないよう、判別は urlinput に任せる
        （read.cgi・dat形式のスレ判定が板判定より先）。
        読み込めない入力は理由をステータスバーに出す。
        """
        from .titlesearch import parse_search_url
        found = parse_search_url(self.url_edit.text())
        if found is not None:
            # ff5ch／エッヂ過去ログの検索URLはアプリ内の
            # 仮想板（スレ一覧）として開く
            self.open_title_search(found[0], found[1])
            return
        from .urlinput import parse_url_input
        target = parse_url_input(self.url_edit.text())
        if target.kind == "thread":
            if target.has_res_spec:
                # レス番付きURLは開いてそのレスへジャンプ
                self.open_res_url_target(target, self.url_edit.text())
                return
            self.show_pane_right_side("review")
            self.url_edit.setText(target.url)
            self.statusBar().showMessage(
                f"スレッドを開きます: {target.url}")
            self.load_thread(Thread(board_url=target.board_url,
                                    dat_name=target.dat_name, title=""))
        elif target.kind == "board":
            self.ensure_thread_list_visible()
            self.url_edit.setText(target.board_url)
            self.load_board(Board(name=target.board_key,
                                  url=target.board_url))
        elif target.kind == "itest":
            self.open_itest_target(target)
        elif target.kind == "external":
            # 画像・ImageViewURLReplace.dat 対象はビューア等へ
            if not self.open_link_url(target.url, background_thread=False):
                self.statusBar().showMessage(
                    "板／スレURLではないため外部ブラウザで"
                    f"開きます: {target.url}")
                self.open_external(target.url)
        else:
            self.statusBar().showMessage(
                f"URLを開けません: {target.reason}")

    def open_external(self, url: str) -> bool:
        """外部ブラウザで開く（設定パス優先、失敗時は既定）。

        開けたら True（設定ブラウザ失敗でも既定で開けたら
        エラー表示を残さない）。全滅時だけ理由を出して False。
        """
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from .paths import (default_app_dir,
                            resolve_configured_path)
        browser = self.settings.external_browser.strip()
        error = None
        if browser:
            import subprocess
            try:
                # 相対パスは exe直下基準、名前だけなら PATH 任せ
                if "/" in browser or "\\" in browser:
                    browser = str(resolve_configured_path(
                        browser, getattr(self, "app_dir", None)))
                subprocess.Popen(
                    [browser, url],
                    cwd=getattr(self, "app_dir", default_app_dir()))
                return True
            except OSError as e:
                error = e
        if QDesktopServices.openUrl(QUrl(url)):
            return True
        import webbrowser
        try:
            if webbrowser.open(url):
                return True
        except Exception:  # noqa: BLE001
            pass
        self.statusBar().showMessage(
            f"外部ブラウザを起動できません: {error}"
            if error is not None else
            f"外部ブラウザで開けませんでした: {url}")
        return False

    # 選択URL一括オープンで一度に開く上限と確認を出す件数。
    # 全選択からの誤クリックで外部ブラウザ／タブを大量に
    # 作らないため（選択したスレ全部タブと同じ考え方）
    SELECTED_URLS_MAX = 100
    SELECTED_URLS_CONFIRM_THRESHOLD = 50

    def _open_thread_link_in_background(self) -> bool:
        return getattr(
            getattr(self, "settings", None),
            "open_thread_link_in_background_tab", False) is True

    def _open_thread_in_background_tab(self, thread: Thread):
        """スレを新しいタブで取得し、現在のタブへ移動しない。

        既に開いているスレでも重複タブを新しく作る（リンクを
        「新しいタブで開く」操作として、既存タブへ飛ばない）。
        取得完了時の再描画・既読・履歴は通常取得と同じで、
        非表示タブの完了で表示中スレのタイトル／ステータスは
        上書きされない（threadops.on_dat 側で判定済み）。
        """
        existing = None
        finder = getattr(self, "_existing_tab_thread", None)
        if finder is not None:
            existing = finder(thread)
        if existing is not None:
            view = self.open_thread_new_tab(
                existing, activate=False)
            dup = getattr(view, "_thread_ref", None) or existing
            self.load_thread(dup, activate=False)
            return dup
        self.load_thread(thread, activate=False)
        return thread

    def _selected_url_mosaic_blocked(
            self, url: str, external: bool = False) -> bool:
        """一括オープンでモザイクを迂回するURLか。

        画像ビューア行きはビューア側でもモザイクが保たれる
        ので開いてよい。動画プレイヤー・URLExec・外部遷移
        （FLASH／$EXTRACACHE含む）にはモザイクが無いため、
        NG URL／全モザイク対象のメディアは開かずに数える
        （単体クリックの1回目＝解除だけ、と揃える）。
        external=True（外部ブラウザで開く）ではビューア行き
        の画像もブラウザ側にモザイクが無いため止める。
        サムネイル埋め込みオフでもビューア／ブラウザ表示の
        モザイク設定は生きるので、その場合は素通りさせない。
        """
        if not external and not getattr(
                getattr(self, "settings", None),
                "embed_images", True):
            return False
        needed = getattr(self, "_image_mosaic_needed", None)
        if needed is None:
            return False
        from .render import is_image_url
        from .video import is_video_url, youtube_video_id
        target = None
        resolve = getattr(self, "resolve_image_target", None)
        if resolve is not None:
            try:
                target = resolve(url, "open")
            except Exception:  # noqa: BLE001
                target = None
        urls = [url]
        if target is not None and target.url:
            urls.append(target.url)
        if not needed(*urls):
            return False
        if target is not None and target.matched:
            if external:
                # ImageViewURLReplace 対象は画像表示が目的。
                # ブラウザで開くと無モザイクで見えてしまう
                return True
            if target.flash:
                return True
            if target.extracache:
                cached = getattr(
                    self, "_image_target_cached", None)
                return not (cached is not None
                            and cached(target))
            if target.opens_in_viewer():
                return False
            return True
        if is_image_url(url):
            return external
        return bool(is_video_url(url) or youtube_video_id(url))

    def open_selected_urls(self, selected: str) -> None:
        """選択範囲内のURLをすべて開く。

        各URLはリンククリックと同じ順序で開く
        （ImageViewURLReplace／画像→URLExec→スレ→動画→外部）。
        スレURLは設定「スレURLリンクをバックグラウンドの
        新しいタブで開く」に従い、オンなら現在のスレに
        フォーカスを残したまま新しいタブで取得する。
        画像は一括オープンとしてビューアで開き、サムネイルの
        モザイク解除クリックとしては扱わない。
        """
        from .render import selected_urls
        urls = selected_urls(selected or "")
        if not urls:
            self.statusBar().showMessage(
                "選択範囲にURLがありません"
                "（http/https・ttp・// で始まるURLが対象）")
            return
        total = len(urls)
        overflow = max(0, total - self.SELECTED_URLS_MAX)
        urls = urls[:self.SELECTED_URLS_MAX]
        if len(urls) > self.SELECTED_URLS_CONFIRM_THRESHOLD:
            confirm = QMessageBox(self)
            confirm.setWindowTitle("選択したURLをすべて開く")
            confirm.setText(
                f"選択した{len(urls)}件のURLをすべて開きますか？\n"
                "タブ・ビューア・外部ブラウザが大量に開く"
                "可能性があります。")
            confirm.setStandardButtons(
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No)
            confirm.setDefaultButton(QMessageBox.StandardButton.No)
            if confirm.exec() != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage(
                    f"{len(urls)}件のURLを開くのをやめました")
                return
        background = self._open_thread_link_in_background()
        opened = 0
        failed = 0
        mosaic_skipped = 0
        for url in urls:
            if self._selected_url_mosaic_blocked(url):
                mosaic_skipped += 1
                continue
            try:
                if self.open_link_url(
                        url, reveal_mosaic=False,
                        background_thread=background):
                    opened += 1
                    continue
                if self.ensure_commands().run_url_exec(url):
                    opened += 1
                    continue
                if self.open_thread_link(
                        url, background=background):
                    opened += 1
                    continue
                from .video import is_video_url
                if is_video_url(url):
                    self.open_video_player(url)
                elif self.open_external(url) is False:
                    failed += 1
                    continue
                opened += 1
            except Exception:  # noqa: BLE001
                # 1件の失敗で残りを止めない。理由は件数で出し、
                # 詳細は crash.log に残す
                failed += 1
                from .crashlog import append_current_exception
                append_current_exception(
                    getattr(self, "log_dir", None))
        notes = []
        if background:
            notes.append(
                "スレURLはバックグラウンドの新しいタブ")
        if overflow:
            notes.append(
                f"上限{self.SELECTED_URLS_MAX}件を超えた"
                f"{overflow}件は開いていません")
        if mosaic_skipped:
            notes.append(
                f"モザイク対象の{mosaic_skipped}件は"
                "開いていません（サムネイルをクリックして"
                "解除してから開いてください）")
        if failed:
            notes.append(f"{failed}件は開けませんでした")
        suffix = f"（{'／'.join(notes)}）" if notes else ""
        self.statusBar().showMessage(
            f"選択したURL {opened}件を開きました{suffix}")

    def open_selected_urls_in_browser(self, selected: str) -> None:
        """選択範囲内のURLを外部ブラウザで開く。

        「選択したURLをすべて開く」と違い、スレURLも画像も
        内部タブ／ビューアへ振り分けず、そのまま外部ブラウザ
        へ渡す（ttp／ttps／// は読み替え、重複除去）。
        モザイク対象のメディアはブラウザ側にモザイクが無い
        ため一括オープンと同じく開かずに数える。
        """
        from .render import selected_urls
        urls = selected_urls(selected or "")
        if not urls:
            self.statusBar().showMessage(
                "選択範囲にURLがありません"
                "（http/https・ttp・// で始まるURLが対象）")
            return
        total = len(urls)
        overflow = max(0, total - self.SELECTED_URLS_MAX)
        urls = urls[:self.SELECTED_URLS_MAX]
        if len(urls) > self.SELECTED_URLS_CONFIRM_THRESHOLD:
            confirm = QMessageBox(self)
            confirm.setWindowTitle(
                "選択したURLをブラウザで開く")
            confirm.setText(
                f"選択した{len(urls)}件のURLをブラウザで"
                "開きますか？\n"
                "ブラウザのタブが大量に開く可能性があります。")
            confirm.setStandardButtons(
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No)
            confirm.setDefaultButton(QMessageBox.StandardButton.No)
            if confirm.exec() != QMessageBox.StandardButton.Yes:
                self.statusBar().showMessage(
                    f"{len(urls)}件のURLをブラウザで開くのを"
                    "やめました")
                return
        opened = failed = mosaic_skipped = 0
        for url in urls:
            if self._selected_url_mosaic_blocked(
                    url, external=True):
                mosaic_skipped += 1
                continue
            try:
                if self.open_external(url) is False:
                    failed += 1
                else:
                    opened += 1
            except Exception:  # noqa: BLE001
                failed += 1
                from .crashlog import append_current_exception
                append_current_exception(
                    getattr(self, "log_dir", None))
        notes = []
        if overflow:
            notes.append(
                f"上限{self.SELECTED_URLS_MAX}件を超えた"
                f"{overflow}件は開いていません")
        if mosaic_skipped:
            notes.append(
                f"モザイク対象の{mosaic_skipped}件は"
                "開いていません（サムネイルをクリックして"
                "解除してから開いてください）")
        if failed:
            notes.append(f"{failed}件は開けませんでした")
        suffix = f"（{'／'.join(notes)}）" if notes else ""
        self.statusBar().showMessage(
            f"選択したURL {opened}件をブラウザで"
            f"開きました{suffix}")

    def open_thread_link(self, url_text: str,
                         background: bool | None = None) -> bool:
        """本文／ポップアップのリンクがスレURLなら内部で開く。

        アドレスバー・ドロップと同じ判別（urlinput）を使うが、
        クリックでは read.cgi／dat 形式のスレURLだけを拾う。
        板URLの形は一般サイトのURL（例: x.com/user/status/…）
        と区別が付かないため、板としては開かず外部ブラウザへ
        任せる。開いたら True（呼び出し側は外部へ流さない）。

        background=None は設定に従う。明示的な開く操作
        （外部コマンド $VIEW 等）は False を渡して従来通り
        開いたスレへ移動する。バックグラウンド時は現在の
        スレ・ペイン・アドレスバーを変えず、新しいタブで
        取得する（既に開いているスレは重複タブを作る）。
        スレタイ検索・板（subback）は板タブなので対象外。
        """
        if background is None:
            background = self._open_thread_link_in_background()
        from .titlesearch import parse_search_url
        found = parse_search_url(url_text)
        if found is not None:
            self.open_title_search(found[0], found[1])
            return True
        from .urlinput import parse_url_input
        target = parse_url_input(url_text)
        if target.kind == "itest":
            # itest／kako の形は一般サイトと区別が付くので
            # 板（subback）・スレとも内部で開く
            return self.open_itest_target(
                target, background=background)
        if target.kind != "thread":
            return False
        if target.has_res_spec:
            # レス番付きURLは開いてそのレスへジャンプ
            # （バックグラウンド時は新しいタブの中でジャンプ
            # 位置を保ち、現在のスレから移動しない）
            return self.open_res_url_target(
                target, url_text, background=background)
        thread = Thread(board_url=target.board_url,
                        dat_name=target.dat_name, title="")
        if background:
            self.statusBar().showMessage(
                "スレッドをバックグラウンドの新しいタブで"
                f"開きます: {target.url}")
            self._open_thread_in_background_tab(thread)
            return True
        self.show_pane_right_side("review")
        self.url_edit.setText(target.url)
        self.statusBar().showMessage(
            f"スレッドを開きます: {target.url}")
        self.load_thread(thread)
        return True

    def open_itest_target(self, target,
                          background: bool = False) -> bool:
        """サーバー名の無い itest／kako URL を解決して開く。

        覚えた解決結果（30分）→ DAT落ち（kako由来）なら
        手元の板一覧 → itest の板ページ、の順に実サーバーを
        探す。生きているスレ・板は手元一覧の古いサーバーを
        使わず itest に聞く。失敗したら理由を出す。
        """
        from .itest import (ServerCache, local_board_url,
                            server_host_from_subback, subback_url)
        cache = getattr(self, "_itest_server_cache", None)
        if cache is None:
            cache = self._itest_server_cache = ServerCache()
        host = cache.get(target.domain, target.board_key)
        if host:
            self._open_resolved_itest(
                target, host, background=background)
            return True
        if target.archived:
            external = getattr(
                getattr(self, "external_boards", None),
                "boards", [])
            # 現在開いている板・開いている板を先に見る。
            # 板移転後に新旧両方がregistryへ残っていると、
            # 先頭一致で旧サーバーが選ばれログ・既読が割れる
            ordered = []
            if getattr(self, "current_board", None) is not None:
                ordered.append(self.current_board)
            ordered += list(getattr(self, "open_boards", [])
                            or [])
            ordered += list(getattr(self, "board_registry", {})
                            .values())
            ordered += list(external or [])
            candidates = [b.url for b in ordered if b is not None]
            board_url = local_board_url(
                candidates, target.domain, target.board_key)
            if board_url:
                # 手元一覧由来は覚えない（古いサーバーかも
                # しれないので、生きているスレで使わない）
                from urllib.parse import urlparse
                self._open_resolved_itest(
                    target, urlparse(board_url).hostname or "",
                    background=background)
                return True
        page = subback_url(target.domain, target.board_key)
        self.statusBar().showMessage(
            f"板のサーバーを探しています…: {page}")
        proxy = getattr(getattr(self, "settings", None),
                        "proxy_url", "") or ""

        def job():
            result = fetch(page, proxy=proxy)
            if result.status == 200 and result.body:
                return server_host_from_subback(
                    result.body, target.domain, target.board_key)
            return ""

        def done(host):
            if host:
                cache.put(target.domain, target.board_key, host)
                self._open_resolved_itest(
                    target, host, background=background)
            else:
                self.statusBar().showMessage(
                    "板のサーバーが分かりませんでした"
                    f"（{page} を確認しました）")

        run_async(self, job, done,
                  on_error=lambda m: self.statusBar().showMessage(
                      f"板のサーバーを探せませんでした: {m}"))
        return True

    def _open_resolved_itest(self, target, host: str,
                             background: bool = False) -> None:
        """実サーバーが分かった itest／kako URL を開く。

        板（subback）は板タブなので background でも従来通り
        移動し、スレだけ新しいタブで取得する。
        """
        from dataclasses import replace
        board_url = f"https://{host}/{target.board_key}/"
        if not target.dat_name:
            self.show_pane_right_side("list")
            self.url_edit.setText(board_url)
            self.load_board(Board(name=target.board_key,
                                  url=board_url))
            return
        thread_url = (f"https://{host}/test/read.cgi/"
                      f"{target.board_key}/{target.dat_name}/")
        resolved = replace(target, kind="thread",
                           url=thread_url, board_url=board_url)
        if resolved.has_res_spec:
            self.open_res_url_target(
                resolved, thread_url, background=background)
            return
        thread = Thread(board_url=board_url,
                        dat_name=target.dat_name, title="")
        if background:
            self.statusBar().showMessage(
                "スレッドをバックグラウンドの新しいタブで"
                f"開きます: {thread_url}")
            self._open_thread_in_background_tab(thread)
            return
        self.show_pane_right_side("review")
        self.url_edit.setText(thread_url)
        self.statusBar().showMessage(
            f"スレッドを開きます: {thread_url}")
        self.load_thread(thread)

    def close_board_tab(self, index: int,
                        record_history: bool = True) -> bool:
        if not 0 <= index < len(self.open_boards):
            return False
        if self.open_boards[index].url in self.locked_boards:
            self.statusBar().showMessage("ロックされたタブは閉じられません")
            return False
        history_save_error = None
        if 0 <= index < len(self.open_boards):
            closed = self.open_boards[index]
            closed_url = closed.url
            # 閉じた板は履歴へ（板タブバー空き領域の中クリックで
            # 戻せる）。$LIST の仮想板は抽出条件が残らないと
            # 開き直せないので入れない。外部板登録の一括削除等
            # 「消す」経路は record_history=False で呼ばれ、
            # 消したはずの板が履歴から復活しない
            recent = getattr(self, "recent_closed_boards", None)
            if record_history and recent is not None \
                    and closed.category != "外部コマンド":
                prev_entries = list(recent.entries)
                try:
                    recent.add(closed.url, closed.name,
                               closed.category)
                    recent.save(self.config_dir
                                / "RecentlyClosedBoards.dat")
                except OSError as e:
                    recent.entries = prev_entries
                    history_save_error = e
            del self.open_boards[index]
            # 閉じた板の新着点灯・subject スナップショットは捨てる
            # （開き直したときに古い点灯が復活しないように。
            # 開いているスレタブに未読があれば refresh が点け直す）
            getattr(self, "_board_unread", {}).pop(closed_url, None)
            getattr(self, "_board_thread_counts", {}).pop(
                closed_url, None)
            self._board_counts_version = getattr(
                self, "_board_counts_version", 0) + 1
        self.board_tabs.removeTab(index)
        self.refresh_tab_colors()
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        if history_save_error is not None:
            self.statusBar().showMessage(
                "タブは閉じましたが最近閉じた板の履歴を"
                f"保存できませんでした: {history_save_error}")
        return True

    def restore_closed_board_tab(self) -> None:
        """直前に閉じた板タブを履歴の先頭から開き直す。

        開いた履歴は消費するので、繰り返すと古い順に
        さかのぼれる。既に開いている板は二重に開かず
        そのタブへ移動する。履歴なし・開けなかった場合は
        理由を出し、開けなかった分は履歴へ戻す。
        """
        from .session import board_identity
        recent = getattr(self, "recent_closed_boards", None)
        entries = recent.entries if recent is not None else []
        discarded = False
        while entries and not entries[0].url:
            entries.pop(0)
            discarded = True
        if not entries:
            if discarded:
                try:
                    recent.save(self.config_dir
                                / "RecentlyClosedBoards.dat")
                except OSError:
                    pass
            self.statusBar().showMessage(
                "最近閉じた板の履歴がありません")
            return
        entry = entries.pop(0)
        save_error = None
        try:
            recent.save(self.config_dir
                        / "RecentlyClosedBoards.dat")
        except OSError as e:
            save_error = e
        label = entry.name or entry.url
        note = ""
        if save_error is not None:
            note = (f"（履歴の保存に失敗: {save_error}。"
                    "次回起動時に同じ履歴が残る場合があります）")
        target = board_identity(entry.url)
        existing = next(
            (i for i, b in enumerate(
                getattr(self, "open_boards", []))
             if board_identity(b.url) == target), None)
        self.ensure_thread_list_visible()
        if existing is not None:
            locked = self.open_boards[existing].url in \
                getattr(self, "locked_boards", set())
            self.load_board(self.open_boards[existing])
            if locked:
                note = "（ロック中のタブです）" + note
            self.statusBar().showMessage(
                f"既に開いているためそのタブへ移動しました{note}: {label}")
            return
        board = Board(name=entry.name, url=entry.url,
                      category=entry.category)
        self.load_board(board)
        if not any(board_identity(b.url) == target
                   for b in getattr(self, "open_boards", [])):
            entries.insert(0, entry)
            try:
                recent.save(self.config_dir
                            / "RecentlyClosedBoards.dat")
            except OSError:
                pass
            self.statusBar().showMessage(
                f"板を開けなかったため履歴に戻しました: {label}")
            return
        self.statusBar().showMessage(
            f"直前に閉じた板を戻しました{note}: {label}")

    def _on_board_tab_moved(self, from_index: int,
                            to_index: int) -> None:
        """板タブのドラッグ並べ替えを open_boards へ合わせる。

        通常タブ（QTabBar の movable）と多段タブ（ボタン側が
        moveTab を呼ぶ）の両方が tabMoved 経由でここへ来る。
        open_boards はタブ位置と1対1で、セッション保存も
        この並びで書くので、合わせないと閉じる・右クリック・
        再起動復元の対象が別の板になる。
        """
        from .tabsize import move_item
        boards = getattr(self, "open_boards", None)
        if boards is None or from_index == to_index or not (
                0 <= from_index < len(boards)
                and 0 <= to_index < len(boards)):
            return
        self.open_boards = move_item(boards, from_index, to_index)
        self.refresh_tab_colors()
        bar = getattr(self, "board_multi_bar", None)
        if bar is not None:
            bar.refresh()
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()

    def move_board_tab(self, from_index: int,
                       to_index: int) -> bool:
        """板タブを指定位置へ移す（多段タブのドラッグ用）。

        実際の並べ替えは tabBar().moveTab が行い、
        open_boards の追随とセッション保存は tabMoved の
        _on_board_tab_moved が受ける。選択中の板は
        そのまま選択され続ける（Qt が currentIndex を寄せる）
        ので、並べ替えで板の再取得は起きない。
        """
        tabs = getattr(self, "board_tabs", None)
        if tabs is None or not (
                0 <= from_index < tabs.count()
                and 0 <= to_index < tabs.count()):
            return False
        if from_index != to_index:
            tabs.tabBar().moveTab(from_index, to_index)
        return True

    def on_board_tab_clicked(self, index: int,
                             already_current: bool = False) -> None:
        """選択中の板タブを押し直したときの一覧復帰。

        tabBarClicked は別タブでは currentChanged より先に
        来る（その時点ではまだ旧タブが選択中）ので、既に
        選択中のタブを押したときだけここで処理し、別タブ
        への切替は on_board_tab_changed に任せる。ログ一覧・
        お気に入り等が一覧を占めていると、選択中の板タブを
        押しても currentChanged が出ずスレ一覧へ戻れなかった。
        多段タブのボタンも同じ経路（already_current=True）。
        """
        if not already_current and \
                index != self.board_tabs.currentIndex():
            return
        if not 0 <= index < len(self.open_boards):
            return
        board = self.open_boards[index]
        if getattr(self, "_thread_list_source", None) == board.url \
                and self.current_board is not None \
                and self.current_board.url == board.url:
            return
        self.ensure_thread_list_visible()
        self.load_board(board)

    def _board_display_pending(self, board) -> bool:
        """load_board で明示的に開いた板の表示待ちか。

        ログ一覧・お気に入り・過去ログ一覧を明示的に開くと
        解除されるので、取得完了がそれらを上書きしない。
        逆にキャッシュが無く取得完了まで一覧が別リストの
        ままだと、304・失敗・200 のどれでも _show_subject
        の表示判定（source 一致）で弾かれてスレ一覧が
        二度と出てこなかった。
        """
        return getattr(
            self, "_board_list_display_pending", "") == board.url

    def _redisplay_board_list(self, board) -> None:
        """表示待ちの板一覧をキャッシュ／空一覧で出し直す。

        304・取得失敗・解析失敗でも、ログ一覧等のまま
        固まらせず、その板の一覧（無ければ理由付き空一覧＋
        過去ログ）へ戻す。
        """
        if not self._board_display_pending(board):
            return
        self._board_list_display_pending = ""
        if getattr(self, "_thread_list_source", None) == board.url:
            return
        raw_cache = getattr(self, "_subject_raw_cache", None) or {}
        raw = raw_cache.get(board.url)
        if raw is None:
            raw = self.board_log(board.url).load_subject()
        if raw:
            self._show_subject(board, raw, display=True)
        else:
            self.board_threads = []
            self._fill_thread_table(
                [], preserve_scroll=False, source=board.url)

    def on_board_tab_changed(self, index: int) -> None:
        # アクティブ/非アクティブでタブ色が変わる
        self.refresh_tab_colors()
        if 0 <= index < len(self.open_boards):
            board = self.open_boards[index]
            if self.current_board is None or \
                    board.url != self.current_board.url:
                self.load_board(board)
            elif getattr(self, "_thread_list_source",
                         None) != board.url:
                # 現在板でも、お気に入り・ログ一覧等が一覧を
                # 占めているときは板タブ選択で出し直す。
                # 同一板として何もしないと過去ログ走査も
                # 発火せず「読み込まない」ままになる
                self.load_board(board)

    def set_list_sort_on_reload(self, value: str) -> None:
        """板のソート（更新時の並び）を変える（即反映・保存）。

        Janeの設定画面の「板のソート」に相当。既定は番号順で、
        勢い・since・タイトル順や、カラムソート維持も選べる。
        切替自体では現在の並びを変えない（次の更新から効く）。
        """
        from .list_order import BOARD_SORT_CHOICES, \
            sanitize_board_sort
        self.settings.list_sort_on_reload = sanitize_board_sort(
            value)
        self.settings.save(self.config_dir / "config.json")
        label = next(
            text for key, text, _c, _d in BOARD_SORT_CHOICES
            if key == self.settings.list_sort_on_reload)
        self.statusBar().showMessage(
            f"板のソート（更新時の並び）: {label}")

    def cycle_list_sort_on_reload(self) -> None:
        """スレ覧メニュー／キー・ジェスチャで板のソートを送る。"""
        from .list_order import BOARD_SORT_CHOICES, \
            sanitize_board_sort
        keys = [key for key, _t, _c, _d in BOARD_SORT_CHOICES]
        current = sanitize_board_sort(
            getattr(self.settings, "list_sort_on_reload", "number"))
        self.set_list_sort_on_reload(
            keys[(keys.index(current) + 1) % len(keys)])

    def _reset_thread_list_sort_on_update(
            self, board_url: str | None = None) -> None:
        """更新時に板のソート（既定は番号昇順）へ戻す。

        subject が前回と同じで詰め直しが省略される更新や
        304・取得失敗でも効くよう、取得開始側（load_board）
        で現在の並び自体を戻す。維持（keep）では何もしない。
        過去ログは現行の下・日付順のまま（モデル側 sort が
        固定する）。新着上位表示はその並びの中で安定分割
        として効き続ける。選択・絞り込み・スクロール位置は
        ソート後始末で保つ。

        表示中が対象板でないとき（お気に入り／ログ一覧等を
        見ながら板を開く、別板へ切り替える）は、表示中の
        別リスト自体を並べ替えずインジケータだけ寄せる。
        詰め直し（キャッシュ表示・取得完了・失敗時の出し
        直し）がその指標で並べる。別リストを捨てる直前に
        ソート＋絞り込み再適用を走らせる無駄も避ける。
        """
        from .list_order import board_sort_target
        target = board_sort_target(
            getattr(self.settings, "list_sort_on_reload", "number"))
        if target is None:
            return
        column, descending = target
        order = (Qt.SortOrder.DescendingOrder if descending
                 else Qt.SortOrder.AscendingOrder)
        table = getattr(self, "thread_table", None)
        if table is None:
            return
        header = table.horizontalHeader()
        if board_url is not None and getattr(
                self, "_thread_list_source", None) != board_url:
            with QSignalBlocker(header):
                header.setSortIndicator(column, order)
            return
        if header.sortIndicatorSection() == column and \
                header.sortIndicatorOrder() == order and \
                column != 6:
            # 勢い（6）は時間で減るので、指標が同じでも
            # 更新のたびに並べ直して順序の入れ替わりへ追随する
            return
        self._remember_thread_selection()
        with QSignalBlocker(header):
            header.setSortIndicator(column, order)
        table.sortItems(column, order)
        # 新着上位・絞り込み・選択・スクロールの後始末は
        # 見出しクリックのソートと同じ経路で当てる
        self._after_thread_sort()

    def reload_thread_list(self) -> None:
        if self.current_board is not None:
            # 手動更新では30秒キャッシュで済ませず、過去ログ
            # DBの差分確認／走査を必ずやり直す（取得済みdatが
            # 一覧へ反映されないままにならないように）
            mark = getattr(self, "_mark_past_cache_stale", None)
            if callable(mark):
                mark(self.current_board.url)
            # 更新だけでは2ペインの右側を一覧へ寄せない
            # （スレを見ながら更新するとスレ欄が閉じてしまうため。
            # 一覧側を見ているときはそのまま一覧が更新される）
            self.load_board(self.current_board)
        else:
            self.statusBar().showMessage("先に板を開いてください")

    def load_board(self, board: Board) -> None:
        if is_past_board(board):
            # 過去ログタブ。subject.txt は取りに行かず、
            # ローカルdatだけを一覧にする
            self._show_past_log_list(board)
            return
        if board.category == "外部コマンド":
            # $LIST の仮想板。subject.txt は取りに行かず、
            # 抽出条件が残っていればページを取り直す
            loader = getattr(self, "_load_command_list_board", None)
            if loader is not None:
                loader(board)
                return
        # 開いている板・選択中板の変化をセッションへ
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        # アドレスバー・お気に入り・スタートアップ等の仮Boardで
        # カテゴリ・正式名を落とさない（全入口でここを通る）
        board = self._resolve_board(board)
        # 板を開く／更新する入口はここに集まる（再読み込み・
        # 板タブ切替・ダブルクリック更新・右クリック再読み
        # 込み）。板のソート（既定は番号順）へ戻し、維持設定
        # ではカラムソートを保つ。過去ログタブ・$LIST仮想板は
        # 上で早期returnするので対象外（日付順・抽出順を保つ）
        self._reset_thread_list_sort_on_update(board.url)
        self.current_board = board
        # 明示的に開いた板は、キャッシュが無く取得完了まで
        # 一覧が別リストのままでも完了時に表示する
        self._board_list_display_pending = board.url
        self.url_edit.setText(board.url)
        self.setWindowTitle(f"OpenJane-Py [{board.name}]")
        # 板タブ（開いた板をタブで保持）
        urls = [b.url for b in self.open_boards]
        if board.url in urls:
            index = urls.index(board.url)
            # 開いている側が仮Boardだったら正式な板へ差し替える
            # （セッション保存・ログフォルダがそちらを見るため）
            self.open_boards[index] = board
            self.board_tabs.setTabText(index, board.name)
            self.board_tabs.setTabToolTip(
                index, f"{board.name}\n{board.url}")
            self.board_tabs.setCurrentIndex(index)
        else:
            self.open_boards.append(board)
            index = self.board_tabs.addTab(QWidget(), board.name)
            self.board_tabs.setTabToolTip(index, f"{board.name}\n{board.url}")
            self.board_tabs.setCurrentIndex(index)
        self.board_registry[board.url] = board
        cached = self.board_log(board.url).load_subject()
        if cached:
            # 板を明示的に開いたので一覧を切り替える
            self._show_subject(board, cached, display=True)
        if board.url in self._loading_boards:
            # タブ切替＋ダブルクリック等で二重取得しない
            note = self._past_status_note(board)
            self.statusBar().showMessage(
                f"{board.name} のスレッド一覧を更新中です"
                + (f"／{note}" if note else ""))
            return
        self._loading_boards.add(board.url)
        self.refresh_tab_colors()
        # キャッシュ表示で出した「過去ログを読み込み中…」や
        # 表示オフ案内を、取得中メッセージで消さない
        note = self._past_status_note(board)
        if not cached and getattr(
                self.settings, "show_past_logs_in_list", False):
            # subject キャッシュが無いと _show_subject が
            # 呼ばれず走査が発火しない。取得完了（304・
            # 失敗含む）で発火させる旨を理由として出す
            note = note or f"{board.name}: 過去ログは一覧取得後に読み込みます"
        self.statusBar().showMessage(
            f"{board.name} のスレッド一覧を取得中…"
            + (f"／{note}" if note else ""))
        ims = (self.subject_modified.get(board.url)
               or self.board_log(board.url).subject_last_modified())
        seq = self._subject_fetch_begin(board.url)
        run_async(self,
                  lambda: fetch(board.subject_url, if_modified_since=ims,
                                proxy=self.settings.proxy_url),
                  lambda r: self.on_subject(board, r, seq),
                  on_error=lambda m: self._board_load_failed(board, m))

    def _subject_fetch_guard(self):
        from .listcolumns import SubjectFetchGuard
        guard = getattr(self, "_subject_guard", None)
        if guard is None:
            guard = self._subject_guard = SubjectFetchGuard()
        return guard

    def _subject_fetch_begin(self, board_url: str) -> int:
        """subject 取得の開始世代を発行する（板更新・巡回・
        次スレ検索で共通）。"""
        return self._subject_fetch_guard().begin()

    def _subject_apply_fresh(self, board_url: str,
                             seq: int | None) -> bool:
        return self._subject_fetch_guard().apply_fresh(
            board_url, seq)

    def _board_load_failed(self, board: Board, message: str) -> None:
        self._loading_boards.discard(board.url)
        self.refresh_tab_colors()
        self._redisplay_board_list(board)
        # 取得失敗でもローカル過去ログは表示できる。走査を
        # 発火させ、理由を最終メッセージへ添える
        note = self._ensure_past_logs(board)
        self.statusBar().showMessage(
            f"{board.name} のスレッド一覧の更新に失敗しました: {message}"
            + (f"／{note}" if note else ""))

    def on_subject(self, board: Board, result,
                   seq: int | None = None) -> None:
        # 移転確認（on_board_top）へ進む場合も一旦解除する。
        # 移転先の取得は load_board が改めてガードを張る
        self._loading_boards.discard(board.url)
        self.refresh_tab_colors()
        if self._subject_fetch_guard().is_stale(seq):
            # datログ一括削除前に始めた取得。移転確認へ進んで
            # subject を取り直したり保存したりしない
            if self._board_display_pending(board):
                self._board_list_display_pending = ""
            return
        self._note_server_date(result.date)
        if result.status == 304:
            # キャッシュ無し＋304では _show_subject が一度も
            # 呼ばれず過去ログ走査が発火しない。ここで発火。
            # ログ一覧等から戻ってきた表示待ちもここで戻す
            self._redisplay_board_list(board)
            note = self._ensure_past_logs(board)
            self.statusBar().showMessage(
                "スレッド一覧は更新されていません"
                + (f"／{note}" if note else ""))
            return
        if result.status == 0:
            # 接続失敗は移転ではないので移転確認はしない。
            # ローカル過去ログは取得失敗でも表示できる
            self._redisplay_board_list(board)
            note = self._ensure_past_logs(board)
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{_fail_reason(result)}）"
                + (f"／{note}" if note else ""))
            return
        if result.status != 200:
            # 板移転の可能性: 板トップのHTMLに移転先が書いてある（仕様メモ）
            self.statusBar().showMessage(
                f"subject.txt の取得に失敗（{_fail_reason(result)}）。移転を確認中…")
            run_async(self, lambda: fetch(board.url),
                      lambda r: self.on_board_top(board, r),
                      on_error=lambda m: self._board_load_failed(
                          board, m))
            return
        if not parse_subject(result.body):
            # 移転ページ等のHTMLが200で返った場合。キャッシュと
            # If-Modified-Since 用時刻を壊すと、次回304で空一覧
            # のまま戻らなくなるので保存せず失敗として扱う
            self._redisplay_board_list(board)
            note = self._ensure_past_logs(board)
            self.statusBar().showMessage(
                "subject.txt を解析できませんでした"
                "（移転の可能性）。前回の一覧を保持します"
                + (f"／{note}" if note else ""))
            return
        if not self._subject_apply_fresh(board.url, seq):
            # 巡回・次スレ検索の新しい取得が既に反映済み。
            # 古い結果でキャッシュ・増レスを巻き戻さない
            return
        if result.last_modified:
            self.subject_modified[board.url] = result.last_modified
        self.board_log(board.url).save_subject(result.body,
                                               result.last_modified)
        self._fetch_board_files(board, seq=seq)
        # 明示的に開いた板の取得完了は、キャッシュ無しで
        # 一覧が別リストのままでも表示する（巡回等の完了で
        # ログ一覧・お気に入りを上書きしない判定は pending
        # が明示オープンでしか立たないことで担保する）
        display = True if self._board_display_pending(board) \
            else None
        if display:
            self._board_list_display_pending = ""
        count = self._show_subject(
            board, result.body, fresh=True, display=display)
        self._play_sound("L_new")
        # 過去ログ走査中の表示をこの最終メッセージで消さない。
        # 表示オフ案内も毎回添える（1回だけだと上書き後に
        # 理由が一切出ず未発火に見える）
        note = self._past_status_note(board)
        self.statusBar().showMessage(
            f"スレッド {count} 件"
            + (f"／{note}" if note else ""))

    def _fetch_board_files(self, board: Board,
                           seq: int | None = None) -> None:
        """head.txt / SETTING.TXT を取得して保存する（条件付き）。"""
        log = self.board_log(board.url)
        epoch = getattr(self, "_log_clean_epoch", 0)

        def job():
            head = fetch(f"{board.url}head.txt",
                         if_modified_since=log.head_last_modified(),
                         proxy=self.settings.proxy_url)
            setting = fetch(f"{board.url}SETTING.TXT",
                            if_modified_since=log.setting_last_modified(),
                            proxy=self.settings.proxy_url)
            return head, setting

        def done(pair):
            if epoch != getattr(self, "_log_clean_epoch", 0) \
                    or self._subject_fetch_guard().is_stale(seq):
                return  # 一括削除後に head/setting を書き戻さない
            head, setting = pair
            if head.status == 200:
                log.save_head(head.body, head.last_modified)
            if setting.status == 200:
                log.save_setting(setting.body, setting.last_modified)

        run_async(self, job, done)

    def _refresh_thread_list_for_ng(self) -> None:
        """NGThread 変更を現在板の一覧へ即反映する（再取得なし）。"""
        board = getattr(self, "current_board", None)
        if is_past_board(board):
            # 過去ログタブ表示中はNGThread変更をそちらへ反映
            if getattr(self, "_thread_list_source", None) == board.url:
                self._show_past_log_list(board, announce=False)
            return
        cache = getattr(self, "_subject_raw_cache", None) or {}
        raw = cache.get(board.url) if board is not None else None
        if board is not None and raw is None:
            # 設定画面で過去ログをオンにした直後等、subject
            # 生データが無いと何も起きず未発火になる。
            # ディスクのキャッシュから出し直す
            raw = self.board_log(board.url).load_subject() or None
        if board is not None and raw is not None:
            self._show_subject(board, raw)
        elif board is not None and getattr(
                self.settings, "show_past_logs_in_list", False):
            note = self._ensure_past_logs(board)
            if note:
                self.statusBar().showMessage(note)

    def _list_meta_store(self) -> ListMetaStore:
        """増レス・最終書込推定・！の材料（板ごとスナップショット）。"""
        store = getattr(self, "_list_meta", None)
        if store is None:
            store = self._list_meta = ListMetaStore.load(
                self.config_dir / "listmeta.json")
        return store

    def _show_subject(self, board: Board, raw: bytes,
                      fresh: bool = False,
                      display: bool | None = None) -> int:
        """subject.txt の生データをスレッド一覧に表示する。

        fresh=True は新しく取得した subject（板更新・お気に入り
        巡回・次スレ検索）のときだけ。キャッシュ表示やNG反映で
        差分を更新すると増レスが潰れるため、そこでは更新しない。
        display=None（既定）は、その板の一覧を表示中のときだけ
        詰め直す。お気に入り一覧・ログ一覧（source=""）を
        表示中に巡回等の非同期完了で現在板の一覧へ化けさせない。
        板を明示的に開く load_board だけ display=True を渡す。
        """
        # NGThread を消したときに一覧へ戻せるよう生データを保持
        # （表示済み一覧はNGで除かれた後なので材料にならない）
        cache = getattr(self, "_subject_raw_cache", None)
        if not isinstance(cache, dict):
            cache = self._subject_raw_cache = {}
        cache[board.url] = raw
        while len(cache) > 8:
            cache.pop(next(iter(cache)))
        entries = parse_subject(raw)
        # 過去ログ判定はNGで除く前の現行キー全部で行う
        # （NGThreadのローカルdatが過去ログとして復活しない）
        current_keys = {e.dat_name for e in entries}
        if fresh and entries:
            # 増レス・最終書込推定はNGで除く前の全件で比べる
            import time as _time
            store = self._list_meta_store()
            if store.update(board.url,
                            [(e.dat_name, e.res_count)
                             for e in entries],
                            int(_time.time())):
                try:
                    store.save(self.config_dir / "listmeta.json")
                except OSError:
                    pass  # 保存できなくても今回の表示は続ける
        # NGThread: タイトルがNGのスレッドは一覧から除く
        entries = [e for e in entries
                   if not self.ng_filter.is_ng_thread(e.title)]
        threads = [Thread(board_url=board.url, dat_name=e.dat_name,
                          title=e.title, res_count=e.res_count)
                   for e in entries]
        # タブ色用: 開いているスレタブの既知レス数を subject で
        # 更新する（未取得あり/新着ありを板更新で判定できるように。
        # 取得済みレス数より小さくはしない）
        # 重複タブは別Threadオブジェクトなので全枚に当てる
        # （1枚だけ更新するとタブ色・一括クローズ判定が
        # 重複間で食い違う）
        open_by_dat: dict[str, list] = {}
        for open_thread, _view in list(self.tabs.values()):
            if open_thread.board_url == board.url:
                open_by_dat.setdefault(
                    open_thread.dat_name, []).append(open_thread)
        for entry_thread in threads:
            for open_thread in open_by_dat.get(
                    entry_thread.dat_name, ()):
                open_thread.res_count = max(
                    open_thread.res_count or 0,
                    entry_thread.res_count,
                    len(open_thread.res_list))
        # 板タブ色用: subject のレス数を板ごとに保持し、refresh の
        # たびに既読の現在値で新着を再計算できるようにする
        # （スレを読んだ後に板タブの点灯が残らないため）
        if not isinstance(getattr(self, "_board_thread_counts", None),
                          dict):
            self._board_thread_counts = {}
        self._board_thread_counts[board.url] = [
            (t.dat_name, t.res_count) for t in threads]
        if fresh:
            # キャッシュ表示では時刻を進めない（古い既知総数が
            # dat取得結果より新しい材料に化けないように）
            counts_at = getattr(
                self, "_board_thread_counts_at", None)
            if not isinstance(counts_at, dict):
                counts_at = self._board_thread_counts_at = {}
            import time as _time
            counts_at[board.url] = _time.time()
        self._board_counts_version = getattr(
            self, "_board_counts_version", 0) + 1
        # 板タブ色用: この板に取得済み新着ありスレがあるか
        self._board_unread[board.url] = any(
            has_fetched_unread(
                self.read_state.read_count(board.url, t.dat_name),
                t.res_count)
            for t in threads)
        self.refresh_tab_colors()
        source = getattr(self, "_thread_list_source", None)
        show_list = display if display is not None else (
            source is None or source == board.url)
        if show_list and self.current_board \
                and self.current_board.url == board.url:
            # board_threads は現行スレだけ（新着判定・巡回・
            # 板タブ色の材料に過去ログを混ぜない）
            self.board_threads = threads
            display_threads = threads
            # 過去ログ走査は同期実行しない（10GB級ログで
            # 起動・板切替が固まる）。キャッシュがあれば即
            # 足し、無ければ現行一覧を先に出して走査完了時に
            # 足す。古いキャッシュでも裏で更新される
            past_immediate = None
            show_past = bool(getattr(
                self.settings, "show_past_logs_in_list", False))
            if show_past:
                def _past_ready(past, _board=board):
                    current = getattr(self, "current_board", None)
                    if current is None \
                            or current.url != _board.url \
                            or not getattr(
                                self.settings,
                                "show_past_logs_in_list", False):
                        return
                    if getattr(self, "_thread_list_source",
                               None) != _board.url:
                        # 別のリスト表示中で足せないときも
                        # 無言で捨てず理由を出す
                        self.statusBar().showMessage(
                            f"{_board.name}: 過去ログ "
                            f"{len(past)} 件あります"
                            "（板タブの一覧で表示します）")
                        return
                    self._fill_thread_table(
                        list(self.board_threads) + list(past),
                        preserve_scroll=True, source=_board.url)
                    shown = getattr(
                        self, "_shown_subject_fingerprint", None)
                    if shown is not None and shown[0] == _board.url:
                        self._shown_subject_fingerprint = (
                            _board.url,
                            shown[1][:-1] + ((
                                len(past),
                                past[0].dat_name if past else "",
                                past[-1].dat_name if past else ""),))
                    if past:
                        limit_note = self._display_limit_note()
                        self.statusBar().showMessage(
                            f"{_board.name}: 過去ログ "
                            f"{len(past)} 件を一覧へ足しました"
                            + (f"／{limit_note}"
                               if limit_note else ""))
                    else:
                        folder = self.board_log(_board.url).folder
                        self.statusBar().showMessage(
                            f"{_board.name}: 過去ログはありません"
                            f"（確認先: {folder}）")
                past_immediate = self._request_past_threads(
                    board, current_keys, on_ready=_past_ready)
                if past_immediate is None:
                    # 走査中であることを出す（無表示だと
                    # 「読み込まない」ように見える）
                    self.statusBar().showMessage(
                        f"{board.name}: 過去ログを読み込み中…")
            # 同じ板の再読み込みでは見ている位置を保ち、板切替では
            # 先頭から見せる（ChMate式に新着ありが上位にまとまる）
            same_board = getattr(
                self, "_thread_list_source", None) == board.url
            # キャッシュ表示→取得完了で同じ subject を二度詰め
            # 直さない（600行×12列のセル生成がリロードのたびに
            # 2回走っていた）。材料（生データ・NGThread・既読・
            # 板名・新着上位表示・勢いの時間バケット）が前回と
            # 同じときだけ詰め直しを省く。板名は一覧の「板」列が
            # 引くレジストリ側の名前で見る（板一覧更新で名前が
            # 変わっても古い列が残らないように）。勢いは時刻で
            # 減るので、1時間ごとに詰め直して追随させる
            import hashlib
            import time as time_mod
            registry_board = getattr(
                self, "board_registry", {}).get(board.url)
            fingerprint = (
                hashlib.sha1(raw).digest(),
                registry_board.name if registry_board is not None
                else board.name,
                tuple(r.pattern for r in self.ng_filter.rules
                      if r.kind == "thread"),
                getattr(self.read_state, "version", None),
                bool(getattr(self.settings, "unread_first", False)),
                int(time_mod.time()) // 3600,
                # ！マークの時間設定を変えたら詰め直す
                getattr(self.settings, "new_thread_mark_hours", 24),
                # 過去ログ表示のオン/オフと表示中の過去ログ
                show_past,
                # 19万件のキー列を指紋にしない（件数と両端で足りる。
                # 中身が変われば走査完了側で詰め直される）
                (len(past_immediate),
                 past_immediate[0].dat_name if past_immediate else "",
                 past_immediate[-1].dat_name if past_immediate else "")
                if past_immediate is not None else None,
            )
            shown = getattr(self, "_shown_subject_fingerprint", None)
            if same_board and shown == (board.url, fingerprint):
                return len(entries)
            if past_immediate:
                display_threads = threads + past_immediate
            self._fill_thread_table(
                display_threads, preserve_scroll=same_board,
                source=board.url)
            # 指紋は詰め直しが成功してから保存する。先に保存
            # すると例外時に半端な一覧のまま省略され続ける
            self._shown_subject_fingerprint = (board.url, fingerprint)
        return len(entries)

    def _thread_list_scroll(self) -> tuple[int, int]:
        """スレ一覧のスクロール位置（縦, 横）。"""
        table = self.thread_table
        return (table.verticalScrollBar().value(),
                table.horizontalScrollBar().value())

    def _restore_thread_list_scroll(
            self, pos: tuple[int, int] | None) -> None:
        """覚えたスクロール位置へ戻す（選択行へ飛ばないため）。

        並べ替え・再読み込み・既読反映で選択を復元すると Qt が
        現在行を見える位置へ寄せ、水色の選択行へ表示が飛んで
        しまう。選択自体は保持しつつ、見ている位置は保つ。
        """
        if pos is None:
            return
        table = self.thread_table
        table.verticalScrollBar().setValue(pos[0])
        table.horizontalScrollBar().setValue(pos[1])

    def _selected_table_threads(self) -> list[Thread]:
        """選択中のスレを表示順に返す（隠れた行・重複は除く）。

        selectedRows() は選択セル全部（行×列）を展開して
        モデルへ問い合わせるため、19万件全選択では十数秒
        固まる。選択範囲から行番号だけを引く。
        """
        model = self.thread_table.selectionModel()
        rows: list[int] = []
        if model is not None:
            for rng in sorted(model.selection(),
                              key=lambda r: r.top()):
                rows.extend(range(rng.top(), rng.bottom() + 1))
        threads: list[Thread] = []
        seen: set[tuple[str, str]] = set()
        record_at = self.thread_table.thread_model.record_at
        for row in rows:
            record = record_at(row)
            if record is None:
                continue
            thread = record.thread
            if not isinstance(thread, Thread):
                thread = self._table_thread(row)
                if thread is None:
                    continue
            key = (thread.board_url, thread.dat_name)
            if key not in seen:
                seen.add(key)
                threads.append(thread)
        return threads

    def _remember_thread_selection(self, *_args) -> None:
        """並べ替え前に選択中のスレ全部を覚える（行番号は変わる）。

        大きい選択（64行超）はモデル側のレコード基準
        スナップショット（ThreadListView）が並べ替え・
        絞り込みをまたいで選択と現在行を保つため、ここでは
        スレ列を作らない（全選択19万件の列生成と復元走査で
        ソート1回に約1秒余分にかかる。threads=None が印）。
        """
        row = self.thread_table.currentRow()
        current = self._table_thread(row) if row >= 0 else None
        model = self.thread_table.selectionModel()
        selected_rows = sum(
            rng.bottom() - rng.top() + 1
            for rng in model.selection()) if model is not None else 0
        threads = None if selected_rows > 64 \
            else self._selected_table_threads()
        self._sort_selection = (
            threads, current,
            self.thread_table.currentColumn(),
            self._thread_list_scroll())

    def _find_thread_row(self, thread) -> int:
        """同じスレ（板URL+キー）の表示中の行。無ければ -1。

        仮想化モデル側の索引で引くので、過去ログ19万件でも
        全行走査しない。絞り込みで隠れた行は -1。
        """
        if thread is None:
            return -1
        model = self.thread_table.thread_model
        candidates = []
        for record in model.find_records(
                thread.board_url, thread.dat_name):
            pos = model.visible_row_of(record)
            if pos >= 0:
                candidates.append((pos, record.thread))
        if not candidates:
            return -1
        # 同じキーが複数ある場合（ログ一覧等）はタイトル一致を優先
        return next(
            (pos for pos, cand in candidates
             if cand is thread or cand.title == thread.title),
            candidates[0][0])

    def _restore_thread_selections(self, threads, current=None,
                                   column: int = 1,
                                   scroll: bool = False) -> bool:
        """選択全部と現在行をスレ基準で戻す。隠れた行は選ばない。

        1件でも戻せたら True。現在行のスレが居なければ、
        戻せた選択の先頭を現在行にする。既定では選択行へ
        スクロールしない（再読み込み・ソート・新着上位の適用で
        水色の選択行へ表示が飛ぶのを防ぐ）。scroll=True は
        意図的にその行を見せたい場面だけ使う。
        """
        col = column if 0 <= column < self.thread_table.columnCount() \
            else 1
        threads = list(threads or [])
        if len(threads) > 32:
            # 大量選択の復元は、欲しいキーだけを1回の走査で
            # 集める（1件ずつの探索も全件索引の保持もしない）
            keys = [(t.board_url, t.dat_name) for t in threads]
            if current is not None:
                keys.append((current.board_url, current.dat_name))
            candidates = self.thread_table.thread_model \
                .visible_candidates_for_keys(keys)

            def find_row(thread):
                if thread is None:
                    return -1
                found = candidates.get(
                    (thread.board_url, thread.dat_name))
                if not found:
                    return -1
                # 同じキーが複数ある場合（ログ一覧等）は
                # タイトル一致を優先（_find_thread_row と同じ）
                return next(
                    (pos for pos, record in found
                     if record.thread is thread
                     or record.thread.title == thread.title),
                    found[0][0])
        else:
            find_row = self._find_thread_row
        rows = []
        seen_rows: set[int] = set()
        for thread in threads:
            row = find_row(thread)
            if row >= 0 and row not in seen_rows:
                seen_rows.add(row)
                rows.append(row)
        current_row = find_row(current)
        if not rows and current_row < 0:
            return False
        pos = None if scroll else self._thread_list_scroll()
        self.thread_table.clearSelection()
        model = self.thread_table.selectionModel()
        if model is not None and rows:
            # 連続区間へまとめて1回で選択する。1行ずつの
            # select は選択モデル側で二乗コストになり、
            # 大量選択の復元が終わらなくなる
            item_selection = QItemSelection()
            last_col = self.thread_table.columnCount() - 1
            ordered = sorted(rows)
            start = prev = ordered[0]
            for row in ordered[1:]:
                if row == prev + 1:
                    prev = row
                    continue
                item_selection.select(
                    self.thread_table.model().index(start, 0),
                    self.thread_table.model().index(prev, last_col))
                start = prev = row
            item_selection.select(
                self.thread_table.model().index(start, 0),
                self.thread_table.model().index(prev, last_col))
            model.select(
                item_selection,
                QItemSelectionModel.SelectionFlag.Select)
        if current_row < 0:
            current_row = rows[0]
        # NoUpdate で複数選択を潰さず現在行だけ移す
        self.thread_table.setCurrentCell(
            current_row, col,
            QItemSelectionModel.SelectionFlag.NoUpdate)
        item = self.thread_table.item(current_row, 1)
        if item is not None and scroll:
            self.thread_table.scrollToItem(item)
        else:
            # setCurrentCell が現在行へ寄せた分を戻す
            self._restore_thread_list_scroll(pos)
        return True

    def _restore_thread_selection(self, thread, column: int = 1) -> bool:
        """同じスレ（板URL+キー）の行へ選択を戻す。隠れた行は選ばない。"""
        return self._restore_thread_selections(
            [thread] if thread is not None else [], thread, column,
            scroll=False)

    def _on_thread_sort_changed(self, *_args) -> None:
        # 見出しクリックの並べ替えが終わってから後始末する。
        # 隠れた行の状態は行番号に付くので、並べ替えると絞り込みと
        # 食い違う。選択も行番号のままでは別のスレを指してしまう
        QTimer.singleShot(0, self._after_thread_sort)

    def _after_thread_sort(self) -> None:
        # 現在のソート結果を副キーとして保ったまま、新着ありを上へ
        self._apply_unread_first()
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(self._list_filter_query())
        remembered = getattr(self, "_sort_selection", None)
        self._sort_selection = None
        if remembered is not None:
            threads, current, column, pos = remembered
            # threads=None は大きい選択の印。選択と現在行は
            # モデル側スナップショットが保っているので、
            # ここで二重に復元しない（絞り込みで隠れた分も
            # スナップショット側で外れている）
            if threads is not None and \
                    (threads or current is not None) and not \
                    self._restore_thread_selections(
                        threads, current, column, scroll=False):
                # 絞り込みで隠れたスレを選択したままにしない
                self.thread_table.clearSelection()
                self.thread_table.setCurrentCell(-1, -1)
            # ソートで選択行へ飛んだ分も含め、見ていた位置へ戻す
            self._restore_thread_list_scroll(pos)

    def _apply_unread_first(self) -> bool:
        """一覧の最終順を当てる: 現行（新着上位は設定オン時）→過去ログ。

        Jane式に、dat落ち過去ログは現行スレのソートへ混ぜず
        現行一覧の下へ付け、日付の新しい順に固定する。現行
        グループ内では現在の並び（番号/勢い等のソート結果）を
        保ち、新着上位オン時はその中で安定分割する。行レコードの
        並べ替えだけなので、過去ログ19万件でもセル移動は起きない。
        既にこの順なら何もしない（選択を無駄に壊さない）。
        呼び出し側で絞り込み・選択復元・行色の当て直しを行うこと。
        """
        return self.thread_table.thread_model.apply_list_order(
            bool(getattr(self.settings, "unread_first", False)))

    def set_unread_first(self, on: bool) -> None:
        """表示→取得済み新着スレを上位に並べる（即反映・保存）。"""
        self.settings.unread_first = bool(on)
        action = getattr(self, "unread_first_action", None)
        if action is not None:
            action.setChecked(self.settings.unread_first)
        self.settings.save(self.config_dir / "config.json")
        selected = self._selected_table_threads()
        row = self.thread_table.currentRow()
        current = self._table_thread(row) if row >= 0 else None
        column = self.thread_table.currentColumn()
        pos = self._thread_list_scroll()
        if self.settings.unread_first:
            self._apply_unread_first()
        else:
            # オフに戻したら現在のソートだけの並びへ戻す
            header = self.thread_table.horizontalHeader()
            self.thread_table.sortItems(
                header.sortIndicatorSection(),
                header.sortIndicatorOrder())
            # ソートで過去ログが現行へ混ざらないよう下へ戻す
            self._apply_unread_first()
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(self._list_filter_query())
        else:
            self._refresh_thread_row_colors()
        if (selected or current is not None) and not \
                self._restore_thread_selections(
                    selected, current, column, scroll=False):
            self.thread_table.clearSelection()
            self.thread_table.setCurrentCell(-1, -1)
        self._restore_thread_list_scroll(pos)
        self.statusBar().showMessage(
            "取得済み新着スレを上位に並べます"
            if self.settings.unread_first else
            "取得済み新着スレの上位表示を解除しました")

    def _sync_thread_list_row(self, thread) -> bool:
        """既読が変わったスレの一覧行をその場で最新にする。

        スレを開く／新着チェック／過去ログ取得で既読が進んだ後や
        「未読として閉じる」で既読を消した後、一覧を再読み込みする
        まで取得・新着列と上位表示の判定が古いままだと、読み終わった
        スレが上位グループに残り続ける。該当行（お気に入り一覧の
        重複行含む）のレス・取得・新着・勢いと新着判定を当て直し、
        上位表示がオンなら現在のソート→分割の順で並べ直す。
        オフのときは並びを変えない（従来どおり）。一覧に居なければ
        何もしない。選択はスレ基準で戻し、一覧はスクロールさせない。
        """
        if thread is None or not thread.board_url or not thread.dat_name:
            return False
        table = getattr(self, "thread_table", None)
        if table is None:
            return False
        records = table.thread_model.find_records(
            thread.board_url, thread.dat_name)
        if not records:
            return False
        read = self.read_state.read_count(thread.board_url,
                                          thread.dat_name)
        selected = self._selected_table_threads()
        current_row = table.currentRow()
        current = self._table_thread(current_row) \
            if current_row >= 0 else None
        column = table.currentColumn()
        pos = self._thread_list_scroll()
        # セル更新で並べ替えが割り込まないよう止める。再有効化で
        # 勝手に再ソートされないようインジケータも退避する
        # （_apply_unread_first と同じ扱い）
        header = table.horizontalHeader()
        section = header.sortIndicatorSection()
        sort_order = header.sortIndicatorOrder()
        sorting = table.isSortingEnabled()
        with QSignalBlocker(header):
            table.setSortingEnabled(False)
            header.setSortIndicator(-1, sort_order)
            try:
                for record in records:
                    cand = record.thread
                    # レス数が分からない経路（未読として閉じる等）では
                    # 一覧に出ているレス数をそのまま使う
                    known = record._cache[1][2] \
                        if record._cache is not None else None
                    res_count = thread.res_count or known \
                        or cand.res_count or 0
                    if res_count:
                        cand.res_count = res_count
                    unread = max(0, res_count - read) if read else 0
                    # 過去ログ行は新着扱いしない（上位表示・太字へ
                    # 混ぜない。未読として閉じても同様）
                    fetched_unread = not getattr(
                        cand, "past_log", False) and \
                        has_fetched_unread(read, res_count)
                    last_fetch = self.read_state.opened_at(
                        thread.board_url, thread.dat_name)
                    values = {2: (str(res_count or ""), res_count or 0),
                              3: (str(read or ""), read or 0),
                              4: (str(unread or ""), unread or 0),
                              9: (format_epoch(last_fetch),
                                  last_fetch)}
                    if res_count and thread.dat_name.isdigit():
                        # 勢いもレス数に連動するので一緒に当て直す
                        import time as time_mod
                        created = int(thread.dat_name)
                        try:
                            time_mod.localtime(created)
                        except (OverflowError, OSError, ValueError):
                            created = 0
                        if created:
                            days = max(
                                (time_mod.time() - created) / 86400, 0.01)
                            ikioi = res_count / days
                            values[6] = (f"{ikioi:.1f}", ikioi)
                    record.fetched_unread = fetched_unread
                    if record._cache is not None:
                        # 材料生成済みの行だけ当て直す。未生成の行は
                        # 表示時に最新材料で作られる
                        for col, (text, sort_value) in \
                                values.items():
                            record._cache[0][col] = text
                            record._cache[1][col] = sort_value
                    table.thread_model.update_record(record)
            finally:
                table.setSortingEnabled(sorting)
                header.setSortIndicator(section, sort_order)
        if not getattr(self.settings, "unread_first", False):
            # 並びは変えなくても、新着判定が変わった行の太字・
            # 新着列アクセント色（と絞り込み一致色）は当て直す。
            # 当て直さないと読み終わった行が太字のまま残る
            self._refresh_thread_row_colors()
            return True
        # 読み終わった行が上位グループに残らないよう、現在の
        # ソートだけの並びに戻してから分割し直す（分割だけだと
        # 下位グループ内での位置がソート順に戻らない）
        if section >= 0:
            table.sortItems(section, sort_order)
        self._apply_unread_first()
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(self._list_filter_query())
        else:
            self._refresh_thread_row_colors()
        if (selected or current is not None) and not \
                self._restore_thread_selections(
                    selected, current, column, scroll=False):
            table.clearSelection()
            table.setCurrentCell(-1, -1)
        self._restore_thread_list_scroll(pos)
        return True

    def _display_limit_note(self) -> str:
        """表示上限の理由。仮想化で全件表示になったので常に空。"""
        return ""

    def _fill_thread_table(self, threads: list[Thread],
                           preserve_scroll: bool = True,
                           source: str | None = None,
                           _full: bool = True) -> None:
        # 一覧の中身が変わったら古いホイール端数を混ぜない
        self.thread_table._wheel_scroll_remainder = 0.0
        if _full:
            self._thread_list_all = list(threads)
            if not getattr(self, "_list_query_cleared", False):
                self._thread_list_filtered_query = None
            # 検索後に欄を空にした場合は実行済みの絞り込み語を
            # 保ち、詰め直し後の当て直しで絞り込みを維持する
        self.thread_table.setUpdatesEnabled(False)
        try:
            self._fill_thread_table_rows(
                threads, preserve_scroll=preserve_scroll,
                source=source)
        finally:
            self.thread_table.setUpdatesEnabled(True)

    def _thread_row_sort_material(self, record):
        """ソート値の材料（日時文字列等の表示材料は作らない）。

        ログ一覧のように現行扱いが19万件ある一覧のソートで
        全件の表示材料を生成・保持しないよう、表示材料
        （_thread_row_material）とソート値だけを引く経路
        （_thread_row_sort_value）で共用する。
        """
        import time as time_mod
        t = record.thread
        read = self.read_state.read_count(t.board_url, t.dat_name)
        unread = max(0, t.res_count - read) if read else 0
        # since: スレキー（作成時刻）から、勢い: レス/日
        created = 0
        ikioi = 0.0
        if t.dat_name.isdigit():
            created = int(t.dat_name)
            try:
                time_mod.localtime(created)
            except (OverflowError, OSError, ValueError):
                # 外部板などキー体系の違う板では桁数の大きい数字が
                # 来ることがあり、localtime が例外を投げて一覧表示
                # ごと落ちる。日時として扱えないキーは空欄にする
                # （検索側 _res_date と同じ扱い）
                created = 0
            if created:
                days = max((time_mod.time() - created) / 86400, 0.01)
                # 並べ替えは表示用の小数1桁に丸めた値でなく生の値で。
                # 丸めると 10.04 と 10.01 が同値になって順序が崩れる
                ikioi = t.res_count / days
        # 板名は現在の板だけでなく板レジストリから引く。
        # お気に入り一覧のように複数板が混ざる表示で
        # 「板」列が空になり、並べ替えも効かなかった
        board = getattr(self, "board_registry", {}).get(t.board_url)
        if board is not None:
            board_name = board.name
        elif self.current_board and \
                t.board_url == real_board_url(
                    self.current_board.url):
            board_name = self.current_board.name.removesuffix(
                "（過去ログ）")
        else:
            board_name = ""
        past = record.past
        last_fetch = self.read_state.opened_at(
            t.board_url, t.dat_name)
        if past:
            # 過去ログに勢い・増レス・最終書込推定・！は
            # 付けない（現行スレの材料ではない）
            ikioi = 0.0
            delta = None
            est = 0
            new_mark = False
        else:
            # 増レス・最終書込（推定）・！は前回 subject
            # との差分材料から。材料が無ければ空欄
            meta = self._list_meta_store().meta(
                t.board_url, t.dat_name)
            delta = meta.get("delta") if meta else None
            est = meta.get("est", 0) if meta else 0
            new_mark = is_new_mark(
                meta, created, int(time_mod.time()),
                getattr(self.settings,
                        "new_thread_mark_hours", 24))
        sort_values = [record.number, None, t.res_count or 0,
                       read or 0, unread or 0, created, ikioi, None,
                       -1 if delta is None else delta,
                       last_fetch, est,
                       1 if new_mark else 0]
        return {
            "read": read, "unread": unread, "created": created,
            "ikioi": ikioi, "board_name": board_name,
            "last_fetch": last_fetch, "delta": delta, "est": est,
            "new_mark": new_mark, "past": past,
            "sort_values": sort_values,
        }

    def _thread_row_sort_value(self, record, column):
        """ソート値だけを引く（表示材料を作らない）。

        列ごとに必要な材料だけを引く。全材料（既読・最終取得・
        差分メタ・localtime等）を毎行作ると、現行扱い19万件の
        ログ一覧ソートが列ごとに約3.3秒かかる（実測）。
        値は _thread_row_sort_material の sort_values と同じ。
        """
        t = record.thread
        if column == 2:
            return t.res_count or 0
        if column == 3:
            return self.read_state.read_count(
                t.board_url, t.dat_name) or 0
        if column == 4:
            read = self.read_state.read_count(
                t.board_url, t.dat_name)
            return max(0, t.res_count - read) if read else 0
        if column == 7:
            board = getattr(self, "board_registry", {}).get(
                t.board_url)
            if board is not None:
                return board.name
            if self.current_board and \
                    t.board_url == real_board_url(
                        self.current_board.url):
                return self.current_board.name.removesuffix(
                    "（過去ログ）")
            return ""
        if column == 9:
            return self.read_state.opened_at(
                t.board_url, t.dat_name)
        if column in (8, 10, 11) and record.past:
            return -1 if column == 8 else 0
        # since／勢い／！は作成時刻が材料。通常のキー範囲
        # では localtime の妥当性確認を省き、範囲外の
        # 異常キーだけ表示側と同じ確認をする
        created = int(t.dat_name) if t.dat_name.isdigit() else 0
        if created > 4102444800:  # 2100-01-01
            import time as time_mod
            try:
                time_mod.localtime(created)
            except (OverflowError, OSError, ValueError):
                created = 0
        if column == 5:
            return created
        if column == 6:
            if record.past or not created:
                return 0.0
            # 現在時刻は8192行だけ使い回す（19万行のソートで
            # time()／monotonic() を行ごとに呼ばない）
            cache = getattr(self, "_sort_now_cache", None)
            if cache is None or cache[0] <= 0:
                import time as time_mod
                cache = self._sort_now_cache = [
                    8192, time_mod.time()]
            cache[0] -= 1
            days = max((cache[1] - created) / 86400, 0.01)
            return t.res_count / days
        # 増レス・最終書込推定・！は差分メタが材料
        meta = self._list_meta_store().meta(
            t.board_url, t.dat_name)
        if column == 8:
            delta = meta.get("delta") if meta else None
            return -1 if delta is None else delta
        if column == 10:
            return meta.get("est", 0) if meta else 0
        if column == 11:
            import time as time_mod
            return 1 if is_new_mark(
                meta, created, int(time_mod.time()),
                getattr(self.settings,
                        "new_thread_mark_hours", 24)) else 0
        material = self._thread_row_sort_material(record)
        return material["sort_values"][column]

    def _thread_row_material(self, record):
        """行の表示材料を作る（表示で必要な行だけ）。

        仮想化モデルの provider。過去ログ19万件でも、見えて
        いる行分しか呼ばれない（ソートは sort provider 側）。
        """
        import time as time_mod
        t = record.thread
        material = self._thread_row_sort_material(record)
        read = material["read"]
        unread = material["unread"]
        created = material["created"]
        ikioi = material["ikioi"]
        board_name = material["board_name"]
        last_fetch = material["last_fetch"]
        delta = material["delta"]
        est = material["est"]
        new_mark = material["new_mark"]
        past = material["past"]
        since_text = time_mod.strftime(
            "%y/%m/%d %H:%M", time_mod.localtime(created)) \
            if created else ""
        ikioi_text = f"{ikioi:.1f}" if created and not past else ""
        # 過去ログも通常行として表示するが、番号は振らない
        number_text = "" if past else str(record.number)
        values = [number_text, record.title,
                  str(t.res_count or ""),
                  str(read or ""), str(unread or ""), since_text,
                  ikioi_text, board_name,
                  "" if delta is None else
                  (f"+{delta}" if delta > 0 else str(delta)),
                  format_epoch(last_fetch),
                  format_epoch(est),
                  "！" if new_mark else ""]
        sort_values = material["sort_values"]
        tooltips = {}
        if est:
            tooltips[10] = (
                "推定値です。レス数の増加を検知した時刻で、"
                "実際の最終書込時刻ではありません")
        if delta is not None:
            tooltips[8] = "前回の一覧取得からの増減"
        if new_mark:
            tooltips[11] = (
                "新規スレ、または作成から"
                f"{getattr(self.settings, 'new_thread_mark_hours', 24)}"
                "時間以内のスレ")
        return values, sort_values, tooltips

    def _fill_thread_table_rows(self, threads: list[Thread],
                                preserve_scroll: bool = True,
                                source: str | None = None) -> None:
        if source is not None:
            self._thread_list_source = source
        # 再読み込みで選択と見ている位置が消えないよう先に覚える。
        # 板切替・お気に入り/ログ一覧など別のリストでは先頭から
        pos = self._thread_list_scroll() if preserve_scroll else None
        selected = self._selected_table_threads()
        selected_row = self.thread_table.currentRow()
        selected_current = self._table_thread(selected_row) \
            if selected_row >= 0 else None
        selected_col = self.thread_table.currentColumn()
        # Jane式: 過去ログは現行の下へ日付順（新しい順）に付け、
        # 現行のソートへ混ぜない。番号は現行スレだけに振る
        threads = current_then_past(threads)
        self._thread_list_display_total = len(threads)
        self._thread_list_shown_count = len(threads)
        # 仮想化: 全件を軽い行レコードで保持し、セル文字列は
        # 表示行についてだけ作る（19万件でも固まらない）
        # current_then_past 済みなので現行は先頭の連続区間。
        # 過去ログ区間はリスト内包で一括生成し、既読材料は
        # 引かない（全件分の引き当てを避ける）
        current_number = next(
            (i for i, t in enumerate(threads) if t.past_log),
            len(threads))
        read_count = self.read_state.read_count
        rows = [ThreadListRow(
                    t, i + 1, i,
                    has_fetched_unread(
                        read_count(t.board_url, t.dat_name),
                        t.res_count or 0), False)
                for i, t in enumerate(threads[:current_number])]
        rows += [ThreadListRow(t, None, tie, False, True)
                 for tie, t in enumerate(
                     threads[current_number:],
                     start=current_number)]
        # 詰める間は並べ替えを止める。再有効化の即時再ソートは
        # インジケータ退避で避け、番号昇順以外だった場合だけ
        # 自前で並べ直す（過去ログは下・日付順に固定される）。
        # 番号昇順は詰めた順そのものなので19万件を触らない
        header = self.thread_table.horizontalHeader()
        section = header.sortIndicatorSection()
        sort_order = header.sortIndicatorOrder()
        with QSignalBlocker(header):
            self.thread_table.setSortingEnabled(False)
            header.setSortIndicator(-1, sort_order)
            try:
                self.thread_table.thread_model.set_rows(
                    rows, self._thread_row_material,
                    current_count=current_number,
                    sort_provider=self._thread_row_sort_value)
            finally:
                # 例外でも並べ替え無効のまま残さない
                self.thread_table.setSortingEnabled(True)
                header.setSortIndicator(section, sort_order)
        if section > 0 or (section == 0 and sort_order
                           == Qt.SortOrder.DescendingOrder):
            self.thread_table.sortItems(section, sort_order)
        # 現在のソート（起動時は番号昇順）で並んだ後、新着ありを上へ
        self._apply_unread_first()
        # 列幅は初期化時の固定値＋タイトル列Stretchに任せる。
        # 詰めるたび resizeColumnsToContents() すると全セル走査で
        # 重い上に、ユーザーが調整した列幅も毎回上書きされてしまう
        # 検索欄に文字が残っているのに一覧だけ全件表示に戻る
        # 不整合を避けるため、絞り込みを掛け直す。空の場合も
        # 前回の隠れた行が残らないよう全行表示に戻す
        search = getattr(self, "list_search", None)
        if search is not None:
            self._filter_thread_list(self._list_filter_query())
        else:
            self._refresh_thread_row_colors()
        if (selected or selected_current is not None) and not \
                self._restore_thread_selections(
                    selected, selected_current, selected_col,
                    scroll=False):
            # 選択していたスレが再読み込みで消えた／板切替で居ない／
            # 絞り込みで隠れた場合、行番号に残った選択が別のスレを
            # 指してしまうので外す（ソート後の後始末と同じ扱い）
            self.thread_table.clearSelection()
            self.thread_table.setCurrentCell(-1, -1)
        if pos is not None:
            self._restore_thread_list_scroll(pos)
        else:
            self.thread_table.verticalScrollBar().setValue(0)
            self.thread_table.horizontalScrollBar().setValue(0)

    def _note_server_date(self, date_header: str | None) -> None:
        """応答の Date ヘッダからサーバ時刻とのずれを記録する。"""
        if not date_header:
            return
        import email.utils
        import time as time_mod
        try:
            server_time = email.utils.parsedate_to_datetime(
                date_header).timestamp()
        except (TypeError, ValueError):
            return
        self.server_offset = int(server_time - time_mod.time())

    def server_now(self) -> int:
        """書き込み time 用のサーバ基準時刻（未来にならないよう少し引く）。"""
        import time as time_mod
        return int(time_mod.time()) + self.server_offset - 10

    def on_board_top(self, board: Board, result) -> None:
        new_url = parse_relocation(result.body) if result.status == 200 \
            else None
        if new_url and new_url != board.url:
            self.statusBar().showMessage(
                f"板が移転しています: {board.url} → {new_url}")
            board.url = new_url
            self.subject_modified.pop(new_url, None)
            self.load_board(board)
        else:
            self.statusBar().showMessage(
                "subject.txt を取得できませんでした（移転先も不明）")

    def show_board_info(self) -> None:
        """head.txt（ローカルルール）と SETTING.TXT（板設定）を表示。"""
        if self.current_board is None:
            QMessageBox.information(self, "板情報", "先に板を開いてください")
            return
        board = self.current_board
        if is_past_board(board):
            # 過去ログタブでも看板は実板のもの
            board = self._real_board_for_past(board) or board
        self.statusBar().showMessage(f"{board.name} の板情報を取得中…")

        def job():
            head = fetch(f"{board.url}head.txt")
            setting = fetch(f"{board.url}SETTING.TXT")
            return head, setting

        run_async(self, job, lambda r: self.on_board_info(board, r))

    def on_board_info(self, board: Board, payload) -> None:
        head, setting = payload
        lines = [f"■ {board.name} ({board.url})", ""]
        if setting.status == 200:
            settings = parse_setting_txt(setting.body)
            for key in ("BBS_TITLE", "BBS_MESSAGE_COUNT", "BBS_NAME_COUNT",
                        "BBS_MAIL_COUNT", "BBS_SUBJECT_COUNT",
                        "BBS_LINE_NUMBER", "BBS_UNICODE"):
                if key in settings:
                    lines.append(f"{key} = {settings[key]}")
            lines.append("")
        if head.status == 200:
            import re as _re
            text = _re.sub(r"<[^>]+>", "\n", decode(head.body))
            text = _re.sub(r"\n{3,}", "\n\n", text).strip()
            lines.append("■ ローカルルール (head.txt)")
            lines.append(text[:4000])
        from PySide6.QtWidgets import QPushButton

        from .dialogutil import (make_dialog_resizable,
                                 resize_dialog_clamped)
        dialog = QDialog(self)
        make_dialog_resizable(dialog, minimum=(420, 320))
        dialog.setWindowTitle(f"板情報 — {board.name}")
        resize_dialog_clamped(dialog, [640, 520], minimum=(420, 320))
        view = QPlainTextEdit(dialog)
        view.setReadOnly(True)
        view.setPlainText("\n".join(lines))
        layout = QVBoxLayout(dialog)
        layout.addWidget(view, 1)
        close_button = QPushButton("閉じる", dialog)
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button)
        dialog.exec()

    def _refresh_thread_row_colors(self, query: str | None = None) -> None:
        """スレ一覧の行色材料をモデルへ当て直す。

        仮想化モデルは表示行についてだけ背景・前景・フォントを
        作るので、ここでは材料（偶奇色・絞り込み一致色・勢い
        着色・新着太字）をモデルへ渡して viewport を描き直す
        だけにする。全行走査はしない。表示の優先順位は
        選択行（QSS の ::item:selected とパレット）＞ 絞り込み一致
        タイトル（設定色、未指定はテーマ既定）＞ 勢い着色
        （閾値以上の勢いセルだけ文字色＋太字）＞ 行の偶奇色。
        偶奇は表示順（絞り込み後の行番号）基準。

        query 省略時は絞り込み欄の現在値を使う。テーマ切替や
        設定保存（apply_area_styles）・Sキーソートから呼ぶときに
        ハイライトだけ消えて絞り込みと食い違わないようにするため。
        """
        from .colors import area_style
        style = area_style(
            getattr(self.settings, "area_styles", {}), "list")
        if query is None:
            search = getattr(self, "list_search", None)
            query = search.currentText() if search is not None else ""
        matcher = self._find_matcher(query) if query.strip() else None
        if matcher is not None and matcher.error:
            matcher = None
        # 勢い着色（既定オン・10000以上・赤）。判定は表示用の
        # 丸め値でなく生の勢い値で行う（モデル側）
        momentum_enabled = getattr(
            self.settings, "momentum_highlight_enabled", True) \
            is not False
        momentum_threshold = sanitize_momentum_threshold(getattr(
            self.settings, "momentum_highlight_threshold", 10000))
        momentum_color = sanitize_momentum_color(getattr(
            self.settings, "momentum_highlight_color", ""))
        self.thread_table.thread_model.set_row_style(
            style, getattr(self.settings, "theme", "light"),
            matcher, self.thread_table.font(),
            momentum_enabled, momentum_threshold, momentum_color)
        self.thread_table.viewport().update()

    # --- 過去ログ検索 ---
    def _filter_thread_list(self, text: str,
                            announce: bool = False) -> None:
        """スレ一覧をタイトルで絞り込み、一致行をハイライトする。

        検索オプション（通常/正規表現/migemo・マルチワード・
        全半角一致）はスレビュー内検索と共有する。不正な正規表現
        のときは理由を表示して絞り込みを掛けない（全件表示）。
        仮想化モデル側で隠れた行はモデル行として存在しないので、
        過去ログ19万件でも全件が対象になる（表示上限の外も含む）。
        """
        # 入力デバウンスで保留中の絞り込みが、詰め直し・
        # ソート等の当て直しの後から古い語で上書きしない
        cancel = getattr(self, "_cancel_list_filter_debounce",
                         None)
        if cancel is not None:
            cancel()
        pos = self._thread_list_scroll()
        matcher = self._find_matcher(text)
        if matcher.error and announce:
            self.statusBar().showMessage(matcher.error)
        records = self.thread_table.thread_model.records
        if not text.strip() or matcher.error:
            visible = len(records)
            if not self.thread_table.thread_model._hidden_count:
                # 既に全件表示なら19万件のフラグ走査をしない
                self._thread_list_filtered_query = text
                self._refresh_thread_row_colors(text)
                self._restore_thread_list_scroll(pos)
                return
            flags = [False] * len(records)
        else:
            flags = [not matcher.matches(record.title)
                     for record in records]
            visible = flags.count(False)
        self.thread_table.thread_model.set_hidden_flags(flags)
        self._thread_list_filtered_query = text
        if announce and text.strip() and not matcher.error:
            self.statusBar().showMessage(
                f"スレ一覧絞り込み「{text.strip()}」: {visible} 件"
                + ("（一致なし）" if visible == 0 else ""))
        # 絞り込みで隠れた行の選択はモデル側の persistent index
        # 付け替えで外れる。現在行だけ消えた場合は残った選択の
        # 先頭へ移す（Enter等が見えないスレを開かないため）
        model = self.thread_table.selectionModel()
        if self.thread_table.currentRow() < 0 and model is not None:
            # selectedRows() の全セル展開を避け、範囲の先頭だけ見る
            remaining = [rng.top() for rng in model.selection()]
            if remaining:
                col = self.thread_table.currentColumn()
                self.thread_table.setCurrentCell(
                    min(remaining), col if col >= 0 else 1,
                    QItemSelectionModel.SelectionFlag.NoUpdate)
        # 隠れた行を除いた表示順で偶奇色（と一致ハイライト）を当てる
        self._refresh_thread_row_colors(text)
        # 絞り込み・現在行整理で選択行へ飛ばないよう位置を保つ
        self._restore_thread_list_scroll(pos)

