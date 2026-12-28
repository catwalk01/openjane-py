"""モダンテーマ — JaneXeno のレイアウトを現代風にアップデートした QSS。

ライト/ダーク/黒板の3テーマ。フラット、角丸、控えめな境界線、アクセントカラー。
黒板は深い緑地にチョーク色の文字で、長時間でも目に優しい配色。

フォント（種類・サイズ）は QSS に書かない。* 等で font-family を
指定すると、各ウィジェットの setFont（板一覧・スレ一覧等の
文字サイズ/種類設定）が上書きされて効かなくなるため。既定の
種類・サイズはアプリフォントで与える（viewops.apply_theme）。
"""

from __future__ import annotations

LIGHT = """
QMainWindow, QWidget { background: #f5f6f8; color: #1c1e21; }
QMenuBar { background: #ffffff; border-bottom: 1px solid #e2e4e9;
           padding: 2px 6px; }
QMenuBar::item { padding: 5px 10px; border-radius: 6px; }
QMenuBar::item:selected { background: #eef1f6; }
QMenu { background: #ffffff; border: 1px solid #e2e4e9; border-radius: 10px;
        padding: 6px; }
QMenu::item { padding: 6px 28px 6px 14px; border-radius: 6px; }
QMenu::item:selected { background: #2f6fed; color: #ffffff; }
QMenu::separator { height: 1px; background: #e2e4e9; margin: 5px 8px; }
QToolBar { background: #ffffff; border-bottom: 1px solid #e2e4e9;
           padding: 4px 8px; spacing: 4px; }
QToolBar QToolButton { padding: 6px 10px; border-radius: 8px; }
QToolBar QToolButton:hover { background: #eef1f6; }
QLineEdit, QComboBox, QPlainTextEdit {
    background: #ffffff; border: 1px solid #d8dce3; border-radius: 8px;
    padding: 6px 10px; selection-background-color: #2f6fed; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #2f6fed; }
QPushButton { background: #ffffff; border: 1px solid #d8dce3;
              border-radius: 8px; padding: 7px 16px; }
QPushButton:hover { background: #eef1f6; }
QPushButton:checked { background: #e3ebfd; font-weight: 600; }
QPushButton:checked:hover { background: #eef1f6; }
QPushButton:default { background: #2f6fed; color: #ffffff; border: none; }
QToolTip { background: #ffffff; color: #1c1e21;
           border: 1px solid #d8dce3; border-radius: 6px;
           padding: 4px 8px; }
QTreeWidget, QTableWidget, QTableView, QListWidget {
    background: #ffffff; border: none; outline: none;
    alternate-background-color: #f8f9fb; }
QTreeWidget::item, QListWidget::item { padding: 4px 6px; border-radius: 6px; }
QTreeWidget::item:selected, QListWidget::item:selected {
    background: #e3ebfd; color: #1c1e21; }
QTableWidget, QTableView { gridline-color: #d8dce3; }
QTableWidget::item, QTableView::item { padding: 2px 4px; }
QTableWidget::item:selected, QTableView::item:selected { background: #e3ebfd; color: #1c1e21; }
QHeaderView { background: #f0f2f5; }
QHeaderView::section { background: #f0f2f5; border: none;
    border-bottom: 1px solid #e2e4e9; padding: 2px 4px;
    font-weight: 600; color: #5a6068; }
QTabWidget::pane { border: none; background: #ffffff; }
QTabBar::tab { background: transparent; padding: 7px 14px; margin: 4px 2px 0 2px;
    border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background: #ffffff;
    font-weight: 600; border: 1px solid #e2e4e9; border-bottom: none; }
QTabBar::tab:hover:!selected { background: #eef1f6; }
QMainWindow::separator { background: #e2e4e9; width: 6px; height: 6px; }
QMainWindow::separator:hover { background: #2f6fed; }
QSplitter::handle { background: #e2e4e9; width: 6px; height: 6px; }
QSplitter::handle:hover { background: #2f6fed; }
QStatusBar { background: #ffffff; border-top: 1px solid #e2e4e9;
             color: #5a6068; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #c9ced8; border-radius: 5px;
                              min-height: 32px; }
QScrollBar::handle:vertical:hover { background: #aab1bf; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #c9ced8; border-radius: 5px;
                                min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QDockWidget { titlebar-close-icon: none; }
QDockWidget::title { background: #f0f2f5; padding: 6px 10px;
                     font-weight: 600; }
QCheckBox { spacing: 8px; }
QDialog { background: #f5f6f8; }
"""

