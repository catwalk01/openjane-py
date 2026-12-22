"""A-B区間のGIF書き出し（Pillow、Qt非依存）。

フレーム取得は QtMultimedia（QVideoSink）側で行い、ここは
RGBバイト列の列をアニメーションGIFへ書くだけ。ffmpeg
実行ファイルは exe に同梱していない（QtMultimedia の
FFmpegプラグインはデコード用で、コマンドとしては使えない）
ため、取得済みフレーム＋Pillow で書く。Pillow は CI の
ビルド依存に入っており、PyInstaller が同梱する。
"""

from __future__ import annotations

from pathlib import Path


def write_gif(path, frames, fps: int) -> int:
    """frames: [(幅, 高さ, RGBバイト列), ...] をGIFへ書く。

    成功したらファイルサイズを返す。Pillow が無い・
    フレームが無い・サイズ不一致は RuntimeError（理由付き）。
    途中失敗で壊れたファイルを残さない。
    """
    if not frames:
        raise RuntimeError("フレームを取得できませんでした")
    try:
        from PIL import Image
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            f"GIF書き出し用ライブラリ（Pillow）が使えません: {e}"
        ) from e
    width, height = frames[0][0], frames[0][1]
    images = []
    for w, h, rgb in frames:
        if (w, h) != (width, height) or len(rgb) < w * h * 3:
            raise RuntimeError(
                "フレームのサイズが途中で変わったため"
                "GIFにできませんでした")
        image = Image.frombytes("RGB", (w, h), rgb[:w * h * 3])
        # GIFは256色。フレームごとに最適パレットへ落とす
        images.append(image.convert(
            "P", palette=Image.Palette.ADAPTIVE, colors=256))
    duration = max(20, round(1000 / max(1, int(fps))))
    target = Path(path)
    # 一時ファイルへ書いてから置き換える（失敗時に既存の
    # 保存先ファイルを消さない・壊れた部分ファイルを残さない）
    tmp = target.with_name(target.name + ".tmp")
    try:
        images[0].save(
            tmp, format="GIF", save_all=True,
            append_images=images[1:], duration=duration,
            loop=0, optimize=False)
        tmp.replace(target)
    except Exception as e:  # noqa: BLE001
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError(f"GIFを書き出せませんでした: {e}") from e
    return target.stat().st_size
