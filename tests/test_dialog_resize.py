"""ダイアログのリサイズ・スクロール・大きさ記憶のテスト。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.dialogutil import (clamp_dialog_size,
                                 sanitize_dialog_size,
                                 sanitize_splitter_width)

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def test_sanitize_and_clamp_dialog_size():
    assert sanitize_dialog_size([1024, 768]) == [1024, 768]
    assert sanitize_dialog_size(None) == [880, 600]
    assert sanitize_dialog_size(["wide", None]) == [880, 600]
    assert sanitize_dialog_size([True, 10]) == [880, 240]
    assert sanitize_dialog_size([10, 99999]) == [320, 10000]
    assert sanitize_dialog_size([800.9, 600.2]) == [800, 600]
    # 画面より大きく開かない。小さい画面では画面に合わせる
    assert clamp_dialog_size([1600, 1200], (1280, 720)) == [1280, 720]
    assert clamp_dialog_size([880, 600], (1920, 1080)) == [880, 600]
    assert clamp_dialog_size([880, 600], (300, 200)) == [300, 200]
    assert clamp_dialog_size([880, 600], None) == [880, 600]
    assert sanitize_splitter_width(220) == 220
    assert sanitize_splitter_width("wide") == 180
    assert sanitize_splitter_width(10) == 110
    assert sanitize_splitter_width(9999) == 600


def test_settings_dialog_size_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    settings = Settings(settings_dialog_size=[1024, 768],
                        settings_dialog_tree_width=240)
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.settings_dialog_size == [1024, 768]
    assert loaded.settings_dialog_tree_width == 240
    # 手編集で壊れていても既定へ寄る
    data = json.loads(path.read_text(encoding="utf-8"))
    data["settings_dialog_size"] = "huge"
    data["settings_dialog_tree_width"] = None
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.settings_dialog_size == [880, 600]
    assert loaded.settings_dialog_tree_width == 180


def test_settings_dialog_wiring():
    src = _src("settings_dialog.py")
    # リサイズ可（最大化・最小化・グリップ）＋前回サイズを
    # 画面内へクランプして開く
    assert "make_dialog_resizable(self" in src
    assert "resize_dialog_clamped" in src
    assert "settings_dialog_size" in src
    # 長いページはスクロール、色・フォント／タブ色は二重にしない
    assert "scrollable_page(widget)" in src
    assert src.count("scroll=False") == 2
    # 左ツリー固定幅をやめ、スプリッタで調整できる
    assert "setFixedWidth(180)" not in src
    assert "QSplitter" in src
    assert "self.splitter.setSizes" in src
    # 本体だけ伸縮し、OK/キャンセルは下部固定
    assert "layout.addWidget(self.splitter, 1)" in src
    assert "layout.addWidget(buttons)" in src
    # 長い説明文で最小幅が押し広がらない
    assert "label.setWordWrap(True)" in src
    assert "WrapLongRows" in src
    # 閉じた時点の大きさを覚える（最大化中は通常サイズ）
    assert "def capture_geometry" in src
    assert "normalGeometry" in src
    # キャンセルでも大きさだけ保存する配線（app側）
    app = _src("app.py")
    assert "dialog.capture_geometry()" in app
    assert "キャンセルでも覚える" in app


def test_other_dialogs_resizable():
    dialogs = _src("dialogs.py")
    # 検索・外部板・NG追加・NG管理・下書き
    assert dialogs.count("make_dialog_resizable") >= 5
    assert "layout.addWidget(self.results, 1)" in dialogs
    assert "layout.addWidget(self.list_widget, 1)" in dialogs
    assert "QSplitter" in dialogs  # 下書きの一覧／編集の幅調整
    gesture = _src("gesture_dialog.py")
    assert "make_dialog_resizable" in gesture
    assert "layout.addLayout(body, 1)" in gesture
    write = _src("write_dialog.py")
    assert write.count("make_dialog_resizable") >= 2  # 本体＋AA選択
    assert "layout.addLayout(form, 1)" in write
    boardops = _src("boardops.py")
    assert "make_dialog_resizable(dialog" in boardops  # 板情報
    util = _src("dialogutil.py")
    assert "WindowMaximizeButtonHint" in util
    assert "WindowMinimizeButtonHint" in util
    assert "setSizeGripEnabled(True)" in util
