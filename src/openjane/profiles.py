"""プロファイル分離 — 設定・状態を用途ごとに分ける。

配置（ポータブル、実行ファイル直下）::

    <exe>/config/                    既定プロファイル（従来どおり）
    <exe>/profiles/profiles.json     プロファイル一覧・前回・起動時選択
    <exe>/profiles/<id>/config/      追加プロファイルの設定・状態
    <exe>/profiles/<id>/Logs/         「ログも分ける」で作った場合だけ
    <exe>/Logs/                      既定のログ（プロファイル間で共有）

既存の config/ はそのまま既定プロファイルとして引き継ぐので、
アップデートで設定が移ったり消えたりしない。追加プロファイル
には旧配置（exe直下・旧Log直下）からの移行を一切行わない
（既定プロファイルのアカウント・お気に入り等が漏れないため）。

ログは既定で共有する（dat を二重に持たず、既読・お気に入り・
NG・下書き・履歴・Cookie・BE 等の設定・状態だけが分かれる）。
作成時に「ログも分ける」を選ぶと、そのプロファイルの
config.json の log_dir_path が profiles/<id>/Logs を指し、
dat・検索索引・画像キャッシュも分かれる。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PROFILE_ID = "default"
DEFAULT_PROFILE_NAME = "既定"
PROFILES_DIR_NAME = "profiles"
REGISTRY_NAME = "profiles.json"
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_RESERVED_IDS = {DEFAULT_PROFILE_ID, "config", "log", "logs",
                 "profiles"}
_MAX_NAME = 64

# 「現在の設定をコピー」で引き継ぐ見た目・操作系ファイル。
# お気に入り・NG・下書き・履歴・Cookie・BEIDList・既読・
# セッションはプロファイルを分ける意味そのものなので写さない。
COPY_FILES = (
    "MenuConfig.ini", "keyconf.ini", "mouse.dat", "mtoolbar.txt",
    "brdcustomize.ini", "ReplaceStr.txt", "AAList.txt",
    "ImageViewURLReplace.dat", "command.dat", "URLExec.dat",
    "SearchEngineList.ini",
)
# config.json から写さないキー（認証・接続先・ログ置き場）。
# ログ置き場を写すと、ログ分離した元プロファイルのログを
# 新プロファイルが共有してしまう。
_SENSITIVE_KEYS = {
    "account_id", "account_password", "session_id",
    "be_mail", "be_password", "be_last_mail",
    "be_last_occurrence",
    "credential_storage", "backup_credential_policy",
    "external_cookie_persist",
    "proxy_url", "log_dir_path",
}


class ProfileError(Exception):
    """理由表示つきで止めるプロファイル操作の失敗。"""


@dataclass
class Profile:
    id: str
    name: str

    @property
    def is_default(self) -> bool:
        return self.id == DEFAULT_PROFILE_ID


@dataclass
class ProfileRegistry:
    profiles: list[Profile] = field(default_factory=list)
    last_profile: str = DEFAULT_PROFILE_ID
    ask_on_startup: bool = False
    error: str = ""


def validate_profile_name(name: str) -> str:
    cleaned = " ".join(str(name or "").split())
    if not cleaned:
        raise ProfileError("プロファイル名を入力してください")
    if len(cleaned) > _MAX_NAME:
        raise ProfileError(
            f"プロファイル名は{_MAX_NAME}文字以内にしてください")
    if any(ord(ch) < 0x20 for ch in cleaned):
        raise ProfileError("プロファイル名に制御文字は使えません")
    return cleaned


def _slug(name: str) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return ascii_part[:32].strip("-")


class ProfileStore:
    """exe直下 profiles/profiles.json の読み書きと実フォルダ操作。"""

    def __init__(self, app_dir: str | Path):
        self.app_dir = Path(app_dir)
        self.profiles_dir = self.app_dir / PROFILES_DIR_NAME
        self.registry_path = self.profiles_dir / REGISTRY_NAME

    # --- 配置 ---
    def profile_dir(self, profile_id: str) -> Path:
        return self.profiles_dir / profile_id

    def config_dir_for(self, profile: Profile) -> Path:
        if profile.is_default:
            return self.app_dir / "config"
        return self.profile_dir(profile.id) / "config"

    def log_dir_for(self, profile: Profile) -> Path:
        """「ログも分ける」プロファイルのログ置き場。"""
        return self.profile_dir(profile.id) / "Logs"

    # --- 読み込み ---
    def load(self) -> ProfileRegistry:
        """壊れた一覧でも起動を止めず、既定だけで返す（理由付き）。"""
        registry = ProfileRegistry(
            profiles=[Profile(DEFAULT_PROFILE_ID,
                              DEFAULT_PROFILE_NAME)])
        if not self.registry_path.exists():
            return registry
        try:
            data = json.loads(
                self.registry_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError,
                json.JSONDecodeError) as e:
            registry.error = (
                f"プロファイル一覧を読めませんでした: {e}")
            return registry
        if not isinstance(data, dict):
            registry.error = "プロファイル一覧の形式が壊れています"
            return registry
        default_name = data.get("default_name")
        if isinstance(default_name, str) and default_name.strip():
            try:
                registry.profiles[0].name = validate_profile_name(
                    default_name)
            except ProfileError:
                pass
        seen_ids = {DEFAULT_PROFILE_ID}
        seen_names = {registry.profiles[0].name.casefold()}
        raw = data.get("profiles")
        if isinstance(raw, list):
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                pid = entry.get("id")
                name = entry.get("name")
                if not isinstance(pid, str) \
                        or not _ID_RE.match(pid) \
                        or pid in _RESERVED_IDS \
                        or pid in seen_ids \
                        or not isinstance(name, str):
                    continue
                try:
                    name = validate_profile_name(name)
                except ProfileError:
                    continue
                if name.casefold() in seen_names:
                    continue
                seen_ids.add(pid)
                seen_names.add(name.casefold())
                registry.profiles.append(Profile(pid, name))
        last = data.get("last_profile")
        if isinstance(last, str) and any(
                p.id == last for p in registry.profiles):
            registry.last_profile = last
        registry.ask_on_startup = data.get("ask_on_startup") is True
        return registry

    def save(self, registry: ProfileRegistry) -> None:
        if registry.error:
            # 壊れた一覧を「既定だけ」の内容で上書きすると、
            # 実フォルダが残っている追加プロファイルが一覧
            # から消えて孤児になる。作成・名前変更・切替記憶
            # 等の保存は止め、理由を伝える（起動自体は既定で
            # 開く従来通り。直すか退避すれば再び使える）
            raise ProfileError(
                "プロファイル一覧が壊れているため保存を"
                f"止めました（{registry.error}）。"
                "profiles/profiles.json を直すか退避してから"
                "再起動してください")
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        default = next(
            (p for p in registry.profiles if p.is_default), None)
        data = {
            "version": 1,
            "default_name": default.name if default
            else DEFAULT_PROFILE_NAME,
            "last_profile": registry.last_profile,
            "ask_on_startup": bool(registry.ask_on_startup),
            "profiles": [
                {"id": p.id, "name": p.name}
                for p in registry.profiles if not p.is_default],
        }
        tmp = self.registry_path.with_name(
            self.registry_path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(
                data, ensure_ascii=False, indent=2),
                encoding="utf-8")
            os.replace(tmp, self.registry_path)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise ProfileError(
                f"プロファイル一覧を保存できませんでした: {e}") from e

    def find(self, registry: ProfileRegistry,
             query: str) -> Profile | None:
        """ID でも表示名でも引ける（コマンドライン指定用）。"""
        wanted = str(query or "").strip()
        if not wanted:
            return None
        for profile in registry.profiles:
            if profile.id == wanted:
                return profile
        folded = wanted.casefold()
        for profile in registry.profiles:
            if profile.name.casefold() == folded:
                return profile
        return None

    # --- 作成・名前変更・削除 ---
    def _new_id(self, registry: ProfileRegistry, name: str) -> str:
        base = _slug(name) or "profile"
        taken = {p.id for p in registry.profiles}
        candidate = base
        while candidate in taken or candidate in _RESERVED_IDS \
                or self.profile_dir(candidate).exists():
            candidate = f"{base}-{uuid.uuid4().hex[:8]}"
        return candidate

    def create(self, registry: ProfileRegistry, name: str, *,
               copy_from_config: str | Path | None = None,
               separate_log: bool = False) -> Profile:
        cleaned = validate_profile_name(name)
        if any(p.name.casefold() == cleaned.casefold()
               for p in registry.profiles):
            raise ProfileError(
                f"「{cleaned}」というプロファイルは既にあります")
        profile = Profile(self._new_id(registry, cleaned), cleaned)
        folder = self.profile_dir(profile.id)
        config = self.config_dir_for(profile)
        try:
            config.mkdir(parents=True, exist_ok=False)
            self._write_migration_marker(config)
            if copy_from_config:
                self._copy_settings(Path(copy_from_config), config)
            if separate_log:
                self._set_log_dir_path(profile, config)
                self.log_dir_for(profile).mkdir(
                    parents=True, exist_ok=True)
            registry.profiles.append(profile)
            self.save(registry)
        except ProfileError:
            registry.profiles = [
                p for p in registry.profiles if p.id != profile.id]
            shutil.rmtree(folder, ignore_errors=True)
            raise
        except OSError as e:
            registry.profiles = [
                p for p in registry.profiles if p.id != profile.id]
            shutil.rmtree(folder, ignore_errors=True)
            raise ProfileError(
                f"プロファイルを作れませんでした: {e}") from e
        return profile

    def _write_migration_marker(self, config: Path) -> None:
        """旧配置フォールバック（BEIDList等）を見ない印。

        追加プロファイルは旧配置から何も引き継がないので、
        移行済みとして記録し、exe直下・旧Log直下の旧ファイルが
        後から拾われないようにする。
        """
        from .paths import MIGRATION_MARKER
        marker = config / MIGRATION_MARKER
        if not marker.exists():
            marker.write_text(json.dumps(
                {"sources": [], "late_files": {}},
                ensure_ascii=False, indent=2), encoding="utf-8")

    def ensure_config(self, profile: Profile) -> Path:
        config = self.config_dir_for(profile)
        config.mkdir(parents=True, exist_ok=True)
        if not profile.is_default:
            self._write_migration_marker(config)
        return config

    def _copy_settings(self, source: Path, config: Path) -> None:
        for name in COPY_FILES:
            src = source / name
            if src.is_file() and not src.is_symlink():
                shutil.copy2(src, config / name)
        skin = source / "skin"
        if skin.is_dir() and not skin.is_symlink():
            shutil.copytree(
                skin, config / "skin",
                ignore=shutil.ignore_patterns(
                    "backups", "__pycache__", "*.tmp"))
        raw = source / "config.json"
        if raw.is_file():
            try:
                data = json.loads(raw.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError,
                    json.JSONDecodeError):
                data = None
            if isinstance(data, dict):
                from .credentials import mask_config_data
                cleaned = {k: v for k, v in
                           mask_config_data(data).items()
                           if k not in _SENSITIVE_KEYS}
                (config / "config.json").write_text(json.dumps(
                    cleaned, ensure_ascii=False, indent=2),
                    encoding="utf-8")

    def _set_log_dir_path(self, profile: Profile,
                          config: Path) -> None:
        path = config / "config.json"
        data = {}
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, UnicodeDecodeError,
                    json.JSONDecodeError):
                data = {}
        # 相対パスは exe直下基準で解決される（paths.py）
        data["log_dir_path"] = (
            f"{PROFILES_DIR_NAME}/{profile.id}/Logs")
        path.write_text(json.dumps(
            data, ensure_ascii=False, indent=2), encoding="utf-8")

    def rename(self, registry: ProfileRegistry, profile_id: str,
               new_name: str) -> Profile:
        cleaned = validate_profile_name(new_name)
        target = next((p for p in registry.profiles
                       if p.id == profile_id), None)
        if target is None:
            raise ProfileError("そのプロファイルは見つかりません")
        if any(p.id != profile_id
               and p.name.casefold() == cleaned.casefold()
               for p in registry.profiles):
            raise ProfileError(
                f"「{cleaned}」というプロファイルは既にあります")
        old = target.name
        target.name = cleaned
        try:
            self.save(registry)
        except ProfileError:
            target.name = old
            raise
        return target

    def delete(self, registry: ProfileRegistry, profile_id: str,
               current_id: str) -> Profile:
        target = next((p for p in registry.profiles
                       if p.id == profile_id), None)
        if target is None:
            raise ProfileError("そのプロファイルは見つかりません")
        if target.is_default:
            raise ProfileError(
                "既定プロファイル（config/）は削除できません")
        if profile_id == current_id:
            raise ProfileError(
                "使用中のプロファイルは削除できません。"
                "別のプロファイルへ切り替えてから削除してください")
        folder = self.profile_dir(profile_id)
        # 一覧のIDは検証済みだが、手編集で profiles/ の外を
        # 指す形になっていないか最後にも確認する
        try:
            resolved = folder.resolve()
            base = self.profiles_dir.resolve()
            resolved.relative_to(base)
        except (OSError, ValueError) as e:
            raise ProfileError(
                "プロファイルフォルダの場所が不正なため"
                "削除を止めました") from e
        if folder.is_symlink():
            raise ProfileError(
                "プロファイルフォルダがリンクのため"
                "削除を止めました（手動で確認してください）")
        try:
            if folder.exists():
                shutil.rmtree(folder)
        except OSError as e:
            raise ProfileError(
                f"プロファイルフォルダを削除できませんでした: {e}"
            ) from e
        registry.profiles = [
            p for p in registry.profiles if p.id != profile_id]
        if registry.last_profile == profile_id:
            registry.last_profile = DEFAULT_PROFILE_ID
        try:
            self.save(registry)
        except ProfileError:
            # フォルダは消えたので一覧だけ古い。次回起動時に
            # フォルダの無いプロファイルとして残るが、開くと
            # 空の設定で作り直される。理由はそのまま伝える
            raise
        return target

    def remember(self, registry: ProfileRegistry,
                 profile_id: str) -> None:
        if registry.last_profile != profile_id:
            registry.last_profile = profile_id
            self.save(registry)

    def set_ask_on_startup(self, registry: ProfileRegistry,
                           ask: bool) -> None:
        if registry.ask_on_startup != bool(ask):
            registry.ask_on_startup = bool(ask)
            self.save(registry)


def launch_command(profile_id: str,
                   skin: str = "") -> tuple[str, list[str]]:
    """プロファイル指定で起動し直すコマンド。

    凍結exeは自分自身、開発時は python -m openjane.app。
    """
    args = ["--profile", profile_id]
    if skin:
        args += ["--skin", skin]
    if getattr(sys, "frozen", False):
        return sys.executable, args
    return sys.executable, ["-m", "openjane.app", *args]
