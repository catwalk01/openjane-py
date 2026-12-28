"""既存 Jane フォルダからのインポート。

Jane / Jane Style / JaneXeno のフォルダを選ぶと、取り込める
ものを先に数えて計画を出し、確認後に現在のプロファイルの
config/ と Logs/（ポータブル範囲内）へコピー・マージする。

方針:
- 元フォルダは一切変更しない。
- 設定ファイル・スキンは上書き前に config/import-backups/
  へ退避する。dat ログは既存ファイルを上書きせずスキップ
  する（今のログを古いコピーで巻き戻さない）。
- お気に入り（favorites.dat の XML）と NG（NG*.txt）は
  既存分へマージし、重複は増やさない。
- BEIDList.txt は認証ポリシーに合わせ、config へコピー
  せずインポート元として読み、セッション用アカウントと
  して返すだけにする。account.cfg 等の認証情報は取り込まない。
- Jane2ch.ini 本体の設定値・session.dat・既読位置は形式が
  異なるため取り込まない（計画の注意書きで知らせる）。
"""

from __future__ import annotations

import html
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from .favorites import Favorite, Favorites
from .ng import NGFilter
from .textdoc import decode_dat_text as _decode_text

# そのまま config/ へコピーする Jane 互換ファイル。
# 左が正規名、右が元フォルダでの別名候補（大文字小文字違い含む）
CONFIG_FILE_ALIASES = {
    "jane2ch.brd": ("jane2ch.brd",),
    "keyconf.ini": ("keyconf.ini",),
    "mouse.dat": ("mouse.dat",),
    "MenuConfig.ini": ("MenuConfig.ini",),
    "ReplaceStr.txt": ("ReplaceStr.txt",),
    "AAList.txt": ("AAList.txt", "AAlist.txt"),
    "URLExec.dat": ("URLExec.dat",),
    "ImageViewURLReplace.dat": ("ImageViewURLReplace.dat",),
    "command.dat": ("command.dat", "Command.dat"),
    "brdcustomize.ini": ("brdcustomize.ini",),
    "SearchEngineList.ini": ("SearchEngineList.ini",),
    "WriteWait.ini": ("WriteWait.ini",),
    "DeniedSPI.txt": ("DeniedSPI.txt",),
    "mtoolbar.txt": ("mtoolbar.txt",),
    "name.dat": ("name.dat",),
    "mail.dat": ("mail.dat",),
    "SearchHistory.txt": ("SearchHistory.txt",),
    "kakikomi.txt": ("kakikomi.txt",),
    "RecentlyClosed.dat": ("RecentlyClosed.dat",),
    "RecentlyRead.dat": ("RecentlyRead.dat",),
    "RecentlyWrote.dat": ("RecentlyWrote.dat",),
}

NG_FILE_NAMES = ("NGnames.txt", "NGaddrs.txt", "NGwords.txt",
                 "NGid.txt", "NGEx.txt", "NGThread.txt", "NGurls.txt", "NGbe.txt")

# ログとしてコピーしないもの（キャッシュ・索引・設定の残骸）
_LOG_SKIP_DIRS = {"vwcache", "susie", "sound", "skin", "profiles"}
_LOG_SKIP_FILES = {"search.db", "crash.log", "bbsmenu.dat",
                   "bbsmenu.idx", "boarddb.db",
                   "openjaneboard.db"}
_LOG_SUFFIXES = {".dat", ".idx", ".idb", ".txt"}

CATEGORY_LABELS = {
    "logs": "datログ",
    "favorites": "お気に入り",
    "ng": "NG",
    "config": "設定ファイル",
    "skin": "スキン",
    "be": "BEアカウント",
}


@dataclass
class ImportItem:
    category: str
    label: str
    count: int = 0          # ファイル数または件数
    size: int = 0           # バイト数（分かるもの）
    conflicts: int = 0      # 既存と重なる数
    detail: str = ""
    # 実行用（表示には出さない）
    copies: list = field(default_factory=list)  # (src, dest, overwrite)


