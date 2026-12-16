"""モダンテーマ — JaneXeno のレイアウトを現代風にアップデートした QSS。

ライト/ダークの2テーマ。フラット、角丸、控えめな境界線、アクセントカラー。
"""

from __future__ import annotations

LIGHT = """
* { font-family: "Segoe UI", "Yu Gothic UI", "Hiragino Sans", sans-serif; }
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
QPushButton:default { background: #2f6fed; color: #ffffff; border: none; }
QTreeWidget, QTableWidget, QListWidget {
    background: #ffffff; border: none; outline: none;
    alternate-background-color: #f8f9fb; }
QTreeWidget::item, QListWidget::item { padding: 4px 6px; border-radius: 6px; }
QTreeWidget::item:selected, QListWidget::item:selected {
    background: #e3ebfd; color: #1c1e21; }
QTableWidget { gridline-color: #d8dce3; }
QTableWidget::item { padding: 4px 8px; }
QTableWidget::item:selected { background: #e3ebfd; color: #1c1e21; }
QHeaderView::section { background: #f0f2f5; border: none;
    border-bottom: 1px solid #e2e4e9; padding: 6px 8px;
    font-weight: 600; color: #5a6068; }
QTabWidget::pane { border: none; background: #ffffff; }
QTabBar::tab { background: transparent; padding: 7px 14px; margin: 4px 2px 0 2px;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
    color: #5a6068; }
QTabBar::tab:selected { background: #ffffff; color: #1c1e21;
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
* { font-family: "Segoe UI", "Yu Gothic UI", "Hiragino Sans", sans-serif; }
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
QPushButton:default { background: #2f6fed; color: #ffffff; border: none; }
QTreeWidget, QTableWidget, QListWidget {
    background: #1f2126; border: none; outline: none;
    alternate-background-color: #23262c; }
QTreeWidget::item, QListWidget::item { padding: 4px 6px; border-radius: 6px; }
QTreeWidget::item:selected, QListWidget::item:selected {
    background: #2c3a57; color: #ffffff; }
QTableWidget { gridline-color: #33373f; }
QTableWidget::item { padding: 4px 8px; }
QTableWidget::item:selected { background: #2c3a57; color: #ffffff; }
QHeaderView::section { background: #23262c; border: none;
    border-bottom: 1px solid #33373f; padding: 6px 8px;
    font-weight: 600; color: #9aa1ab; }
QTabWidget::pane { border: none; background: #1f2126; }
QTabBar::tab { background: transparent; padding: 7px 14px; margin: 4px 2px 0 2px;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
    color: #9aa1ab; }
QTabBar::tab:selected { background: #1f2126; color: #ffffff;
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

THEMES = {"light": LIGHT, "dark": DARK}
