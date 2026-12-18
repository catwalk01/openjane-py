"""外部板の下書き宛先が5ch宛てにならないことの回帰テスト。

外部板のスレをURL・お気に入り・リンクから開くと、現在の板
（板タブ）は前に開いていた5chの板のままなことがある。
新規下書きの宛先を現在の板から決めると、外部板を見ながら
作った下書きが5ch宛てになってしまう。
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


VIP = _Board("VIP", "https://hayabusa9.5ch.io/news4vip/")
KENMO_THREAD = _Thread("http://kenmo.org/poverty/",
                       "1797480090", "外部板スレ")


def _editor(kind, thread, **window_kwargs):
    window = SimpleNamespace(
        current_board=VIP, current_thread=thread,
        board_registry={}, open_boards=[],
        external_boards=SimpleNamespace(boards=[
            _Board("貧困板", "http://kenmo.org/poverty/")]),
        **window_kwargs)
    editor = SimpleNamespace(kind=kind, window=window)
    # _board_name_for も実物を使う
    editor._board_name_for = lambda url: _method(
        "draft_editor.py", "DraftEditorWidget",
        "_board_name_for", {})(editor, url)
    return editor


def test_new_reply_draft_targets_visible_external_thread():
    func = _method("draft_editor.py", "DraftEditorWidget",
                   "_new_draft_target", {})
    target = func(_editor("reply", KENMO_THREAD))
    assert target["board_url"] == "http://kenmo.org/poverty/"
    assert target["board_name"] == "貧困板"
    assert target["dat_name"] == "1797480090"
    assert target["thread_title"] == "外部板スレ"


def test_new_thread_draft_targets_visible_external_board():
    func = _method("draft_editor.py", "DraftEditorWidget",
                   "_new_draft_target", {})
    target = func(_editor("thread", KENMO_THREAD))
    assert target["board_url"] == "http://kenmo.org/poverty/"
    assert target["dat_name"] == ""
    assert target["thread_title"] == ""


def test_new_draft_without_thread_uses_current_board():
    func = _method("draft_editor.py", "DraftEditorWidget",
                   "_new_draft_target", {})
    target = func(_editor("reply", None))
    assert target["board_url"] == VIP.url
    assert target["dat_name"] == ""
    # ログ検索結果では dat を固定しない（従来通り）
    target = func(_editor(
        "reply", _Thread("local://poverty/", "999", "ログ")))
    assert target["board_url"] == VIP.url
    assert target["dat_name"] == ""


def test_draft_roundtrip_and_target_label_shows_url(tmp_path):
    from openjane.drafts import Draft, DraftStore
    path = tmp_path / "drafts.json"
    store = DraftStore(path)
    store.add(Draft(kind="reply", message="本文",
                    board_url="http://bbs.eddibb.cc/liveedge/",
                    board_name="実況板", dat_name="1797567681",
                    thread_title="外部スレ"))
    loaded = DraftStore(path).drafts[0]
    assert loaded.board_url == "http://bbs.eddibb.cc/liveedge/"
    assert loaded.dat_name == "1797567681"
    # 板名だけでなくURLも見える（宛先違いに気づける）
    assert "http://bbs.eddibb.cc/liveedge/" in loaded.target_label
    assert "実況板" in loaded.target_label
    # 壊れた宛先（スレ未指定）もそのまま表示する
    broken = Draft(kind="reply", board_url=VIP.url,
                   board_name="VIP")
    assert VIP.url in broken.target_label
    assert "スレ未指定" in broken.target_label


def _resolve():
    namespace = {"Board": _Board, "Thread": _Thread}
    return _method("writeops.py", "WriteOpsMixin",
                   "_resolve_draft_target", namespace)


def _draft(**kwargs):
    base = dict(kind="reply", board_url="", board_name="",
                dat_name="", thread_title="")
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_resolve_external_draft_keeps_external_url():
    resolve = _resolve()
    window = SimpleNamespace(
        board_registry={}, tabs={}, current_board=VIP,
        current_thread=KENMO_THREAD)
    board, thread, reason = resolve(window, _draft(
        board_url="http://kenmo.org/poverty/",
        board_name="貧困板", dat_name="1797480090",
        thread_title="外部板スレ"))
    assert reason == ""
    assert board.url == "http://kenmo.org/poverty/"
    assert thread.board_url == "http://kenmo.org/poverty/"


def test_resolve_broken_draft_shows_both_urls_and_stops():
    resolve = _resolve()
    window = SimpleNamespace(
        board_registry={}, tabs={}, current_board=VIP,
        current_thread=KENMO_THREAD)
    # 外部板を見ながら作ったのに5chの板だけ保存された壊れた下書き
    board, thread, reason = resolve(window, _draft(
        board_url=VIP.url, board_name="VIP"))
    assert board is None and thread is None
    assert VIP.url in reason
    assert "http://kenmo.org/poverty/" in reason
    assert "投稿しません" in reason


def test_resolve_dat_without_board_url_does_not_mix():
    resolve = _resolve()
    window = SimpleNamespace(
        board_registry={}, tabs={}, current_board=VIP,
        current_thread=KENMO_THREAD)
    # datだけあって板URLが無い下書きを現在の板（5ch）と
    # 組み合わせて同じdat番号の別スレへ書かない
    board, thread, reason = resolve(
        window, _draft(dat_name="1111111111"))
    assert board is None and thread is None
    assert "宛先URLが未指定" in reason
    # 表示中スレとdatが一致すればその板が宛先
    board, thread, reason = resolve(
        window, _draft(dat_name="1797480090"))
    assert reason == ""
    assert board.url == "http://kenmo.org/poverty/"


def test_post_url_for_external_board():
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
    poster = Poster(opener=opener)
    result = poster.post_reply(
        "http://kenmo.org/poverty/", "1797480090",
        name="", mail="sage", message="テスト")
    assert result.status is PostStatus.SUCCESS
    assert opener.requests[0].full_url == \
        "http://kenmo.org/test/bbs.cgi"
    body = opener.requests[0].data.decode("ascii")
    assert "bbs=poverty" in body
    assert "key=1797480090" in body
    # パス付き外部板は prefix を落とさない
    opener2 = _Opener()
    Poster(opener=opener2).post_reply(
        "https://example.com/bbs/liveedge/", "123",
        name="", mail="", message="x")
    assert opener2.requests[0].full_url == \
        "https://example.com/bbs/test/bbs.cgi"


def test_success_page_with_confirm_word_is_not_confirm():
    from openjane.post import PostStatus, parse_response
    # 成功ページ本文に「書き込み確認」の語があっても確認扱いに
    # しない（直接投稿で書き込み画面が立ち上がらない）
    html = ("<html><head><title>書きこみました</title></head>"
            "<body>書きこみました。書き込み確認は不要です。"
            "</body></html>")
    assert parse_response(html, 200).status is PostStatus.SUCCESS
    # 本物の確認画面（タイトル＋隠しフィールド）は確認のまま
    confirm = ("<html><head><title>書き込み確認</title></head>"
               '<body><input type=hidden name="code" value="x">'
               "全責任を負うことを承諾して書き込む</body></html>")
    result = parse_response(confirm, 200)
    assert result.status is PostStatus.CONFIRM
    assert result.confirm_fields["code"] == "x"


def test_post_guard_message_shows_urls():
    from openjane.postguard import post_target_confirm_message
    message = post_target_confirm_message(
        "VIP", VIP.url, "投稿先スレ", "111",
        [KENMO_THREAD], "VIP", VIP.url)
    assert VIP.url in message
    assert "http://kenmo.org/poverty/" in message


def test_direct_post_dialog_only_on_confirm_wiring():
    write = _src("write_dialog.py")
    posted = write[write.index("    def on_posted"):]
    # 書き込み画面を表示するのは確認画面のときだけ
    assert posted.count("self.exec()") == 1
    confirm_part = posted[posted.index("PostStatus.CONFIRM"):]
    assert "self.exec()" in confirm_part
    # 宛先URLが画面にも出る
    assert "宛先" in write and "board.url" in write
    editor = _src("draft_editor.py")
    assert "draft.target_label" in editor
