"""ログ検索の板選択 — 純粋ロジック（Qtなし）。

Jane系「ログから検索」の板ツリー／検索対象リスト／簡易選択に
対応する。板の同一性は板名だけでは決まらない（カテゴリ違い・
外部板で同名があり得る）ので、ログフォルダの相対パス
（例: ``2ch/雑談系２/ニュー速(嫌儲)``）をキーにする。
検索側（search.LogSearch）はこのキーを ``board_path`` として
索引に持ち、対象板のログだけに絞る。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .loglayout import find_board_folder
from .paths import is_non_log_path

# 簡易選択のモード（Janeの1〜5に対応）
MODE_ACTIVE = "active"            # 1 アクティブな板
MODE_OPEN = "open"                # 2 タブで開いている板
MODE_FAVORITES = "favorites"      # 3 お気に入りの板
MODE_ALL = "all"                  # 4 全取得ログ
MODE_THREAD_BOARD = "thread_board"  # 5 アクティブなスレの板
MODE_CUSTOM = "custom"            # 手動で追加／削除した対象

SIMPLE_MODES = (
    (MODE_ACTIVE, "1 アクティブな板"),
    (MODE_OPEN, "2 タブで開いている板"),
    (MODE_FAVORITES, "3 お気に入りの板"),
    (MODE_ALL, "4 全取得ログ"),
    (MODE_THREAD_BOARD, "5 アクティブなスレの板"),
)

# 簡易選択で対象が空だったときの理由（空のまま検索して
# 「0件」とだけ出ると、板が無いのか当たらないのか分からない）
EMPTY_REASONS = {
    MODE_ACTIVE: "アクティブな板がありません（先に板を開いてください）",
    MODE_OPEN: "タブで開いている板がありません",
    MODE_FAVORITES: "お気に入りの板がありません",
    MODE_THREAD_BOARD: "アクティブなスレがありません",
    MODE_CUSTOM: "検索対象の板がありません"
                 "（左の板ツリーから追加するか簡易選択を選んでください）",
}


@dataclass(frozen=True)
class BoardChoice:
    """検索対象にできる板1件。board_path が絞り込みキー。"""

    name: str
    category: str = ""
    url: str = ""
    board_path: str = ""  # ログフォルダ相対パス（posix形式）

    @property
    def key(self) -> str:
        return self.board_path or self.name

    @property
    def label(self) -> str:
        if self.category:
            return f"{self.name}（{self.category}）"
        return self.name


def choice_for_board(board, log_dir) -> BoardChoice:
    """Board（name/url/category）→ BoardChoice。

    ログフォルダは boardops.board_log と同じ find_board_folder で
    決める。カテゴリ・正式名が欠けた仮Boardのまま呼ぶと
    フォルダがずれるので、呼び出し側で既知の板へ寄せておく。
    """
    folder = find_board_folder(
        log_dir, board.category, board.name, board.url)
    try:
        rel = folder.relative_to(Path(log_dir)).as_posix()
    except ValueError:
        rel = folder.name
    return BoardChoice(name=board.name or folder.name,
                       category=board.category or "",
                       url=board.url or "", board_path=rel)


def dedupe_choices(choices) -> list[BoardChoice]:
    """キー重複を除き、元の順序を保つ。"""
    seen: set[str] = set()
    result: list[BoardChoice] = []
    for choice in choices:
        if choice is None or not choice.key or choice.key in seen:
            continue
        seen.add(choice.key)
        result.append(choice)
    return result


def simple_selection(mode: str, *, active=None, open_boards=(),
                     favorite_boards=(), thread_board=None):
    """簡易選択 → 対象リスト。全取得ログだけ None（絞り込みなし）。

    対象が無いモードは空リストを返し、理由は EMPTY_REASONS で
    呼び出し側が表示する（全件検索へ勝手に広げない）。
    """
    if mode == MODE_ALL:
        return None
    if mode == MODE_ACTIVE:
        picked = [active] if active is not None else []
    elif mode == MODE_OPEN:
        picked = list(open_boards)
    elif mode == MODE_FAVORITES:
        picked = list(favorite_boards)
    elif mode == MODE_THREAD_BOARD:
        picked = [thread_board] if thread_board is not None else []
    else:
        picked = []
    return dedupe_choices(picked)


def target_keys(choices) -> set[str] | None:
    """対象リスト → 検索へ渡すキー集合。None は全板対象。"""
    if choices is None:
        return None
    return {choice.key for choice in choices if choice.key}


def _board_url_from_log(folder: Path) -> str:
    """ログフォルダの setting.idb / dat idx から板URLを読む。

    お気に入り等、カテゴリ・正式名の分からない板でも
    実フォルダへ寄せられるようにするため。読めなければ空。
    板移転後は古い setting.idb／古い idx のURLが残るので、
    読めた候補のうち一番新しいファイルのものを返す。
    先頭の idx が壊れていても後続を試す。
    """
    candidates: list[tuple[float, str]] = []
    setting = folder / "setting.idb"
    try:
        first = setting.read_bytes().decode(
            "cp932", errors="replace").splitlines()
        if first and first[0].endswith("SETTING.TXT"):
            url = first[0][:-len("SETTING.TXT")]
            if url.startswith(("http://", "https://")):
                candidates.append(
                    (setting.stat().st_mtime,
                     url.rstrip("/") + "/"))
    except OSError:
        pass
    # idx が数万ある板で全件ソート＋二重statをしない。
    # scandir で新しい順の候補だけ保持し、読めるまで試す
    idx_candidates: list[tuple[float, Path]] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if not entry.name.lower().endswith(".idx"):
                    continue
                try:
                    mtime = entry.stat().st_mtime
                except OSError:
                    continue
                idx_candidates.append((mtime, Path(entry.path)))
    except OSError:
        idx_candidates = []
    idx_candidates.sort(key=lambda item: item[0], reverse=True)
    for mtime, idx in idx_candidates[:50]:
        try:
            lines = idx.read_bytes().decode(
                "cp932", errors="replace").splitlines()
        except OSError:
            continue
        if len(lines) > 5 and lines[5].startswith(
                ("http://", "https://")):
            candidates.append((mtime, lines[5].rstrip("/") + "/"))
            break  # 一番新しい読める idx で十分
    if not candidates:
        return ""
    return max(candidates)[1]


def log_board_choices(log_dir, config_dir=None) -> list[BoardChoice]:
    """取得済みログの板フォルダ一覧（datのあるフォルダだけ）。

    板一覧（bbsmenu）から消えた板や外部板のログも、実フォルダが
    あれば検索対象に選べるようにする。カテゴリはフォルダ構成
    （2ch/<カテゴリ>/<板名>）から読む。旧配置の
    <log_dir>/<板名>/*.dat も拾う。
    """
    root = Path(log_dir)
    choices: list[BoardChoice] = []
    two_ch = root / "2ch"
    if two_ch.is_dir():
        for cat_dir in sorted(p for p in two_ch.iterdir() if p.is_dir()):
            for board_dir in sorted(
                    p for p in cat_dir.iterdir() if p.is_dir()):
                if is_non_log_path(board_dir, root, config_dir):
                    continue
                if any(board_dir.glob("*.dat")):
                    choices.append(BoardChoice(
                        name=board_dir.name, category=cat_dir.name,
                        url=_board_url_from_log(board_dir),
                        board_path=board_dir.relative_to(root).as_posix()))
    if root.is_dir():
        for board_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            if board_dir.name == "2ch":
                continue
            if is_non_log_path(board_dir, root, config_dir):
                continue  # config/Susie/Sound/skin/VwCache は板でない
            if any(board_dir.glob("*.dat")):
                choices.append(BoardChoice(
                    name=board_dir.name,
                    url=_board_url_from_log(board_dir),
                    board_path=board_dir.name))
    return dedupe_choices(choices)
