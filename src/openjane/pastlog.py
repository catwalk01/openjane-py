"""過去ログ（dat落ちしたローカルdat）の一覧表示。

現行スレ一覧への混在表示と、過去ログだけの板タブの両方で
使う。過去ログタブは実板と同じURLでは板タブの同一性
（open_boards をURLで引く既存経路）と衝突するので、
URL末尾にフラグメントを付けた仮想板として持つ。スレ自体の
board_url は実板URLのままなので、開く・ログ削除・既読等の
既存経路はそのまま効く。仮想板URLを投稿・板情報等の
実板として使う経路では real_board_url() で戻すこと。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .dat import decode, parse_dat_line, parse_subject
from .model import Board, Thread

PAST_LOG_CATEGORY = "過去ログ"
PAST_LOG_FRAGMENT = "#past-log"


def is_past_board(board) -> bool:
    return board is not None and \
        getattr(board, "category", "") == PAST_LOG_CATEGORY and \
        str(getattr(board, "url", "")).endswith(PAST_LOG_FRAGMENT)


def real_board_url(url: str) -> str:
    url = str(url or "")
    if url.endswith(PAST_LOG_FRAGMENT):
        return url[:-len(PAST_LOG_FRAGMENT)]
    return url


def past_board_url(real_url: str) -> str:
    return real_board_url(real_url) + PAST_LOG_FRAGMENT


def make_past_board(board: Board) -> Board:
    name = board.name or real_board_url(board.url).rstrip(
        "/").rsplit("/", 1)[-1]
    if not name.endswith("（過去ログ）"):
        name = f"{name}（過去ログ）"
    return Board(name=name, url=past_board_url(board.url),
                 category=PAST_LOG_CATEGORY)


def _idx_title_count(idx_path: Path) -> tuple[str, int]:
    try:
        lines = idx_path.read_bytes().decode(
            "cp932", errors="replace").splitlines()
    except OSError:
        return "", 0
    title = lines[0].strip() if lines else ""
    count = 0
    if len(lines) > 2:
        try:
            count = int(lines[2].strip())
        except ValueError:
            count = 0
    return title, max(0, count)


def _dat_title_count(dat_path: Path) -> tuple[str, int]:
    try:
        raw = dat_path.read_bytes()
    except OSError:
        return "", 0
    if not raw:
        return "", 0
    first = raw.split(b"\n", 1)[0]
    res = parse_dat_line(decode(first).rstrip("\r"), 1)
    title = res.title.strip() if res is not None else ""
    count = raw.count(b"\n")
    if not raw.endswith(b"\n"):
        count += 1
    # 空行だけのdatをレスありに数えない
    if not raw.strip():
        count = 0
    return title, count


def scan_past_threads(folder, board_url: str,
                      current_keys=()) -> list[Thread]:
    """板フォルダのローカルdatから過去ログスレを作る。

    current_keys（現行subjectにあるキー）は除く。タイトル・
    レス数は .idx を優先し、無い／壊れているときだけ dat を
    読む。新しいスレ（キー降順）から並べる。
    """
    folder = Path(folder)
    current = {str(k) for k in current_keys or ()}
    threads: list[Thread] = []
    try:
        dat_files = list(folder.glob("*.dat"))
    except OSError:
        return []
    for dat_path in dat_files:
        key = dat_path.stem
        if not key.isdigit() or key in current:
            continue
        try:
            if dat_path.stat().st_size <= 0:
                continue
        except OSError:
            continue
        title, count = _idx_title_count(
            folder / f"{key}.idx")
        if not count:
            # レス数が読めないidxは壊れているとみなし、
            # タイトルもdat側を正とする（文字化けを出さない）
            title, count = _dat_title_count(dat_path)
        elif not title:
            title, _ = _dat_title_count(dat_path)
        if not count:
            continue
        threads.append(Thread(
            board_url=board_url, dat_name=key,
            title=title or key, res_count=count,
            dat_dropped=True, past_log=True))
    threads.sort(key=lambda t: int(t.dat_name), reverse=True)
    return threads


def folder_signature(folder) -> tuple:
    """dat/idx の名前・大きさ・更新時刻の指紋（キャッシュ用）。"""
    folder = Path(folder)
    items = []
    try:
        paths = sorted(folder.glob("*.dat")) + \
            sorted(folder.glob("*.idx"))
    except OSError:
        return ()
    for path in paths:
        if not path.stem.isdigit():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        items.append((path.name, stat.st_size, stat.st_mtime_ns))
    return tuple(items)


class PastLogOpsMixin:
    """過去ログ表示の切替と過去ログタブ（MainWindowミックスイン）。"""

    def _past_threads_for(self, board: Board,
                          current_keys=()) -> list[Thread]:
        """板の過去ログ（NGThread・現行スレを除く）。

        フォルダ走査は指紋キャッシュ付き。返す Thread は
        毎回コピーする（開いたタブ側のレス数更新等で
        キャッシュ側が汚れないように）。
        """
        real_url = real_board_url(board.url)
        folder = self.board_log(real_url).folder
        signature = folder_signature(folder)
        cache = getattr(self, "_past_log_cache", None)
        if not isinstance(cache, dict):
            cache = self._past_log_cache = {}
        cached = cache.get(str(folder))
        if cached is not None and cached[0] == signature:
            scanned = cached[1]
        else:
            scanned = scan_past_threads(folder, real_url)
            cache[str(folder)] = (signature, scanned)
            while len(cache) > 8:
                cache.pop(next(iter(cache)))
        current = {str(k) for k in current_keys or ()}
        return [replace(t) for t in scanned
                if t.dat_name not in current
                and not self.ng_filter.is_ng_thread(t.title)]

    def _past_log_signature(self, board: Board) -> tuple:
        folder = self.board_log(real_board_url(board.url)).folder
        return folder_signature(folder)

    def _current_subject_keys(self, board: Board) -> set[str]:
        raw_cache = getattr(self, "_subject_raw_cache", None) or {}
        raw = raw_cache.get(real_board_url(board.url))
        if not raw:
            raw = self.board_log(
                real_board_url(board.url)).load_subject()
        return {e.dat_name for e in parse_subject(raw)} if raw \
            else set()

    def set_show_past_logs(self, on: bool) -> None:
        """スレ一覧に過去ログも表示する切替（即反映・保存）。"""
        self.settings.show_past_logs_in_list = bool(on)
        action = getattr(self, "past_logs_action", None)
        if action is not None:
            action.setChecked(
                self.settings.show_past_logs_in_list)
        try:
            self.settings.save(self.config_dir / "config.json")
            error = ""
        except OSError as e:
            error = f"（設定を保存できませんでした: {e}）"
        # 現在板の一覧を表示中のときだけ詰め直す。過去ログ
        # タブ・お気に入り・ログ一覧表示中は上書きしない
        # （_refresh_thread_list_for_ng 側の指紋で判定される）
        refresh = getattr(self, "_refresh_thread_list_for_ng", None)
        if refresh is not None:
            refresh()
        self.statusBar().showMessage(
            ("スレ一覧に過去ログも表示します"
             if self.settings.show_past_logs_in_list else
             "スレ一覧の過去ログ表示を解除しました") + error)

    def toggle_past_logs_action(self) -> None:
        self.set_show_past_logs(
            not getattr(self.settings,
                        "show_past_logs_in_list", False))

    def _real_board_for_past(self, board=None,
                             board_url: str = ""):
        """過去ログタブの元になる実板を解決する。無ければ None。"""
        if board is not None and is_past_board(board):
            board_url = real_board_url(board.url)
            board = None
        if board is not None:
            if getattr(board, "category", "") == "外部コマンド":
                return None
            return self._resolve_board(board)
        url = real_board_url(board_url)
        if not url:
            current = getattr(self, "current_board", None)
            if current is None:
                return None
            if is_past_board(current):
                url = real_board_url(current.url)
            elif getattr(current, "category", "") == "外部コマンド":
                return None
            else:
                return self._resolve_board(current)
        known = self.board_registry.get(url)
        if known is not None:
            return known
        for open_board in getattr(self, "open_boards", []):
            if open_board.url == url:
                return open_board
        # 外部板等、カテゴリ・正式名は既知の板へ寄せる
        # （ログフォルダがずれないように）
        return self._resolve_board(Board(
            name=url.rstrip("/").rsplit("/", 1)[-1], url=url))

    def open_past_log_list_new_tab(self, board=None,
                                   board_url: str = "") -> None:
        """過去ログ一覧を新しい板タブで開く（既にあればそこへ）。"""
        real = self._real_board_for_past(board, board_url)
        if real is None:
            self.statusBar().showMessage(
                "過去ログ一覧を開く板がありません"
                "（先に板を開いてください）")
            return
        virtual = make_past_board(real)
        self.show_pane_right_side("list")
        self._show_past_log_list(virtual)

    def _show_past_log_list(self, virtual: Board,
                            announce: bool = True) -> None:
        """過去ログだけの一覧を板タブとして表示する。"""
        from PySide6.QtWidgets import QWidget

        real_url = real_board_url(virtual.url)
        real = self._real_board_for_past(board_url=real_url)
        if real is not None:
            virtual = make_past_board(real)
        schedule = getattr(self, "_schedule_session_save", None)
        if schedule is not None:
            schedule()
        self.current_board = virtual
        self.url_edit.setText(real_url)
        self.setWindowTitle(f"OpenJane-Py [{virtual.name}]")
        urls = [b.url for b in self.open_boards]
        if virtual.url in urls:
            index = urls.index(virtual.url)
            self.open_boards[index] = virtual
            self.board_tabs.setTabText(index, virtual.name)
            self.board_tabs.setTabToolTip(
                index, f"{virtual.name}\n{real_url}")
            self.board_tabs.setCurrentIndex(index)
        else:
            self.open_boards.append(virtual)
            index = self.board_tabs.addTab(QWidget(), virtual.name)
            self.board_tabs.setTabToolTip(
                index, f"{virtual.name}\n{real_url}")
            self.board_tabs.setCurrentIndex(index)
        current_keys = self._current_subject_keys(virtual)
        threads = self._past_threads_for(virtual, current_keys)
        # 新着1件開く・板タブ色の材料に過去ログを混ぜない
        self.board_threads = []
        same = getattr(self, "_thread_list_source", None) \
            == virtual.url
        self._fill_thread_table(
            threads, preserve_scroll=same, source=virtual.url)
        self.refresh_tab_colors()
        if not announce:
            return
        if threads:
            note = "" if current_keys else \
                "（現行一覧が未取得のためローカルログ全部）"
            self.statusBar().showMessage(
                f"{virtual.name}: 過去ログ {len(threads)} 件{note}")
        else:
            self.statusBar().showMessage(
                f"{virtual.name}: 過去ログはありません"
                "（dat落ちしたローカルdatが無いか、"
                "現行スレだけです）")

    def _refresh_past_logs_after_delete(
            self, board_url: str) -> None:
        """ログ削除後に表示中の一覧から消えた過去ログを外す。"""
        source = getattr(self, "_thread_list_source", None)
        if source == past_board_url(board_url):
            current = getattr(self, "current_board", None)
            if current is not None and is_past_board(current):
                self._show_past_log_list(current, announce=False)
            return
        if source == board_url and getattr(
                self.settings, "show_past_logs_in_list", False):
            refresh = getattr(
                self, "_refresh_thread_list_for_ng", None)
            if refresh is not None:
                refresh()
