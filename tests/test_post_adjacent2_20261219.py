"""直近push（外部板下書き宛先・直接投稿で書き込み欄が
立ち上がる問題の修正）の隣接漏れ再監査（2026-12-19）の
回帰テスト。

GUIモジュールは libEGL が無く import できないため、対象
メソッドだけ AST で切り出してフェイク相手に実動作を見る。
配線だけの箇所は既存テストと同じくソース確認に留める。
"""

import ast
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"
sys.path.insert(0, str(ROOT / "src"))


def _src(name):
    return (SRC / name).read_text(encoding="utf-8")


def _method(filename, class_name, method_name, namespace):
    tree = ast.parse(_src(filename))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) \
                        and item.name == method_name:
                    for sub in ast.walk(item):
                        if isinstance(sub, ast.ImportFrom) \
                                and sub.level == 1 and sub.module:
                            sub.level = 0
                            sub.module = f"openjane.{sub.module}"
                    module = ast.Module(body=[item],
                                        type_ignores=[])
                    ast.fix_missing_locations(module)
                    exec(compile(module, filename, "exec"),
                         namespace)
                    return namespace[method_name]
    raise AssertionError(f"{class_name}.{method_name} not found")


class _Board:
    def __init__(self, name="", url=""):
        self.name = name
        self.url = url


class _Thread:
    def __init__(self, board_url="", dat_name="", title=""):
        self.board_url = board_url
        self.dat_name = dat_name
        self.title = title


def _resolve():
    return _method("writeops.py", "WriteOpsMixin",
                   "_resolve_draft_target",
                   {"Board": _Board, "Thread": _Thread})


def _draft(**kwargs):
    base = dict(kind="reply", board_url="", board_name="",
                dat_name="", thread_title="")
    base.update(kwargs)
    return SimpleNamespace(**base)


def _window(**kwargs):
    base = dict(board_registry={}, tabs={},
                current_board=None, current_thread=None)
    base.update(kwargs)
    return SimpleNamespace(**base)


VIP = _Board("VIP", "https://hayabusa9.5ch.io/news4vip/")


def test_resolve_unspecified_draft_never_adopts_visible():
    resolve = _resolve()
    visible = _Thread(VIP.url, "111", "表示中")
    window = _window(current_board=VIP, current_thread=visible)
    # レス下書き・スレ立て下書きとも宛先未指定は止める
    for kind in ("reply", "thread"):
        board, thread, reason = resolve(
            window, _draft(kind=kind))
        assert board is None and thread is None
        assert "宛先が未指定" in reason
        assert "投稿しません" in reason
        assert VIP.url in reason


def test_resolve_canonicalizes_thread_url_and_schemeless():
    resolve = _resolve()
    window = _window(current_board=VIP)
    # 宛先欄にスレURLが保存されていても板＋datへ寄せる
    board, thread, reason = resolve(window, _draft(
        board_url="http://kenmo.org/test/read.cgi/poverty/1797480090/"))
    assert reason == ""
    assert board.url == "http://kenmo.org/poverty/"
    assert thread.dat_name == "1797480090"
    # datとスレURLが食い違う場合は止める
    board, thread, reason = resolve(window, _draft(
        board_url="http://kenmo.org/test/read.cgi/poverty/111/",
        dat_name="222"))
    assert board is None and "食い違" in reason
    # index.html付き・スキーム無し・.dat付きも寄せる
    board, thread, reason = resolve(window, _draft(
        board_url="kenmo.org/poverty/index.html",
        dat_name="1797480090.dat"))
    assert reason == ""
    assert board.url == "https://kenmo.org/poverty/"
    assert thread.dat_name == "1797480090"


def test_new_draft_target_ignores_hidden_thread_pane():
    func = _method("draft_editor.py", "DraftEditorWidget",
                   "_new_draft_target", {})
    hidden = _Thread("http://kenmo.org/poverty/", "999", "隠れた外部")
    editor = SimpleNamespace(
        kind="reply", _board_name_for=lambda _url: "",
        window=SimpleNamespace(
            current_board=VIP, current_thread=hidden,
            # 2ペインでスレ一覧側表示中＝表示中スレなし
            _visible_threads_for_post_guard=lambda: []))
    target = func(editor)
    # 一覧で見ている板（VIP）が宛先で、隠れたスレのdatは固定しない
    assert target["board_url"] == VIP.url
    assert target["dat_name"] == ""
    # 表示中なら従来どおり外部板スレが宛先
    editor.window._visible_threads_for_post_guard = \
        lambda: [hidden]
    target = func(editor)
    assert target["board_url"] == "http://kenmo.org/poverty/"
    assert target["dat_name"] == "999"