@dataclass
class ImportPlan:
    source: Path
    config_dir: Path
    log_dir: Path
    cancelled: bool = False
    items: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    favorites: list = field(default_factory=list)
    be_accounts: list = field(default_factory=list)
    ng_sources: list = field(default_factory=list)

    @property
    def total_count(self) -> int:
        return sum(item.count for item in self.items)

    def summary_lines(self, categories=None) -> list[str]:
        lines = []
        for item in self.items:
            if categories is not None \
                    and item.category not in categories:
                continue
            text = f"{item.label}: {item.count}件"
            if item.size:
                text += f"（{_format_size(item.size)}）"
            if item.conflicts:
                text += f"、既存と重なる分 {item.conflicts}件"
            if item.detail:
                text += f" — {item.detail}"
            lines.append(text)
        lines.extend(f"注意: {w}" for w in self.warnings)
        return lines


@dataclass
class ImportResult:
    imported: dict = field(default_factory=dict)
    skipped: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)
    be_accounts: list = field(default_factory=list)
    backup_dir: str = ""
    cancelled: bool = False

    def summary(self) -> str:
        parts = []
        for category, count in self.imported.items():
            if count:
                parts.append(
                    f"{CATEGORY_LABELS.get(category, category)}"
                    f" {count}件")
        text = "、".join(parts) if parts else "取り込んだものはありません"
        skipped = sum(self.skipped.values())
        if skipped:
            text += f"（既存のためスキップ {skipped}件）"
        if self.cancelled:
            text += "（途中でキャンセル）"
        if self.backup_dir:
            text += f"\n上書き前の退避先: {self.backup_dir}"
        if self.errors:
            text += "\n失敗:\n" + "\n".join(self.errors[:10])
            if len(self.errors) > 10:
                text += f"\n…ほか{len(self.errors) - 10}件"
        return text


def _format_size(size: int) -> str:
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f}GB"
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.1f}MB"
    if size >= 1024:
        return f"{size / 1024:.1f}KB"
    return f"{size}B"


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


def _overlap(a: Path, b: Path) -> bool:
    try:
        ra, rb = a.resolve(), b.resolve()
    except OSError:
        return False
    return ra == rb or ra.is_relative_to(rb) or rb.is_relative_to(ra)


def _same_path(a, b) -> bool:
    return os.path.normcase(os.path.abspath(a)) == \
        os.path.normcase(os.path.abspath(b))


def _walk_files(root: Path, skip_dirs=()):
    """rglob の全件リスト化を避けて1件ずつ返す。

    数GB・数万ファイルでも、計画作成のメモリはコピー一覧分
    だけに抑える。シンボリックリンクのフォルダは辿らない。
    """
    skip = {name.casefold() for name in skip_dirs}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            name for name in dirnames
            if name.casefold() not in skip
            and not os.path.islink(os.path.join(dirpath, name)))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if not path.is_symlink():
                yield path


class _ScanCancelled(Exception):
    pass


class _CopyCancelled(Exception):
    pass


def _child_case_insensitive(folder: Path, name: str) -> Path | None:
    """folder 直下から大文字小文字を区別せず name を探す。"""
    direct = folder / name
    if direct.exists():
        return direct
    try:
        entries = list(folder.iterdir())
    except OSError:
        return None
    lowered = name.casefold()
    for entry in entries:
        if entry.name.casefold() == lowered:
            return entry
    return None


def _find_file(roots, aliases) -> Path | None:
    for root in roots:
        for alias in aliases:
            found = _child_case_insensitive(root, alias)
            if found is not None and found.is_file():
                return found
    return None


