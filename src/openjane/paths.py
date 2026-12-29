"""アプリのフォルダ構成 — config と Logs の分離。

実行ファイル直下は実行ファイルだけに近づける:

    <exe>/OpenJane-Py.exe
    <exe>/config/   設定・状態ファイル（jane2ch.brd, config.json,
                    MenuConfig.ini, keyconf.ini, mouse.dat,
                    BEIDList.txt, お気に入り・既読・下書き・履歴・
                    NG・ReplaceStr・AAList・URLExec・外部コマンド等）
    <exe>/Logs/2ch/<カテゴリ>/<板名>/   スレログ（dat/idx/subject等）
    <exe>/Logs/     ログ寄りのキャッシュ（bbsmenu, search.db,
                    VwCache, crash.log）

旧配置（exe直下の jane2ch.brd / BEIDList.txt、exe直下 Log の
直下の設定・状態ファイル）からは初回にコピー移行する。元は
消さず、新配置に既にあるファイルは上書きしない（新配置が
優先）。カスタム log_dir_path を明示指定していても config は
exe直下の config/ のままで、旧設定がそのカスタムログ側に
あればそちらからも移行する。

ポータブル徹底のため、既定では %APPDATA%・ホーム・作業
フォルダ（cwd）からは自動移行も自動探索もしない。さらの
exe を置いたフォルダの config/ と Logs/ だけを読むので、
ショートカットの作業フォルダが旧 Jane フォルダでもそちらの
設定・ログを拾わない。exe直下以外にある旧データを使いたい
場合は config/・Logs/ へ手動コピーする。設定や起動引数で
相対パスを指定した場合は作業フォルダではなく exe直下を
基準に解決する（明示した絶対パス・カスタムパスは尊重する）。

移行済みの旧配置は config/.migrated-v1 に記録し、次回からは
その旧配置を見ない。記録しないと、config 側で消した設定・
お気に入り・BEIDList 等が起動のたびに旧配置から復活してしまう。
旧配置から取り込み直したいときは .migrated-v1 を消して起動する。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """一時ファイル経由で原子的に書く（途中失敗で壊さない）。"""
    import tempfile
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=target.parent, prefix=f".{target.stem}-",
        suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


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
    "NGThread.txt", "NGurls.txt", "NGbe.txt",
    "ReplaceStr.txt",
    "AAList.txt",
    "URLExec.dat",
    "ImageViewURLReplace.dat",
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
    "external_cookies.txt",
    "session.dat",
    "window_state.txt",
    "window_state_list.txt",
    "RecentlyClosed.dat",
    "RecentlyClosedBoards.dat",
    "RecentlyRead.dat",
    "RecentlyWrote.dat",
    "listmeta.json",
    "favpatrol.json",
    "image_cache_index.json",
    "video_favorites.json",
)

# config/ へ置くフォルダ（旧配置では Log 直下にあった）
CONFIG_DIRS = ("Susie", "Sound")

# 移行済みの旧配置を記録するファイル（config 直下）
MIGRATION_MARKER = ".migrated-v1"

# .migrated-v1 導入後に CONFIG_FILES へ追加したファイル。
# 既存ユーザーのマーカーには旧配置が移行済みと記録されて
# いるため、そのままでは exe直下・旧Log に置いたこれらが
# 一度も移行されない。ファイル×旧配置ごとに1回だけ試行し、
# 試行済みはマーカーの late_files に記録する（config 側で
# 消した分が旧配置から復活しないように）。今後 CONFIG_FILES
# へ追加するときはここにも足すこと。
_LATE_CONFIG_FILES = ("ImageViewURLReplace.dat", "command.dat",
                      "NGurls.txt", "NGbe.txt",
                      "image_cache_index.json",
                      "video_favorites.json")

# 旧配置で exe 直下に置かれていたファイル。
# BEIDList は大文字小文字違いの旧名も拾い、正規名で移行する。
_APP_DIR_FILES = {
    "jane2ch.brd": ("jane2ch.brd",),
    "BEIDList.txt": ("BEIDList.txt", "BEIDlist.txt", "beidlist.txt"),
    "ImageViewURLReplace.dat": ("ImageViewURLReplace.dat",),
    "command.dat": ("command.dat", "Command.dat"),
}


@dataclass
class AppPaths:
    app_dir: Path
    config_dir: Path
    log_dir: Path
    migrated: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def default_app_dir() -> Path:
    """実行ファイル直下（開発時はリポジトリ直下）。

    作業フォルダ（cwd）は見ない。ショートカットの作業
    フォルダが旧 Jane フォルダでも、そちらの設定・ログを
    勝手に拾わないため。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_configured_path(value: str | Path,
                            app_dir: str | Path | None = None) -> Path:
    """明示指定されたパスを解決する。

    絶対パスと ~ は指定どおり尊重し、相対パスは作業
    フォルダではなく実行ファイル直下を基準にする。
    """
    path = Path(str(value).strip()).expanduser()
    if path.is_absolute():
        return path
    base = Path(app_dir).expanduser() if app_dir else default_app_dir()
    if not base.is_absolute():
        base = default_app_dir() / base
    return base / path


