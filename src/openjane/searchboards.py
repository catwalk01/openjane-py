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

from .loglayout import board_folder, find_board_folder
from .model import Board, resolve_board
from .paths import is_non_log_path
from .postguard import normalize_board_url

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
    # idx が十数万ある板で全件stat＋ソートをしない。datキーは
    # スレ立て時刻なので、一番大きいキーの idx だけを追い、
    # stat は実際に読めた1件だけにする（検索窓を開くたびに
    # 全idxを触ると窓が出るまで固まって見える）。一番新しい
    # idx が壊れているときだけ、大きいキー順に後続を試す
    def idx_url(idx: Path):
        try:
            lines = idx.read_bytes().decode(
                "cp932", errors="replace").splitlines()
        except OSError:
            return None
        if len(lines) > 5 and lines[5].startswith(
                ("http://", "https://")):
            try:
                mtime = idx.stat().st_mtime
            except OSError:
                mtime = 0.0
            return mtime, lines[5].rstrip("/") + "/"
        return None

    best: tuple[int, Path] | None = None
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = entry.name
                if not name.lower().endswith(".idx"):
                    continue
                stem = name[:-4]
                key = int(stem) if stem.isdigit() else 0
                if best is None or key > best[0]:
                    best = (key, Path(entry.path))
    except OSError:
        best = None
    found = idx_url(best[1]) if best is not None else None
    if found is None and best is not None:
        idx_candidates: list[tuple[int, Path]] = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    name = entry.name
                    if not name.lower().endswith(".idx"):
                        continue
                    stem = name[:-4]
                    key = int(stem) if stem.isdigit() else 0
                    idx_candidates.append((key, Path(entry.path)))
        except OSError:
            idx_candidates = []
        idx_candidates.sort(key=lambda item: item[0], reverse=True)
        for _key, idx in idx_candidates[:50]:
            found = idx_url(idx)
            if found is not None:
                break  # 一番新しい読める idx で十分
    if found is not None:
        candidates.append(found)
    if not candidates:
        return ""
    return max(candidates)[1]


def _folder_has_dat(folder: Path) -> bool:
    # glob は名前照合を全件に掛ける。scandir で最初の dat で止める
    try:
        with os.scandir(folder) as entries:
            return any(entry.name.lower().endswith(".dat")
                       for entry in entries)
    except OSError:
        return False


def _subdirs(folder: Path) -> list[Path]:
    try:
        with os.scandir(folder) as entries:
            return sorted(
                (Path(entry.path) for entry in entries
                 if entry.is_dir()),
                key=lambda p: p.name)
    except OSError:
        return []


def log_board_choices(log_dir, config_dir=None) -> list[BoardChoice]:
    """取得済みログの板フォルダ一覧（datのあるフォルダだけ）。

    板一覧（bbsmenu）から消えた板や外部板のログも、実フォルダが
    あれば検索対象に選べるようにする。カテゴリはフォルダ構成
    （2ch/<カテゴリ>/<板名>）から読む。旧配置の
    <log_dir>/<板名>/*.dat、Janeルート指定の
    <log_dir>/Log/2ch/...・<log_dir>/Logs/2ch/...、2chフォルダ
    自体を指定した <log_dir>/<カテゴリ>/<板名> も拾う。
    重い走査なので呼び出し側はワーカースレッドで回すこと。
    """
    root = Path(log_dir)
    choices: list[BoardChoice] = []

    def add(board_dir: Path, category: str) -> None:
        if is_non_log_path(board_dir, root, config_dir):
            return
        if _folder_has_dat(board_dir):
            choices.append(BoardChoice(
                name=board_dir.name, category=category,
                url=_board_url_from_log(board_dir),
                board_path=board_dir.relative_to(root).as_posix()))

    def scan_categories(base: Path) -> None:
        for cat_dir in _subdirs(base):
            for board_dir in _subdirs(cat_dir):
                add(board_dir, cat_dir.name)

    if not root.is_dir():
        return []
    for base in (root / "2ch", root / "Log" / "2ch",
                 root / "Logs" / "2ch"):
        if base.is_dir():
            scan_categories(base)
    for child in _subdirs(root):
        if child.name in ("2ch", "Log", "Logs"):
            continue
        if is_non_log_path(child, root, config_dir):
            continue  # config/Susie/Sound/skin/VwCache は板でない
        if _folder_has_dat(child):
            add(child, "")  # 旧配置 <log_dir>/<板名>
        else:
            # 2chフォルダ自体を指定した形 <log_dir>/<カテゴリ>/<板名>
            for board_dir in _subdirs(child):
                add(board_dir, child.name)
    return dedupe_choices(choices)


