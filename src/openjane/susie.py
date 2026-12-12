"""Susieプラグイン（.spi）対応の画像デコード。

SusieプラグインはWindows DLL。ctypes で読み込み、公式APIを呼ぶ:
  GetPluginInfo(infono, buf, buflen)  0:バージョン 1:名前 2:拡張子 3:形式名
  IsSupported(filename, header)       対応形式か判定
  GetPicture(buf, len, flag, &hbinfo, &hbmp, progress, ldata)
      flag=1 でメモリ上の画像データを渡す。hbinfo/hbmp は
      BITMAPINFO とビット列への LocalAlloc ハンドル。
Windows以外では利用不可（プラグイン一覧の取得のみ可能）。
DeniedSPI.txt に書かれたプラグインは読み込まない。
"""

from __future__ import annotations

import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SusiePlugin:
    path: Path
    name: str = ""
    extensions: list[str] = field(default_factory=list)
    _dll: object = None

    def supports(self, filename: str) -> bool:
        ext = Path(filename).suffix.lower().lstrip(".")
        return ext in self.extensions


def load_denied(path: str | Path) -> set[str]:
    p = Path(path)
    if not p.exists():
        return set()
    return {line.strip().lower() for line in
            p.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip() and not line.startswith("//")}


def dib_to_bmp(dib: bytes) -> bytes:
    """BITMAPINFO＋ビット列（DIB）を BMP ファイル形式に変換する。"""
    if len(dib) < 40:
        raise ValueError("DIBが短すぎます")
    header_size = struct.unpack_from("<I", dib, 0)[0]
    bit_count = struct.unpack_from("<H", dib, 14)[0]
    compression = struct.unpack_from("<I", dib, 16)[0]
    colors_used = struct.unpack_from("<I", dib, 32)[0]
    if colors_used == 0 and bit_count <= 8:
        colors_used = 1 << bit_count
    color_table = colors_used * 4
    if compression == 3:  # BI_BITFIELDS: マスク3つ分
        color_table += 12
    bits_offset = 14 + header_size + color_table
    file_header = b"BM" + struct.pack(
        "<IHHI", 14 + len(dib), 0, 0, bits_offset)
    return file_header + dib


class SusieLoader:
    def __init__(self, plugin_dir: str | Path,
                 denied_file: str | Path | None = None):
        self.plugin_dir = Path(plugin_dir)
        self.denied = load_denied(denied_file) if denied_file else set()
        self.plugins: list[SusiePlugin] = []
        self.available = sys.platform == "win32"
        self._discover()

    def _discover(self) -> None:
        if not self.plugin_dir.is_dir():
            return
        for spi in sorted(self.plugin_dir.glob("*.spi")):
            if spi.name.lower() in self.denied:
                continue
            plugin = SusiePlugin(path=spi)
            if self.available:
                self._load_info(plugin)
            self.plugins.append(plugin)

    def _load_info(self, plugin: SusiePlugin) -> None:
        import ctypes
        try:
            dll = ctypes.WinDLL(str(plugin.path))
        except OSError:
            return
        plugin._dll = dll
        buf = ctypes.create_string_buffer(256)
        if dll.GetPluginInfo(1, buf, 256) > 0:
            plugin.name = buf.value.decode("cp932", errors="replace")
        if dll.GetPluginInfo(2, buf, 256) > 0:
            ext_text = buf.value.decode("cp932", errors="replace")
            plugin.extensions = [
                e.strip().lstrip("*.").lower()
                for e in ext_text.replace(";", ",").split(",") if e.strip()]

    def plugin_for(self, filename: str) -> SusiePlugin | None:
        for plugin in self.plugins:
            if plugin.supports(filename):
                return plugin
        return None

    def decode(self, filename: str, data: bytes) -> bytes | None:
        """画像データを BMP 形式にデコードして返す。失敗時 None。"""
        if not self.available:
            return None
        plugin = self.plugin_for(filename)
        if plugin is None or plugin._dll is None:
            return None
        import ctypes
        dll = plugin._dll
        kernel32 = ctypes.WinDLL("kernel32")
        # IsSupported: 先頭2KBのヘッダで判定
        header = ctypes.create_string_buffer(data[:2048], 2048)
        try:
            if not dll.IsSupported(filename.encode("cp932"),
                                   header):
                return None
        except Exception:
            pass  # 判定できないプラグインもあるので続行
        hbinfo = ctypes.c_void_p()
        hbmp = ctypes.c_void_p()
        buf = ctypes.create_string_buffer(data, len(data))
        result = dll.GetPicture(buf, len(data), 1,  # flag=1: メモリ入力
                                ctypes.byref(hbinfo), ctypes.byref(hbmp),
                                None, 0)
        if result != 0 or not hbinfo.value or not hbmp.value:
            return None
        try:
            info_ptr = kernel32.LocalLock(hbinfo)
            info_size = kernel32.LocalSize(hbinfo)
            info = ctypes.string_at(info_ptr, info_size)
            kernel32.LocalUnlock(hbinfo)
            bits_ptr = kernel32.LocalLock(hbmp)
            bits_size = kernel32.LocalSize(hbmp)
            bits = ctypes.string_at(bits_ptr, bits_size)
            kernel32.LocalUnlock(hbmp)
        finally:
            kernel32.LocalFree(hbinfo)
            kernel32.LocalFree(hbmp)
        return dib_to_bmp(info + bits)