def default_config_dir(app_dir: str | Path | None = None) -> Path:
    if app_dir:
        return resolve_configured_path("config", app_dir)
    return default_app_dir() / "config"


# 既定ログフォルダ名。Jane の Logs に合わせる。旧既定は Log。
DEFAULT_LOG_DIR_NAME = "Logs"
LEGACY_LOG_DIR_NAME = "Log"


def default_log_dir(app_dir: str | Path | None = None) -> Path:
    return resolve_configured_path(
        DEFAULT_LOG_DIR_NAME, app_dir) if app_dir \
        else default_app_dir() / DEFAULT_LOG_DIR_NAME


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


_LEGACY_CONFIG_NAMES = frozenset(
    name.casefold() for name in CONFIG_FILES)


def _textual_key(path: str | Path) -> str:
    """ファイルシステムを触らない正規化キー（abspath+normcase）。"""
    return os.path.normcase(os.path.abspath(str(path)))


def _textual_rel(path: str | Path,
                 base: str | Path) -> tuple[str, ...] | None:
    """base 配下なら相対パーツを返す（resolve しない）。

    dat ごとに resolve() すると数万件で数秒かかるため、
    通常経路（rglob/os.walk で得た log 配下パス）は
    文字列照合だけで判定する。
    """
    path_key = _textual_key(path)
    base_key = _textual_key(base)
    if path_key == base_key:
        return ()
    prefix = base_key.rstrip(os.sep) + os.sep
    if path_key.startswith(prefix):
        return tuple(path_key[len(prefix):].split(os.sep))
    return None


def is_legacy_config_file(path: str | Path,
                          log_dir: str | Path) -> bool:
    """Log 直下に残った旧設定・状態ファイルか。

    移行後も旧ファイルは消さないので、ログ一覧や検索索引が
    mouse.dat 等をスレdatと誤認しないよう除外に使う。板
    フォルダ配下の同名datは本物のログなので対象外。
    """
    path = Path(path)
    # Windows は大文字小文字を区別しないので Mouse.dat 等も旧設定
    if path.name.casefold() not in _LEGACY_CONFIG_NAMES:
        return False
    if _textual_key(path.parent) == _textual_key(log_dir):
        return True
    # シンボリックリンク等の別表記だけ resolve で確かめる
    # （名前が一致した少数件だけなので起動を塞がない）
    return _same(path.parent, Path(log_dir))


def is_non_log_path(path: str | Path, log_dir: str | Path,
                    config_dir: str | Path | None = None) -> bool:
    """log_dir 配下でもスレログではない場所か。

    Log直下の旧設定、旧配置の Susie/Sound/skin、画像
    キャッシュ VwCache、log_dir 配下に置かれた config
    フォルダ配下が対象。ログ一覧・検索索引・一括削除が
    設定datをスレdatと誤認しないよう共通で使う。
    """
    path = Path(path)
    log = Path(log_dir)
    if is_legacy_config_file(path, log):
        return True
    rel = _textual_rel(path, log)
    if rel:
        legacy = {name.casefold() for name in CONFIG_DIRS} \
            | {"skin", "vwcache", "profiles"}
        if rel[0].casefold() in legacy:
            return True
    if config_dir:
        config = Path(config_dir)
        if _textual_key(config) != _textual_key(log) \
                and _textual_rel(path, config) is not None:
            return True
        # config がリンク経由で log 配下にある場合だけ
        # resolve で確かめる（config が log 外なら通常の
        # dat ごとに resolve しない）
        config_rel = _textual_rel(config, log)
        if config_rel:
            try:
                path.resolve().relative_to(config.resolve())
                return True
            except (OSError, ValueError):
                pass
    return False


