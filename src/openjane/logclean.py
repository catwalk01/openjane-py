"""datログ一括削除（まっさら化）の純粋ロジック。

新規インストールでは dat ログ・外部板登録・お気に入りは
何も入っていない（sample / packaging / CI artifact にも
同梱していない）。既存の Log フォルダや旧既定
（%APPDATA%\\OpenJane-Py\\Log）からの移行で残ったログを、
ユーザーが確認したときだけ安全に消せるようにする。

安全策:
- 対象は log_dir 配下の既知のログ／キャッシュファイルだけ。
  config 側の設定・お気に入り等には触らない（呼び出し側で
  選択した分だけ別途消す）。
- Log 直下の旧設定ファイル（mouse.dat 等）はスレログでは
  ないので消さない。
- シンボリックリンク先は辿らない（リンク自体だけ外す）。
- 自動では何も消さない。削除は確認ダイアログを通った
  ときだけ呼び出し側が実行する。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from .paths import is_legacy_config_file

# 板フォルダ内のログ／キャッシュとして消してよいファイル名・拡張子
_BOARD_FILES = {"subject.txt", "subject.idb", "head.txt", "head.idb",
                "setting.txt", "setting.idb",
                "bbsmenu.dat", "bbsmenu.idx"}
_LOG_SUFFIXES = {".dat", ".idx"}


@dataclass
class LogCleanScan:
    """一括削除の対象集計（確認ダイアログ表示用）。"""

    dat_count: int = 0            # スレdat（bbsmenu.dat除く）
    board_count: int = 0          # dat/subjectのある板フォルダ数
    external_board_count: int = 0  # うち外部板フォルダ数
    log_files: int = 0            # ログ対象ファイル総数
    log_bytes: int = 0
    cache_files: int = 0          # VwCache配下
    cache_bytes: int = 0
    log_paths: list[Path] = field(default_factory=list)
    cache_paths: list[Path] = field(default_factory=list)

    @property
    def total_files(self) -> int:
        return self.log_files + self.cache_files

    @property
    def total_bytes(self) -> int:
        return self.log_bytes + self.cache_bytes


@dataclass
class LogCleanResult:
    deleted_files: int = 0
    deleted_bytes: int = 0
    errors: list[str] = field(default_factory=list)


def format_bytes(size: int) -> str:
    """容量表示（B/KB/MB/GB）。"""
    value = float(max(0, int(size)))
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"  # pragma: no cover


def is_external_board_url(url: str) -> bool:
    """5ch/2ch系でない板URLか（外部掲示板判定）。

    空・local:// は外部板として数えない（ログ検索結果等）。
    """
    url = str(url or "").strip()
    if not url or url.startswith("local://"):
        return False
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    return not (host == "5ch.io" or host.endswith(".5ch.io")
                or host == "2ch.net" or host.endswith(".2ch.net")
                or host == "bbspink.com"
                or host.endswith(".bbspink.com"))


def is_safe_log_dir(log_dir: str | Path) -> bool:
    """一括削除してよいログフォルダか。

    ルートやホームフォルダ自体を指定されていたら、配下の
    dat を根こそぎ消す事故になるので止める。
    """
    try:
        root = Path(log_dir).resolve()
    except OSError:
        return False
    if root.parent == root:
        return False
    try:
        if root == Path.home().resolve():
            return False
    except (OSError, RuntimeError):
        pass
    return True


def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _iter_files(root: Path):
    """root配下のファイルを、リンク先を辿らずに列挙する。"""
    if not root.is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root,
                                                followlinks=False):
        # リンクされたフォルダの中身は対象にしない
        dirnames[:] = [d for d in dirnames
                       if not (Path(dirpath) / d).is_symlink()]
        for name in filenames:
            yield Path(dirpath) / name


def _is_log_file(path: Path, log_dir: Path) -> bool:
    if is_legacy_config_file(path, log_dir):
        return False  # Log直下の旧設定dat等は設定であってログでない
    rel = path.relative_to(log_dir)
    if rel.parts and rel.parts[0] == "VwCache":
        return False  # キャッシュ側で数える
    if path.name in _BOARD_FILES:
        return True
    return path.suffix.lower() in _LOG_SUFFIXES


def _board_url_from_idx(folder: Path) -> str:
    """板フォルダの idx から板URLを拾う（外部板判定用）。"""
    for idx in sorted(folder.glob("*.idx")):
        if idx.name in ("subject.idb", "head.idb", "setting.idb"):
            continue
        try:
            lines = idx.read_bytes().decode(
                "cp932", errors="replace").splitlines()
        except OSError:
            continue
        if len(lines) > 5 and lines[5].strip():
            return lines[5].strip()
    return ""


def scan_log_dir(log_dir: str | Path) -> LogCleanScan:
    """log_dir 配下の削除対象を集計する（何も消さない）。"""
    root = Path(log_dir)
    scan = LogCleanScan()
    if not root.is_dir():
        return scan
    board_folders: set[Path] = set()
    external_folders: set[Path] = set()
    idx_url_cache: dict[Path, str] = {}
    for path in _iter_files(root):
        if not _within(path, root):
            continue
        rel = path.relative_to(root)
        try:
            size = path.lstat().st_size
        except OSError:
            size = 0
        if rel.parts and rel.parts[0] == "VwCache":
            scan.cache_paths.append(path)
            scan.cache_files += 1
            scan.cache_bytes += size
            continue
        if not _is_log_file(path, root):
            continue
        scan.log_paths.append(path)
        scan.log_files += 1
        scan.log_bytes += size
        if path.suffix.lower() == ".dat" \
                and path.name != "bbsmenu.dat":
            scan.dat_count += 1
        if path.name in ("subject.txt",) \
                or (path.suffix.lower() == ".dat"
                    and path.name != "bbsmenu.dat"):
            board_folders.add(path.parent)
            # 外部板: カテゴリフォルダが「外部板」か、
            # idx の板URLが5ch系でないもの
            if path.parent not in idx_url_cache:
                idx_url_cache[path.parent] = \
                    _board_url_from_idx(path.parent)
            if "外部板" in rel.parts[:-1] or is_external_board_url(
                    idx_url_cache[path.parent]):
                external_folders.add(path.parent)
    scan.board_count = len(board_folders)
    scan.external_board_count = len(external_folders)
    scan.log_paths.sort()
    scan.cache_paths.sort()
    return scan


def delete_scanned(scan: LogCleanScan, log_dir: str | Path,
                   include_cache: bool = True) -> LogCleanResult:
    """集計済みの対象を消す。空になった板フォルダも畳む。

    log_dir 自体と、その直下の旧設定ファイル・crash.log・
    search.db（開いたままの索引。呼び出し側で中身を空にする）
    は消さない。失敗した分は errors に残し、残りは続ける。
    """
    root = Path(log_dir)
    result = LogCleanResult()
    paths = list(scan.log_paths)
    if include_cache:
        paths += scan.cache_paths
    for path in paths:
        # 集計後に差し替えられたリンク先等を消さないよう再確認
        if not _within(path, root) \
                or is_legacy_config_file(path, root):
            continue
        try:
            size = path.lstat().st_size
        except OSError:
            size = 0
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            result.errors.append(f"{path.name}: {e}")
            continue
        result.deleted_files += 1
        result.deleted_bytes += size
    # 空フォルダを深い順に畳む（log_dir 自体は残す）。
    # 中身が残っているフォルダは rmdir が失敗するだけ
    if root.is_dir():
        dirs = []
        for dirpath, dirnames, _filenames in os.walk(
                root, followlinks=False):
            dirnames[:] = [d for d in dirnames
                           if not (Path(dirpath) / d).is_symlink()]
            dirs.extend(Path(dirpath) / d for d in dirnames)
        for folder in sorted(dirs, key=lambda p: len(p.parts),
                             reverse=True):
            try:
                folder.rmdir()
            except OSError:
                pass
    return result


def strip_external_boards(boards, custom_categories):
    """板リストから外部板（5ch系でない板）を除く。

    jane2ch.brd のカスタムカテゴリに残った外部板
    （kenmo.org 等）も対象。5ch系の板だけのカスタム
    カテゴリは残し、空になったカスタムカテゴリは落とす。
    戻り値は (残す板, 残すカスタムカテゴリ, 除いた件数)。
    """
    kept = [b for b in boards if not is_external_board_url(b.url)]
    removed = len(boards) - len(kept)
    kept_cats = {b.category for b in kept}
    custom = {c for c in (custom_categories or set())
              if c in kept_cats}
    return kept, custom, removed