DARK = """
QMainWindow, QWidget { background: #1b1d21; color: #e6e8eb; }
QMenuBar { background: #23262c; border-bottom: 1px solid #33373f;
           padding: 2px 6px; }
QMenuBar::item { padding: 5px 10px; border-radius: 6px; }
QMenuBar::item:selected { background: #2e323a; }
QMenu { background: #23262c; border: 1px solid #33373f; border-radius: 10px;
        padding: 6px; }
QMenu::item { padding: 6px 28px 6px 14px; border-radius: 6px; }
QMenu::item:selected { background: #2f6fed; color: #ffffff; }
QMenu::separator { height: 1px; background: #33373f; margin: 5px 8px; }
QToolBar { background: #23262c; border-bottom: 1px solid #33373f;
           padding: 4px 8px; spacing: 4px; }
QToolBar QToolButton { padding: 6px 10px; border-radius: 8px; }
QToolBar QToolButton:hover { background: #2e323a; }
QLineEdit, QComboBox, QPlainTextEdit {
    background: #23262c; border: 1px solid #3a3f48; border-radius: 8px;
    padding: 6px 10px; selection-background-color: #2f6fed; }
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #2f6fed; }
QPushButton { background: #2a2e35; border: 1px solid #3a3f48;
              border-radius: 8px; padding: 7px 16px; }
QPushButton:hover { background: #333842; }
QPushButton:checked { background: #2c3a57; font-weight: 600; }
QPushButton:checked:hover { background: #333842; }
QPushButton:default { background: #2f6fed; color: #ffffff; border: none; }
QToolTip { background: #23262c; color: #e6e8eb;
           border: 1px solid #33373f; border-radius: 6px;
           padding: 4px 8px; }
QTreeWidget, QTableWidget, QTableView, QListWidget {
    background: #1f2126; border: none; outline: none;
    alternate-background-color: #23262c; }
QTreeWidget::item, QListWidget::item { padding: 4px 6px; border-radius: 6px; }
QTreeWidget::item:selected, QListWidget::item:selected {
    background: #2c3a57; color: #ffffff; }
QTableWidget, QTableView { gridline-color: #33373f; }
QTableWidget::item, QTableView::item { padding: 2px 4px; }
QTableWidget::item:selected, QTableView::item:selected { background: #2c3a57; color: #ffffff; }
QHeaderView { background: #23262c; }
QHeaderView::section { background: #23262c; border: none;
    border-bottom: 1px solid #33373f; padding: 2px 4px;
    font-weight: 600; color: #9aa1ab; }
QTabWidget::pane { border: none; background: #1f2126; }
QTabBar::tab { background: transparent; padding: 7px 14px; margin: 4px 2px 0 2px;
    border-top-left-radius: 8px; border-top-right-radius: 8px; }
QTabBar::tab:selected { background: #1f2126;
    font-weight: 600; border: 1px solid #33373f; border-bottom: none; }
QTabBar::tab:hover:!selected { background: #2e323a; }
QMainWindow::separator { background: #33373f; width: 6px; height: 6px; }
QMainWindow::separator:hover { background: #2f6fed; }
QSplitter::handle { background: #33373f; width: 6px; height: 6px; }
QSplitter::handle:hover { background: #2f6fed; }
QStatusBar { background: #23262c; border-top: 1px solid #33373f;
             color: #9aa1ab; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #3f444f; border-radius: 5px;
                              min-height: 32px; }
QScrollBar::handle:vertical:hover { background: #525866; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #3f444f; border-radius: 5px;
                                min-width: 32px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QDockWidget::title { background: #23262c; padding: 6px 10px;
                     font-weight: 600; }
QCheckBox { spacing: 8px; }
QDialog { background: #1b1d21; }
"""

# 黒板: DARK と同じセレクタ構成を、深い緑地＋チョーク色へ
# 置き換える。セレクタの追加漏れで一部だけダーク色が残る
# 事故を防ぐため、色の対応表で機械的に変換する
_BLACKBOARD_COLORS = {
    "#1b1d21": "#1d3329",  # 地（黒板の深い緑）
    "#e6e8eb": "#f0ecd9",  # チョーク白
    "#23262c": "#264237",  # 面
    "#33373f": "#3d5c4c",  # 境界線
    "#2e323a": "#2f4d3e",  # ホバー
    "#2f6fed": "#4f7d5a",  # 選択・アクセント（チョーク緑）
    "#3a3f48": "#496b58",  # 入力枠
    "#2a2e35": "#2b4a3a",  # ボタン
    "#333842": "#355847",  # ボタンホバー
    "#1f2126": "#213a2f",  # 一覧・ペイン地
    "#2c3a57": "#3a5f4a",  # 選択行
    "#ffffff": "#f5f2e2",  # 選択文字（チョーク白）
    "#9aa1ab": "#b7c2ae",  # 補助文字
    "#3f444f": "#4a6b58",  # スクロールバー
    "#525866": "#5f826d",
}
BLACKBOARD = DARK
for _src, _dst in _BLACKBOARD_COLORS.items():
    BLACKBOARD = BLACKBOARD.replace(_src, _dst)
# フォーカス枠だけチョーク黄色にして、緑地でも位置が分かるように
BLACKBOARD = BLACKBOARD.replace(
    "QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {\n"
    "    border-color: #4f7d5a; }",
    "QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {\n"
    "    border-color: #d9c27a; }")

THEMES = {"light": LIGHT, "dark": DARK, "blackboard": BLACKBOARD}
THEME_ORDER = ("light", "dark", "blackboard")
THEME_LABELS = {"light": "ライト", "dark": "ダーク",
                "blackboard": "黒板"}


def sanitize_theme_name(theme) -> str:
    return theme if theme in THEMES else "light"


# 画像ポップアップ（読み込み中・失敗文を含む）の地色・文字色・枠。
# 白地固定だとダーク／黒板の明るい文字色が白地に乗って読めない
_IMAGE_POPUP_COLORS = {
    "light": ("#ffffff", "#1c1e21", "#d8dce3"),
    "dark": ("#23262c", "#e6e8eb", "#33373f"),
    "blackboard": ("#264237", "#f0ecd9", "#3d5c4c"),
}


def image_popup_style(theme) -> str:
    background, foreground, border = _IMAGE_POPUP_COLORS[
        sanitize_theme_name(theme)]
    return (f"background:{background};color:{foreground};"
            f"border:1px solid {border};"
            "border-radius:10px;padding:6px;")


def next_theme(theme) -> str:
    """テーマ切替の巡回（ライト→ダーク→黒板→ライト）。"""
    current = sanitize_theme_name(theme)
    return THEME_ORDER[(THEME_ORDER.index(current) + 1)
                       % len(THEME_ORDER)]
