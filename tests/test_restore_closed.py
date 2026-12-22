"""戻る/進む廃止と「直前に閉じたスレを戻す」の回帰テスト。

GUIなしで確認できる範囲: アクション定義・既定キー/ジェスチャ・
旧設定ファイルの耐性・配線と理由表示のソース検査。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES, KeyConf

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "openjane"


def _source(name: str) -> str:
    return (SRC / name).read_text(encoding="utf-8")


def test_back_forward_actions_are_retired():
    assert "back" not in DEFAULT_ACTIONS
    assert "forward" not in DEFAULT_ACTIONS
    key, caption = DEFAULT_ACTIONS["restore_closed_tab"]
    assert key == "Ctrl+Shift+T"
    assert caption == "直前に閉じたスレを戻す"
    # スレを閉じる／戻すはジェスチャ既定にも入っている
    assert DEFAULT_GESTURES["↓→"] == "close_tab"
    assert DEFAULT_GESTURES["↓←"] == "restore_closed_tab"
    assert "back" not in DEFAULT_GESTURES.values()
    assert "forward" not in DEFAULT_GESTURES.values()


def test_old_keyconf_with_back_forward_loads(tmp_path):
    # 旧 keyconf.ini に back/forward が残っていても壊れず、
    # 既定キー（Ctrl+Shift+T）がそのまま効く
    (tmp_path / "keyconf.ini").write_text(
        "[Key]\nback = Alt+Left\nforward = Alt+Right\n"
        "close_tab = Ctrl+Shift+W\n"
        "[Caption]\nback = 戻る\nforward = 進む\n",
        encoding="utf-8")
    conf = KeyConf.load(tmp_path / "keyconf.ini")
    assert "back" not in conf.keys
    assert "forward" not in conf.keys
    assert conf.keys["restore_closed_tab"] == "Ctrl+Shift+T"
    assert conf.keys["close_tab"] == "Ctrl+Shift+W"
    # 書き出しにも廃止アクションは残らない
    conf.save(tmp_path / "out.ini")
    out = (tmp_path / "out.ini").read_text(encoding="utf-8")
    assert "restore_closed_tab = Ctrl+Shift+T" in out
    assert "\nback =" not in out
    assert "\nforward =" not in out


def test_restore_closed_tab_wiring_and_reasons():
    menus = _source("menus.py")
    assert '"restore_closed_tab": self.restore_closed_tab' in menus
    assert 'thread_menu.addAction(a["restore_closed_tab"])' in menus
    assert 'a["back"]' not in menus
    assert 'a["forward"]' not in menus

    threadops = _source("threadops.py")
    assert "def restore_closed_tab(self)" in threadops
    # RecentlyClosed の先頭を消費して開く（繰り返しで古い順に戻る）
    assert "entry = entries.pop(0)" in threadops
    assert "RecentlyClosed.dat" in threadops
    # 履歴保存に失敗しても開くこと自体は続け、理由を添える
    assert "履歴の保存に失敗" in threadops
    # 履歴なし・既に開いている・ロック中は理由を表示する
    assert "最近閉じたスレの履歴がありません" in threadops
    assert "既に開いているためそのタブへ移動しました" in threadops
    assert "ロック中のタブです" in threadops
    assert "直前に閉じたスレを戻しました" in threadops


def test_jump_back_forward_ui_is_gone():
    # レスジャンプ自体は残るが、戻る/進むUIと履歴は消えている
    app = _source("app.py")
    assert "def jump_to_res(self, number: int, view=None)" in app
    for name in ("app.py", "inputops.py", "dialogs.py", "menus.py"):
        source = _source(name)
        assert "jump_back" not in source, name
        assert "jump_forward" not in source, name
        assert "jump_history" not in source, name


def test_recent_list_broken_when_does_not_crash(tmp_path):
    # 手編集・旧形式の NaN / inf 時刻で int() が落ちて
    # 起動が止まらない（壊れた時刻は 0 へ寄せる）
    import json

    from openjane.session import RecentList

    path = tmp_path / "RecentlyClosed.dat"
    path.write_text(json.dumps([
        {"board_url": "https://a.example/b/",
         "dat_name": "1", "title": "x", "when": float("nan")},
        {"board_url": "https://a.example/b/",
         "dat_name": "2", "title": "y", "when": float("inf")},
        {"board_url": "https://a.example/b/",
         "dat_name": "3", "title": "z", "when": 123},
    ]), encoding="utf-8")
    loaded = RecentList.load(path)
    assert [e.when for e in loaded.entries] == [0, 0, 123]


def _threadops_methods(*names):
    import ast
    import textwrap

    from openjane.logdeleteconfirm import thread_identity
    from openjane.model import Thread

    src = _source("threadops.py")
    tree = ast.parse(src)
    namespace = {"Thread": Thread,
                 "thread_identity": thread_identity}
    for name in names:
        method = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef)
            and node.name == name)
        exec(textwrap.dedent(ast.get_source_segment(src, method)),
             namespace)  # noqa: S102 - 自リポジトリの実メソッド
    return namespace


def test_restore_matches_open_tab_despite_notation(tmp_path):
    # 履歴（http・末尾スラッシュなし・.dat付き）と開いている
    # タブ（https・スラッシュあり）が同一スレなら、二重に
    # 開かず既存タブへ移動する
    from openjane.model import Thread
    from openjane.session import RecentEntry, RecentList

    ns = _threadops_methods("restore_closed_tab",
                            "_existing_tab_thread")
    existing = Thread(board_url="https://a.example/b/",
                      dat_name="1700000000", title="既存")
    opened = []

    class _Status:
        messages = []

        def showMessage(self, message):  # noqa: N802
            self.messages.append(message)

    class _Host:
        config_dir = tmp_path
        locked_views = set()
        tabs = {("https://a.example/b/", "1700000000"):
                (existing, object())}

        def __init__(self):
            self.recent_closed = RecentList(entries=[RecentEntry(
                "http://a.example/b", "1700000000.dat", "既存", 1)])
            self._status = _Status()

        def statusBar(self):  # noqa: N802
            return self._status

        def _refresh_history_menu(self):
            pass

        def _open_thread_from_list(self, thread):
            opened.append(thread)
            return True

    for name in ("restore_closed_tab", "_existing_tab_thread"):
        setattr(_Host, name, ns[name])
    host = _Host()
    host.restore_closed_tab()
    assert host.recent_closed.entries == []
    assert "既に開いている" in host._status.messages[-1]


def test_restore_requeues_history_when_open_fails(tmp_path):
    # open_tab の例外等でタブが開いていないのに「戻しました」
    # と出して履歴だけ消費しない。先頭へ戻して再試行できる
    from openjane.session import RecentEntry, RecentList

    ns = _threadops_methods("restore_closed_tab",
                            "_existing_tab_thread")

    class _Status:
        messages = []

        def showMessage(self, message):  # noqa: N802
            self.messages.append(message)

    class _Host:
        config_dir = tmp_path
        locked_views = set()
        tabs = {}

        def __init__(self):
            self.recent_closed = RecentList(entries=[RecentEntry(
                "https://a.example/b/", "1700000000", "題", 1)])
            self._status = _Status()

        def statusBar(self):  # noqa: N802
            return self._status

        def _refresh_history_menu(self):
            pass

        def _open_thread_from_list(self, _thread):
            return False  # タブが開かなかった

    for name in ("restore_closed_tab", "_existing_tab_thread"):
        setattr(_Host, name, ns[name])
    host = _Host()
    host.restore_closed_tab()
    assert len(host.recent_closed.entries) == 1
    assert host.recent_closed.entries[0].dat_name == "1700000000"
    assert "履歴に戻しました" in host._status.messages[-1]
    saved = RecentList.load(tmp_path / "RecentlyClosed.dat")
    assert len(saved.entries) == 1