def _candidate_roots(source: Path) -> list[Path]:
    """設定ファイルがありそうな場所（Jane ルートとその下）。"""
    roots = [source]
    for name in ("Log", "Logs", "Option", "config"):
        child = _child_case_insensitive(source, name)
        if child is not None and child.is_dir() \
                and not any(_same(child, r) for r in roots):
            roots.append(child)
    return roots


def _log_root(source: Path) -> Path | None:
    """dat ログのルート（2ch/ を含むフォルダ）を探す。"""
    for name in ("Logs", "Log"):
        child = _child_case_insensitive(source, name)
        if child is not None and child.is_dir():
            return child
    if _child_case_insensitive(source, "2ch") is not None:
        return source
    return None


_ATTR_RE = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
_ITEM_RE = re.compile(r"<(folder|item)\b([^>]*)>", re.IGNORECASE)


def parse_jane_favorites(path: str | Path) -> list[Favorite]:
    """favorites.dat（XML形式）をお気に入り一覧へ変換する。

    フォルダは名前の頭に「フォルダ名/」を付けて残す
    （スタートアップ配下の起動時オープンもそのまま効く）。
    読めない行は飛ばし、例外は出さない。
    """
    try:
        text = _decode_text(Path(path).read_bytes())
    except OSError:
        return []
    favorites: list[Favorite] = []
    folder_stack: list[str] = []
    # folder の開閉を追うため、閉じタグも含めて走査する
    token_re = re.compile(
        r"<(/?)(folder|item)\b([^>]*?)(/?)>", re.IGNORECASE)
    for match in token_re.finditer(text):
        closing, tag, attrs_text, self_closing = match.groups()
        tag = tag.lower()
        if closing:
            if tag == "folder" and folder_stack:
                folder_stack.pop()
            continue
        attrs = {k.casefold(): html.unescape(v)
                 for k, v in _ATTR_RE.findall(attrs_text)}
        if tag == "folder":
            if not self_closing:
                folder_stack.append(attrs.get("name", "").strip())
            continue
        name = attrs.get("name", "").strip()
        dat_name = attrs.get("datname", "").strip()
        if dat_name.lower().endswith(".dat"):
            dat_name = dat_name[:-4]
        board_url = _favorite_board_url(attrs)
        if not board_url:
            continue
        prefix = "/".join(f for f in folder_stack if f)
        display = f"{prefix}/{name}" if prefix and name else name
        if not display:
            display = board_url
        kind = "thread" if dat_name else "board"
        favorites.append(Favorite(kind, display, board_url, dat_name))
    return favorites


def _favorite_board_url(attrs: dict) -> str:
    uri = attrs.get("uri", "").strip()
    if uri:
        parsed = urlparse(uri)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            # スレURLなら板URLへ寄せる（datName は別属性が正）
            path = parsed.path
            marker = "/test/read.cgi/"
            if marker in path:
                board = path.split(marker, 1)[1].split("/", 1)[0]
                if board:
                    return (f"{parsed.scheme}://{parsed.netloc}"
                            f"/{board}/")
            return uri if uri.endswith("/") else uri + "/"
    host = attrs.get("host", "").strip().strip("/")
    host = re.sub(r"^https?://", "", host)
    bbs = attrs.get("bbs", "").strip().strip("/")
    if host and bbs:
        return f"https://{host}/{bbs}/"
    return ""


