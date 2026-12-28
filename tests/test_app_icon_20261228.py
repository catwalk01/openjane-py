"""タスクバー／ウィンドウ／exe アイコンの回帰テスト。

QtWidgets はこのVMで import できない（libEGLなし）ため、
純粋ロジック（AppUserModelID）と配線・パッケージングを固定する。
実際のタスクバー表示は Windows 実機確認（WINDOWS-CHECK）。
"""
from pathlib import Path

from openjane.appicon import (APP_USER_MODEL_ID, ICON_SIZES,
                              set_windows_app_user_model_id)

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def test_app_user_model_id_windows_only():
    calls = []

    class FakeShell32:
        @staticmethod
        def SetCurrentProcessExplicitAppUserModelID(app_id):
            calls.append(app_id)
            return 0

    assert set_windows_app_user_model_id(
        platform="win32", loader=FakeShell32) is True
    assert calls == [APP_USER_MODEL_ID]
    # Windows 以外では呼ばない
    assert set_windows_app_user_model_id(
        platform="linux", loader=FakeShell32) is False
    assert calls == [APP_USER_MODEL_ID]

    class FailingShell32:
        @staticmethod
        def SetCurrentProcessExplicitAppUserModelID(app_id):
            raise OSError("nope")

    # 失敗しても起動を止めない
    assert set_windows_app_user_model_id(
        platform="win32", loader=FailingShell32) is False


def test_icon_sizes_cover_taskbar_to_large():
    assert ICON_SIZES[0] == 16
    assert 32 in ICON_SIZES and 48 in ICON_SIZES
    assert ICON_SIZES[-1] == 256
    assert list(ICON_SIZES) == sorted(ICON_SIZES)


def test_app_and_main_window_set_window_icon():
    app = (SRC / "app.py").read_text(encoding="utf-8")
    # 識別子は QApplication／窓より前、アイコンは窓より前
    assert app.index("set_windows_app_user_model_id()") \
        < app.index("app = QApplication(sys.argv)") \
        < app.index("apply_app_icon(app)") \
        < app.index("window = MainWindow(")
    # メインウィンドウ自体にも明示（直接構築でも欠けない）
    assert "self.setWindowIcon(make_app_icon())" in app
    icon = (SRC / "appicon.py").read_text(encoding="utf-8")
    assert "app.setWindowIcon(icon)" in icon
    assert 'app.setApplicationName("OpenJane-Py")' in icon


def test_exe_icon_is_generated_not_silently_missing():
    spec = (ROOT / "packaging" / "openjane.spec").read_text(
        encoding="utf-8")
    # icon.ico が無ければ生成し、無言でアイコン無しにしない
    assert "make_icon.py" in spec
    assert "icon=str(ICON)" in spec
    assert "else None" not in spec
    for script in ("build.bat", "build.ps1"):
        text = (ROOT / "packaging" / script).read_text(
            encoding="utf-8")
        assert "make_icon.py" in text, script
        # 保存先案内はポータブル配置（exe直下）が正
        assert "APPDATA" not in text, script
    workflow = (ROOT / ".github" / "workflows"
                / "build-windows.yml").read_text(encoding="utf-8")
    assert "make_icon.py" in workflow
