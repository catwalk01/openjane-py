"""設定バックアップ — config/ 一式の世代管理（表示なしロジック）。

バックアップは config/backups/ 配下に zip で置く。既定では
認証情報（config.json のパスワード／トークン／メール、
BEIDList.txt、cookies.txt、external_cookies.txt、DPAPI
ストア）を除外する。
暗号化済みのみ含める／平文も含める（非推奨・手動のみ）は
設定で明示選択した場合だけ。ポータブル範囲（config/ 配下）
から出さない。

対象は config/ 配下の設定・状態ファイル一式（config.json、
MenuConfig.ini、keyconf.ini、mouse.dat、jane2ch.brd、NG・
お気に入り・既読・下書き・command.dat・
ImageViewURLReplace.dat、skin/・Sound/ 等）。Logs/ の dat
ログは含めない。backups/ 自身、Susie/（プラグイン本体）、
*.bak*（単体ファイルの世代）、*.tmp は含めない。

世代の種類:
- manual: 手動（ツール→設定バックアップ）
- auto: 設定変更のたびの自動（間引き・上限あり）
- daily / weekly / monthly: 期間ごとに最新を残す世代
- pre-restore: 復元前に退避した現状

復元は manifest の検証（パス・サイズ・sha256）を全部通して
から行い、現状を pre-restore へ退避してから当てる。途中で
失敗したら退避から戻す。バックアップに無い設定ファイルは
復元時に消す（後から足した NG 等が残らないように）。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath

BACKUP_DIR_NAME = "backups"
MANIFEST_NAME = "_openjane_backup.json"
MANIFEST_VERSION = 1

KIND_LABELS = {
    "manual": "手動",
    "auto": "自動（設定変更）",
    "daily": "日次",
    "weekly": "週次",
    "monthly": "月次",
    "pre-restore": "復元前の退避",
}
PERIOD_KINDS = ("daily", "weekly", "monthly")

# 保持世代数の既定。設定で変えられる（1〜100 に寄せる）
DEFAULT_KEEP = {
    "manual": 20,
    "auto": 20,
    "daily": 7,
    "weekly": 4,
    "monthly": 6,
    "pre-restore": 5,
}

# 自動バックアップの発火対象。既読・セッション・下書き・履歴
# 等の「操作のたびに変わる状態」と、板一覧取得で自動更新
# される jane2ch.brd は含めない（含めると閲覧中／起動の
# たびにバックアップし続ける）。内容としては全部入る。
TRIGGER_FILES = frozenset({
    "config.json", "MenuConfig.ini", "keyconf.ini", "mouse.dat",
    "BEIDList.txt", "favorites.json", "video_favorites.json",
    "external_boards.json", "ng.json", "NGnames.txt",
    "NGaddrs.txt", "NGwords.txt", "NGid.txt", "NGEx.txt",
    "NGThread.txt", "NGurls.txt", "NGbe.txt", "ReplaceStr.txt", "AAList.txt",
    "URLExec.dat", "ImageViewURLReplace.dat", "command.dat",
    "SearchEngineList.ini", "brdcustomize.ini", "DeniedSPI.txt",
    "mtoolbar.txt",
})
TRIGGER_DIRS = ("skin",)

_EXCLUDE_DIRS = {BACKUP_DIR_NAME, "Susie", "__pycache__",
                 "import-backups"}
# config がログフォルダと重なった場合（--config-dir 指定や
# フォールバック）でも、ログツリーと既存Janeの BoardDB.db
# （サイドカー含む）を読み・上書き・削除しないための除外。
# 直下の 2ch/・VwCache/ と、どこにあっても BoardDB.db*・
# 自前DB・検索索引は設定ではない
_LOG_TREE_DIRS_FOLDED = {"2ch", "vwcache"}
_LOG_DB_PREFIXES = ("boarddb.db", "openjaneboard.db",
                    "search.db")
_EXCLUDE_DIRS_FOLDED = {d.casefold() for d in _EXCLUDE_DIRS}
# 移行マーカーはこの環境固有（旧配置の絶対パス入り）。
# バックアップへ入れず、復元でも消さない（消すと旧配置
# からの移行が再実行され、消した設定が復活する）
_PRESERVE_FILES = {".migrated-v1"}
_NAME_RE = re.compile(
    r"^openjane-config-(manual|auto|daily|weekly|monthly|"
    r"pre-restore)-(\d{8})-(\d{6})(?:-(\d+))?\.zip$")


class BackupError(Exception):
    """理由表示つきで止めるバックアップ／復元の失敗。"""


@dataclass
class BackupInfo:
    path: Path
    kind: str
    created_at: datetime | None
    size: int = 0
    file_count: int | None = None
    broken_reason: str = ""
    # 認証情報の扱い: excluded / encrypted / plain / legacy-plain
    credential_mode: str = ""
    credentials_stripped: bool = False

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


@dataclass
class RestoreResult:
    restored: BackupInfo
    pre_restore: BackupInfo | None = None
    removed: list[str] = field(default_factory=list)
    # included / stripped_preserved / decrypt_failed / none
    credential_status: str = "none"
    credential_message: str = ""


def backup_dir(config_dir: str | Path) -> Path:
    return Path(config_dir) / BACKUP_DIR_NAME


def sanitize_keep(value, kind: str) -> int:
    default = DEFAULT_KEEP.get(kind, 10)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    if isinstance(value, float) and not (
            value == value and abs(value) != float("inf")):
        return default  # NaN / Infinity
    return max(1, min(100, int(value)))


def sanitize_keep_map(values: dict | None) -> dict:
    values = values or {}
    return {kind: sanitize_keep(values.get(kind), kind)
            for kind in DEFAULT_KEEP}


def _is_excluded_file(name: str) -> bool:
    lower = name.casefold()
    return lower.endswith((".tmp", ".restore-tmp")) \
        or ".bak" in lower \
        or lower.startswith(_LOG_DB_PREFIXES)


def collect_config_files(config_dir: str | Path) -> list[Path]:
    """バックアップ対象の相対パス一覧（posix 形式でソート）。"""
    root = Path(config_dir)
    found: list[Path] = []
    if not root.is_dir():
        return found
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        # 直下の backups/Susie は丸ごと対象外。シンボリック
        # リンクのフォルダは辿らない（外のファイルを拾わない）
        dirnames[:] = [
            d for d in dirnames
            if not (rel_dir == Path(".")
                    and d.casefold() in _EXCLUDE_DIRS_FOLDED)
            and not (rel_dir == Path(".")
                     and d.casefold() in _LOG_TREE_DIRS_FOLDED)
            and d.casefold() != "__pycache__"
            and not (Path(dirpath) / d).is_symlink()]
        for name in filenames:
            if _is_excluded_file(name) or (
                    rel_dir == Path(".")
                    and name in _PRESERVE_FILES):
                continue
            path = Path(dirpath) / name
            if path.is_symlink():
                continue
            found.append(path.relative_to(root))
    return sorted(found, key=lambda p: p.as_posix())


def trigger_fingerprint(config_dir: str | Path) -> tuple:
    """設定変更の検知用指紋（対象ファイルの大きさ・更新時刻）。"""
    root = Path(config_dir)
    items = []
    for name in sorted(TRIGGER_FILES):
        path = root / name
        try:
            st = path.stat()
        except OSError:
            items.append((name, None))
        else:
            items.append((name, st.st_size, st.st_mtime_ns))
    for dirname in TRIGGER_DIRS:
        base = root / dirname
        if not base.is_dir():
            items.append((dirname + "/", None))
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if not (Path(dirpath) / d).is_symlink()]
            for name in sorted(filenames):
                path = Path(dirpath) / name
                if path.is_symlink() or _is_excluded_file(name):
                    continue
                try:
                    st = path.stat()
                except OSError:
                    continue
                items.append((path.relative_to(root).as_posix(),
                              st.st_size, st.st_mtime_ns))
    return tuple(items)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _unique_path(folder: Path, kind: str, now: datetime) -> Path:
    stamp = now.strftime("%Y%m%d-%H%M%S")
    candidate = folder / f"openjane-config-{kind}-{stamp}.zip"
    suffix = 2
    while candidate.exists():
        candidate = folder / (
            f"openjane-config-{kind}-{stamp}-{suffix}.zip")
        suffix += 1
    return candidate


def _credential_payload(root: Path, files: list[Path]) -> dict:
    """現在の認証情報を集める（暗号化して入れる場合用）。"""
    import base64 as _b64
    payload: dict = {"fields": {}, "files": {}}
    config_path = root / "config.json"
    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(
                encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if isinstance(data, dict):
            from .credentials import extract_credentials
            payload["fields"] = extract_credentials(data)
    # DPAPI ストアが正の場合は中身を移し替える
    from .credentials import CredentialError, load_store
    try:
        stored = load_store(root)
    except CredentialError:
        stored = None
    if stored:
        if stored.get("fields"):
            payload["fields"] = stored["fields"]
        if stored.get("be_accounts"):
            payload["be_accounts"] = stored["be_accounts"]
    from .credentials import is_credential_file
    for rel in files:
        if is_credential_file(rel.name) \
                and rel.name.casefold() != "credentials.dpapi":
            try:
                payload["files"][rel.as_posix()] = _b64.b64encode(
                    (root / rel).read_bytes()).decode("ascii")
            except OSError:
                pass
    return payload


def create_backup(config_dir: str | Path, kind: str,
                  now: datetime | None = None,
                  credential_policy: str = "exclude",
                  allow_plain: bool = False) -> BackupInfo:
    """config/ 一式を zip へ固める。失敗は BackupError（理由付き）。"""
    if kind not in KIND_LABELS:
        raise BackupError(f"不明なバックアップ種別です: {kind}")
    root = Path(config_dir)
    now = now or datetime.now()
    folder = backup_dir(root)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise BackupError(
            f"バックアップフォルダを作れませんでした: {e}") from e
    from .credentials import (BACKUP_ENTRY_NAME, CredentialError,
                              encode_payload, is_credential_file,
                              mask_config_data,
                              sanitize_backup_policy)
    policy = sanitize_backup_policy(credential_policy)
    # 平文入りは手動＋明示確認（allow_plain）だけ。自動・
    # 期間・退避は安全側（除外）へ倒す
    if policy == "plain" and not (kind == "manual" and allow_plain):
        policy = "exclude"
    files = collect_config_files(root)
    entries = []
    payloads: list[tuple[str, bytes]] = []
    stripped: list[str] = []
    for rel in files:
        name = rel.as_posix()
        if policy != "plain" and is_credential_file(rel.name):
            stripped.append(name)
            continue
        try:
            data = (root / rel).read_bytes()
        except OSError as e:
            raise BackupError(
                f"{name} を読めませんでした: {e}") from e
        if policy != "plain" and name == "config.json":
            try:
                parsed = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                parsed = None
            if isinstance(parsed, dict):
                data = json.dumps(mask_config_data(parsed),
                                  ensure_ascii=False,
                                  indent=2).encode("utf-8")
        entries.append({"path": name, "size": len(data),
                        "sha256": _sha256(data)})
        payloads.append((name, data))
    credential_mode = "plain" if policy == "plain" else "excluded"
    encryption_note = ""
    if policy == "encrypted":
        try:
            blob = encode_payload(_credential_payload(root, files))
        except CredentialError as e:
            # 暗号化できない環境では平文へ落とさず除外する
            encryption_note = str(e)
        else:
            entries.append({"path": BACKUP_ENTRY_NAME,
                            "size": len(blob),
                            "sha256": _sha256(blob)})
            payloads.append((BACKUP_ENTRY_NAME, blob))
            credential_mode = "encrypted"
    manifest = {
        "version": MANIFEST_VERSION,
        "kind": kind,
        "created_at": now.isoformat(timespec="seconds"),
        "files": entries,
        # 後方互換の追加メタデータ（旧版は無視する）
        "credentials_stripped": credential_mode == "excluded",
        "credential_mode": credential_mode,
        "stripped_files": stripped,
    }
    if encryption_note:
        manifest["credential_encryption_unavailable"] = \
            encryption_note
    target = _unique_path(folder, kind, now)
    tmp = folder / (target.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w",
                             zipfile.ZIP_DEFLATED) as zf:
            for name, data in payloads:
                zf.writestr(name, data)
            zf.writestr(MANIFEST_NAME, json.dumps(
                manifest, ensure_ascii=False, indent=2))
        # 書き終えた zip が読めることを確認してから確定する
        with zipfile.ZipFile(tmp) as zf:
            bad = zf.testzip()
        if bad is not None:
            raise BackupError(f"バックアップの検証に失敗しました: {bad}")
        os.replace(tmp, target)
    except BackupError:
        tmp.unlink(missing_ok=True)
        raise
    except (OSError, zipfile.BadZipFile) as e:
        tmp.unlink(missing_ok=True)
        raise BackupError(
            f"バックアップを保存できませんでした: {e}") from e
    return BackupInfo(path=target, kind=kind, created_at=now,
                      size=target.stat().st_size,
                      file_count=len(entries),
                      credential_mode=credential_mode,
                      credentials_stripped=(
                          credential_mode == "excluded"))


def _parse_name(path: Path) -> tuple[str, datetime | None] | None:
    match = _NAME_RE.match(path.name)
    if not match:
        return None
    try:
        created = datetime.strptime(
            match.group(2) + match.group(3), "%Y%m%d%H%M%S")
    except ValueError:
        created = None
    return match.group(1), created


def _read_manifest(path: Path) -> dict:
    try:
        with zipfile.ZipFile(path) as zf:
            raw = zf.read(MANIFEST_NAME)
    except KeyError as e:
        raise BackupError("manifest がありません"
                          "（このアプリのバックアップではない可能性）") from e
    except (OSError, zipfile.BadZipFile) as e:
        raise BackupError(f"zip を読めません: {e}") from e
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise BackupError(f"manifest が壊れています: {e}") from e
    if not isinstance(manifest, dict) \
            or manifest.get("version") != MANIFEST_VERSION \
            or not isinstance(manifest.get("files"), list):
        raise BackupError("manifest の形式が想定と違います")
    return manifest


def list_backups(config_dir: str | Path) -> list[BackupInfo]:
    """世代一覧（新しい順）。壊れたものも理由付きで含める。"""
    folder = backup_dir(config_dir)
    infos: list[BackupInfo] = []
    if not folder.is_dir():
        return infos
    for path in folder.iterdir():
        if not path.is_file() or path.is_symlink():
            continue
        parsed = _parse_name(path)
        if parsed is None:
            continue
        kind, created = parsed
        info = BackupInfo(path=path, kind=kind, created_at=created)
        try:
            info.size = path.stat().st_size
        except OSError as e:
            info.broken_reason = f"読めません: {e}"
            infos.append(info)
            continue
        try:
            manifest = _read_manifest(path)
        except BackupError as e:
            info.broken_reason = str(e)
        else:
            info.file_count = len(manifest["files"])
            mode = manifest.get("credential_mode")
            if isinstance(mode, str) and mode:
                info.credential_mode = mode
                info.credentials_stripped = bool(
                    manifest.get("credentials_stripped"))
            else:
                # メタデータの無い旧世代は平文入りの可能性
                info.credential_mode = "legacy-plain"
            stamp = manifest.get("created_at")
            if isinstance(stamp, str):
                try:
                    parsed_stamp = datetime.fromisoformat(stamp)
                    if parsed_stamp.tzinfo is not None:
                        parsed_stamp = parsed_stamp.astimezone(
                        ).replace(tzinfo=None)
                    info.created_at = parsed_stamp
                except ValueError:
                    pass
        infos.append(info)
    def _suffix(info):
        match = _NAME_RE.match(info.path.name)
        return int(match.group(4)) if match and match.group(4) else 1
    infos.sort(key=lambda i: (i.created_at or datetime.min,
                              _suffix(i), i.path.name),
               reverse=True)
    return infos


def prune_backups(config_dir: str | Path,
                  keep: dict | None = None,
                  protect=()) -> list[Path]:
    """種類ごとに保持世代数を超えた古い分を消す。"""
    keep_map = sanitize_keep_map(keep)
    removed: list[Path] = []
    by_kind: dict[str, list[BackupInfo]] = {}
    for info in list_backups(config_dir):
        by_kind.setdefault(info.kind, []).append(info)
    protected = {Path(p).resolve() for p in protect}
    for kind, infos in by_kind.items():
        # 壊れた世代は保持数に数えない（最新が壊れていると
        # 正常な旧世代まで消えてしまう）。壊れた世代は
        # 理由を見られるよう最新1件だけ残して消す
        limit = keep_map.get(kind, 10)
        valid = [i for i in infos if not i.broken_reason]
        broken = [i for i in infos if i.broken_reason]
        for info in valid[limit:] + broken[1:]:
            if info.path.resolve() in protected:
                continue
            try:
                info.path.unlink()
            except OSError:
                continue
            removed.append(info.path)
    return removed


def period_key(kind: str, when: datetime) -> str:
    if kind == "daily":
        return when.strftime("%Y-%m-%d")
    if kind == "weekly":
        iso = when.isocalendar()
        return f"{iso[0]}-W{iso[1]:02d}"
    if kind == "monthly":
        return when.strftime("%Y-%m")
    raise BackupError(f"期間世代ではない種別です: {kind}")


def ensure_periodic_backups(
        config_dir: str | Path, now: datetime | None = None,
        keep: dict | None = None,
        credential_policy: str = "exclude") -> list[BackupInfo]:
    """日次・週次・月次で、今の期間の世代が無ければ作る。

    起動時・設定変更時・日付が変わったときに呼ぶ想定。
    """
    now = now or datetime.now()
    existing = {(info.kind, period_key(info.kind, info.created_at))
                for info in list_backups(config_dir)
                if info.kind in PERIOD_KINDS and info.created_at
                and not info.broken_reason}
    created: list[BackupInfo] = []
    for kind in PERIOD_KINDS:
        if (kind, period_key(kind, now)) in existing:
            continue
        created.append(create_backup(
            config_dir, kind, now=now,
            credential_policy=credential_policy))
    if created:
        prune_backups(config_dir, keep)
    return created


def _validate_entry_name(name: str) -> str:
    """zip 内パスの安全性（絶対パス・..・backups/Susie 混入）。"""
    if not name or "\\" in name:
        raise BackupError(f"不正なパスが含まれています: {name!r}")
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts \
            or "." in pure.parts:
        raise BackupError(f"不正なパスが含まれています: {name!r}")
    if pure.parts and pure.parts[0].casefold() \
            in _EXCLUDE_DIRS_FOLDED | _LOG_TREE_DIRS_FOLDED:
        raise BackupError(
            f"復元対象外のパスが含まれています: {name!r}")
    from .credentials import BACKUP_ENTRY_NAME
    if pure.as_posix() == BACKUP_ENTRY_NAME:
        return pure.as_posix()
    if pure.as_posix() in _PRESERVE_FILES \
            or _is_excluded_file(pure.name):
        raise BackupError(
            f"復元対象外のファイルが含まれています: {name!r}")
    return pure.as_posix()


def _load_validated(path: Path) -> tuple[dict, dict[str, bytes]]:
    """manifest と全ファイルの検証を通した中身を返す。"""
    manifest = _read_manifest(path)
    expected: dict[str, dict] = {}
    for entry in manifest["files"]:
        if not isinstance(entry, dict) \
                or not isinstance(entry.get("path"), str):
            raise BackupError("manifest のファイル一覧が壊れています")
        name = _validate_entry_name(entry["path"])
        if name in expected:
            raise BackupError(f"manifest に重複があります: {name}")
        expected[name] = entry
    payloads: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if len(names) != len(set(names)):
                raise BackupError("zip 内に重複ファイルがあります")
            extra = [n for n in names
                     if n != MANIFEST_NAME and n not in expected]
            if extra:
                raise BackupError(
                    "manifest に無いファイルが含まれています: "
                    + ", ".join(extra[:3]))
            missing = [n for n in expected if n not in names]
            if missing:
                raise BackupError(
                    "manifest のファイルが zip にありません: "
                    + ", ".join(missing[:3]))
            for name, entry in expected.items():
                data = zf.read(name)
                if len(data) != entry.get("size") \
                        or _sha256(data) != entry.get("sha256"):
                    raise BackupError(
                        f"{name} が manifest と一致しません"
                        "（壊れている可能性）")
                payloads[name] = data
    except BackupError:
        raise
    except (OSError, zipfile.BadZipFile, RuntimeError) as e:
        raise BackupError(f"zip を読めません: {e}") from e
    return manifest, payloads


def _apply_payloads(root: Path,
                    payloads: dict[str, bytes],
                    preserve: frozenset = frozenset()) -> list[str]:
    """検証済み中身を config/ へ当て、余分な設定を消す。"""
    removed: list[str] = []
    for name, data in payloads.items():
        target = root / Path(*PurePosixPath(name).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".restore-tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
    for rel in collect_config_files(root):
        if rel.as_posix() not in payloads \
                and rel.as_posix().casefold() not in preserve:
            (root / rel).unlink()
            removed.append(rel.as_posix())
    # 空になったフォルダ（skin の旧サブフォルダ等）を畳む。
    # backups/Susie は触らない
    for dirpath, dirnames, _filenames in os.walk(root, topdown=False):
        rel = Path(dirpath).relative_to(root)
        if rel == Path(".") or rel.parts[0].casefold() \
                in _EXCLUDE_DIRS_FOLDED | _LOG_TREE_DIRS_FOLDED:
            continue
        try:
            Path(dirpath).rmdir()
        except OSError:
            pass
    return removed


def _current_credential_files(root: Path) -> dict[str, bytes]:
    from .credentials import is_credential_file
    found = {}
    for rel in collect_config_files(root):
        if is_credential_file(rel.name):
            try:
                found[rel.as_posix()] = (root / rel).read_bytes()
            except OSError:
                pass
    return found


def restore_backup(config_dir: str | Path, backup_path: str | Path,
                   now: datetime | None = None,
                   keep: dict | None = None,
                   credential_policy: str = "exclude") -> RestoreResult:
    """世代を復元する。現状は pre-restore へ退避してから当てる。

    認証情報の扱い:
    - 除外世代: 現在の認証情報を保持する（不在をエラーにしない）
    - 暗号化世代: 復号できれば当てる。失敗したら非秘匿設定
      だけ復元し、認証情報は再入力待ちへ縮退する
    - 平文／旧世代: そのまま当てる
    ZIP破損・hash不一致は検証段階で止め、config を変更しない。
    """
    root = Path(config_dir)
    path = Path(backup_path)
    if not path.is_file():
        raise BackupError(f"バックアップが見つかりません: {path.name}")
    manifest, payloads = _load_validated(path)
    from .credentials import (BACKUP_ENTRY_NAME, CredentialError,
                              decode_payload, extract_credentials,
                              is_credential_file)
    mode = manifest.get("credential_mode")
    if not isinstance(mode, str) or not mode:
        mode = "legacy-plain"
    current_files = _current_credential_files(root)
    current_fields: dict = {}
    config_path = root / "config.json"
    if config_path.is_file():
        try:
            parsed = json.loads(config_path.read_text(
                encoding="utf-8"))
        except (OSError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            current_fields = extract_credentials(parsed)
    # 退避は現在のポリシー（平文は自動で作らない）
    now = now or datetime.now()
    pre = create_backup(root, "pre-restore", now=now,
                        credential_policy=credential_policy)
    prune_backups(root, keep, protect=(path, pre.path))

    apply_payloads = dict(payloads)
    blob = apply_payloads.pop(BACKUP_ENTRY_NAME, None)
    preserve: set[str] = set()
    pending_store = None
    credential_status = "none"
    credential_message = ""
    if mode == "excluded" or manifest.get("credentials_stripped"):
        # 除外されて未復元: 現在の認証情報をそのまま残す
        preserve = {name.casefold() for name in current_files}
        credential_status = "stripped_preserved"
        credential_message = (
            "この世代は認証情報を除外して保存されていたため、"
            "認証情報は現在のものを保持しました")
        raw = apply_payloads.get("config.json")
        if raw is not None and current_fields:
            try:
                restored_cfg = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                restored_cfg = None
            if isinstance(restored_cfg, dict):
                restored_cfg.update({
                    k: v for k, v in current_fields.items()
                    if v or k in restored_cfg})
                apply_payloads["config.json"] = json.dumps(
                    restored_cfg, ensure_ascii=False,
                    indent=2).encode("utf-8")
    elif mode == "encrypted" and blob is not None:
        try:
            payload = decode_payload(blob)
        except CredentialError as e:
            # 復号失敗で未復元: 非秘匿設定だけ当て、認証情報
            # ファイルは消して再入力待ちにする
            credential_status = "decrypt_failed"
            credential_message = (
                f"認証情報を復号できなかったため未復元です"
                f"（再入力してください）: {e}")
        else:
            import base64 as _b64
            credential_status = "included"
            credential_message = "暗号化済み認証情報を復元しました"
            fields = payload.get("fields") or {}
            raw = apply_payloads.get("config.json")
            if raw is not None and isinstance(fields, dict):
                try:
                    restored_cfg = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    restored_cfg = None
                if isinstance(restored_cfg, dict):
                    # 保存ポリシーが平文のときだけ config へ戻し、
                    # それ以外は DPAPI ストアへ移す
                    storage = restored_cfg.get("credential_storage")
                    if storage == "plain":
                        restored_cfg.update(fields)
                    else:
                        # 適用で消されないよう、適用後に書く
                        pending_store = payload
                        restored_cfg["credential_storage"] = "os"
                    apply_payloads["config.json"] = json.dumps(
                        restored_cfg, ensure_ascii=False,
                        indent=2).encode("utf-8")
            for name, encoded in (payload.get("files")
                                  or {}).items():
                if is_credential_file(Path(name).name) \
                        and "/" not in name:
                    try:
                        apply_payloads[name] = _b64.b64decode(
                            encoded, validate=True)
                    except Exception:
                        pass
    elif mode in ("plain", "legacy-plain"):
        credential_status = "included"
        credential_message = (
            "この世代には認証情報が平文で含まれていました"
            if mode == "legacy-plain" else
            "平文の認証情報を復元しました")
    try:
        removed = _apply_payloads(root, apply_payloads,
                                  preserve=frozenset(preserve))
        if pending_store is not None:
            from .credentials import save_store
            try:
                save_store(root, pending_store)
            except (CredentialError, OSError) as e:
                credential_status = "decrypt_failed"
                credential_message = (
                    "認証情報を保存できなかったため"
                    f"未復元です（再入力してください）: {e}")
        if credential_status == "decrypt_failed":
            # 旧認証情報を残さない（再入力待ちへ縮退）
            for name in current_files:
                try:
                    (root / name).unlink(missing_ok=True)
                except OSError:
                    pass
    except OSError as e:
        try:
            _manifest, pre_payloads = _load_validated(pre.path)
            pre_payloads.pop(BACKUP_ENTRY_NAME, None)
            # 退避が除外世代でも、保持していた認証情報は戻す
            for name, data in current_files.items():
                pre_payloads.setdefault(name, data)
            _apply_payloads(root, pre_payloads)
        except (BackupError, OSError) as rollback_error:
            raise BackupError(
                f"復元に失敗し、退避からの巻き戻しも失敗しました: "
                f"{e} / {rollback_error}"
                f"（退避: {pre.path.name}）") from e
        raise BackupError(
            f"復元に失敗したため現状へ戻しました: {e}") from e
    kind = manifest.get("kind")
    if kind not in KIND_LABELS:
        parsed = _parse_name(path)
        kind = parsed[0] if parsed else "manual"
    created = None
    stamp = manifest.get("created_at")
    if isinstance(stamp, str):
        try:
            created = datetime.fromisoformat(stamp)
            if created.tzinfo is not None:
                created = created.astimezone().replace(tzinfo=None)
        except ValueError:
            created = None
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    info = BackupInfo(path=path, kind=kind, created_at=created,
                      size=size, file_count=len(payloads),
                      credential_mode=mode,
                      credentials_stripped=bool(
                          manifest.get("credentials_stripped")))
    return RestoreResult(restored=info, pre_restore=pre,
                         removed=removed,
                         credential_status=credential_status,
                         credential_message=credential_message)


def legacy_plaintext_backups(
        config_dir: str | Path) -> list[BackupInfo]:
    """平文入り可能性のある旧世代／平文世代の一覧。"""
    return [info for info in list_backups(config_dir)
            if info.credential_mode in ("legacy-plain", "plain")
            and not info.broken_reason]


