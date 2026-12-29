"""Qt 標準ダイアログ等の日本語翻訳（qtbase_ja.qm 等）の導入。

配布サイズ削減で Qt 翻訳は日本語だけ同梱しているが、
QTranslator を入れないと .qm は読まれず、標準ボタン等は
英語のままになる。起動直後（窓を作る前）にここで入れる。
見つからない・読めない場合は何もせず起動を止めない
（英語表示に戻るだけ）。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 読む翻訳ファイル（標準部品 → マルチメディア → まとめ）
TRANSLATION_FILES = ("qtbase_ja.qm", "qtmultimedia_ja.qm",
                     "qt_ja.qm")


def translation_dirs(meipass=None, pyside6_dir=None,
                     qt_translations_path=None) -> list[Path]:
    """翻訳ファイルがあり得るフォルダを優先順に返す。

    配置は環境で違う: 開発時は site-packages/PySide6/Qt/
    translations（Linux）や PySide6/translations（Windows）、
    PyInstaller 同梱時は _internal/PySide6/... 配下。
    QLibraryInfo の TranslationsPath が正しく指す環境では
    それを先頭に置く。
    """
    dirs: list[Path] = []
    if qt_translations_path:
        dirs.append(Path(qt_translations_path))
    roots = []
    if meipass:
        roots.append(Path(meipass))
    if pyside6_dir:
        # PySide6 フォルダ自体と、その親（_internal 等）
        roots.append(Path(pyside6_dir).parent)
        dirs.append(Path(pyside6_dir) / "Qt" / "translations")
        dirs.append(Path(pyside6_dir) / "translations")
    for root in roots:
        dirs.append(root / "PySide6" / "Qt" / "translations")
        dirs.append(root / "PySide6" / "translations")
    seen: set[str] = set()
    unique = []
    for d in dirs:
        key = str(d)
        if key not in seen:
            seen.add(key)
            unique.append(d)
    return unique


def install_qt_translations(app, dirs=None,
                            translator_factory=None) -> list[str]:
    """日本語翻訳を app へ入れる。読めたファイル名を返す。

    translator_factory はテスト用差し替え（既定は
    QTranslator）。翻訳オブジェクトは app に保持させる
    （参照が切れると GC されて翻訳が外れるため）。
    """
    if dirs is None:
        qt_path = None
        pyside6_dir = None
        try:
            from PySide6.QtCore import QLibraryInfo
            qt_path = QLibraryInfo.path(
                QLibraryInfo.LibraryPath.TranslationsPath)
        except Exception:  # noqa: BLE001 - 翻訳なしで続行
            qt_path = None
        try:
            import PySide6
            pyside6_dir = Path(PySide6.__file__).resolve().parent
        except Exception:  # noqa: BLE001
            pyside6_dir = None
        dirs = translation_dirs(
            meipass=getattr(sys, "_MEIPASS", None),
            pyside6_dir=pyside6_dir,
            qt_translations_path=qt_path)
    if translator_factory is None:
        from PySide6.QtCore import QTranslator
        translator_factory = QTranslator
    loaded: list[str] = []
    keep = getattr(app, "_oj_translators", None)
    if keep is None:
        keep = []
        try:
            app._oj_translators = keep
        except Exception:  # noqa: BLE001
            pass
    for name in TRANSLATION_FILES:
        for folder in dirs:
            path = Path(folder) / name
            if not path.is_file():
                continue
            translator = translator_factory()
            try:
                ok = translator.load(str(path))
            except Exception:  # noqa: BLE001
                ok = False
            if ok and app.installTranslator(translator):
                keep.append(translator)
                loaded.append(name)
            break
    return loaded
