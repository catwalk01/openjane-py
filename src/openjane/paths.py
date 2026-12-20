"""アプリのフォルダ構成 — config と Log の分離。

実行ファイル直下は実行ファイルだけに近づける:

    <exe>/OpenJane-Py.exe
    <exe>/config/   設定・状態ファイル（jane2ch.brd, config.json,
                    MenuConfig.ini, keyconf.ini, mouse.dat,
                    BEIDList.txt, お気に入り・既読・下書き・履歴・
                    NG・ReplaceStr・AAList・URLExec・外部コマンド等）
    <exe>/Log/2ch/<カテゴリ>/<板名>/   スレログ（dat/idx/subject等）
    <exe>/Log/      ログ寄りのキャッシュ（bbsmenu, search.db,
                    VwCache, crash.log）

旧配置（exe直下の jane2ch.brd / BEIDList.txt、Log 直下の設定・
状態ファイル）からは初回にコピー移行する。元は消さず、新配置に
既にあるファイルは上書きしない（新配置が優先）。カスタム
log_dir_path を指定していても config は exe直下の config/ のまま
で、旧設定がカスタムログ側にあればそちらからも移行する。
"""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

# config/ へ置く設定・状態ファイル（旧配置では Log 直下にあった）
CONFIG_FILES = (
    "jane2ch.brd",
    "config.json",
    "MenuConfig.ini",
    "keyconf.ini",
    "mouse.dat",
    "BEIDList.txt",
    "favorites.json",
    "readstate.json",
    "drafts.json",
    "external_boards.json",
    "ng.json",
    "NGnames.txt",
    "NGaddrs.txt",
    "NGwords.txt",
    "NGid.txt",
    "NGEx.txt",
    "NGThread.txt",
    "ReplaceStr.txt",
    "AAList.txt",
    "URLExec.dat",
    "command.dat",
    "SearchEngineList.ini",
    "brdcustomize.ini",
    "WriteWait.ini",
    "DeniedSPI.txt",
    "mtoolbar.txt",
    "name.dat",
    "mail.dat",
    "SearchHistory.txt",
    "kakikomi.txt",
    "cookies.txt",
    "session.dat",
    "window_state.txt",
    "window_state_list.txt",
    "RecentlyClosed.dat",
    "RecentlyRead.dat",
    "RecentlyWrote.dat",
    "listmeta.json",
    "favpatrol.json",
)

# config/ へ置くフォルダ（旧配置では Log 直下にあった）
CONFIG_DIRS = ("Susie", "Sound")

# 旧配置で exe 直下（やカレント）に置かれていたファイル。
# BEIDList は大文字小文字違いの旧名も拾い、正規名で移行する。
_APP_DIR_FILES = {
    "jane2ch.brd": ("jane2ch.brd",),
    "BEIDList.txt": ("BEIDList.txt", "BEIDlist.txt", "beidlist.txt"),
}