def _default_log_form(path: Path, app: Path) -> Path | None:
    """既定ログの置き場（exe直下／プロファイル分離）なら
    Logs 側のパスを返す。カスタム指定は対象外で None。"""
    rel = _textual_rel(path, app)
    if not rel:
        return None
    folded = tuple(part.casefold() for part in rel)
    if folded in (("log",), ("logs",)):
        return app / DEFAULT_LOG_DIR_NAME
    if len(rel) == 3 and folded[0] == "profiles" \
            and folded[2] in ("log", "logs"):
        return app / rel[0] / rel[1] / DEFAULT_LOG_DIR_NAME
    return None


def normalized_log_dir_setting(
        value: str, app_dir: str | Path | None = None) -> str:
    """設定のログフォルダ指定が旧既定 Log なら Logs 表記へ。

    相対指定は相対のまま、絶対指定は絶対のまま返す。
    カスタムフォルダ（既定の置き場でない Log 等）は不変。
    """
    text = str(value or "").strip()
    if not text:
        return text
    app = (resolve_configured_path(app_dir)
           if app_dir else default_app_dir())
    target = _default_log_form(
        resolve_configured_path(text, app), app)
    if target is None:
        return text
    if Path(text).expanduser().is_absolute():
        return str(target)
    return target.relative_to(app).as_posix()


_LOG_MERGE_MARKER = ".openjane-log-merge-v1.json"


def _merge_missing_tree(src: Path, dest: Path) -> tuple[int, int]:
    """src の中身を、dest に無いファイルだけ移動する。

    同名ファイルは dest（Logs 側）を優先して src に残す。
    戻り値は (移動件数, 新たに残した件数)。空になった
    フォルダは畳む。同一ボリューム内の rename だけなので
    数GBでもコピーにはならない。

    残した同名ファイルは dest 側のマーカーへ記録する。
    記録しないと、Logs 側で消したログが次回起動の引き継ぎで
    旧 Log から復活してしまう。記録済みの分は dest が
    無くても移動せず、毎回のエラー表示もしない。
    """
    marker = dest / _LOG_MERGE_MARKER
    known_kept: set[str] = set()
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(
                data.get("kept"), list):
            known_kept = {str(p) for p in data["kept"]}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        pass
    moved = kept = 0
    newly_kept: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(src, topdown=False):
        folder = Path(dirpath)
        for name in filenames:
            source = folder / name
            rel = source.relative_to(src).as_posix()
            if rel == _LOG_MERGE_MARKER:
                continue
            # Jane側DB本体とサイドカーは絶対に動かさない
            # （検出をすり抜けた配置でも Jane を壊さない）
            if name.casefold().startswith("boarddb.db"):
                kept += 1
                newly_kept.add(rel)
                continue
            if rel in known_kept:
                continue
            target = dest / source.relative_to(src)
            if target.exists() or target.is_symlink():
                kept += 1
                newly_kept.add(rel)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, target)
            moved += 1
        for name in dirnames:
            try:
                (folder / name).rmdir()
            except OSError:
                pass
    if newly_kept:
        try:
            atomic_write_bytes(marker, json.dumps(
                {"kept": sorted(known_kept | newly_kept)},
                ensure_ascii=False).encode("utf-8"))
        except OSError:
            # 記録できなくても今回の引き継ぎ自体は有効。
            # 次回また同名として残る（エラーは呼び出し側）
            pass
    try:
        src.rmdir()
    except OSError:
        pass
    return moved, kept