def scan_jane_folder(source, config_dir, log_dir,
                     progress=None) -> ImportPlan:
    """取り込めるものを数えて計画を返す（何も変更しない）。

    progress(件数, バイト数) が False を返したら中断し、
    cancelled な計画を返す。数GBでもGUIスレッドで呼ばず、
    ワーカーから使う前提（呼び出し側が進捗・キャンセルを出す）。
    """
    source = Path(source)
    config_dir = Path(config_dir)
    log_dir = Path(log_dir)
    plan = ImportPlan(source=source, config_dir=config_dir,
                      log_dir=log_dir)
    if not source.is_dir():
        plan.warnings.append("選んだフォルダが見つかりません")
        return plan
    if _same(source, config_dir) or _same(source, log_dir):
        plan.warnings.append(
            "現在の設定／ログフォルダ自体は取り込み元にできません")
        return plan
    roots = _candidate_roots(source)
    try:
        _scan_logs(plan, source, progress)
        _scan_favorites(plan, roots)
        _scan_ng(plan, roots, progress)
        _scan_config_files(plan, roots, progress)
        _scan_skin(plan, source, roots, progress)
        _scan_be(plan, roots)
    except _ScanCancelled:
        plan.cancelled = True
        plan.items = []
        plan.favorites = []
        plan.be_accounts = []
        plan.ng_sources = []
        plan.warnings.append("確認をキャンセルしました")
        return plan

    # 取り込まないものの明示（黙って落とさない）
    for name, note in (
            ("Jane2ch.ini",
             "Jane2ch.ini の設定値は形式が異なるため取り込みません"),
            ("account.cfg",
             "account.cfg（認証情報）は取り込みません"),
            ("session.dat",
             "session.dat（開いていたタブ）は取り込みません")):
        if _find_file(roots, (name,)) is not None:
            plan.warnings.append(note)
    # BoardDB.db は板フォルダごとにあるので専用検出で見る
    from .pastdb import find_jane_board_db
    if find_jane_board_db(source) is not None:
        plan.warnings.append(
            "BoardDB.db（Jane側データベース）は形式に互換性が"
            "無いため取り込みません。過去ログ一覧は"
            "OpenJaneBoard.db へ作り直します")
    if not plan.items:
        plan.warnings.append(
            "取り込めるものが見つかりませんでした"
            "（Jane のフォルダか確認してください）")
    return plan


def _scan_logs(plan: ImportPlan, source: Path, progress=None) -> None:
    root = _log_root(source)
    if root is None:
        return
    copies = []
    size = 0
    conflicts = 0
    dat_count = 0
    overlap = _overlap(root, plan.log_dir)
    for path in _walk_files(root, _LOG_SKIP_DIRS):
        rel = path.relative_to(root)
        if path.name.casefold() in _LOG_SKIP_FILES:
            continue
        if path.suffix.casefold() not in _LOG_SUFFIXES:
            continue
        if len(rel.parts) == 1 and (
                path.name in CONFIG_FILE_ALIASES
                or path.name in NG_FILE_NAMES
                or path.name.casefold() in (
                    "favorites.dat", "session.dat")):
            continue
        dest = plan.log_dir / rel
        if overlap and _same_path(path, dest):
            continue
        try:
            file_size = path.stat().st_size
        except OSError:
            file_size = 0
        copies.append((str(path), str(dest), False, file_size))
        size += file_size
        if dest.exists():
            conflicts += 1
        if path.suffix.casefold() == ".dat":
            dat_count += 1
        if progress is not None and len(copies) % 256 == 0:
            if progress(len(copies), size) is False:
                raise _ScanCancelled
    if copies:
        plan.items.append(ImportItem(
            category="logs", label="datログ",
            count=len(copies), size=size, conflicts=conflicts,
            detail=f"dat {dat_count}件。既存のログは上書きしません",
            copies=copies))


def _scan_favorites(plan: ImportPlan, roots) -> None:
    path = _find_file(roots, ("favorites.dat",))
    favorites = parse_jane_favorites(path) if path else []
    if not favorites:
        # OpenJane-Py の config フォルダを選んだ場合
        json_path = _find_file(roots, ("favorites.json",))
        if json_path is not None:
            favorites = Favorites.load(json_path).items
    if not favorites:
        return
    existing = Favorites.load(
        plan.config_dir / "favorites.json").items
    conflicts = sum(1 for fav in favorites if fav in existing)
    plan.favorites = favorites
    plan.items.append(ImportItem(
        category="favorites", label="お気に入り",
        count=len(favorites), conflicts=conflicts,
        detail="既存のお気に入りへ追加します（重複は増えません）"))


