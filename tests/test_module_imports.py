"""起動時 ModuleNotFoundError の回帰テスト。

2026-12-25、リモートの image_viewer.py がファイル全体を
base64 文字列として保存された状態で push され、PyInstaller が
モジュールとして取り込めず、起動時に
``ModuleNotFoundError: No module named 'openjane.image_viewer'``
になった。ローカル側で検出できる範囲として、全モジュールが
Python として構文解析でき、パッケージ内 import がすべて
実在モジュールへ解決できることを固定する。
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _modules():
    return {p.stem for p in SRC.glob("*.py")}


def test_all_modules_parse_as_python():
    # base64 化されたファイルは構文解析で落ちる（長い1トークン等）
    for path in sorted(SRC.glob("*.py")):
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_all_package_imports_resolve():
    modules = _modules()
    missing = []
    for path in sorted(SRC.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"),
                         filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                if node.module:
                    top = node.module.split(".")[0]
                    if top not in modules:
                        missing.append((path.name, node.lineno, node.module))
                else:
                    for alias in node.names:
                        if alias.name not in modules:
                            missing.append(
                                (path.name, node.lineno, alias.name))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("openjane."):
                        top = alias.name.split(".")[1]
                        if top not in modules:
                            missing.append(
                                (path.name, node.lineno, alias.name))
            elif (isinstance(node, ast.ImportFrom) and node.module
                  and node.module.startswith("openjane.")):
                top = node.module.split(".")[1]
                if top not in modules:
                    missing.append((path.name, node.lineno, node.module))
    assert missing == []


def test_dynamic_openjane_references_resolve():
    modules = _modules()
    refs = set()
    for path in SRC.glob("*.py"):
        refs.update(re.findall(r"openjane\.([a-z_][a-z0-9_]*)",
                               path.read_text(encoding="utf-8")))
    assert refs <= modules


def test_dialogs_image_viewer_import_target_exists():
    dialogs = (SRC / "dialogs.py").read_text(encoding="utf-8")
    assert "from .image_viewer import ImageViewerDialog" in dialogs
    viewer = (SRC / "image_viewer.py").read_text(encoding="utf-8")
    tree = ast.parse(viewer)
    classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
    assert {"ImageViewerDialog", "ImageViewerWidget"} <= classes


def test_spec_collects_src_package():
    spec = (ROOT / "packaging" / "openjane.spec").read_text(
        encoding="utf-8")
    # pathex が src を指していれば、静的 import される
    # openjane.* は PyInstaller が自動で取り込む
    assert 'pathex=[str(ROOT / "src")]' in spec
    launcher = (ROOT / "packaging" / "launcher.py").read_text(
        encoding="utf-8")
    assert "from openjane.app import main" in launcher