def migrate_default_log_dir(
        log_dir: str | Path,
        app_dir: str | Path | None = None,
        translate_legacy: bool = True,
) -> tuple[Path, list[str], list[str]]:
    """旧既定 Log フォルダを Logs へ引き継ぐ。

    対象は exe直下 Log と profiles/<id>/Log（および既に
    Logs を指している場合の隣の Log）だけ。カスタム指定の
    ログフォルダは触らない。Logs が無ければ Log をそのまま
    リネームし、両方あれば Logs に無いファイルだけ移動する
    （同名は Logs 優先で Log に残し、理由を errors に残す）。
    失敗したら旧 Log をそのまま使い続ける（ログを読めなく
    しない）。戻り値は (使うログフォルダ, 移行メモ, エラー)。
    translate_legacy=False では Log を明示指定されたものと
    みなしてそのまま使う（Logs 指定時の隣の Log 引き継ぎ
    だけ行う）。--log-dir の明示指定を尊重するため。
    """
    app = (resolve_configured_path(app_dir)
           if app_dir else default_app_dir())
    log = resolve_configured_path(log_dir, app)
    target = _default_log_form(log, app)
    if target is None:
        return log, [], []
    if not translate_legacy and log.name.casefold() == "log":
        return log, [], []
    legacy = target.with_name(LEGACY_LOG_DIR_NAME)
    if not legacy.exists() and not legacy.is_symlink():
        return target, [], []
    if _same(legacy, target):
        return target, [], []
    notes: list[str] = []
    errors: list[str] = []
    # 旧 Log が既存Janeの置き場（板フォルダに BoardDB.db が
    # ある）なら、リネームも中身の移動もしない。Jane が
    # 起動中だと DB 本体・ジャーナルを動かすことになり、
    # Jane側を壊しかねない。Logs が無ければ旧 Log のまま
    # 使い、両方あれば Logs 側だけ使って旧側は残す
    try:
        from .pastdb import find_jane_board_db
        jane_db = find_jane_board_db(legacy)
    except Exception:  # noqa: BLE001 - 検出失敗で起動を止めない
        jane_db = None
    if jane_db is not None:
        use = target if target.exists() else legacy
        errors.append(
            f"旧ログフォルダ {legacy} に Jane側の BoardDB.db が"
            "あるため自動では移しませんでした"
            f"（{use} を使います。DB互換は無く、同じ Logs の"
            "同時共有は未保証です）")
        return use, notes, errors
    try:
        if not target.exists():
            # フォルダごとリネーム（リンクならリンク自体）
            os.rename(legacy, target)
            notes.append(
                f"{legacy.name}/ を {target.name}/ へ移しました")
            return target, notes, errors
        if legacy.is_symlink() or not legacy.is_dir() \
                or not target.is_dir():
            errors.append(
                f"旧ログフォルダ {legacy} と {target} の両方が"
                "あるため自動ではまとめませんでした"
                f"（{target} を使います）")
            return target, notes, errors
        moved, kept = _merge_missing_tree(legacy, target)
        if moved:
            notes.append(
                f"旧 {legacy.name}/ から {moved} 件を "
                f"{target.name}/ へ移しました")
        if kept:
            errors.append(
                f"旧ログフォルダ {legacy} に同名ファイルが "
                f"{kept} 件残っています（{target} 側を優先"
                "しました。不要なら手動で整理してください）")
        return target, notes, errors
    except OSError as e:
        # 移行できなくても旧 Log のまま読めるようにする
        errors.append(
            f"旧ログフォルダ {legacy} を {target} へ移せません"
            f"でした: {e}（旧フォルダのまま使います）")
        return legacy, notes, errors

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
    for dirpath, _dirs, files in os.walk(src):
        for name in files:
            path = Path(dirpath) / name
            if _copy_missing(path, dest / path.relative_to(src)):
                count += 1
    return count


