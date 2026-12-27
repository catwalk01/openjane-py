"""手編集テキストファイル共通の文字コード判定と文書モデル補助。

command.dat / keyconf.ini の編集モデルと、ImageViewURLReplace.dat /
Janeインポートの読み取りで同じ判定を共有する（2026-12-28
リファクタリングで各モジュールから集約）。
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def decode_dat_text(raw: bytes) -> str:
    """command.dat 等の文字列化（UTF-8優先、駄目ならShift_JIS）。"""
    for codec in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(codec)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp932", errors="replace")


def detect_encoding(raw: bytes) -> tuple[str, str]:
    """(文字列, 文字コード名)。decode_dat_text と同じ優先順位。

    壊れたバイトは置換文字へ潰さず、書き戻しで元のバイト列へ
    戻せる形（surrogateescape）で保持する。
    """
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            return (raw.decode("utf-8-sig",
                               errors="surrogateescape"),
                    "utf-8-sig")
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return (raw.decode("cp932", errors="surrogateescape"),
                "cp932")


class TextDocumentMixin:
    """行保持型の編集文書（parse/serialize を持つ dataclass）共通部。

    encoding / existed / newline / final_newline フィールドと
    parse(text) / serialize() を実装側が持つ前提。
    """

    @classmethod
    def from_bytes(cls, raw: bytes | None):
        if raw is None:
            return cls(existed=False)
        text, encoding = detect_encoding(raw)
        doc = cls.parse(text)
        doc.encoding = encoding
        doc.newline = "\r\n" if "\r\n" in text else "\n"
        doc.existed = True
        return doc

    def to_bytes(self) -> bytes:
        text = self.serialize()
        if self.encoding == "cp932":
            try:
                return text.encode(
                    "cp932", errors="surrogateescape")
            except UnicodeEncodeError:
                # Shift_JIS で書けない文字が入ったら UTF-8 へ
                # （壊れた元のバイトはそのまま残す）
                return text.encode(
                    "utf-8", errors="surrogateescape")
        return text.encode(
            self.encoding, errors="surrogateescape")


def disk_changed_since(path: Path | None,
                       digest: str | None) -> bool:
    """開いている間にファイルが外部で書き換わったか。

    digest は開いた時点の sha1（無ければ None）。読めない場合は
    変わったものとして扱う（上書き確認を出す側に倒す）。
    """
    if path is None:
        return False
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raw = None
    except OSError:
        return True
    current = hashlib.sha1(raw).hexdigest() \
        if raw is not None else None
    return current != digest