def _scan_ng(plan: ImportPlan, roots, progress=None) -> None:
    sources = []
    total = 0
    for name in NG_FILE_NAMES:
        path = _find_file(roots, (name,))
        if path is None:
            continue
        sources.append(path)
        try:
            with path.open("rb") as fh:
                for line in fh:
                    if line.strip():
                        total += 1
                    if progress is not None and total % 10000 == 0 \
                            and line.strip():
                        if progress(total, 0) is False:
                            raise _ScanCancelled
        except OSError:
            pass
    json_path = _find_file(roots, ("ng.json",))
    if json_path is not None:
        count = len(NGFilter.load(json_path).rules)
        if count:
            sources.append(json_path)
            total += count
    if not sources:
        return
    plan.ng_sources = sources
    copies = []
    conflicts = 0
    for path in sources:
        if path.name.casefold() == "ng.json":
            continue  # マージだけする（上書きしない）
        dest = plan.config_dir / path.name
        if _same(path, dest):
            continue
        try:
            file_size = path.stat().st_size
        except OSError:
            file_size = 0
        copies.append((str(path), str(dest), True, file_size))
        if dest.exists():
            conflicts += 1
    plan.items.append(ImportItem(
        category="ng", label="NG",
        count=total, conflicts=conflicts,
        detail="既存のNGへ追加します（重複は増えません）",
        copies=copies))


def _scan_config_files(plan: ImportPlan, roots, progress=None) -> None:
    base = sum(len(item.copies) for item in plan.items)
    copies = []
    names = []
    conflicts = 0
    size = 0
    for canonical, aliases in CONFIG_FILE_ALIASES.items():
        path = _find_file(roots, aliases)
        if path is None:
            continue
        dest = plan.config_dir / canonical
        if _same(path, dest):
            continue
        try:
            file_size = path.stat().st_size
        except OSError:
            file_size = 0
        copies.append((str(path), str(dest), True, file_size))
        names.append(canonical)
        if dest.exists():
            conflicts += 1
        size += file_size
    # Susie / Sound フォルダも設定寄りとして一緒に運ぶ
    for folder_name in ("Susie", "Sound"):
        folder = None
        for root in roots:
            found = _child_case_insensitive(root, folder_name)
            if found is not None and found.is_dir():
                folder = found
                break
        if folder is None:
            continue
        overlap = _overlap(folder, plan.config_dir)
        for path in _walk_files(folder):
            dest = (plan.config_dir / folder_name
                    / path.relative_to(folder))
            if overlap and _same_path(path, dest):
                continue
            try:
                file_size = path.stat().st_size
            except OSError:
                file_size = 0
            copies.append((str(path), str(dest), True, file_size))
            size += file_size
            if dest.exists():
                conflicts += 1
            if progress is not None and len(copies) % 256 == 0:
                if progress(base + len(copies), size) is False:
                    raise _ScanCancelled
    if copies:
        detail = "、".join(names[:6])
        if len(names) > 6:
            detail += f" ほか{len(names) - 6}件"
        plan.items.append(ImportItem(
            category="config", label="設定ファイル",
            count=len(copies), size=size, conflicts=conflicts,
            detail=detail, copies=copies))


