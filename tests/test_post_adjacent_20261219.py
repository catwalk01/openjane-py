"""直近3機能（メモ欄／Shift+Enter直接投稿／誤爆防止）の
隣接漏れ自己監査（2026-12-19）の回帰テスト。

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
    """クラスメソッドのソースを切り出して関数として返す。"""
    tree = ast.parse(_src(filename))
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) \
                        and item.name == method_name:
                    # 相対 import は絶対 import へ寄せて実行する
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
    from openjane import postguard
    namespace = {"Board": _Board, "Thread": _Thread}
    # メソッド内の相対 import を実モジュールへ寄せる
    sys.modules.setdefault("openjane.postguard", postguard)
    func = _method("writeops.py", "WriteOpsMixin",
                   "_resolve_draft_target", namespace)
    return func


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


def test_resolve_blocks_local_draft_target():
    resolve = _resolve()
    board, thread, reason = resolve(
        _window(), _draft(board_url="local://poverty/",
                          dat_name="111"))
    assert board is None and thread is None
    assert "書き込めません" in reason


def test_resolve_matches_thread_across_scheme_spelling():
    resolve = _resolve()
    tab_thread = _Thread("https://hayabusa9.5ch.io/news4vip/",
                         "111", "表示中")
    window = _window(
        board_registry={
            "https://hayabusa9.5ch.io/news4vip/":
                _Board("VIP", "https://hayabusa9.5ch.io/news4vip/")},
        tabs={("x", "111"): (tab_thread, object())})
    board, thread, reason = resolve(
        window, _draft(board_url="http://hayabusa9.5ch.io/news4vip",
                       dat_name="111"))
    assert reason == ""
    # 別表記でも既存タブのスレそのもの（重複タブを作らない）
    assert thread is tab_thread
    assert board.url == "https://hayabusa9.5ch.io/news4vip/"


def test_resolve_does_not_borrow_local_or_other_board_thread():
    resolve = _resolve()
    board = _Board("VIP", "https://hayabusa9.5ch.io/news4vip/")
    # 宛先未指定の下書き＋表示中がログ検索結果（local://）
    window = _window(
        current_board=board,
        current_thread=_Thread("local://poverty/", "999", "ログ"))
    _b, thread, reason = resolve(window, _draft())
    assert thread is None and "投稿しません" in reason
    # 宛先の板と違う板の表示中スレも流用しない
    window = _window(
        current_board=board,
        current_thread=_Thread("https://egg.5ch.io/applism/",
                               "999", "別板"))
    _b, thread, reason = resolve(window, _draft())
    assert thread is None and "投稿しません" in reason
    assert "https://egg.5ch.io/applism/" in reason
    # 宛先未指定の下書きは、同じ板の表示中スレへも無言で
    # すり替えない（2026-12-19 再監査で仕様変更。宛先表示が
    # 「未指定」のまま表示中スレへ投稿できてしまうため）
    current = _Thread("http://hayabusa9.5ch.io/news4vip",
                      "111", "表示中")
    window = _window(current_board=board, current_thread=current)
    _b, thread, reason = resolve(window, _draft())
    assert thread is None and "投稿しません" in reason
    assert "宛先が未指定" in reason


class _View:
    def __init__(self, visible=True):
        self._visible = visible

    def isVisible(self):
        return self._visible


class _Group:
    def __init__(self, view):
        self._view = view

    def count(self):
        return 1 if self._view is not None else 0

    def currentWidget(self):
        return self._view


class _Detached:
    def __init__(self, view, visible=True, minimized=False):
        self.view = view
        self._visible = visible
        self._minimized = minimized

    def isVisible(self):
        return self._visible

    def isMinimized(self):
        return self._minimized


def test_visible_threads_excludes_hidden_pane_and_minimized():
    func = _method("writeops.py", "WriteOpsMixin",
                   "_visible_threads_for_post_guard", {})
    hidden = _Thread("https://a.example/b/", "1", "隠れた側")
    shown = _Thread("https://a.example/b/", "2", "分離窓")
    minimized = _Thread("https://a.example/b/", "3", "最小化")
    views = {}
    hidden_view, shown_view, min_view = _View(False), _View(), _View()
    views[id(hidden_view)] = hidden
    views[id(shown_view)] = shown
    views[id(min_view)] = minimized
    window = SimpleNamespace(
        thread_tabs=_Group(hidden_view),   # 2ペインで一覧側表示中
        thread_tabs_b=None,
        detached_windows=[_Detached(shown_view),
                          _Detached(min_view, minimized=True)],
        tabs={},
        _thread_for_view=lambda v: views.get(id(v)))
    assert func(window) == [shown]


def test_new_draft_target_does_not_mix_board_and_dat():
    func = _method("draft_editor.py", "DraftEditorWidget",
                   "_new_draft_target", {})
    board = _Board("VIP", "https://hayabusa9.5ch.io/news4vip/")

    def editor(kind, thread):
        return SimpleNamespace(
            kind=kind, _board_name_for=lambda _url: "",
            window=SimpleNamespace(current_board=board,
                                   current_thread=thread))

    # ログ検索結果を見ながら新規作成しても dat を固定しない
    target = func(editor(
        "reply", _Thread("local://poverty/", "999", "ログ")))
    assert target["board_url"] == board.url
    assert target["dat_name"] == "" and target["thread_title"] == ""
    # 現在の板と違う板（外部板等）のスレでは、その板・スレを
    # 宛先にする（現在の板＝5ch宛てにしない）
    target = func(editor(
        "reply", _Thread("https://egg.5ch.io/applism/",
                         "999", "別板")))
    assert target["board_url"] == "https://egg.5ch.io/applism/"
    assert target["dat_name"] == "999"
    # 同じ板なら固定する（表記違い含む）
    target = func(editor(
        "reply", _Thread("http://hayabusa9.5ch.io/news4vip",
                         "111", "表示中")))
    assert target["dat_name"] == "111"
    assert target["thread_title"] == "表示中"
    # スレ立て下書きに表示中スレのタイトルを混ぜない
    target = func(editor(
        "thread", _Thread(board.url, "111", "表示中")))
    assert target["dat_name"] == "" and target["thread_title"] == ""


def test_close_blocked_while_posting_wiring():
    dialogs = _src("dialogs.py")
    draft_dialog = dialogs[dialogs.index("class DraftDialog"):]
    # 閉じるボタン（accept）・Esc（reject）・×（closeEvent）全部
    for name in ("def accept", "def reject", "def closeEvent"):
        assert name in draft_dialog
    assert draft_dialog.count("_direct_posting()") >= 3
    assert "結果が出るまで閉じられません" in draft_dialog
    write = _src("write_dialog.py")
    assert "def closeEvent" in write
    reject = write[write.index("    def reject"):]
    reject = reject[:reject.index("    def do_post")]
    assert "_posting" in reject
    assert "結果が出るまで閉じられません" in reject


def test_direct_post_ime_and_failure_wiring():
    editor = _src("draft_editor.py")
    direct = editor[editor.index("    def _direct_post"):]
    direct = direct[:direct.index("    def _post")]
    # ボタン／ジェスチャ経由でも IME 変換中は投稿しない
    assert "shortcut.composing" in direct
    assert "IME変換中です" in direct
    # 自動保存の保存失敗で例外を投げ続けない
    assert editor.count("except OSError") >= 3
    assert "下書きを保存できませんでした" in editor
    # スレ立てタイトル空は理由付きで止める（直接投稿含む）
    write = _src("write_dialog.py")
    assert "タイトルが空です" in write
    # 同期例外でも完了通知・送信中解除を保証する
    assert "except Exception" in write
    writeops = _src("writeops.py")
    direct_ops = writeops[writeops.index("def post_draft_direct"):]
    direct_ops = direct_ops[:direct_ops.index("def post_submit_action")]
    assert "finally:" in direct_ops
    assert "on_done(ok, message)" in direct_ops


def test_memo_kind_switch_blocked_while_posting_wiring():
    writeops = _src("writeops.py")
    show = writeops[writeops.index("def show_memo_panel"):]
    show = show[:show.index("def hide_memo_panel")]
    # 送信中の種類指定で設定・タイトルだけ先に変えない
    assert "_direct_posting" in show
    assert "kind = editor.kind" in show
