"""外部板登録のテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.external import ExternalBoards


def test_external_boards(tmp_path):
    ext = ExternalBoards()
    board = ext.add("テスト板", "https://example.com/test")
    assert board is not None
    assert board.url == "https://example.com/test/"  # 末尾スラッシュ補完
    assert board.category == "外部板"
    # 同じURLは名前更新のみ
    ext.add("テスト板2", "https://example.com/test/")
    assert len(ext.boards) == 1
    assert ext.boards[0].name == "テスト板2"
    # 不正な入力は弾く
    assert ext.add("", "https://example.com/x/") is None
    assert ext.add("名前", "ftp://example.com/") is None
    # 保存・読み込み
    path = tmp_path / "external_boards.json"
    ext.save(path)
    loaded = ExternalBoards.load(path)
    assert loaded.boards[0].name == "テスト板2"
    loaded.remove("https://example.com/test")
    assert loaded.boards == []
    assert ExternalBoards.load(tmp_path / "none.json").boards == []
