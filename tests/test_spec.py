"""2ch仕様メモ（Samba24）準拠のテスト。ドメインは現在の5ch.io。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.dat import parse_relocation, parse_setting_txt
from openjane.model import Thread
from openjane.net import USER_AGENT
from openjane.post import PostStatus, parse_response


def test_user_agent_format():
    # Monazilla/1.00 ブラウザ名/バージョン
    assert USER_AGENT == "Monazilla/1.00 OpenJane-Py/0.1.0"


def test_kako_urls():
    # 5ch は oyster を先に試し、旧 kako 倉庫は試さない。
    # 最後は kako.5ch.io の閲覧ページ（kako_html_url）
    t = Thread(board_url="https://hayabusa9.5ch.io/news4vip/",
               dat_name="1700000000")
    assert t.kako_urls() == [
        "https://hayabusa9.5ch.io/news4vip/oyster/1700/1700000000.dat",
    ]
    assert t.kako_html_url() == \
        "https://kako.5ch.io/test/read.cgi/news4vip/1700000000/"
    t9 = Thread(board_url="https://hayabusa9.5ch.io/news4vip/",
                dat_name="100000000")
    assert t9.kako_urls() == [
        "https://hayabusa9.5ch.io/news4vip/oyster/1000/100000000.dat",
    ]
    # bbspink は oyster の後に旧 kako 倉庫も試す
    pink = Thread(board_url="https://mercury.bbspink.com/avideo/",
                  dat_name="1788606033")
    assert pink.kako_urls() == [
        "https://mercury.bbspink.com/avideo/oyster/1788/1788606033.dat",
        "https://mercury.bbspink.com/avideo/kako/1788/17886/1788606033.dat.gz",
        "https://mercury.bbspink.com/avideo/kako/1788/17886/1788606033.dat",
    ]
    assert pink.kako_html_url() == ""
    # 2ch互換板は従来の kako 倉庫だけ
    edge = Thread(board_url="https://bbs.eddibb.cc/liveedge/",
                  dat_name="1792148654")
    assert edge.kako_urls() == [
        "https://bbs.eddibb.cc/liveedge/kako/1792/17921/1792148654.dat.gz",
        "https://bbs.eddibb.cc/liveedge/kako/1792/17921/1792148654.dat",
    ]
    edge9 = Thread(board_url="https://bbs.eddibb.cc/liveedge/",
                   dat_name="123456789")
    assert edge9.kako_urls()[0] == \
        "https://bbs.eddibb.cc/liveedge/kako/123/123456789.dat.gz"


def test_setting_txt():
    raw = "BBS_TITLE=テスト板\nBBS_MESSAGE_COUNT=2048\n".encode("cp932")
    settings = parse_setting_txt(raw)
    assert settings["BBS_TITLE"] == "テスト板"
    assert settings["BBS_MESSAGE_COUNT"] == "2048"


def test_relocation():
    html = ('<html><head><title>2chbbs..</title></head><body>'
            '<a href="https://newserver.5ch.io/news4vip/">GO !</a>'
            '</body></html>').encode("cp932")
    assert parse_relocation(html) == "https://newserver.5ch.io/news4vip/"
    normal = "<html><head><title>通常の板</title></head></html>".encode("cp932")
    assert parse_relocation(normal) is None


def test_post_cookie_confirm():
    html = ("<html><!-- 2ch_X:cookie -->\n書き込み確認\n"
            '<input type=hidden name="code" value="xyz">')
    r = parse_response(html, 200)
    assert r.status is PostStatus.CONFIRM
    assert r.confirm_fields["code"] == "xyz"


def test_post_ocha_and_error():
    ocha = ("<HTML><HEAD><TITLE>お茶でも飲みましょう。</TITLE></HEAD>"
            "サーバの負荷が高いので書きこめません。</HTML>")
    r = parse_response(ocha, 200)
    assert r.status is PostStatus.ERROR
    assert "負荷" in r.message
    err = ("<html><!-- 2ch_X:error --><head><title>ＥＲＲＯＲ！</title>"
           "</head><body><b>本文が長すぎます</b></body></html>")
    r = parse_response(err, 200)
    assert r.status is PostStatus.ERROR
    assert r.message == "本文が長すぎます"