def _scan_skin(plan: ImportPlan, source: Path, roots, progress=None) -> None:
    skin_root = None
    for root in [source, *roots]:
        found = _child_case_insensitive(root, "skin")
        if found is not None and found.is_dir():
            skin_root = found
            break
    if skin_root is None:
        return
    # skin/ 直下に Res.html があればそのフォルダ自体が1スキン、
    # 無ければ子フォルダごとに1スキンとして数える
    skins: list[tuple[str, Path]] = []
    if _child_case_insensitive(skin_root, "Res.html") is not None:
        skins.append((source.name or "imported", skin_root))
    else:
        for child in sorted(skin_root.iterdir()):
            if child.is_dir() and _child_case_insensitive(
                    child, "Res.html") is not None:
                skins.append((child.name, child))
    base = sum(len(item.copies) for item in plan.items)
    copies = []
    conflicts = 0
    size = 0
    for name, folder in skins:
        overlap = _overlap(folder, plan.config_dir)
        for path in _walk_files(folder):
            dest = (plan.config_dir / "skin" / name
                    / path.relative_to(folder))
            if overlap and _same_path(path, dest):
                continue
            try:
                file_size = path.stat().st_size
            except OSError:
                file_size = 0
            copies.append((str(path), str(dest), True, file_size))
            if dest.exists():
                conflicts += 1
            size += file_size
            if progress is not None and len(copies) % 256 == 0:
                if progress(base + len(copies), size) is False:
                    raise _ScanCancelled
    if copies:
        plan.items.append(ImportItem(
            category="skin", label="スキン",
            count=len(skins), size=size, conflicts=conflicts,
            detail="、".join(name for name, _ in skins[:5])
            + "（config/skin/ へコピー。使うには設定でスキン名を指定）",
            copies=copies))


def _scan_be(plan: ImportPlan, roots) -> None:
    path = _find_file(
        roots, ("BEIDList.txt", "BEIDlist.txt", "beidlist.txt"))
    if path is None:
        return
    from .be import load_be_list
    try:
        accounts = load_be_list(path)
    except OSError:
        accounts = []
    if not accounts:
        plan.warnings.append(
            "BEIDList.txt はありましたが読み込める"
            "アカウントがありませんでした")
        return
    plan.be_accounts = [{"mail": a.mail, "password": a.password}
                        for a in accounts]
    plan.items.append(ImportItem(
        category="be", label="BEアカウント",
        count=len(accounts),
        detail="ファイルはコピーせず、選択中の保存方法"
               "（既定はセッション中のみ）で扱います"))


def execute_import(plan: ImportPlan, categories=None,
                   progress=None) -> ImportResult:
    """計画を実行する。

    progress(完了バイト数, 全バイト数) が False を返したら
    途中で止める（取り込み済み分は残り、コピー途中の
    ファイルは残さない）。大きなファイルの途中でも止まれる
    ようチャンク単位で確認し、進捗通知は間引く。
    GUIスレッドで呼ばずワーカーから使う前提。
    """
    result = ImportResult()
    selected = [item for item in plan.items
                if categories is None
                or item.category in categories]
    total_bytes = 0
    for item in selected:
        for copy in item.copies:
            total_bytes += copy[3] if len(copy) > 3 else 0
    done_bytes = 0
    last_report = 0.0
    last_report_bytes = 0
    backup_root: Path | None = None

    def report(force=False) -> bool:
        nonlocal last_report, last_report_bytes
        if progress is None:
            return True
        now = time.monotonic()
        # 通知は間引くが、キャンセル確認が遅れないよう
        # 一定量進んだら必ず呼ぶ
        if not force and now - last_report < 0.1 \
                and done_bytes - last_report_bytes < 256 * 1024:
            return True
        last_report = now
        last_report_bytes = done_bytes
        return progress(done_bytes, total_bytes) is not False

    def backup(dest: Path) -> None:
        nonlocal backup_root
        if not dest.exists() or not dest.is_file():
            return
        if backup_root is None:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup_root = (plan.config_dir / "import-backups"
                           / stamp)
            result.backup_dir = str(backup_root)
        try:
            rel = dest.relative_to(plan.config_dir)
        except ValueError:
            rel = Path(dest.name)
        target = backup_root / rel
        if not target.exists():
            _copy_atomic(dest, target,
                         lambda _n: report())

    if not report(force=True):
        result.cancelled = True
        return result
    try:
        for item in selected:
            if not report(force=True):
                raise _CopyCancelled
            if item.category == "favorites":
                _import_favorites(plan, result, backup)
                continue
            if item.category == "ng":
                _import_ng(plan, result, backup)
            if item.category == "be":
                result.be_accounts = list(plan.be_accounts)
                result.imported["be"] = len(plan.be_accounts)
                continue
            copied_files = 0
            for copy in item.copies:
                src = Path(copy[0])
                dest = Path(copy[1])
                overwrite = copy[2]
                file_size = copy[3] if len(copy) > 3 else 0
                if not report():
                    raise _CopyCancelled
                if dest.exists() and not overwrite:
                    result.skipped[item.category] = \
                        result.skipped.get(item.category, 0) + 1
                    done_bytes += file_size
                    continue
                try:
                    if overwrite:
                        backup(dest)

                    def _chunk(n, _size=file_size):
                        nonlocal done_bytes
                        done_bytes += n
                        return report()

                    _copy_atomic(src, dest, _chunk)
                    # stat 時のサイズと実コピー量の差を寄せる
                    copied_files += 1
                    if item.category not in ("ng", "skin"):
                        result.imported[item.category] = \
                            result.imported.get(item.category, 0) + 1
                except _CopyCancelled:
                    raise
                except OSError as e:
                    if len(result.errors) < 100:
                        result.errors.append(
                            f"{src.name} を取り込めませんでした: {e}")
                    done_bytes += file_size
            if item.category == "skin" and copied_files:
                result.imported["skin"] = item.count
    except _CopyCancelled:
        result.cancelled = True
        return result
    done_bytes = max(done_bytes, total_bytes)
    report(force=True)
    return result


