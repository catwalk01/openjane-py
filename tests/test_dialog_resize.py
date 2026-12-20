"""ダイアログのリサイズ・スクロール・大きさ記憶のテスト。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.config import Settings
from openjane.dialogutil import (clamp_dialog_size,
                                 resolve_captured_geometry,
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
    # 外部板・NG追加・NG管理・下書き（検索は search_dialog.py）
    assert dialogs.count("make_dialog_resizable") >= 4
    assert "layout.addWidget(self.results, 1)" in _src("search_dialog.py")
    assert "layout.addWidget(self.list_widget, 1)" in dialogs
    # 下書きの一覧／編集の幅調整は共通編集ウィジェット側
    assert "QSplitter" in _src("draft_editor.py")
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
    assert "setSizeGripEnabled(size_grip)" in util


def test_broken_config_values_do_not_crash(tmp_path):
    # 手編集configのNaN/Infinity（Pythonのjsonは読める）や
    # 巨大intで起動時に落ちない
    assert sanitize_dialog_size([float("nan"), float("inf")]) \
        == [880, 600]
    assert sanitize_dialog_size([10 ** 400, -10 ** 400]) \
        == [10000, 240]
    assert sanitize_splitter_width(float("nan")) == 180
    assert sanitize_splitter_width(float("inf")) == 180
    assert sanitize_splitter_width(10 ** 400) == 600
    assert clamp_dialog_size([float("nan"), 600], (1280, 720)) \
        == [880, 600]
    path = tmp_path / "config.json"
    path.write_text(
        '{"settings_dialog_size": [NaN, Infinity],'
        ' "settings_dialog_tree_width": NaN}', encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.settings_dialog_size == [880, 600]
    assert loaded.settings_dialog_tree_width == 180


def test_captured_geometry_not_eroded_by_small_screen():
    # 小さい画面でクランプされて開き、未変更で閉じたら
    # 元の保存値を浸食しない（大きさ・ツリー幅とも）
    assert resolve_captured_geometry(
        [700, 500], 150, [700, 500], 150,
        [1200, 800], 300) == ([1200, 800], 300)
    # 実際に変えたら現在値を保存する（片方だけ変更も可）
    assert resolve_captured_geometry(
        [760, 540], 150, [700, 500], 150,
        [1200, 800], 300) == ([760, 540], 300)
    assert resolve_captured_geometry(
        [700, 500], 210, [700, 500], 150,
        [1200, 800], 300) == ([1200, 800], 210)
    # 最大化・最小化中で通常サイズが取れない／未表示でも
    # 保存値を壊さない
    assert resolve_captured_geometry(
        [0, 0], 0, None, None,
        [1200, 800], 300) == ([1200, 800], 300)
    assert resolve_captured_geometry(
        None, None, None, None,
        [1200, 800], 300) == ([1200, 800], 300)
    # baselineが取れていない場合は従来通り現在値を保存する
    assert resolve_captured_geometry(
        [760, 540], 210, None, None,
        [1200, 800], 300) == ([760, 540], 210)


def test_no_custom_dialog_left_unresizable():
    # 自作QDialog（クラス・直接生成）の洗い出し漏れ防止。
    # 新しいダイアログを足したらdialogutilの作法に乗せること
    import re
    offenders = []
    for path in sorted((ROOT / "src" / "openjane").glob("*.py")):
        src = path.read_text(encoding="utf-8")
        creates = re.findall(r"class \w+\(QDialog\)", src) \
            + re.findall(r"= QDialog\(", src)
        if creates and "make_dialog_resizable" not in src:
            offenders.append(path.name)
    assert offenders == []
    # 画像／動画ビューア・分離窓も初回は画面内へクランプする
    assert "resize_dialog_clamped(self, [900, 700]" \
        in _src("image_viewer.py")
    assert "resize_dialog_clamped(self, [880, 620]" \
        in _src("video_player.py")
    assert "resize_dialog_clamped(self, [900, 700]" \
        in _src("dialogs.py")  # 分離スレッド窓
    # 外部板・NG追加も初期サイズをクランプする
    # ログ検索分は search_dialog.py へ分割済み
    assert _src("dialogs.py").count("resize_dialog_clamped") >= 5
    assert "resize_dialog_clamped" in _src("search_dialog.py")


def test_enter_does_not_trigger_close_buttons():
    # 追加した「閉じる」等がEnterの既定ボタンにならない
    # （検索Enter確定・NG追加・下書き・AA選択を壊さない）
    dialogs = _src("dialogs.py")
    # ログ検索の閉じる／追加／削除は search_dialog.py 側
    assert dialogs.count("setAutoDefault(False)") >= 2
    assert _src("search_dialog.py").count(
        "setAutoDefault(False)") >= 3
    assert "self.pattern_edit.returnPressed.connect(self.add_rule)" \
        in dialogs
    assert "setAutoDefault(False)" in _src("write_dialog.py")
    # 設定画面はスクロール中のホイールでスピン／コンボの
    # 値が変わらないようフォーカス必須にする
    settings = _src("settings_dialog.py")
    assert "Qt.FocusPolicy.StrongFocus" in settings
    assert "def showEvent" in settings
    assert "resolve_captured_geometry" in settings
    # キャンセル時の大きさ保存失敗で落ちない
    assert "設定画面の大きさを保存できませんでした" in _src("app.py")


def test_settings_dialog_opens_despite_broken_config(tmp_path):
    # 設定ダイアログが読む項目の型が壊れていても生成で
    # 例外にならないよう、読み込み時に型を寄せる
    from openjane.dialogutil import clamp_dialog_position
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "skin_name": 123, "skin_path": None, "proxy_url": [],
        "external_browser": 1, "log_dir_path": {}, 
        "image_cache_path": True, "account_id": 9,
        "session_id": None, "be_mail": [],
        "sound_on_update": "yes", "embed_images": 0,
        "hidden_columns": "レス",
    }), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.skin_name == "default"
    assert loaded.skin_path == ""
    assert loaded.proxy_url == ""
    assert loaded.account_id == ""
    assert loaded.sound_on_update is False
    assert loaded.embed_images is True
    assert loaded.hidden_columns == []
    # 画面外位置は画面内へ寄る（開かないように見える防止）
    assert clamp_dialog_position(
        (-5000, -5000), (880, 600), (0, 0, 1920, 1080)) == (0, 0)
    assert clamp_dialog_position(
        (5000, 5000), (880, 600), (0, 0, 1920, 1080)) == (1040, 480)
    assert clamp_dialog_position(
        (100, 100), (880, 600), (0, 0, 1920, 1080)) == (100, 100)
    assert clamp_dialog_position(
        (100, 100), (880, 600), None) == (100, 100)
    # 配線: 例外時はログ＋既定サイズで再試行＋理由表示、
    # 初回表示で画面内保証、QWidget.window() を隠さない
    app = _src("app.py")
    assert "既定の大きさで" in app
    assert "設定画面を開けませんでした" in app
    settings = _src("settings_dialog.py")
    assert "ensure_dialog_on_screen(self)" in settings
    assert "self.window = window" not in settings


def test_no_findchildren_tuple_argument():
    # PySide6 の findChildren/findChild は型タプルを受け付けず
    # TypeError になる（設定画面が開かなくなった真因）。
    # 型ごとに探して結合すること。全ソースを静的検査する。
    import ast
    offenders = []
    for path in sorted((ROOT / "src" / "openjane").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute)
                    and func.attr in ("findChildren", "findChild")):
                continue
            if node.args and isinstance(node.args[0], ast.Tuple):
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
    # 修正箇所は型ごとに探している
    assert "findChildren(widget_type)" in _src("settings_dialog.py")
    assert "findChildren(widget_type)" in _src("dialogutil.py")
