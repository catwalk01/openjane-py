"""セッション・履歴 — session.dat / name.dat / mail.dat / kakikomi.txt /
SearchHistory.txt / RecentlyClosed・Read・Wrote.dat 相当。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import save_with_backup
from .logdeleteconfirm import thread_identity


def _clean_index(value, count: int, default: int = -1) -> int:
    """選択中インデックスを範囲内へ寄せる（壊れた値は default）。"""
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    if count <= 0:
        return -1
    return max(0, min(value, count - 1))


@dataclass
class Session:
    """終了時に開いていた板タブとスレッドタブ。

    boards: [{url, name, category?}]（板タブの並び順。category は
    ログフォルダ決定に使うので落とさない。無い旧形式も読める）、
    active_board は
    その選択中。tabs: [{board_url, dat_name, title, group}]
    （group は 0=メイン、1=分割ビュー、-1=分離ウィンドウ。
    分離は起動時にタブとして戻す）。active_tabs はグループごとの
    選択中タブ（tabs 内のインデックス、無ければ -1）、
    active_group は操作対象だったグループ。
    split_orientation/split_ratio は分割の向きと境界比率
    （無い旧形式は左右・半々として読む）。
    board_url/board_name/active_tab は旧形式との互換用に残す。
    skipped は読み込み時に壊れていて捨てた件数（保存はしない）。
    """

    board_url: str = ""
    board_name: str = ""
    tabs: list[dict] = field(default_factory=list)
    active_tab: int = 0
    boards: list[dict] = field(default_factory=list)
    active_board: int = -1
    active_tabs: list[int] = field(default_factory=list)
    active_group: int = 0
    # 分割ビューの向きと境界位置（左/上側の比率）。
    # 保存しないと上下分割が再起動で左右に戻ってしまう
    split_orientation: str = "horizontal"
    split_ratio: float = 0.5
    skipped: int = field(default=0, repr=False, compare=False)

    def save(self, path: str | Path) -> None:
        save_with_backup(path, json.dumps(
            {"board_url": self.board_url, "board_name": self.board_name,
             "tabs": self.tabs, "active_tab": self.active_tab,
             "boards": self.boards, "active_board": self.active_board,
             "active_tabs": self.active_tabs,
             "active_group": self.active_group,
             "split_orientation": self.split_orientation,
             "split_ratio": self.split_ratio},
            ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: str | Path) -> "Session":
        p = Path(path)
        if not p.exists():
            return cls()
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            # ファイル自体が壊れていることも件数として知らせる
            # （無言で「前回何も開いていなかった」扱いにしない）
            return cls(skipped=1)
        if not isinstance(data, dict):
            return cls(skipped=1)
        skipped = 0
        # 板タブ（旧形式は board_url/board_name の1件だけ）
        boards: list[dict] = []
        seen_urls: set[str] = set()
        raw_boards = data.get("boards")
        if isinstance(raw_boards, list):
            for item in raw_boards:
                if not isinstance(item, dict) \
                        or not isinstance(item.get("url"), str) \
                        or not item["url"]:
                    skipped += 1
                    continue
                if item["url"] in seen_urls:
                    continue
                seen_urls.add(item["url"])
                name = item.get("name")
                board = {"url": item["url"],
                         "name": name if isinstance(name, str)
                         and name else item["url"]}
                category = item.get("category")
                if isinstance(category, str) and category:
                    board["category"] = category
                boards.append(board)
        board_url = data.get("board_url")
        board_url = board_url if isinstance(board_url, str) else ""
        board_name = data.get("board_name")
        board_name = board_name if isinstance(board_name, str) else ""
        # board_url からの補完は旧形式（boards キーが無い）だけ。
        # 新形式で boards=[] は「板タブを全部閉じて終了した」
        # ことなので、current_board の名残で閉じた板を復活させない
        if board_url and board_url not in seen_urls \
                and not isinstance(raw_boards, list):
            boards.append({"url": board_url,
                           "name": board_name or board_url})
            seen_urls.add(board_url)
        active_board = _clean_index(data.get("active_board"),
                                    len(boards))
        if active_board < 0 and board_url:
            active_board = next(
                (i for i, b in enumerate(boards)
                 if b["url"] == board_url), -1)
        if boards and active_board < 0:
            active_board = 0
        # スレッドタブ（重複タブは同じ板+キーでも残す）
        tabs: list[dict] = []
        raw_tabs = data.get("tabs")
        if isinstance(raw_tabs, list):
            for item in raw_tabs:
                if not isinstance(item, dict) \
                        or not isinstance(item.get("board_url"), str) \
                        or not item["board_url"] \
                        or not isinstance(item.get("dat_name"), str) \
                        or not item["dat_name"]:
                    skipped += 1
                    continue
                title = item.get("title")
                group = item.get("group", 0)
                # 1.0 等の float は == では通ってしまうが、
                # 後段の添字アクセスで落ちるため int だけ受ける
                if isinstance(group, bool) \
                        or not isinstance(group, int) \
                        or group not in (0, 1, -1):
                    group = 0
                tabs.append({
                    "board_url": item["board_url"],
                    "dat_name": item["dat_name"],
                    "title": title if isinstance(title, str) else "",
                    "group": group})
        elif raw_tabs is not None:
            skipped += 1
        # 選択中タブ（旧形式は active_tab のみ）
        raw_active = data.get("active_tabs")
        active_tabs: list[int] = []
        if isinstance(raw_active, list):
            for value in raw_active[:2]:
                active_tabs.append(
                    _clean_index(value, len(tabs)))
        active_tab = _clean_index(data.get("active_tab"), len(tabs))
        if not active_tabs:
            active_tabs = [active_tab]
        active_group = data.get("active_group", 0)
        if isinstance(active_group, bool) \
                or not isinstance(active_group, int) \
                or active_group not in (0, 1):
            active_group = 0
        if active_group >= len(active_tabs) \
                or active_tabs[active_group] < 0:
            # 選択中が無いグループを操作対象にしない
            active_group = 0
        if 0 <= active_group < len(active_tabs):
            active_tab = active_tabs[active_group]
        split_orientation = data.get("split_orientation")
        if split_orientation not in ("horizontal", "vertical"):
            split_orientation = "horizontal"
        split_ratio = data.get("split_ratio")
        if isinstance(split_ratio, bool) \
                or not isinstance(split_ratio, (int, float)):
            split_ratio = 0.5
        # NaN は min/max を素通りして 0.98 へ寄ってしまうため、
        # 非有限値は半々へ戻す（config 側のサニタイズと揃える）
        import math
        if not math.isfinite(split_ratio):
            split_ratio = 0.5
        split_ratio = max(0.02, min(0.98, float(split_ratio)))
        return cls(board_url=board_url, board_name=board_name,
                   tabs=tabs, active_tab=active_tab,
                   boards=boards, active_board=active_board,
                   active_tabs=active_tabs,
                   active_group=active_group,
                   split_orientation=split_orientation,
                   split_ratio=split_ratio, skipped=skipped)


class TextList:
    """1行1件のテキストリスト（name.dat / mail.dat / SearchHistory.txt）。"""

    def __init__(self, items: list[str] | None = None, limit: int = 50):
        self.items = items or []
        self.limit = limit

    def add(self, value: str) -> None:
        value = value.strip()
        if not value:
            return
        if value in self.items:
            self.items.remove(value)
        self.items.insert(0, value)
        del self.items[self.limit:]

    def save(self, path: str | Path) -> None:
        Path(path).write_text("\n".join(self.items) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path, limit: int = 50) -> "TextList":
        p = Path(path)
        if not p.exists():
            return cls(limit=limit)
        # Jane由来の name.dat/mail.dat は Shift_JIS のことがある
        try:
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = p.read_text(encoding="cp932", errors="replace")
        items: list[str] = []
        for line in text.splitlines():
            line = line.strip()
            if line and line not in items:
                items.append(line)
        return cls(items=items[:limit], limit=limit)


@dataclass
class RecentEntry:
    board_url: str
    dat_name: str
    title: str
    when: int = 0


class RecentList:
    """最近閉じた／読んだ／書いたスレッド（Recently*.dat 相当）。"""

    def __init__(self, entries: list[RecentEntry] | None = None,
                 limit: int = 100):
        self.entries = entries or []
        self.limit = limit

    def add(self, board_url: str, dat_name: str, title: str) -> None:
        # 板URL表記・.dat有無のゆれで同じスレが履歴に二重に
        # 残ると、ログ削除で片方だけ外れて Ctrl+Shift+T 等から
        # 消したはずのログが再取得で復活する
        target = thread_identity(board_url, dat_name)
        self.entries = [e for e in self.entries
                        if thread_identity(e.board_url,
                                           e.dat_name) != target]
        self.entries.insert(0, RecentEntry(board_url, dat_name, title,
                                           int(time.time())))
        del self.entries[self.limit:]

    def remove(self, board_url: str, dat_name: str) -> bool:
        """指定スレを履歴から外す。外したら True（ログ削除用）。"""
        target = thread_identity(board_url, dat_name)
        kept = [e for e in self.entries
                if thread_identity(e.board_url, e.dat_name) != target]
        removed = len(kept) != len(self.entries)
        self.entries = kept
        return removed

    def remove_many(self, pairs) -> bool:
        """複数スレを履歴から外す。外したら True（一括削除用）。

        1件ごとに remove() すると履歴100件全件へ
        thread_identity を掛ける走査が件数分繰り返され、
        1万件削除で十数秒固まる。対象集合を作って
        履歴側を1回だけ走査する。
        """
        targets = {thread_identity(url, dat) for url, dat in pairs}
        if not targets:
            return False
        kept = [e for e in self.entries
                if thread_identity(e.board_url, e.dat_name)
                not in targets]
        removed = len(kept) != len(self.entries)
        self.entries = kept
        return removed

    def save(self, path: str | Path) -> None:
        data = [{"board_url": e.board_url, "dat_name": e.dat_name,
                 "title": e.title, "when": e.when} for e in self.entries]
        save_with_backup(path, json.dumps(data, ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: str | Path, limit: int = 100) -> "RecentList":
        p = Path(path)
        if not p.exists():
            return cls(limit=limit)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return cls(limit=limit)
        if not isinstance(data, list):
            return cls(limit=limit)
        entries = []
        for d in data:
            # 壊れた履歴1件で起動が落ちないようにする
            # （Ctrl+Shift+T の復元元でもある）
            if not isinstance(d, dict) \
                    or not isinstance(d.get("board_url"), str) \
                    or not d["board_url"] \
                    or not isinstance(d.get("dat_name"), str) \
                    or not d["dat_name"]:
                continue
            title = d.get("title")
            when = d.get("when", 0)
            if isinstance(when, bool) \
                    or not isinstance(when, (int, float)):
                when = 0
            if isinstance(when, float):
                # JSON の NaN / 1e999（inf）は int() で落ちて
                # 起動自体が止まる。壊れた時刻は 0 へ寄せる
                import math
                when = int(when) if math.isfinite(when) else 0
            entries.append(RecentEntry(
                d["board_url"], d["dat_name"],
                title if isinstance(title, str) else "", int(when)))
        return cls(entries=entries[:limit], limit=limit)


def board_identity(url: str) -> tuple[str, str, str]:
    """板URLの同一性（http/https・末尾スラッシュのゆれを吸収）。

    過去ログ仮想板のフラグメントは実板と区別するため残す。
    """
    from urllib.parse import urlparse
    text = str(url or "").strip()
    parsed = urlparse(text)
    if parsed.netloc:
        return ((parsed.hostname or "").lower(),
                parsed.path.rstrip("/"), parsed.fragment)
    return ("", text.rstrip("/"), "")


@dataclass
class RecentBoardEntry:
    url: str
    name: str
    category: str = ""
    when: int = 0


class RecentBoardList:
    """最近閉じた板タブ（RecentlyClosedBoards.dat 相当）。

    スレの RecentlyClosed とは別に持つ。板タブバーの空き領域
    中クリックで先頭を消費して開き直し、繰り返すと古い順に
    さかのぼれる。
    """

    def __init__(self, entries=None, limit: int = 100):
        self.entries = entries or []
        self.limit = limit

    def add(self, url: str, name: str, category: str = "") -> None:
        if not str(url or "").strip():
            return
        target = board_identity(url)
        self.entries = [e for e in self.entries
                        if board_identity(e.url) != target]
        self.entries.insert(0, RecentBoardEntry(
            url, name or "", category or "", int(time.time())))
        del self.entries[self.limit:]

    def save(self, path: str | Path) -> None:
        data = [{"url": e.url, "name": e.name,
                 "category": e.category, "when": e.when}
                for e in self.entries]
        save_with_backup(
            path, json.dumps(data, ensure_ascii=False, indent=2))

    @classmethod
    def load(cls, path: str | Path,
             limit: int = 100) -> "RecentBoardList":
        p = Path(path)
        if not p.exists():
            return cls(limit=limit)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            return cls(limit=limit)
        if not isinstance(data, list):
            return cls(limit=limit)
        entries = []
        for d in data:
            if not isinstance(d, dict) \
                    or not isinstance(d.get("url"), str) \
                    or not d["url"]:
                continue
            name = d.get("name")
            category = d.get("category")
            when = d.get("when", 0)
            if isinstance(when, bool) \
                    or not isinstance(when, (int, float)):
                when = 0
            if isinstance(when, float):
                import math
                when = int(when) if math.isfinite(when) else 0
            entries.append(RecentBoardEntry(
                d["url"],
                name if isinstance(name, str) else "",
                category if isinstance(category, str) else "",
                int(when)))
        return cls(entries=entries[:limit], limit=limit)


def append_kakikomi(path: str | Path, board_url: str, dat_name: str,
                    title: str, name: str, mail: str, message: str) -> None:
    """書き込み履歴を kakikomi.txt に追記する。"""
    stamp = time.strftime("%Y/%m/%d %H:%M:%S")
    entry = (f"[{stamp}] {title} ({board_url}{dat_name})\n"
             f"名前: {name} メール: {mail}\n{message}\n"
             f"{'-' * 40}\n")
    with Path(path).open("a", encoding="utf-8") as f:
        f.write(entry)
