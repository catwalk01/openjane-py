"""PyInstaller 用エントリポイント。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.app import main

if __name__ == "__main__":
    raise SystemExit(main())
