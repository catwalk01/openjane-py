"""選択URLをまとめて見開き（2画面）で開く機能のテスト。

QtWidgets はこのVMで import できない（libEGLなし）ため、
純粋ロジックは直接／ASTで実行し、配線はソース検査する。
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "openjane"


def _src(name: str) -> str:
    text = (SRC / name).read_text(encoding="utf-8")
    _extra = {'popupops.py': 'thumbnailops.py', 'contextmenus.py': 'logdeleteops.py', 'settings_dialog.py': 'settings_pages.py'}.get(name)
    return text + ((SRC / _extra).read_text(encoding="utf-8") if _extra else "")


def _viewer_logic():
    tree = ast.parse(_src("image_viewer.py"))
    names = {"batch_image_order", "spread_indices", "next_index"}
    nodes = [n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name in names]
    assert {n.name for n in nodes} == names
    namespace: dict = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]),
                 "image_viewer_batch", "exec"), namespace)
    return namespace


def test_selected_image_urls_order_dedupe_and_normalize():
    from openjane.render import selected_image_urls
    text = (
        "1枚目 https://example.com/1.jpg。\n"
        "2枚目 https://example.com/2.png?x=1#y\n"
        "ttp://example.com/3.webp ttps://example.com/4.gif\n"
        "//example.com/5.jpg （https://example.com/6.jpeg）\n"
        # 重複は順序を保って1回だけ
        "https://example.com/1.jpg\n"
        # BEアイコン・非直リンクは対象外
        "sssp://img.5ch.io/ico/4ou.gif\n"
        "https://example.com/page.html?f=a.jpg\n"
        "https://example.com/a.jpg.html\n"
        "https://example.com/movie.mp4\n")
    assert selected_image_urls(text) == [
        "https://example.com/1.jpg",
        "https://example.com/2.png?x=1#y",
        "http://example.com/3.webp",
        "https://example.com/4.gif",
        "https://example.com/5.jpg",
        "https://example.com/6.jpeg",
    ]
    assert selected_image_urls("") == []
    assert selected_image_urls("画像なし https://example.com/") == []
    # 空白なしの区切り（|・、・括弧・バッククォート）でも
    # 1つのURLに融合せず、それぞれ拾う
    assert selected_image_urls(
        "https://example.com/a.jpg|https://example.com/b.jpg、"
        "https://example.com/c.jpg（https://example.com/d.jpg）"
        "`https://example.com/e.jpg`") == [
            "https://example.com/a.jpg",
            "https://example.com/b.jpg",
            "https://example.com/c.jpg",
            "https://example.com/d.jpg",
            "https://example.com/e.jpg"]
    # 段落区切り（QLabel選択）でも拾う
    assert selected_image_urls(
        "https://example.com/a.jpg\u2029"
        "https://example.com/b.jpg") == [
            "https://example.com/a.jpg",
            "https://example.com/b.jpg"]


def test_batch_image_order_makes_selected_contiguous():
    order = _viewer_logic()["batch_image_order"]
    # 既存なし: 末尾へ選択順
    assert order(["x", "y"], ["a", "b"]) == (["x", "y", "a", "b"], 2)
    # 既存が散らばっていても選択順のブロックに寄せる
    assert order(["a", "x", "b", "y"], ["b", "c", "a"]) == (
        ["b", "c", "a", "x", "y"], 0)
    assert order(["x", "a", "y"], ["a", "b"]) == (
        ["x", "a", "b", "y"], 1)
    # 全部既存でも選択順に並び替え、先頭が現在位置
    assert order(["b", "a"], ["a", "b"]) == (["a", "b"], 0)
    assert order(["a"], []) == (["a"], -1)


def test_spread_pairing_and_paging_after_batch():
    logic = _viewer_logic()
    order, current = logic["batch_image_order"](
        ["x"], ["a", "b", "c", "d"])
    assert order[current:current + 4] == ["a", "b", "c", "d"]
    spread = logic["spread_indices"]
    # 右開き: 現在が右・次が左。左開きは逆
    assert spread(current, len(order), True, True) == (
        current + 1, current)
    assert spread(current, len(order), True, False) == (
        current, current + 1)
    # ページ送りは2枚ずつ、単画面へ戻せば1枚ずつ
    nxt = logic["next_index"]
    assert nxt(current, len(order), 1, two_page=True) == current + 2
    assert nxt(current, len(order), 1, two_page=False) == current + 1


def test_menu_and_action_wiring():
    context = _src("contextmenus.py")
    popup = _src("popupops.py")
    # スレビュー／ポップアップ両方の右クリックに出る
    assert "_add_selected_images_menu_item" in context
    assert "_add_selected_images_menu_item" in popup
    # 選択範囲の外を右クリックしたら離れた選択を開かない
    assert "if ng_selected:" in context
    for label in ("選択した画像を見開きで開く",
                  "選択した画像を開く（1件）",
                  "画像URLなし"):
        assert label in popup, label
    # 0件・1件・上限の理由表示
    assert "選択範囲に画像URLがありません" in popup
    assert "画像URLが1件のため見開き設定は変えずに開きました" in popup
    # 見開き設定が既にオンなら1件でも次のタブと並ぶので単画面と名乗らない
    assert "1件・単画面" not in popup
    assert "SELECTED_IMAGES_MAX = 100" in popup
    assert "既に開いていた" in popup
    # 見開きで開き、右開き／左開きは既存設定を使う
    assert "_open_image_viewer_urls(\n            urls, two_page=True)" in popup
    assert "image_right_to_left" in popup
    # keyconf／ジェスチャ割り当て可・既定未割り当て
    from openjane.keyconf import DEFAULT_ACTIONS, DEFAULT_GESTURES
    key, caption = DEFAULT_ACTIONS["open_selected_images_spread"]
    assert key == "" and caption == "選択した画像を見開きで開く"
    assert "open_selected_images_spread" not in \
        DEFAULT_GESTURES.values()
    assert "open_selected_images_spread_action" in _src("menus.py")
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    assert "open_selected_images_spread = \n" in sample
    assert "open_selected_images_spread = 選択した画像を見開きで開く" \
        in sample
    # メニューカスタマイズのカタログに載っている
    from openjane.menuconfig import CONTEXT_CATALOG
    for kind in ("context.thread_view", "context.popup"):
        assert "選択した画像を見開きで開く" in CONTEXT_CATALOG[kind]
        assert "選択した画像を開く" in CONTEXT_CATALOG[kind]


def test_viewer_batch_lazy_load_wiring():
    viewer = _src("image_viewer.py")
    assert "def open_images(self, urls" in viewer
    assert "batch_image_order(" in viewer
    # 取得は表示分＋次の見開きだけ（全件取得しない）
    assert "_ensure_page_loaded" in viewer
    assert "load_started" in viewer
    # 失敗した画像は開き直しで再試行する
    assert "前回失敗した画像は開き直しで再試行する" in viewer
    # 単画面へ戻す既存切替はそのまま
    assert "def set_two_page(self, on: bool)" in viewer
    assert '"見開き（二画面）"' in viewer
    # ダイアログ経由でもまとめて開ける
    assert "def open_images(self, urls" in viewer.split(
        "class ImageViewerDialog")[1]
    popup = _src("popupops.py")
    assert "viewer.open_images(urls, two_page=two_page)" in popup
    assert "self._image_dialog.open_images(" in popup