def test_parse_confirm_with_success_phrase_is_not_success():
    from openjane.post import PostStatus, parse_response
    # 同意文・引用に成功文句が混ざった確認画面を成功にしない
    # （未投稿なのに下書きが消える）
    html = ("<html><head><title>書き込み確認</title></head>"
            "<body>書きこみました、とはまだ言えません。"
            '<input type=hidden name="code" value="x">'
            "全責任を負うことを承諾して書き込む</body></html>")
    result = parse_response(html, 200)
    assert result.status is PostStatus.CONFIRM
    assert result.confirm_fields["code"] == "x"
    # エラータイトル＋本文の引用成功文句も成功にしない
    html = ("<html><head><title>ＥＲＲＯＲ</title></head>"
            "<body><b>書きこみました、は引用です</b></body></html>")
    assert parse_response(html, 200).status is PostStatus.ERROR
    # 成功タイトル＋本文の確認の語は成功のまま（直近修正の維持）
    html = ("<html><head><title>書きこみました</title></head>"
            "<body>書きこみました。書き込み確認は不要です。"
            "</body></html>")
    assert parse_response(html, 200).status is PostStatus.SUCCESS


def test_parse_confirm_single_quoted_hidden_fields():
    from openjane.post import PostStatus, parse_response
    html = ("<html>\n書き込み確認\n"
            "<input type='hidden' name='code' value='a b&amp;c'>"
            "<input type='hidden' name='time' value='1700000000'>")
    result = parse_response(html, 200)
    assert result.status is PostStatus.CONFIRM
    assert result.confirm_fields["code"] == "a b&c"
    assert result.confirm_fields["time"] == "1700000000"


def test_post_url_strips_board_file_and_dat_suffix():
    from openjane.post import Poster, PostStatus

    class _Resp:
        status = 200

        def read(self):
            return "書きこみました。".encode("cp932")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class _Opener:
        def __init__(self):
            self.requests = []

        def open(self, req, timeout=None):
            self.requests.append(req)
            return _Resp()

    opener = _Opener()
    result = Poster(opener=opener).post_reply(
        "http://kenmo.org/poverty/index.html", "1797480090.dat",
        name="", mail="sage", message="x")
    assert result.status is PostStatus.SUCCESS
    assert opener.requests[0].full_url == \
        "http://kenmo.org/test/bbs.cgi"
    body = opener.requests[0].data.decode("ascii")
    assert "bbs=poverty" in body
    assert "key=1797480090" in body
    assert opener.requests[0].get_header("Referer") == \
        "http://kenmo.org/poverty/"


def test_be_applies_only_to_5ch_boards():
    from openjane.be import be_applies_to_board
    assert be_applies_to_board("https://hayabusa9.5ch.io/news4vip/")
    assert be_applies_to_board("https://5ch.io/news4vip/")
    assert not be_applies_to_board("http://kenmo.org/poverty/")
    assert not be_applies_to_board("https://example.com/bbs/liveedge/")
    assert not be_applies_to_board("")
    assert not be_applies_to_board(None)
    # 書き込み画面側の配線: 外部板ではBEチェック無効、
    # 外部板投稿でBE Cookieを消さない
    write = _src("write_dialog.py")
    assert "be_applies_to_board(board.url)" in write
    assert "BEは5ch.ioの板にだけ使えます" in write
    assert 'getattr(self, "_be_applies", True)' in write
    # 直接投稿中（非表示）のBE確認はメインウィンドウ側に出す
    assert "self if self.isVisible()" in write


def test_direct_post_cleanup_and_double_open_wiring():
    writeops = _src("writeops.py")
    direct = writeops[writeops.index("def post_draft_direct"):]
    direct = direct[:direct.index("def post_submit_action")]
    # 下書き削除の保存失敗を成功メッセージに警告として残す
    assert "下書きの削除を" in direct
    assert "except OSError" in direct
    # 送信中の同じ下書きを書き込み画面で開き直せない
    open_draft = writeops[writeops.index("def open_draft"):]
    open_draft = open_draft[:open_draft.index("def open_write_dialog")]
    assert "_direct_posting_draft" in open_draft
    assert "送信中です" in open_draft
