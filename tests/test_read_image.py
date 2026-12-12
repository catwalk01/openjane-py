"""既読管理と画像埋め込みのテスト。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.readstate import ReadState
from openjane.render import body_to_html, image_urls

BOARD = "https://hayabusa9.5ch.net/news4vip/"


def test_readstate(tmp_path):
    state = ReadState()
    assert state.read_count(BOARD, "1700000000") == 0
    assert state.unread(BOARD, "1700000000", 120) == 120
    state.mark_read(BOARD, "1700000000", 100)
    assert state.unread(BOARD, "1700000000", 120) == 20
    state.mark_read(BOARD, "1700000000", 50)  # 巻き戻らない
    assert state.read_count(BOARD, "1700000000") == 100
    path = tmp_path / "readstate.json"
    state.save(path)
    assert ReadState.load(path).read_count(BOARD, "1700000000") == 100
    assert ReadState.load(tmp_path / "none.json").entries == {}


def test_image_urls_and_embed():
    body = "見て https://example.com/pic.jpg と https://example.com/page"
    assert image_urls(body) == ["https://example.com/pic.jpg"]
    html = body_to_html(body, embed_images=True)
    assert '<img class="thumb" src="https://example.com/pic.jpg"' in html
    assert 'class="image-link"' in html
    html_plain = body_to_html(body)
    assert "<img" not in html_plain