def _source_key(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def has_migration_marker(config_dir: str | Path | None) -> bool:
    """旧配置からの移行が済んでいるか（.migrated-v1 の有無）。"""
    if not config_dir:
        return False
    return (Path(config_dir) / MIGRATION_MARKER).exists()


def _load_migrated_sources(
        config: Path) -> tuple[set[str], dict[str, set[str]], bool]:
    """(移行済み旧配置, 後追加ファイルの試行済み旧配置,
    マーカーが壊れているか)。"""
    marker = config / MIGRATION_MARKER
    if not marker.exists():
        return set(), {}, False
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        sources = data.get("sources") if isinstance(data, dict) \
            else None
        if not isinstance(sources, list):
            return set(), {}, True
        late: dict[str, set[str]] = {}
        raw_late = data.get("late_files")
        if isinstance(raw_late, dict):
            for name, tried in raw_late.items():
                if isinstance(name, str) \
                        and isinstance(tried, list):
                    late[name] = {t for t in tried
                                  if isinstance(t, str)}
        return {s for s in sources if isinstance(s, str)}, \
            late, False
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return set(), {}, True


def migrate_to_config(config_dir: str | Path,
                      old_log_dirs=(),
                      app_dir: str | Path | None = None) -> tuple[list[str], list[str]]:
    """旧配置の設定・状態ファイルを config/ へコピー移行する。

    戻り値は (移行した名前, エラー文字列)。新配置に既にある
    ファイルは上書きせず、旧ファイルも消さない。1件失敗しても
    他は続ける（起動を止めない）。移行済みの旧配置は
    .migrated-v1 に記録して次回から見ない（config 側で消した
    ファイルが旧配置から復活しないように）。後から増えた旧配置
    （カスタムログフォルダ等）は未記録なので移行される。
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
    done_sources, late_tried, marker_broken = \
        _load_migrated_sources(config)
    if marker_broken:
        # 壊れたマーカーでも「移行済み」として扱う。ここで
        # 移行し直すと消したはずの設定が復活してしまう
        return migrated, [
            f"{MIGRATION_MARKER} が壊れているため旧配置からの"
            "移行を止めました（取り込み直す場合はこのファイルを"
            "消して起動してください）"]
    def source_done(path: Path, done: set[str]) -> bool:
        # 旧既定 Log が Logs へリネームされても移行済み扱いを
        # 引き継ぐ（config 側で消した設定が復活しないように）
        if _source_key(path) in done:
            return True
        if path.name.casefold() in ("log", "logs"):
            sibling = path.with_name(
                LEGACY_LOG_DIR_NAME
                if path.name.casefold() == "logs"
                else DEFAULT_LOG_DIR_NAME)
            return _source_key(sibling) in done
        return False

    fresh_logs = [d for d in log_dirs
                  if not source_done(d, done_sources)]
    app_fresh = app is not None \
        and _source_key(app) not in done_sources
    # 後追加ファイルは、移行済みの旧配置からでも
    # ファイル×旧配置ごとに1回だけ試行する
    all_sources = list(log_dirs) + ([app] if app else [])
    late_todo = {
        name for name in _LATE_CONFIG_FILES
        if any(not source_done(d, late_tried.get(name, set()))
               for d in all_sources)}
    if not fresh_logs and not app_fresh and not late_todo:
        return migrated, errors
    # 世代バックアップ（.bak/.bak2/.bak3）も一緒に移す
    # （config.json だけ移って復旧用が旧Logに残らないように）
    names = CONFIG_FILES + tuple(
        f"{name}.bak{suffix}" for name in CONFIG_FILES
        for suffix in ("", "2", "3"))
    for name in names:
        base_name = name.split(".bak")[0]
        is_late = base_name in late_todo
        if not is_late and not fresh_logs and not app_fresh:
            continue
        # 通常ファイルは未移行の旧配置だけ、後追加ファイルは
        # そのファイルで未試行の旧配置だけを見る
        if is_late:
            tried = late_tried.get(base_name, set())
            name_logs = [d for d in log_dirs
                         if not source_done(d, tried)]
            name_app = app if app is not None \
                and not source_done(app, tried) else None
        else:
            name_logs = fresh_logs
            name_app = app if app_fresh else None
        dest = config / name
        if dest.is_dir():
            errors.append(
                f"{name} と同名のフォルダが config にあるため"
                "移行できませんでした")
            continue
        if dest.exists():
            continue
        candidates: list[Path] = []
        # 旧Log側を先に見る（実際に使われていた設定がそちらにある）。
        # brd/BEIDList は旧Logに無ければ exe直下も見る。
        # 作業フォルダ（cwd）は見ない（ポータブル徹底）。
        candidates += [d / name for d in name_logs]
        if name in _APP_DIR_FILES:
            if name_app is not None:
                candidates += [name_app / alt
                               for alt in _APP_DIR_FILES[name]]
            # BEIDList の大文字小文字違いが旧Log側にある場合も拾う
            candidates += [d / alt for d in name_logs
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
        for old in fresh_logs:
            try:
                if _copy_tree_missing(old / name, config / name):
                    migrated.append(name + "/")
                    break
            except OSError as e:
                errors.append(f"{name}/ を移行できませんでした: {e}")
                break
    if not errors:
        # 全件移行できた旧配置だけ記録する。失敗があれば
        # 次回起動で再試行する（記録すると取りこぼす）
        sources = done_sources \
            | {_source_key(d) for d in fresh_logs}
        if app is not None and app_fresh:
            sources.add(_source_key(app))
        late_record = {
            name: sorted(late_tried.get(name, set())
                         | {_source_key(d) for d in all_sources})
            for name in _LATE_CONFIG_FILES}
        marker = config / MIGRATION_MARKER
        tmp = marker.with_name(marker.name + ".tmp")
        try:
            tmp.write_text(json.dumps(
                {"sources": sorted(sources),
                 "late_files": late_record},
                ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, marker)
        except OSError as e:
            errors.append(
                f"移行済み記録を保存できませんでした: {e}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return migrated, errors


def prepare_paths(log_dir: str | Path,
                  config_dir: str | Path | None = None,
                  app_dir: str | Path | None = None,
                  extra_old_log_dirs=(),
                  migrate_legacy: bool = True) -> AppPaths:
    """config/Logs の場所を決め、旧配置から移行して返す。

    config フォルダを作れない場合は旧来どおり log_dir を
    設定置き場として使い、理由を errors に残す（起動は止めない）。
    migrate_legacy=False は追加プロファイル用で、旧配置
    （exe直下・旧Log直下）の設定・状態を一切引き継がない
    （既定プロファイルの中身が漏れないため）。ただし既定
    ログフォルダ自体の Log→Logs 移行は共有ログでも行う
    （設定の中身は移さず、フォルダ名だけ揃えるため）。
    """
    app = (resolve_configured_path(app_dir)
           if app_dir else default_app_dir())
    # 明示指定の相対パスも作業フォルダではなく exe直下基準
    log = resolve_configured_path(log_dir, app)
    config = (resolve_configured_path(config_dir, app)
              if config_dir else app / "config")
    # 旧既定 Log は Logs へ引き継いでから読む。移行元に
    # 既定フォルダが含まれる場合（カスタム指定時の旧既定
    # 等）も同じく揃える
    log, log_notes, log_errors = migrate_default_log_dir(
        log, app, translate_legacy=False)
    extra_logs = []
    for d in extra_old_log_dirs:
        if d:
            resolved, notes, errs = migrate_default_log_dir(
                resolve_configured_path(d, app), app,
                translate_legacy=False)
            extra_logs.append(resolved)
            log_notes += notes
            log_errors += errs
    old_logs = [log, *extra_logs]
    if migrate_legacy:
        migrated, errors = migrate_to_config(
            config, old_logs, app_dir=app)
    else:
        migrated, errors = [], []
        try:
            config.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            errors = [f"configフォルダを作れませんでした: {e}"]
    migrated = log_notes + migrated
    errors = log_errors + errors
    if errors and not config.is_dir():
        # config が作れない環境では設定を失わないよう旧配置で動く
        return AppPaths(app_dir=app, config_dir=log, log_dir=log,
                        migrated=migrated, errors=errors)
    return AppPaths(app_dir=app, config_dir=config, log_dir=log,
                    migrated=migrated, errors=errors)
