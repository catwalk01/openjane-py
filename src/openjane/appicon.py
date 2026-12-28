"""アプリ／ウィンドウ／タスクバー用アイコン。

exe ファイル自体のアイコンは PyInstaller が packaging/icon.ico を
埋め込むが、それだけでは実行中のタスクバーボタンに表示される
アイコン（ウィンドウアイコン）にはならない。QApplication と
メインウィンドウの両方へ明示的に設定し、プロファイル選択や
分離ウィンドウ等のトップレベル窓にも継承させる。

アイコン画像ファイルには依存せず、packaging/make_icon.py と
同じ意匠（青い角丸に白い「J」）を複数サイズで描く。同梱漏れや
作業フォルダの違いでアイコンが消える経路を作らないため。
"""

from __future__ import annotations

import sys

# Windows のタスクバーで同じアプリとして束ねるための識別子。
# プロファイルごとに変えると別アプリ扱いになるので固定する。
APP_USER_MODEL_ID = "catwalk01.OpenJane-Py"

# タスクバー（16〜32px）から Alt+Tab／高DPIまで使うサイズ。
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def set_windows_app_user_model_id(platform: str | None = None,
                                  loader=None) -> bool:
    """Windows で AppUserModelID を設定する。成否を返す。

    タスクバーボタンが作られる前に呼ぶ必要があるため、
    QApplication を作る前に呼ぶ。Windows 以外・失敗時は
    何もせず False（起動を止めない）。
    """
    if (platform if platform is not None else sys.platform) != "win32":
        return False
    try:
        if loader is None:
            import ctypes

            loader = ctypes.windll.shell32
        result = loader.SetCurrentProcessExplicitAppUserModelID(
            APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001 - アイコン都合で起動を止めない
        return False
    # HRESULT: 0 (S_OK) が成功。None を返す偽物も成功扱い。
    return result in (None, 0)


def make_app_icon():
    """複数サイズ入りの QIcon を描いて返す。"""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import (QColor, QFont, QIcon, QPainter,
                               QPixmap)

    icon = QIcon()
    for size in ICON_SIZES:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        margin = max(1.0, size * 8 / 256)
        radius = size * 48 / 256
        rect = QRectF(margin, margin,
                      size - margin * 2, size - margin * 2)
        # make_icon.py と同じ配色: 下地の濃い青＋上半分の明るい青
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(11, 60, 110))
        painter.drawRoundedRect(rect, radius, radius)
        painter.save()
        painter.setClipRect(QRectF(0, 0, size, size / 2))
        painter.setBrush(QColor(21, 101, 192))
        painter.drawRoundedRect(rect, radius, radius)
        painter.restore()
        font = QFont("Arial")
        font.setBold(True)
        font.setPixelSize(max(8, round(size * 170 / 256)))
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "J")
        painter.end()
        icon.addPixmap(pixmap)
    return icon


def apply_app_icon(app):
    """QApplication へアイコンとアプリ名を設定し、アイコンを返す。

    トップレベル窓（メイン・プロファイル選択・分離窓・ダイアログ）
    はここで設定したアイコンを継承する。
    """
    try:
        icon = make_app_icon()
    except Exception:  # noqa: BLE001 - アイコン都合で起動を止めない
        from PySide6.QtGui import QIcon
        icon = QIcon()
    app.setWindowIcon(icon)
    app.setApplicationName("OpenJane-Py")
    app.setApplicationDisplayName("OpenJane-Py")
    return icon
