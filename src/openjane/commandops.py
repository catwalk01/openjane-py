"""command.dat（外部コマンド）の実行（MainWindowミックスイン）。

config/command.dat を読み、ファイル更新・設定OKで再読込する。
表示場所は名前の頭文字で決まる（* ツールのみ、/ スレ欄のみ、
+ レス番メニュー、% スレ一覧のみ、無印は通常箇所）。
$LIST はページからスレリンクを抽出して板として表示し、
$VIEW はビューア、$CHOTTO はちょっと見ポップアップで開く。
"""

from __future__ import annotations

import html
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from .asyncutil import run_async
from .commands import (
    PLACE_TOOL, CommandContext, CommandSet, command_argv,
    extract_list_entries, is_url_command, needs_input,
    split_command_kind, substitute,
)
from .model import Board, Thread
from .net import fetch
from .paths import default_app_dir, resolve_configured_path

# $LIST の仮想板カテゴリ（subject.txt は取りに行かない印）
COMMAND_LIST_CATEGORY = "外部コマンド"


from .titlesearchops import TitleSearchOpsMixin


class CommandOpsMixin(TitleSearchOpsMixin):
    # --- 読み込み・再読込 -------------------------------------------
    def ensure_commands(self, force: bool = False) -> CommandSet:
        """現在の command.dat 等を返す（更新されていれば再読込）。"""
        now = time.monotonic()
        checked = getattr(self, "_commands_checked", 0.0)
        current = getattr(self, "commands", None)
        if current is not None and not force \
                and now - checked < 1.0:
            return current
        self._commands_checked = now
        config_dir = getattr(self, "config_dir", None)
        stamp = None
        if config_dir is not None:
            parts = []
            for name in ("command.dat", "URLExec.dat",
                         "SearchEngineList.ini"):
                try:
                    stat = (Path(config_dir) / name).stat()
                    parts.append((stat.st_mtime_ns, stat.st_size))
                except OSError:
                    parts.append(None)
            stamp = tuple(parts)
        if current is not None and not force and \
                stamp == getattr(self, "_commands_stamp", None):
            return current
        loaded = CommandSet.load(config_dir) \
            if config_dir is not None else CommandSet()
        changed = current is None \
            or loaded.version != current.version
        self.commands = loaded
        self._commands_stamp = stamp
        if changed:
            # 編集前の $LIST 抽出条件で再読み込みしない
            specs = getattr(self, "_command_list_specs", None)
            if specs:
                # スレタイ検索の仮想板は command.dat と無関係
                # なので消さない（再読み込みできなくなる）
                for key in [k for k, v in specs.items()
                            if len(v) < 4 or not v[3]]:
                    del specs[key]
            if loaded.errors:
                status = getattr(self, "statusBar", None)
                if status is not None:
                    status().showMessage(
                        "command.dat: "
                        + "／".join(loaded.errors[:3]))
            refresh = getattr(self, "_refresh_command_menu", None)
            if refresh is not None:
                refresh()
        return loaded

    def reload_commands(self) -> CommandSet:
        """設定OK等で強制再読込する。"""
        return self.ensure_commands(force=True)

    # --- 置換材料 ---------------------------------------------------
    def _command_board(self, thread: Thread | None) -> Board | None:
        if thread is not None and thread.board_url:
            registry = getattr(self, "board_registry", {}) or {}
            board = registry.get(thread.board_url)
            if board is not None:
                return board
            external = getattr(
                getattr(self, "external_boards", None),
                "boards", []) or []
            for candidate in [*getattr(self, "open_boards", []),
                              *external,
                              getattr(self, "current_board", None)]:
                if candidate is not None and \
                        candidate.url == thread.board_url:
                    return candidate
            return Board(name="", url=thread.board_url)
        board = getattr(self, "current_board", None)
        from .pastlog import is_past_board
        if is_past_board(board):
            # $BURL 等へ仮想URLを渡さない
            return self._real_board_for_past(board) or board
        return board

    def _command_context(self, thread: Thread | None = None,
                         text: str = "", link: str = "",
                         number: str = "") -> CommandContext:
        if thread is None:
            current = getattr(self, "current_thread", None)
            thread = current if isinstance(current, Thread) else None
        board = self._command_board(thread)
        board_url = thread.board_url if thread is not None \
            and thread.board_url else (
                board.url if board is not None else "")
        thread_url = ""
        if thread is not None and thread.dat_name:
            make_url = getattr(self, "_thread_url", None)
            thread_url = make_url(thread) if make_url else ""
            if not thread_url and board_url:
                thread_url = thread.thread_url
        localdat = localidx = ""
        if thread is not None and thread.dat_name and board_url \
                and not board_url.startswith("local://"):
            try:
                log = self.board_log(board_url)
                localdat = str(log.dat_path(thread.dat_name))
                localidx = str(log.idx_path(thread.dat_name))
            except Exception:  # noqa: BLE001 - 材料が無いだけ
                localdat = localidx = ""
        segments = [s for s in urlparse(board_url).path.split("/")
                    if s]
        app_dir = getattr(self, "app_dir", None) or default_app_dir()
        return CommandContext(
            text=text or "", link=link or "",
            url=thread_url or board_url,
            title=thread.title if thread is not None else "",
            number=str(number or ""),
            boardname=board.name if board is not None else "",
            burl=board_url,
            bbsname=segments[-1] if segments else "",
            host=urlparse(board_url).netloc,
            datname=thread.dat_name if thread is not None else "",
            basepath=str(app_dir),
            logpath=str(getattr(self, "log_dir", "") or ""),
            localdat=localdat, localidx=localidx,
            thread=thread)

    # --- メニュー構築 -------------------------------------------------
    def _add_command_items(self, menu, place: str,
                           context: CommandContext) -> int:
        """menu へ指定場所の外部コマンドを足す。足した件数を返す。"""
        commands = self.ensure_commands().commands_for(place)
        added = 0
        for cmd in commands:
            # QMenu の & はニーモニック指定なので逃がす
            label = cmd.name.replace("&", "&&")
            if cmd.children:
                sub = menu.addMenu(label)
                for child in cmd.children:
                    sub.addAction(
                        child.name.replace("&", "&&"),
                        lambda _checked=False, c=child,
                        x=context: self.run_external_command(c, x))
                added += 1
            else:
                menu.addAction(
                    label,
                    lambda _checked=False, c=cmd, x=context:
                    self.run_external_command(c, x))
                added += 1
        return added

    def _add_command_submenu(self, menu, place: str,
                             context: CommandContext) -> bool:
        """右クリックメニューへ「外部コマンド」サブメニューを足す。

        該当項目が無ければ何も足さない（メニューを膨らませない）。
        """
        if not self.ensure_commands().commands_for(place):
            return False
        sub = menu.addMenu("外部コマンド")
        # ポップアップ内メニューの最前面指定をサブメニューにも
        # 引き継ぐ（ポップアップに覆われて押せなくしない）
        try:
            from PySide6.QtCore import Qt
            if menu.windowFlags() & \
                    Qt.WindowType.WindowStaysOnTopHint:
                sub.setWindowFlag(
                    Qt.WindowType.WindowStaysOnTopHint, True)
        except Exception:  # noqa: BLE001
            pass
        self._add_command_items(sub, place, context)
        return True

    def _refresh_command_menu(self) -> None:
        """ツール→外部コマンドを現在の command.dat で作り直す。"""
        menu = getattr(self, "_command_menu", None)
        if menu is None:
            return
        if getattr(self, "_refreshing_command_menu", False):
            return  # ensure_commands 経由の再入で二重に足さない
        self._refreshing_command_menu = True
        try:
            self._refresh_command_menu_inner(menu)
        finally:
            self._refreshing_command_menu = False

    def _refresh_command_menu_inner(self, menu) -> None:
        # 先に再読込してから作り直す（clear 後に変更検知で
        # 再入して項目が二重になるのを防ぐ）
        self.ensure_commands()
        menu.clear()
        context = self._command_context(
            text=self._current_selection_text())
        if not self._add_command_items(menu, PLACE_TOOL, context):
            act = menu.addAction(
                "（command.dat に該当項目がありません）")
            act.setEnabled(False)
        # 編集画面（設定→操作→外部コマンド）への入口。
        # command.dat の項目とは区切って末尾に置く
        menu.addSeparator()
        edit_action = getattr(self, "actions", {}).get(
            "command_edit")
        if edit_action is not None:
            menu.addAction(edit_action)
        else:
            menu.addAction(
                "外部コマンドの編集…",
                lambda _checked=False: self.open_settings(
                    page=("機能", "外部コマンド")))

    def _current_selection_text(self) -> str:
        """現在のスレビューの選択文字列（ツールメニュー用）。"""
        group = getattr(self, "active_group", None)
        view = group.currentWidget() if group is not None else None
        cursor = getattr(view, "textCursor", None)
        if cursor is None:
            return ""
        try:
            return cursor().selectedText().replace(
                "\u2029", "\n").replace("\u2028", "\n")
        except Exception:  # noqa: BLE001
            return ""

    # --- 実行 ---------------------------------------------------------
    def run_external_command(self, cmd, context: CommandContext) -> None:
        try:
            self._run_external_command_inner(cmd, context)
        except Exception as e:  # noqa: BLE001 - 無反応にしない
            self.statusBar().showMessage(
                f"外部コマンド「{cmd.name}」を実行できません"
                f"でした: {e}")

    def _run_external_command_inner(
            self, cmd, context: CommandContext) -> None:
        if cmd.children:
            return  # サブメニュー親は実行対象ではない
        template = cmd.command or ""
        if not template.strip():
            self.statusBar().showMessage(
                f"外部コマンド「{cmd.name}」にコマンドが"
                "書かれていません")
            return
        if needs_input(template):
            from PySide6.QtWidgets import QInputDialog
            value, ok = QInputDialog.getText(
                self, cmd.name, "入力してください",
                text=context.text or "")
            if not ok:
                self.statusBar().showMessage(
                    f"外部コマンド「{cmd.name}」をやめました")
                return
            context.input = value
        kind, rest = split_command_kind(template)
        if kind == "list":
            url = substitute(rest, context).strip()
            self.open_command_list(cmd, url)
            return
        if kind == "view":
            self._open_command_view(
                substitute(rest, context).strip(), context)
            return
        if kind == "chotto":
            self._open_command_chotto(
                substitute(rest, context).strip(), context)
            return
        if is_url_command(template):
            url = substitute(template, context).strip()
            if not re.match(r"https?://\S+$", url,
                            re.IGNORECASE):
                self.statusBar().showMessage(
                    f"外部コマンド「{cmd.name}」のURLが"
                    f"不正です: {url}")
                return
            self.open_external(url)
            return
        argv = command_argv(template, context)
        if not argv:
            self.statusBar().showMessage(
                f"外部コマンド「{cmd.name}」を実行できません"
                "でした（空のコマンド）")
            return
        exe = argv[0]
        if "/" in exe or "\\" in exe:
            # 相対パスは作業フォルダではなく exe直下基準
            argv[0] = str(resolve_configured_path(
                exe, getattr(self, "app_dir", None)))
        app_dir = getattr(self, "app_dir", None) \
            or default_app_dir()
        try:
            subprocess.Popen(argv, shell=False, cwd=app_dir)
        except OSError as e:
            self.statusBar().showMessage(
                f"外部コマンド「{cmd.name}」を起動できません"
                f"でした: {e}")
            return
        self.statusBar().showMessage(
            f"外部コマンド「{cmd.name}」を実行しました")

    def _open_command_view(self, url: str,
                           context: CommandContext) -> None:
        """$VIEW: ビューアで表示（画像・動画・スレは内部）。"""
        if not url:
            self.statusBar().showMessage(
                "$VIEW のURLが空です")
            return
        if not url.lower().startswith(("http://", "https://")):
            # $TEXT/$INPUT 由来の file: 等を外部へ渡さない
            self.statusBar().showMessage(
                f"$VIEW のURLが不正です: {url}")
            return
        if self.open_link_url(url, background_thread=False):
            return
        # $VIEW は明示的な開く操作なので、リンク用設定が
        # オンでも開いたスレへ移動する
        if self.open_thread_link(url, background=False):
            return
        from .video import is_video_url
        if is_video_url(url):
            if not self.ensure_commands().run_url_exec(url):
                self.open_video_player(url)
            return
        self.statusBar().showMessage(
            "ビューアで表示できないURLのため外部ブラウザで"
            f"開きます: {url}")
        self.open_external(url)

    def _open_command_chotto(self, url: str,
                             context: CommandContext) -> None:
        """$CHOTTO: ちょっと見ビューア（ポップアップでプレビュー）。"""
        if not url:
            self.statusBar().showMessage("$CHOTTO のURLが空です")
            return
        thread = context.thread if isinstance(
            context.thread, Thread) else None
        # 画像はホバーと同じ画像ポップアップで見る。
        # 補正に当たったURLはブロック・$FLASH・$EXTRACACHE・
        # 補正後非画像も含めて補正経路に寄せ、元URLを
        # 素通りで取得しない
        target = self.resolve_image_target(url, "open")
        if target.matched:
            if target.blocked or target.flash or \
                    target.extracache:
                self.open_image_target(target)
                return
            if target.opens_in_viewer():
                self.show_image_popup(
                    url, level=0, thread=thread, target=target)
                return
            url = target.url  # 補正後のページをちょっと見する
        elif not url.lower().startswith(("http://", "https://")):
            self.statusBar().showMessage(
                f"$CHOTTO のURLが不正です: {url}")
            return
        from .render import is_image_url
        if is_image_url(url):
            self.show_image_popup(url, level=0, thread=thread)
            return
        self.statusBar().showMessage(f"ちょっと見取得中… {url}")
        proxy = self.settings.proxy_url
        # 取得中に別のポップアップを開いたら、完了結果で
        # それを奪わないよう世代を控える（明示操作なので、
        # 何も出ていないときは従来どおり表示する）
        generation = getattr(self, "_popup_generation", 0)
        run_async(
            self,
            lambda: fetch(url, proxy=proxy,
                          max_bytes=8 * 1024 * 1024),
            lambda r: self._show_chotto_result(
                url, r, thread, generation=generation),
            on_error=lambda m: self.statusBar().showMessage(
                f"ちょっと見の取得に失敗しました: {m}"))

    def _show_chotto_result(self, url: str, result,
                            thread: Thread | None,
                            generation=None) -> None:
        if generation is not None and getattr(
                self, "_popup_generation", 0) != generation:
            stack = getattr(self, "_popup_stack", None) or []
            if any(entry.get("widget") is not None
                   and entry["widget"].isVisible()
                   for entry in stack):
                self.statusBar().showMessage(
                    "ちょっと見の取得が終わりましたが、別の"
                    f"ポップアップ表示中のため出しません: {url}")
                return
        if result.status != 200:
            self.statusBar().showMessage(
                f"ちょっと見の取得に失敗しました"
                f"（HTTP {result.status}）: {url}")
            return
        from .image_url_replace import decode_page_text
        text = decode_page_text(result.body)
        text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "",
                      text)
        text = re.sub(r"(?i)<br\s*/?>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        lines = [line.strip() for line in text.splitlines()
                 if line.strip()]
        body = "\n".join(lines)[:4000]
        if not body:
            self.statusBar().showMessage(
                f"ちょっと見で表示できる本文がありません: {url}")
            return
        skin = self._skin_for_thread(thread) \
            if thread is not None else None
        shown = html.escape(body).replace("\n", "<br>")
        if skin is not None:
            shown = skin.popup_wrap(shown)
        self._show_popup(shown, 560, skin=skin, level=0,
                         thread=thread,
                         key=("chotto", url))

    # --- $LIST（板として表示） ---------------------------------------
    def open_command_list(self, cmd, url: str) -> None:
        if not re.match(r"https?://\S+$", url or "",
                        re.IGNORECASE):
            self.statusBar().showMessage(
                f"外部コマンド「{cmd.name}」の $LIST URLが"
                f"不正です: {url}")
            return
        specs = getattr(self, "_command_list_specs", None)
        if specs is None:
            specs = self._command_list_specs = {}
        specs[url] = (cmd.name, url, cmd.pattern, "")
        board = Board(name=cmd.name, url=url,
                      category=COMMAND_LIST_CATEGORY)
        self._fetch_command_list(board)

    def _load_command_list_board(self, board: Board) -> None:
        """仮想板（$LIST）の再読み込み。subject.txt は取らない。"""
        specs = getattr(self, "_command_list_specs", {}) or {}
        spec = specs.get(board.url)
        if spec is None:
            # 再起動後は抽出条件が残っていない。ページURLへ
            # subject.txt を取りに行くと壊れるので理由を出す
            self.current_board = board
            self.board_threads = []
            self._fill_thread_table([], preserve_scroll=False,
                                    source=board.url)
            self.statusBar().showMessage(
                "外部コマンドの板は再起動後は再実行して"
                "ください（抽出条件が残っていません）")
            return
        self._fetch_command_list(board)

    def _fetch_command_list(self, board: Board) -> None:
        specs = getattr(self, "_command_list_specs", {}) or {}
        spec = specs.get(board.url,
                         (board.name, board.url, "", ""))
        _name, url, pattern = spec[:3]
        kind = spec[3] if len(spec) > 3 else ""
        # 世代は板（URL）ごと。別板の取得で互いを捨てない
        generations = getattr(
            self, "_command_list_generations", None)
        if generations is None:
            generations = self._command_list_generations = {}
        generation = generations.get(board.url, 0) + 1
        generations[board.url] = generation
        start_board = getattr(self, "current_board", None)
        start_url = start_board.url \
            if start_board is not None else ""
        self.ensure_thread_list_visible()
        self._board_list_display_pending = ""
        self.statusBar().showMessage(
            f"{board.name} の一覧を取得中… {url}")
        proxy = self.settings.proxy_url
        run_async(
            self,
            lambda: fetch(url, proxy=proxy,
                          max_bytes=8 * 1024 * 1024),
            lambda r: self._show_command_list_result(
                board, pattern, r, generation, start_url, kind),
            on_error=lambda m: self.statusBar().showMessage(
                f"{board.name} の取得に失敗しました: {m}"))

    def _show_command_list_result(self, board: Board, pattern: str,
                                  result, generation: int,
                                  start_url: str = "",
                                  kind: str = "") -> None:
        generations = getattr(
            self, "_command_list_generations", {}) or {}
        if generation != generations.get(board.url, 0):
            return  # 古い取得結果で新しい一覧を上書きしない
        if result.status != 200:
            self.statusBar().showMessage(
                f"{board.name} の取得に失敗しました"
                f"（HTTP {result.status}）")
            return
        from .image_url_replace import decode_page_text
        try:
            if kind:
                # スレタイ検索（ff5ch / エッヂ過去ログ）
                from .titlesearch import parse_results
                entries = parse_results(kind, result.body)
            else:
                entries = extract_list_entries(
                    decode_page_text(result.body), pattern,
                    board.url)
        except re.error as e:
            self.statusBar().showMessage(
                f"{board.name} の抽出正規表現が不正です: {e}")
            return
        threads = [Thread(board_url=e.board_url,
                          dat_name=e.dat_name, title=e.title,
                          res_count=e.res_count)
                   for e in entries
                   if not self.ng_filter.is_ng_thread(e.title)]
        # 板タブ（開いた板をタブで保持）。load_board と同じ扱い。
        # 取得中に別板へ移っていたら表示を引き戻さず、
        # タブだけ作って一覧は次に選んだときに取り直す
        current = getattr(self, "current_board", None)
        moved_away = current is not None and start_url \
            and current.url not in (start_url, board.url)
        urls = [b.url for b in self.open_boards]
        if board.url in urls:
            index = urls.index(board.url)
            self.open_boards[index] = board
            self.board_tabs.setTabText(index, board.name)
            if not moved_away:
                self.board_tabs.setCurrentIndex(index)
        else:
            self.open_boards.append(board)
            from PySide6.QtWidgets import QWidget
            index = self.board_tabs.addTab(QWidget(), board.name)
            if not moved_away:
                self.board_tabs.setCurrentIndex(index)
        self.board_tabs.setTabToolTip(
            index, f"{board.name}\n{board.url}")
        if moved_away:
            self.statusBar().showMessage(
                f"{board.name}: スレッド {len(threads)} 件"
                "（タブに用意しました）")
            schedule = getattr(
                self, "_schedule_session_save", None)
            if schedule is not None:
                schedule()
            return
        self.current_board = board
        self.url_edit.setText(board.url)
        self.setWindowTitle(f"OpenJane-Py [{board.name}]")
        self.board_threads = threads
        self._fill_thread_table(threads, preserve_scroll=False,
                                source=board.url)
        self.refresh_tab_colors()
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        if threads:
            self.statusBar().showMessage(
                f"{board.name}: スレッド {len(threads)} 件")
        else:
            self.statusBar().showMessage(
                f"{board.name}: スレが見つかりませんでした"
                if kind else
                f"{board.name}: スレリンクを抽出できません"
                "でした（抽出正規表現を確認してください）")