@dataclass(frozen=True)
class BoardPanelData:
    """検索ダイアログの板選択まわり一式（ワーカースレッドで作る）。

    categories は板ツリー表示用（見出し, 板リスト）、simple は
    簡易選択モード → 対象リスト（全取得ログだけ None）。
    """

    categories: tuple
    log_choices: tuple
    simple: dict


def _normalized_name(name: str) -> str:
    import unicodedata
    return "".join(
        unicodedata.normalize("NFKC", name or "").casefold().split())


def build_board_panel(*, log_dir, config_dir=None,
                      registry_boards=(), external_boards=(),
                      favorite_boards=(), active_board=None,
                      open_boards=(), current_board=None,
                      thread_board_url: str = "",
                      log_choices=None) -> BoardPanelData:
    """板ツリー・簡易選択の材料をまとめて作る（Qtなし）。

    以前はダイアログ表示前にGUIスレッドで、板一覧の全板ごとに
    find_board_folder（カテゴリ列挙）＋取得済みログ全走査
    （巨大板では全idxのstat）を回していたため、窓が出るまで
    固まって見えた。ここでは取得済みログを1回だけ走査して
    索引化し、各板は表引きで実フォルダへ寄せる。表に無い板は
    正規の場所を指すだけにする（ログが無い板のフォルダ探しに
    全カテゴリを列挙しない）。お気に入り等の少数だけ、表で
    寄せられなければ従来のフォルダ探しへ落とす。

    log_choices を渡すと取得済みログの走査を省略して再利用する
    （簡易選択の切り替えのたびに全ログを走査し直さないため。
    開き直し・ログ削除時は呼び出し側が渡さず走査し直す）。
    """
    if log_choices is None:
        log_choices = log_board_choices(log_dir, config_dir) \
            if log_dir else []
    else:
        log_choices = list(log_choices)
    by_url: dict[str, list[BoardChoice]] = {}
    by_category_name: dict[tuple[str, str], list[BoardChoice]] = {}
    by_name: dict[str, list[BoardChoice]] = {}
    by_path: dict[str, BoardChoice] = {}
    for choice in log_choices:
        by_path.setdefault(choice.board_path, choice)
        by_category_name.setdefault(
            (choice.category, choice.name), []).append(choice)
        by_name.setdefault(_normalized_name(choice.name),
                           []).append(choice)
        if choice.url:
            by_url.setdefault(
                normalize_board_url(choice.url), []).append(choice)

    registry = list(registry_boards or [])
    external = list(external_boards or [])
    opened = list(open_boards or [])
    registry_by_url = {b.url: b for b in registry
                       if getattr(b, "url", "")}

    def resolve(board):
        # window._resolve_board と同じ候補順（登録板・開いている
        # 板・外部板・現在の板）。登録板はURL表引きで済ませ、
        # 板一覧全件の正規化を板ごとに繰り返さない。カテゴリと
        # 正式名がそろった板は候補によらずそのまま正になる
        # （resolve_board の判定と同じ）ので候補走査を省く
        key = board.url.rstrip("/").rsplit("/", 1)[-1]
        if board.category and board.name not in ("", board.url, key):
            return board
        return resolve_board(board, [
            registry_by_url.get(board.url), *opened, *external,
            current_board])

    # お気に入りのスレ等、同じ板が何百件も来ることがある。
    # 表引き・フォルダ探しを板ごとに繰り返さない
    choice_cache: dict = {}

    def choice(board, *, fallback_scan: bool = False):
        if board is None or not getattr(board, "url", ""):
            # URLの無い壊れたお気に入り等を幻の板として
            # 対象に入れない（対象なし理由を出す）
            return None
        cache_key = (board.url, getattr(board, "category", ""),
                     getattr(board, "name", ""), fallback_scan)
        if cache_key in choice_cache:
            return choice_cache[cache_key]
        result = _choice(board, fallback_scan=fallback_scan)
        choice_cache[cache_key] = result
        return result

    def _choice(board, *, fallback_scan: bool = False):
        if getattr(board, "category", "") == "過去ログ" \
                and board.url.endswith("#past-log"):
            # 過去ログタブは実板のログとして検索対象にする
            board = Board(name="", url=board.url[:-len("#past-log")])
        board = resolve(board)
        if not log_dir:
            return BoardChoice(name=board.name,
                               category=board.category or "",
                               url=board.url)
        folder = board_folder(log_dir, board.category or "",
                              board.name or "", board.url)
        try:
            rel = folder.relative_to(Path(log_dir)).as_posix()
        except ValueError:
            rel = folder.name
        wanted_url = normalize_board_url(board.url)

        def acceptable(candidate: BoardChoice) -> bool:
            # 名前だけで寄せる候補は、idx／setting.idb の板URLが
            # 別板を指していたら掴まない（同名の別板のログを
            # 検索対象にしてしまう）。正規の場所そのものは、
            # ログ保存先（find_board_folder の正規優先）と
            # そろえるためURLが食い違っても対象にする
            return (candidate.board_path == rel
                    or not candidate.url
                    or normalize_board_url(candidate.url) == wanted_url)

        def pick(candidates):
            # 同じ板のフォルダが複数あるときは正規の場所を優先
            # する（カテゴリ移動前の古いフォルダだけを検索して
            # 現在のログを見失わないため）
            for candidate in candidates:
                if candidate.board_path == rel:
                    return candidate
            return candidates[0] if candidates else None

        found = pick(by_url.get(wanted_url, []))
        if found is None and board.category and board.name:
            found = pick([c for c in by_category_name.get(
                (board.category, board.name), []) if acceptable(c)])
        if found is None and board.name:
            same = [c for c in by_name.get(
                _normalized_name(board.name), []) if acceptable(c)]
            if len(same) == 1:
                found = same[0]
        if found is not None:
            return BoardChoice(
                name=board.name or found.name,
                category=board.category or found.category,
                url=board.url, board_path=found.board_path)
        if rel in by_path or not fallback_scan \
                or _folder_has_dat(folder):
            return BoardChoice(
                name=board.name or folder.name,
                category=board.category or "", url=board.url,
                board_path=rel)
        # カテゴリ・正式名が欠けた仮Board（お気に入りのスレ等）は
        # 実フォルダが表に無い形があり得る。正規フォルダが
        # subject.txt だけのときも実ログのある仮名フォルダ等を
        # 見失わないよう、少数だけ従来通り探す
        return choice_for_board(board, log_dir)

    favorite_choices = dedupe_choices(
        [choice(b, fallback_scan=True) for b in favorite_boards or []])
    categories: dict[str, list[BoardChoice]] = {}
    known_keys = {c.key for c in favorite_choices}
    for board in registry + external:
        picked = choice(board)
        if picked is not None:
            known_keys.add(picked.key)
            categories.setdefault(
                board.category or "その他", []).append(picked)
    tree: list[tuple[str, tuple]] = []
    if favorite_choices:
        tree.append(("お気に入り", tuple(favorite_choices)))
    for title, choices in categories.items():
        picked = dedupe_choices(choices)
        if picked:
            tree.append((title, tuple(picked)))
    # 板一覧に無い取得済みログ（外部板・消えた板）も選べる
    rest = tuple(c for c in log_choices if c.key not in known_keys)
    if rest:
        tree.append(("取得済みログ", rest))

    def thread_choice():
        if not thread_board_url:
            return None
        if thread_board_url.startswith("local://"):
            # ログ検索結果タブは board_path を local:// の後ろに
            # 持つ（同名板・カテゴリ違いを取り違えない）。
            # 板名だけの旧形式は、同名が1つだけのときだけ寄せる
            key = thread_board_url[len("local://"):].strip("/")
            found = by_path.get(key)
            if found is not None:
                return found
            same = [c for c in log_choices if c.name == key]
            return same[0] if len(same) == 1 else None
        return choice(Board(name="", url=thread_board_url),
                      fallback_scan=True)

    simple = {
        MODE_ACTIVE: simple_selection(
            MODE_ACTIVE,
            active=choice(active_board, fallback_scan=True)),
        MODE_OPEN: simple_selection(
            MODE_OPEN,
            open_boards=[choice(b, fallback_scan=True)
                         for b in opened]),
        MODE_FAVORITES: simple_selection(
            MODE_FAVORITES, favorite_boards=favorite_choices),
        MODE_ALL: None,
        MODE_THREAD_BOARD: simple_selection(
            MODE_THREAD_BOARD, thread_board=thread_choice()),
    }
    return BoardPanelData(categories=tuple(tree),
                          log_choices=tuple(log_choices),
                          simple=simple)
