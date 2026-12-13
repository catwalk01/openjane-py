"""接続失敗（DNS・タイムアウト等）で例外を投げないことのテスト。

fetch / Poster が例外を投げるとワーカースレッドで握り潰され、
UI が「取得中…」「送信中…」のまま固まる。
"""

import sys
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane import net
from openjane.post import Poster, PostStatus


class _FailingOpener:
    def open(self, req, timeout=None):
        raise urllib.error.URLError("Name or service not known")


def test_fetch_connection_failure_returns_status_zero():
    with mock.patch.object(net.urllib.request, "build_opener",
                           return_value=_FailingOpener()):
        result = net.fetch("https://example.invalid/bbsmenu.html")
    assert result.status == 0
    assert result.body == b""
    assert "Name or service not known" in result.error


def test_fetch_timeout_returns_status_zero():
    class TimeoutOpener:
        def open(self, req, timeout=None):
            raise TimeoutError("timed out")

    with mock.patch.object(net.urllib.request, "build_opener",
                           return_value=TimeoutOpener()):
        result = net.fetch("https://example.com/")
    assert result.status == 0
    assert result.error


def test_post_connection_failure_returns_error_result():
    poster = Poster(opener=_FailingOpener())
    result = poster.post_reply("https://example.invalid/board/",
                               "1234567890", name="", mail="sage",
                               message="test")
    assert result.status is PostStatus.ERROR
    assert "接続に失敗" in result.message
