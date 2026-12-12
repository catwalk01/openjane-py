"""アプリアイコン（icon.ico / icon.png）を生成する。

CI ではバイナリをリポジトリに入れず、ビルド前にこれを実行する。
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([8, 8, S - 8, S - 8], radius=48, fill=(11, 60, 110, 255))
d.rounded_rectangle([8, 8, S - 8, S // 2], radius=48, fill=(21, 101, 192, 255))
font = None
for candidate in (
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
):
    try:
        font = ImageFont.truetype(candidate, 170)
        break
    except OSError:
        continue
if font is None:
    font = ImageFont.load_default()
d.text((S // 2, S // 2 + 6), "J", font=font, fill=(255, 255, 255, 255),
       anchor="mm")

here = Path(__file__).resolve().parent
img.save(here / "icon.png")
img.save(here / "icon.ico",
         sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64),
                (128, 128), (256, 256)])
print("icon.ico / icon.png written")