def _copy_atomic(src: Path, dest: Path, on_chunk=None) -> None:
    """1MBずつコピーする。on_chunk(バイト数) が False なら
    一時ファイルを消して _CopyCancelled。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".import-tmp")
    try:
        with src.open("rb") as fin, tmp.open("wb") as fout:
            while True:
                chunk = fin.read(1024 * 1024)
                if not chunk:
                    break
                fout.write(chunk)
                if on_chunk is not None \
                        and on_chunk(len(chunk)) is False:
                    raise _CopyCancelled
        shutil.copystat(src, tmp)
        os.replace(tmp, dest)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _import_favorites(plan, result, backup) -> None:
    path = plan.config_dir / "favorites.json"
    try:
        backup(path)
        favorites = Favorites.load(path)
        added = 0
        for fav in plan.favorites:
            if fav not in favorites.items:
                favorites.items.append(fav)
                added += 1
        if added:
            path.parent.mkdir(parents=True, exist_ok=True)
            favorites.save(path)
        result.imported["favorites"] = added
        result.skipped["favorites"] = \
            len(plan.favorites) - added
    except OSError as e:
        result.errors.append(
            f"お気に入りを取り込めませんでした: {e}")


def _import_ng(plan, result, backup) -> None:
    path = plan.config_dir / "ng.json"
    try:
        backup(path)
        ng_filter = NGFilter.load(path)
        added = 0
        for source in plan.ng_sources:
            if source.name.casefold() == "ng.json":
                for rule in NGFilter.load(source).rules:
                    if ng_filter.add(rule.kind, rule.pattern):
                        added += 1
            else:
                added += _import_ng_file(ng_filter, source)
        if added:
            path.parent.mkdir(parents=True, exist_ok=True)
            ng_filter.save(path)
        result.imported["ng"] = added
    except OSError as e:
        result.errors.append(f"NGを取り込めませんでした: {e}")


def _import_ng_file(ng_filter: NGFilter, path: Path) -> int:
    kind_by_name = {name.casefold(): kind for kind, name
                    in NGFilter._JANE_FILES.items()}
    kind = kind_by_name.get(path.name.casefold())
    if kind is None:
        return 0
    added = 0
    with path.open("rb") as fh:
        for raw in fh:
            line = _decode_text(raw).strip()
            if line and ng_filter.add(kind, line):
                added += 1
    return added
