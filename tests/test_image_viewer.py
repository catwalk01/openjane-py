"""画像ビューア拡張（タブ/見開き/ホイール/メニュー）のテスト。

QtWidgets はこのVMで import できない（libEGLなし）ため、
純粋ロジックは AST で切り出して実行し、配線はソース検査する。
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "openjane"


def _logic():
    tree = ast.parse((SRC / "image_viewer.py").read_text(encoding="utf-8"))
    names = {"spread_indices", "wheel_step", "next_index", "tab_title"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    namespace: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "image_viewer_logic", "exec"), namespace)
    return namespace


def test_spread_indices():
    f = _logic()["spread_indices"]
    assert f(0, 3, False, True) == (0, None)       # 単画面
    assert f(0, 3, True, True) == (1, 0)           # 右開き: 現在が右
    assert f(0, 3, True, False) == (0, 1)          # 左開き: 現在が左
    assert f(2, 3, True, True) == (2, None)        # 次が無い
    assert f(0, 1, True, True) == (0, None)
    assert f(-1, 0, True, True) == (-1, None)


def test_wheel_and_next_index():
    logic = _logic()
    assert logic["wheel_step"](-120) == 1
    assert logic["wheel_step"](120) == -1
    assert logic["wheel_step"](0) == 0
    nxt = logic["next_index"]
    assert nxt(0, 5, 1) == 1
    assert nxt(0, 5, 1, two_page=True) == 2        # 見開きは2枚ずつ
    assert nxt(4, 5, 1, two_page=True) == 4        # 端で止まる
    assert nxt(3, 5, 1, two_page=True) == 4
    assert nxt(0, 5, -1) == 0
    assert nxt(0, 0, 1) == -1


def test_tab_title():
    f = _logic()["tab_title"]
    assert f("https://example.com/a/b.jpg") == "b.jpg"
    assert f("https://example.com/a/b.jpg?x=1") == "b.jpg"
    assert len(f("https://example.com/" + "a" * 40 + ".jpg")) <= 24


def test_config_roundtrip(tmp_path):
    import sys
    sys.path.insert(0, str(SRC.parent))
    from openjane.config import Settings
    settings = Settings()
    assert settings.image_two_page is False
    assert settings.image_right_to_left is True
    assert settings.image_fit is True
    settings.image_two_page = True
    settings.image_right_to_left = False
    settings.image_fit = False
    path = tmp_path / "config.json"
    settings.save(path)
    loaded = Settings.load(path)
    assert loaded.image_two_page is True
    assert loaded.image_right_to_left is False
    assert loaded.image_fit is False


def test_wiring_source():
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    app = (SRC / "app.py").read_text(encoding="utf-8")
    # 既存import互換（dialogs から再エクスポート）
    assert "from .image_viewer import ImageViewerDialog" in dialogs
    assert "class ImageViewerDialog" not in dialogs
    # タブ・ホイール・メニュー
    assert "tabCloseRequested.connect(self.close_tab)" in viewer
    assert "QEvent.Type.Wheel" in viewer
    for label in ("外部ブラウザで開く", "URLをコピー", "画像を保存",
                  "見開き（二画面）", "右開き（マンガ式）",
                  "画面にフィット", "このタブを閉じる",
                  "次の画像", "前の画像"):
        assert label in viewer, label
    # tabInserted/tabRemoved はシグナルでないので connect しない
    assert "tabInserted.connect" not in viewer
    assert "tabRemoved.connect" not in viewer
    # app はビューアを1つ保持してタブ追加、ドック表示も維持
    assert "_ensure_image_viewer" in app
    assert "viewer_dock.setWidget(viewer)" in app
    assert "_save_image_viewer_settings" in app
    # VwCache / 非同期取得 / decode コールバック維持
    assert "VwCache" in app
    assert "run_async" in viewer and ".vch" in viewer
    assert "decode_image" in app