@dataclass
class AppPaths:
    app_dir: Path
    config_dir: Path
    log_dir: Path
    migrated: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def default_app_dir() -> Path:
    """実行ファイル直下（開発時はカレントフォルダ）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path.cwd()


def default_config_dir(app_dir: str | Path | None = None) -> Path:
    return Path(app_dir or default_app_dir()) / "config"


def default_log_dir(app_dir: str | Path | None = None) -> Path:
    if getattr(sys, "frozen", False) or app_dir is not None:
        return Path(app_dir or default_app_dir()) / "Log"
    return Path("Log")


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


def is_legacy_config_file(path: str | Path,
                          log_dir: str | Path) -> bool:
    """Log 直下に残った旧設定・状態ファイルか。

    移行後も旧ファイルは消さないので、ログ一覧や検索索引が
    mouse.dat 等をスレdatと誤認しないよう除外に使う。板
    フォルダ配下の同名datは本物のログなので対象外。
    """
    path = Path(path)
    return path.name in CONFIG_FILES and _same(path.parent, Path(log_dir))


def _copy_missing(src: Path, dest: Path) -> bool:
    """dest が無ければ src をコピーする。元は消さない。

    一時ファイルへ書いてから置き換えるので、途中で落ちても
    中途半端なファイルが新配置に残って旧配置を隠さない。
    """
    if dest.exists() or not src.is_file() or _same(src, dest):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".migrate-tmp")
    try:
        shutil.copy2(src, tmp)
        if dest.exists():  # 競合したら新配置を優先して捨てる
            tmp.unlink(missing_ok=True)
            return False
        os.replace(tmp, dest)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return True


def _copy_tree_missing(src: Path, dest: Path) -> int:
    """フォルダの中身を、無いファイルだけコピーする。件数を返す。"""
    if not src.is_dir() or _same(src, dest):
        return 0
    count = 0
    for path in sorted(src.rglob("*")):
        if path.is_file():
            if _copy_missing(path, dest / path.relative_to(src)):
                count += 1
    return count


def migrate_to_config(config_dir: str | Path,
                      old_log_dirs=(),
                      app_dir: str | Path | None = None) -> tuple[list[str], list[str]]:
    """旧配置の設定・状態ファイルを config/ へコピー移行する。

    戻り値は (移行した名前, エラー文字列)。新配置に既にある
    ファイルは上書きせず、旧ファイルも消さない。1件失敗しても
    他は続ける（起動を止めない）。
    """
    config = Path(config_dir)
    migrated: list[str] = []
    errors: list[str] = []
    log_dirs = [Path(d) for d in old_log_dirs if d]
    app = Path(app_dir) if app_dir else None
    try:
        config.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return migrated, [f"configフォルダを作れませんでした: {e}"]
    # 世代バックアップ（.bak/.bak2/.bak3）も一緒に移す
    # （config.json だけ移って復旧用が旧Logに残らないように）
    names = CONFIG_FILES + tuple(
        f"{name}.bak{suffix}" for name in CONFIG_FILES
        for suffix in ("", "2", "3"))
    for name in names:
        dest = config / name
        if dest.exists():
            continue
        candidates: list[Path] = []
        # 旧Log側を先に見る（実際に使われていた設定がそちらにある）。
        # brd/BEIDList は旧Logに無ければ exe直下・カレントも見る。
        candidates += [d / name for d in log_dirs]
        if name in _APP_DIR_FILES:
            bases = [app, Path.cwd()] if app else [Path.cwd()]
            for base in bases:
                if base is not None:
                    candidates += [base / alt
                                   for alt in _APP_DIR_FILES[name]]
            # BEIDList の大文字小文字違いが旧Log側にある場合も拾う
            candidates += [d / alt for d in log_dirs
                           for alt in _APP_DIR_FILES[name]]
        for src in candidates:
            try:
                if _copy_missing(src, dest):
                    migrated.append(name)
                    break
            except OSError as e:
                errors.append(f"{name} を移行できませんでした: {e}")
                break
    for name in CONFIG_DIRS:
        for old in log_dirs:
            try:
                if _copy_tree_missing(old / name, config / name):
                    migrated.append(name + "/")
                    break
            except OSError as e:
                errors.append(f"{name}/ を移行できませんでした: {e}")
                break
    return migrated, errors


def prepare_paths(log_dir: str | Path,
                  config_dir: str | Path | None = None,
                  app_dir: str | Path | None = None,
                  extra_old_log_dirs=()) -> AppPaths:
    """config/Log の場所を決め、旧配置から移行して返す。

    config フォルダを作れない場合は旧来どおり log_dir を
    設定置き場として使い、理由を errors に残す（起動は止めない）。
    """
    app = Path(app_dir) if app_dir else default_app_dir()
    log = Path(log_dir)
    config = Path(config_dir) if config_dir else app / "config"
    old_logs = [log, *[Path(d) for d in extra_old_log_dirs if d]]
    migrated, errors = migrate_to_config(config, old_logs, app_dir=app)
    if errors and not config.is_dir():
        # config が作れない環境では設定を失わないよう旧配置で動く
        return AppPaths(app_dir=app, config_dir=log, log_dir=log,
                        migrated=migrated, errors=errors)
    return AppPaths(app_dir=app, config_dir=config, log_dir=log,
                    migrated=migrated, errors=errors)
