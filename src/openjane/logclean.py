"""datログ一括削除（まっさら化）の純粋ロジック。

新規インストールでは dat ログ・外部板登録・お気に入りは
何も入っていない（sample / packaging / CI artifact にも
同梱していない）。既存の Log フォルダに残ったログを、
ユーザーが確認したときだけ安全に消せるようにする。
既定では exe直下の config/ と Logs/ だけを読む（%APPDATA%・
ホーム・作業フォルダからは自動移行・自動探索しない）。

安全策:
- 対象は log_dir 配下の既知のログ／キャッシュファイルだけ。
  config 側の設定・お気に入り等には触らない（呼び出し側で
  選択した分だけ別途消す）。config フォルダが log_dir の
  配下にある場合（--config-dir Logs/config、log_dir=exe直下等）
  も、その配下は丸ごと対象外にする。
- Log 直下の旧設定ファイル（mouse.dat 等）と、旧配置の
  Susie/Sound/skin フォルダはスレログではないので消さない。
- シンボリックリンク／ジャンクションの先は辿らない。
  外向きリンクはリンク自体も残す（中身もリンクも消さない）。
- 自動では何も消さない。削除は確認ダイアログを通った
  ときだけ呼び出し側が実行する。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from .paths import CONFIG_DIRS, is_legacy_config_file

# 板フォルダ内のログ／キャッシュとして消してよいファイル名・拡張子
_BOARD_FILES = {"subject.txt", "subject.idb", "head.txt", "head.idb",
                "setting.txt", "setting.idb",
                "bbsmenu.dat", "bbsmenu.idx"}
_LOG_SUFFIXES = {".dat", ".idx"}


def _is_jane_board_db(path: Path) -> bool:
    # 既存JaneのDB（サイドカー含む）は、画像キャッシュの
    # 指し先がJaneのLogs等でも絶対に消さない
    return path.name.casefold().startswith("boarddb.db")
# Log 直下に残った旧配置の設定系フォルダ（中身はログではない）
# profiles/ は他プロファイルの設定・分離ログ置き場。
# log_dir が exe直下でも一括削除で巻き込まない
_LEGACY_DIRS = {name.casefold() for name in CONFIG_DIRS} \
    | {"skin", "profiles"}


@dataclass
class LogCleanScan:
    """一括削除の対象集計（確認ダイアログ表示用）。"""

    dat_count: int = 0            # スレdat（bbsmenu.dat除く）
    board_count: int = 0          # dat/subjectのある板フォルダ数
    external_board_count: int = 0  # うち外部板フォルダ数
    log_files: int = 0            # ログ対象ファイル総数
    log_bytes: int = 0
    cache_files: int = 0          # 画像キャッシュ配下
    cache_bytes: int = 0
    log_paths: list[Path] = field(default_factory=list)
    cache_paths: list[Path] = field(default_factory=list)
    # 実際に数えたキャッシュフォルダ（カスタム指定含む）。
    # 危険な場所を指していて数えなかった場合は None
    cache_dir: Path | None = None
    cache_skipped_reason: str = ""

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
    missing_files: int = 0   # 集計後に既に消えていた分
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


def _resolved(path: str | Path) -> Path | None:
    try:
        return Path(path).resolve()
    except OSError:
        return None


def _is_within(path: Path, root: Path) -> bool:
    """path が root 自身かその配下か（解決済み同士で比べる）。"""
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def is_safe_log_dir(log_dir: str | Path,
                    config_dir: str | Path | None = None,
                    app_dir: str | Path | None = None) -> bool:
    """一括削除してよいログフォルダか。

    ルート・ホーム・ホームや実行フォルダの祖先を指定されて
    いたら、配下の dat を根こそぎ消す事故になるので止める。
    exe直下（config の親）や config==log の旧配置フォール
    バックは、config 配下を除外した上で許可する。
    """
    root = _resolved(log_dir)
    if root is None or root.parent == root:
        return False
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    if home is not None and _is_within(home, root):
        return False  # ホーム自体・その祖先
    if app_dir:
        app = _resolved(app_dir)
        if app is not None and app != root and _is_within(app, root):
            return False  # 実行フォルダの祖先
    return True


def _within(path: Path, root: Path) -> bool:
    resolved = _resolved(path)
    root_resolved = _resolved(root)
    return resolved is not None and root_resolved is not None \
        and _is_within(resolved, root_resolved)


def _is_link_dir(path: Path) -> bool:
    """シンボリックリンク／ジャンクションのフォルダか。"""
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    return bool(isjunction and isjunction(path))


def _excluded_dirs(root: Path,
                   config_dir: str | Path | None) -> list[Path]:
    """log_dir 配下で対象外にするフォルダ（解決済み）。"""
    root_resolved = _resolved(root)
    excluded: list[Path] = []
    if root_resolved is None:
        return excluded
    # 旧配置の Susie/Sound/skin（config==log のときの置き場含む）
    for name in _LEGACY_DIRS:
        excluded.append(root_resolved / name)
    if config_dir:
        config = _resolved(config_dir)
        if config is not None and config != root_resolved \
                and _is_within(config, root_resolved):
            excluded.append(config)
    return excluded


def _is_excluded(path: Path, excluded: list[Path]) -> bool:
    resolved = _resolved(path)
    if resolved is None:
        return True
    # Windows 前提で大文字小文字違い（Susie/susie）も同じ扱い
    parts = [part.casefold() for part in resolved.parts]
    for folder in excluded:
        folder_parts = [part.casefold() for part in folder.parts]
        if parts[:len(folder_parts)] == folder_parts:
            return True
    return False


def _iter_files(root: Path, excluded: list[Path]):
    """root配下のファイルを、リンク先・除外フォルダを辿らず列挙。"""
    if not root.is_dir() or _is_link_dir(root):
        return
    root_resolved = _resolved(root)
    for dirpath, dirnames, filenames in os.walk(root,
                                                followlinks=False):
        kept = []
        for name in dirnames:
            folder = Path(dirpath) / name
            if _is_link_dir(folder):
                continue
            resolved = _resolved(folder)
            # ジャンクション等で外へ出たフォルダは辿らない
            if resolved is None or root_resolved is None \
                    or not _is_within(resolved, root_resolved):
                continue
            if _is_excluded(folder, excluded):
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            yield Path(dirpath) / name


def _is_cache_path(path: Path, root: Path,
                   cache_dir: Path | None) -> bool:
    if cache_dir is not None and _within(path, cache_dir):
        return True
    try:
        rel = path.relative_to(root)
    except ValueError:
        return False
    return bool(rel.parts) and rel.parts[0].casefold() == "vwcache"


def _is_log_file(path: Path, log_dir: Path) -> bool:
    if is_legacy_config_file(path, log_dir):
        return False  # Log直下の旧設定dat等は設定であってログでない
    if path.name.casefold() in _BOARD_FILES:
        return True
    return path.suffix.lower() in _LOG_SUFFIXES


def _board_url_from_idx(folder: Path) -> str:
    """板フォルダの idx から板URLを拾う（外部板判定用）。"""
    for idx in sorted(folder.glob("*.idx")):
        if idx.name.casefold() in ("subject.idb", "head.idb",
                                   "setting.idb"):
            continue
        try:
            lines = idx.read_bytes().decode(
                "cp932", errors="replace").splitlines()
        except OSError:
            continue
        if len(lines) > 5 and lines[5].strip():
            return lines[5].strip()
    return ""


def _safe_cache_dir(cache_dir: str | Path | None, root: Path,
                    config_dir: str | Path | None
                    ) -> tuple[Path | None, str]:
    """数えてよい画像キャッシュフォルダか判定する。

    カスタム image_cache_path がルート・ホーム・log/config の
    祖先等を指していたら、キャッシュとして根こそぎ消す事故に
    なるので数えず理由を返す。
    """
    if not cache_dir:
        return None, ""
    cache = Path(cache_dir)
    resolved = _resolved(cache)
    if resolved is None or resolved.parent == resolved:
        return None, "画像キャッシュの場所が危険なため対象外です"
    try:
        home = Path.home().resolve()
    except (OSError, RuntimeError):
        home = None
    if home is not None and _is_within(home, resolved):
        return None, "画像キャッシュの場所が危険なため対象外です"
    root_resolved = _resolved(root)
    if root_resolved is not None and (
            resolved == root_resolved
            or (_is_within(root_resolved, resolved)
                and not _is_within(resolved, root_resolved))):
        # log 自体・その祖先をキャッシュ扱いしない
        return None, "画像キャッシュの場所が危険なため対象外です"
    if config_dir:
        config = _resolved(config_dir)
        # config==log の旧配置フォールバックでは Logs/VwCache が
        # 既定キャッシュなので、その場合だけ重なりを許す
        if config is not None and config != root_resolved \
                and (_is_within(config, resolved)
                     or _is_within(resolved, config)):
            return None, \
                "画像キャッシュが設定フォルダと重なるため対象外です"
        if config is not None and config == root_resolved \
                and root_resolved is not None \
                and _is_within(resolved, root_resolved):
            rel = resolved.relative_to(root_resolved)
            if rel.parts and rel.parts[0].casefold() in _LEGACY_DIRS:
                return None, \
                    "画像キャッシュが設定フォルダと重なるため対象外です"
    if root_resolved is not None \
            and _is_within(resolved, root_resolved) \
            and resolved != root_resolved:
        rel = resolved.relative_to(root_resolved)
        if rel.parts and rel.parts[0].casefold() in _LEGACY_DIRS:
            return None, \
                "画像キャッシュが設定系フォルダのため対象外です"
    if _is_link_dir(cache):
        return None, \
            "画像キャッシュがリンク先のため対象外です"
    return cache, ""


def scan_log_dir(log_dir: str | Path,
                 config_dir: str | Path | None = None,
                 cache_dir: str | Path | None = None
                 ) -> LogCleanScan:
    """log_dir 配下の削除対象を集計する（何も消さない）。

    config_dir が log_dir 配下にある場合はその配下を除外する。
    cache_dir は実際の画像キャッシュフォルダ（カスタム指定
    含む）。未指定なら log_dir/VwCache をキャッシュとして数える。
    """
    root = Path(log_dir)
    scan = LogCleanScan()
    cache, reason = _safe_cache_dir(cache_dir, root, config_dir)
    scan.cache_dir = cache
    scan.cache_skipped_reason = reason
    excluded = _excluded_dirs(root, config_dir)
    # キャッシュフォルダ自体は除外対象でも数える
    # （config 配下に置かれたキャッシュは _safe_cache_dir で
    # 既に弾かれている）
    board_folders: set[Path] = set()
    external_folders: set[Path] = set()
    idx_url_cache: dict[Path, str] = {}

    def add_cache(path: Path) -> None:
        if _is_jane_board_db(path):
            return
        try:
            size = path.lstat().st_size
        except OSError:
            size = 0
        scan.cache_paths.append(path)
        scan.cache_files += 1
        scan.cache_bytes += size

    if root.is_dir():
        for path in _iter_files(root, excluded):
            if not _within(path, root):
                continue
            if _is_cache_path(path, root, cache):
                add_cache(path)
                continue
            if not _is_log_file(path, root):
                continue
            try:
                size = path.lstat().st_size
            except OSError:
                size = 0
            scan.log_paths.append(path)
            scan.log_files += 1
            scan.log_bytes += size
            name = path.name.casefold()
            if path.suffix.lower() == ".dat" \
                    and name != "bbsmenu.dat":
                scan.dat_count += 1
            if name == "subject.txt" \
                    or (path.suffix.lower() == ".dat"
                        and name != "bbsmenu.dat"):
                board_folders.add(path.parent)
                # 外部板: カテゴリフォルダが「外部板」か、
                # idx の板URLが5ch系でないもの
                if path.parent not in idx_url_cache:
                    idx_url_cache[path.parent] = \
                        _board_url_from_idx(path.parent)
                try:
                    rel = path.relative_to(root)
                except ValueError:
                    rel = path
                if "外部板" in rel.parts[:-1] \
                        or is_external_board_url(
                            idx_url_cache[path.parent]):
                    external_folders.add(path.parent)
    # log_dir の外にあるカスタムキャッシュも数える
    if cache is not None and not _within(cache, root) \
            and cache.is_dir():
        for path in _iter_files(cache, []):
            if _within(path, cache):
                add_cache(path)
    scan.board_count = len(board_folders)
    scan.external_board_count = len(external_folders)
    scan.log_paths.sort()
    scan.cache_paths = sorted(set(scan.cache_paths))
    scan.cache_files = len(scan.cache_paths)
    return scan


def delete_scanned(scan: LogCleanScan, log_dir: str | Path,
                   include_cache: bool = True,
                   config_dir: str | Path | None = None
                   ) -> LogCleanResult:
    """集計済みの対象を消す。空になった板フォルダも畳む。

    log_dir 自体と、その直下の旧設定ファイル・crash.log・
    search.db（開いたままの索引。呼び出し側で中身を空にする）
    は消さない。失敗した分は errors に残し、残りは続ける。
    畳むのは今回ファイルを消したフォルダの祖先だけで、
    元からあった空フォルダ（Susie 等）は消さない。
    """
    root = Path(log_dir)
    result = LogCleanResult()
    excluded = _excluded_dirs(root, config_dir)
    targets: list[tuple[Path, bool]] = [
        (path, False) for path in scan.log_paths]
    if include_cache:
        targets += [(path, True) for path in scan.cache_paths]
    deleted_parents: list[Path] = []
    for path, is_cache in targets:
        # 集計後に差し替えられたリンク先等を消さないよう再確認
        allowed_root = scan.cache_dir if is_cache \
            and scan.cache_dir is not None else root
        if _is_jane_board_db(path) \
                or not _within(path, allowed_root) \
                or is_legacy_config_file(path, root) \
                or (not is_cache and _is_excluded(path, excluded)):
            result.errors.append(
                f"{path}: 対象外に変わっていたため消していません")
            continue
        if not path.exists() and not path.is_symlink():
            result.missing_files += 1
            continue
        try:
            size = path.lstat().st_size
        except OSError:
            size = 0
        try:
            path.unlink()
        except OSError as e:
            result.errors.append(f"{path}: {e}")
            continue
        result.deleted_files += 1
        result.deleted_bytes += size
        deleted_parents.append(path.parent)
    # 今回空になったフォルダだけ深い順に畳む。
    # log_dir 自体・除外フォルダ・リンク先は畳まない
    folders: set[Path] = set()
    for parent in deleted_parents:
        folder = parent
        while folder != root and _within(folder, root) \
                or (scan.cache_dir is not None
                    and folder != scan.cache_dir
                    and _within(folder, scan.cache_dir)):
            if _is_link_dir(folder) \
                    or _is_excluded(folder, excluded):
                break
            folders.add(folder)
            if folder.parent == folder:
                break
            folder = folder.parent
        # キャッシュフォルダ自体も空になれば畳む
        # （log_dir 自体は残す）
        if scan.cache_dir is not None and include_cache \
                and _within(parent, scan.cache_dir) \
                and scan.cache_dir != root \
                and not _is_link_dir(scan.cache_dir):
            folders.add(scan.cache_dir)
    for folder in sorted(folders, key=lambda p: len(p.parts),
                         reverse=True):
        try:
            folder.rmdir()
        except OSError:
            pass
    return result


def delete_legacy_state_copies(names, log_dir: str | Path,
                               config_dir: str | Path,
                               app_dir: str | Path | None = None,
                               extra_bases=(),
                               include_legacy_bases: bool = True
                               ) -> list[str]:
    """旧配置に残った状態ファイルのコピーを消す。エラー文字列を返す。

    config 側を空にしても、旧配置（Log直下・exe直下）
    のコピーが残っていると「まっさら」にならず、config 側の
    ファイルを消したときに移行で復活する。config 側の本体
    （空にしたファイル）は消さず、世代バックアップ（.bak等）
    だけ一緒に消す。

    include_legacy_bases=False は追加プロファイル用。旧配置
    （Log直下・exe直下）は既定プロファイルの移行元なので、
    追加プロファイルのまっさら化で消してはいけない（追加分
    へは移行しない作りなので、残っても復活はしない）。
    その場合も config 側の世代バックアップだけは消す。
    """
    errors: list[str] = []
    config = Path(config_dir)
    # 作業フォルダ（cwd）の同名ファイルは消さない
    bases: list[Path] = []
    if include_legacy_bases:
        bases.append(Path(log_dir))
        if app_dir:
            bases.append(Path(app_dir))
        bases += [Path(b) for b in extra_bases if b]
    seen: set[Path] = set()
    for name in names:
        variants = [name] + [f"{name}.bak{suffix}"
                             for suffix in ("", "2", "3")]
        for variant in variants:
            candidates = [base / variant for base in bases]
            # config 側は世代バックアップだけ（本体は空のまま残す）
            if variant != name:
                candidates.append(config / variant)
            for path in candidates:
                resolved = _resolved(path)
                if resolved is None or resolved in seen:
                    continue
                seen.add(resolved)
                if _resolved(config / name) == resolved:
                    continue  # config 本体は消さない
                try:
                    if path.is_file() or path.is_symlink():
                        path.unlink()
                except OSError as e:
                    errors.append(f"{path}: {e}")
    return errors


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
