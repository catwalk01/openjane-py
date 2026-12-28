"""認証情報の保存ポリシーと OS 保護ストア（表示なし）。

既定はセッションのみ（ディスクへ自動保存しない）。永続化は
明示オプトインで、Windows では DPAPI（同一ユーザーだけが
復号できる）で config/credentials.dpapi へ置く。ポータブル
範囲は exe 直下 config/ のままで、%APPDATA% 等へは書かない。
DPAPI が使えない環境では暗号化保存を選んでも平文へ落とさず、
セッション保持へ縮退して理由を返す。

平文保存（plain）は非推奨の明示オプトインだけ。
"""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

STORAGE_SESSION = "session"
STORAGE_OS = "os"
STORAGE_PLAIN = "plain"
STORAGE_VALUES = (STORAGE_SESSION, STORAGE_OS, STORAGE_PLAIN)
STORAGE_LABELS = {
    STORAGE_SESSION: "保存しない（セッション中のみ・既定）",
    STORAGE_OS: "OS保護で保存する（Windows DPAPI）",
    STORAGE_PLAIN: "平文で保存する（非推奨）",
}

BACKUP_EXCLUDE = "exclude"
BACKUP_ENCRYPTED = "encrypted"
BACKUP_PLAIN = "plain"
BACKUP_VALUES = (BACKUP_EXCLUDE, BACKUP_ENCRYPTED, BACKUP_PLAIN)
BACKUP_LABELS = {
    BACKUP_EXCLUDE: "認証情報を除外する（既定）",
    BACKUP_ENCRYPTED: "暗号化済み認証情報のみ含める",
    BACKUP_PLAIN: "平文も含める（非推奨・手動のみ）",
}

# config.json 内で認証情報として扱う項目。メールアドレスも含む
CREDENTIAL_FIELDS = (
    "account_id", "account_password", "session_id",
    "be_mail", "be_password", "be_last_mail",
    "be_last_occurrence",
)
# バックアップから丸ごと外すファイル（大小文字違い含む）
CREDENTIAL_FILES = frozenset({
    "beidlist.txt", "cookies.txt", "external_cookies.txt",
    "credentials.dpapi",
})
STORE_NAME = "credentials.dpapi"
# zip 内の暗号化済み認証情報エントリ名
BACKUP_ENTRY_NAME = "_openjane_credentials.dpapi"
_SECRET_KEY_HINTS = ("password", "passwd", "token", "secret",
                     "session_id", "cookie", "credential")


class CredentialError(Exception):
    """理由表示つきの認証情報ストア失敗（復号失敗を含む）。"""


def sanitize_storage(value) -> str:
    return value if value in STORAGE_VALUES else STORAGE_SESSION


def sanitize_backup_policy(value) -> str:
    return value if value in BACKUP_VALUES else BACKUP_EXCLUDE


def is_credential_file(name: str) -> bool:
    return Path(name).name.casefold() in CREDENTIAL_FILES


def _mask_value(key: str, value):
    lowered = key.casefold()
    if any(hint in lowered for hint in _SECRET_KEY_HINTS):
        return "" if isinstance(value, str) else None
    if isinstance(value, dict):
        return {k: _mask_value(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_value(key, v) for v in value]
    return value


def mask_config_data(data: dict) -> dict:
    """config.json 相当 dict から認証情報を取り除いた複製。"""
    masked = {}
    for key, value in data.items():
        if key in CREDENTIAL_FIELDS:
            # 元に無い項目は増やさない（旧形式の往復を保つ）
            masked[key] = 0 if key == "be_last_occurrence" else ""
        elif key == "extra" and isinstance(value, dict):
            masked[key] = _mask_value(key, value)
        else:
            masked[key] = value
    return masked


def extract_credentials(data: dict) -> dict:
    return {k: data.get(k, 0 if k == "be_last_occurrence" else "")
            for k in CREDENTIAL_FIELDS}


def has_plaintext_credentials(data: dict) -> bool:
    return any(data.get(k) for k in CREDENTIAL_FIELDS
               if k != "be_last_occurrence")


# --- DPAPI（Windows のみ。テストでは差し替え可能） ---

def dpapi_available() -> bool:
    return sys.platform == "win32"


def _dpapi(data: bytes, protect: bool) -> bytes:
    if not dpapi_available():
        raise CredentialError(
            "OS保護（DPAPI）は Windows でのみ使えます")
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_byte))]

    buffer = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data),
                ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    dst = _Blob()
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    func = crypt32.CryptProtectData if protect \
        else crypt32.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN=0x1（ダイアログを出さない）
    ok = func(ctypes.byref(src), None, None, None, None, 0x1,
              ctypes.byref(dst))
    if not ok:
        raise CredentialError(
            "OS保護の暗号化／復号に失敗しました"
            f"（Win32エラー {kernel32.GetLastError()}）")
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        kernel32.LocalFree(dst.pbData)


def encrypt_bytes(data: bytes) -> bytes:
    return _dpapi(data, True)


def decrypt_bytes(data: bytes) -> bytes:
    return _dpapi(data, False)


def encode_payload(payload: dict) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return base64.b64encode(encrypt_bytes(raw))


def decode_payload(blob: bytes) -> dict:
    try:
        raw = decrypt_bytes(base64.b64decode(blob, validate=True))
        payload = json.loads(raw.decode("utf-8"))
    except CredentialError:
        raise
    except Exception as e:
        raise CredentialError(f"認証情報の復号に失敗しました: {e}") from e
    if not isinstance(payload, dict):
        raise CredentialError("認証情報の形式が想定と違います")
    return payload


def store_path(config_dir: str | Path) -> Path:
    return Path(config_dir) / STORE_NAME


def save_store(config_dir: str | Path, payload: dict) -> None:
    """DPAPI ストアへ原子的に書く。失敗は CredentialError。"""
    blob = encode_payload(payload)
    target = store_path(config_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, target)


def load_store(config_dir: str | Path) -> dict | None:
    """ストアを読む。無ければ None、復号失敗は CredentialError。"""
    target = store_path(config_dir)
    if not target.is_file():
        return None
    try:
        blob = target.read_bytes()
    except OSError as e:
        raise CredentialError(f"認証情報ストアを読めません: {e}") from e
    return decode_payload(blob)


def delete_store(config_dir: str | Path) -> None:
    try:
        store_path(config_dir).unlink(missing_ok=True)
    except OSError:
        pass
