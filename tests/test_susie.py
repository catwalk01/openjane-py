"""Susieプラグイン基盤のテスト（DLL呼び出しはWindowsのみ）。"""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.susie import SusieLoader, SusiePlugin, dib_to_bmp, load_denied


def _dib(bit_count=24, colors_used=0, compression=0):
    header = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, bit_count,
                         compression, 16, 0, 0, colors_used, 0)
    return header + b"\x00" * 16


def test_dib_to_bmp():
    bmp = dib_to_bmp(_dib())
    assert bmp[:2] == b"BM"
    offset = struct.unpack_from("<I", bmp, 10)[0]
    assert offset == 14 + 40  # 24bitはカラーテーブルなし
    bmp8 = dib_to_bmp(_dib(bit_count=8))
    offset8 = struct.unpack_from("<I", bmp8, 10)[0]
    assert offset8 == 14 + 40 + 256 * 4  # 256色テーブル


def test_denied_and_discovery(tmp_path):
    (tmp_path / "DeniedSPI.txt").write_text("ifmag.spi\n", encoding="utf-8")
    assert load_denied(tmp_path / "DeniedSPI.txt") == {"ifmag.spi"}
    plugin_dir = tmp_path / "Susie"
    plugin_dir.mkdir()
    (plugin_dir / "ifmag.spi").write_bytes(b"MZ")
    (plugin_dir / "ifpic.spi").write_bytes(b"MZ")
    loader = SusieLoader(plugin_dir, tmp_path / "DeniedSPI.txt")
    names = [p.path.name for p in loader.plugins]
    assert names == ["ifpic.spi"]  # DeniedSPI は除外
    # Windows以外ではデコード不可（例外にならない）
    if not loader.available:
        assert loader.decode("x.pic", b"data") is None


def test_plugin_supports():
    plugin = SusiePlugin(path=Path("ifmag.spi"), extensions=["mag", "maki"])
    assert plugin.supports("image.MAG")
    assert not plugin.supports("image.png")
