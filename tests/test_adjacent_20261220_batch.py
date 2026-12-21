"""2026-12-19夜〜20日朝バッチ相互作用の隣接漏れ回帰テスト。

対象: お気に入り巡回／次スレ検索／リンク抽出／手動しおり／
自分・返信・重要／スレ一覧カラム／メニューカスタマイズの
組み合わせで見つかった実バグ。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _src(name: str) -> str:
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


# --- メニューカスタマイズ ---

def test_catalog_numeric_labels_can_hide_and_order():
    """カタログの数字入り項目が設定で効く（正規化の食い違い）。"""
    from openjane.menuconfig import (MenuConfig, arrange,
                                     label_candidates)
    items = ["開く", "新着を1つ開く", "コピー"]
    id_of = lambda it: label_candidates(it)  # noqa: E731
    config = MenuConfig(
        hidden={"context.board_tab": ["新着を1つ開く"]})
    assert arrange(items, "context.board_tab", config, id_of) == [
        "開く", "コピー"]
    config = MenuConfig(
        order={"context.favorite": [
            "新着のあるお気に入りを1件開く", "開く"]})
    items2 = ["開く", "新着のあるお気に入りを1件開く", "検索をクリア"]
    assert arrange(items2, "context.favorite", config, id_of) == [
        "新着のあるお気に入りを1件開く", "開く", "検索をクリア"]


def test_nested_paren_label_candidates():
    from openjane.menuconfig import label_candidates
    assert "NGIDに追加" in label_candidates(
        "NGIDに追加（IDなし（ID:???））")
    assert "次スレ候補検索" in label_candidates(
        "次スレ候補検索（開けません（ログ検索結果など））")


def test_context_catalog_covers_new_items():
    """新機能の右クリック項目がカタログに載っている。

    載っていないと設定画面で隠せず、並べ替えで最下段へ沈む。
    """
    from openjane.menuconfig import CONTEXT_CATALOG
    for kind in ("context.thread_view", "context.popup"):
        for label in (">>N へレス", ">>N の後にしおり",
                      "しおりを解除", ">>N を自分の書き込みにする",
                      ">>N をチェック", "NGネームに追加",
                      "NGIDに追加", "NGワードに追加",
                      "返信ツリー表示を解除"):
            assert label in CONTEXT_CATALOG[kind], (kind, label)
    assert "オートリロード" in CONTEXT_CATALOG["context.thread_tab"]
    assert "オートリロード" in CONTEXT_CATALOG["context.thread_view"]
    assert "選択したN件のログ削除" in \
        CONTEXT_CATALOG["context.thread_list"]
    assert "選択したN件をお気に入りから削除" in \
        CONTEXT_CATALOG["context.favorite"]


def test_menuconfig_bom_and_default_section(tmp_path):
    from openjane.menuconfig import MenuConfig
    path = tmp_path / "MenuConfig.ini"
    path.write_bytes(
        "﻿[DEFAULT]\nhidden = コピー\n"
        "[main.thread]\nhidden = レス\n".encode("utf-8"))
    config = MenuConfig.load(path)
    # BOMでも読める。[DEFAULT] は全セクションへ漏れない
    assert config.hidden == {"main.thread": ["レス"]}


def test_menu_reapply_keeps_late_inserted_actions():
    """初回適用後に足された項目が再適用で消えない配線。"""
    menuui = _src("menuui.py")
    assert "_oj_menu_original" in menuui
    assert "初回適用の後に insertAction された項目" in menuui
    menus = _src("menus.py")
    # カタログにも後付け項目（ペイン表示トグル）を出す
    assert "初回適用後に足された項目" in menus


def test_settings_save_preserves_hand_edited_menuconfig():
    """設定保存で MenuConfig.ini 手編集分が消えない。"""
    from openjane.menuconfig import MenuConfig, merge_catalog_result
    result = merge_catalog_result(
        MenuConfig(
            hidden={"context.thread_view": ["NGIDに追加"],
                    "main.thread": ["書き込む"]},
            order={"context.thread_view": ["NGIDに追加"]}),
        {
            "context.thread_view": [
                ["コピー", "コピー", False, 0],
                ["レス", "レス", True, 1]],
            "main.thread": [
                ["write", "書き込む", False, 0],
                ["check_new", "新着チェック", False, 1]],
        })
    # 設定画面はこの合成を通る配線
    assert "merge_catalog_result(" in _src("settings_dialog.py")
    # カタログ外の手編集は残る
    assert "NGIDに追加" in result.hidden["context.thread_view"]
    assert "レス" in result.hidden["context.thread_view"]
    assert result.order["context.thread_view"] == ["NGIDに追加"]
    # ラベル別名で隠していた項目は画面で表示に戻したので消える
    assert "書き込む" not in result.hidden.get("main.thread", [])


def test_icon_kind_specific_labels_win():
    from openjane.menuui import icon_kind_for
    assert icon_kind_for(None, "前スレ候補を開く") == "prev"
    assert icon_kind_for(None, "次スレ候補を開く") == "next"
    assert icon_kind_for(None, "巡回をキャンセル") == "stop"
    assert icon_kind_for(
        None, "お気に入り巡回（更新チェック）") == "refresh"
    assert icon_kind_for(None, ">>3 をチェック（重要レス）") == "star"
    assert icon_kind_for(
        None, ">>3 を自分の書き込みにする") == "check"
    assert icon_kind_for(
        None, "リンクを含むレスのみ抽出") == "link"


def test_keyconf_percent_and_non_utf8(tmp_path):
    from openjane.keyconf import KeyConf
    path = tmp_path / "keyconf.ini"
    conf = KeyConf.load(path)
    conf.captions["close_tab"] = "100%閉じる"
    conf.keys["close_tab"] = "Ctrl+%"
    conf.save(path)  # % で保存が落ちない
    loaded = KeyConf.load(path)
    assert loaded.captions["close_tab"] == "100%閉じる"
    assert loaded.keys["close_tab"] == "Ctrl+%"
    # cp932等で手編集されても起動を止めない
    path.write_bytes("[Key]\nclose_tab = あ\n".encode("cp932"))
    loaded = KeyConf.load(path)
    assert loaded.keys  # 既定で戻る


# --- 壊れた保存値 ---

def test_readstate_nan_infinity_do_not_crash(tmp_path):
    from openjane.readstate import ReadState
    path = tmp_path / "readstate.json"
    for payload in ('{"a|b":{"read":NaN}}',
                    '{"a|b":{"read":1,"opened":Infinity}}',
                    '{"a|b":{"read":1,"pos":'
                    '{"number":2,"offset":NaN}}}'):
        path.write_text(payload, encoding="utf-8")
        state = ReadState.load(path)  # 落ちない
        assert state.read_count("a", "b") in (0, 1)


def test_favpatrol_and_favorites_broken_values(tmp_path):
    from openjane.favorites import Favorites
    from openjane.favpatrol import FavPatrolStore
    path = tmp_path / "favpatrol.json"
    path.write_text(
        '{"https://e/x/|1":{"total":1e999,"checked_at":NaN}}',
        encoding="utf-8")
    store = FavPatrolStore.load(path)
    assert store.entries[("https://e/x/", "1")].total == 0
    fav_path = tmp_path / "favorites.json"
    for payload in ("{broken", '{"a":1}',
                    '[{"kind":"thread"}, 42,'
                    ' {"kind":"board","name":"板",'
                    '  "board_url":"https://e/x/"}]'):
        fav_path.write_text(payload, encoding="utf-8")
        favs = Favorites.load(fav_path)  # 落ちない
    assert len(favs.items) == 1
    assert favs.items[0].name == "板"


# --- 次スレ・subject ---

def test_nextthread_year_not_part_number():
    from openjane.nextthread import normalize_title
    result = normalize_title("テストスレ 2025")
    assert result.part is None
    assert "2025" in result.base
    # 本来の連番は従来通り
    assert normalize_title("テストスレ 12").part == 12
    assert normalize_title("テストスレ その3").part == 3


def test_parse_subject_huge_numbers_do_not_crash():
    from openjane.dat import parse_subject
    raw = ("1700000000.dat<>通常 (100)\n"
           f"1700000001.dat<>異常 ({'9' * 5000})\n").encode("cp932")
    entries = parse_subject(raw)
    assert [e.title for e in entries] == ["通常"]


def test_subject_stale_fetch_does_not_roll_back():
    """後着した古い subject 取得を捨てる世代判定。"""
    from openjane.listcolumns import SubjectFetchGuard
    guard = SubjectFetchGuard()
    seq_old = guard.begin()
    seq_new = guard.begin()
    assert guard.apply_fresh("https://e/x/", seq_new)
    assert not guard.apply_fresh("https://e/x/", seq_old)
    # 別板は影響しない。世代なし経路は常に反映
    assert guard.apply_fresh("https://e/y/", seq_old)
    assert guard.apply_fresh("https://e/x/", None)


def test_subject_cache_and_list_guards_wiring():
    boardops = _src("boardops.py")
    # 解析不能200でキャッシュ・時刻を壊さない
    assert "subject.txt を解析できませんでした" in boardops
    # お気に入り／ログ一覧表示中は一覧を化けさせない
    assert "display: bool | None = None" in boardops
    assert "_thread_list_source" in boardops
    favpatrolops = _src("favpatrolops.py")
    # 巡回も解析できたときだけ保存。304でも点灯材料を作る
    assert "解析できたときだけキャッシュと時刻を更新する" \
        in favpatrolops
    assert "_show_subject(board, cached)" in favpatrolops
    assert "_show_subject(board, cached)" in _src("nextthreadops.py")
    # 巡回が例外で止まらない
    assert "_fav_patrol_board_done_inner" in favpatrolops
    # 重複タブだけ残っていてもタブを増やさない
    assert "_existing_tab_thread(thread)" in favpatrolops


# --- しおり・新着区切り・ポップアップ印 ---

def _skin(tmp_path):
    from openjane.skin import Skin
    (tmp_path / "Header.html").write_text(
        "<html><head></head><body>", encoding="utf-8")
    (tmp_path / "Res.html").write_text(
        "<div>res<NUMBER/></div>", encoding="utf-8")
    (tmp_path / "NewRes.html").write_text(
        "<div>new<NUMBER/></div>", encoding="utf-8")
    (tmp_path / "BookMark.html").write_text(
        "<div>BOOKMARK</div>", encoding="utf-8")
    (tmp_path / "NewMark.html").write_text(
        "<div>NEWMARK</div>", encoding="utf-8")
    return Skin(tmp_path)


def _thread(numbers):
    from openjane.model import Res, Thread
    return Thread(
        board_url="https://e.5ch.io/test/", dat_name="1700000000",
        title="テスト", res_count=100,
        res_list=[Res(number=i, name="名無し", mail="",
                      date_id="", body=f"本文{i}", title="")
                  for i in numbers])


def test_bookmark_and_newmark_survive_extraction(tmp_path):
    skin = _skin(tmp_path)
    # しおり先(2)・新着先頭(3)が抽出で表示に無い
    html = skin.render_thread(
        _thread([1, 4, 5]), {1: "a", 4: "d", 5: "e"},
        new_from=3, bookmark_at=2, total_count=100)
    assert "BOOKMARK" in html
    assert "NEWMARK" in html
    # 境界位置: しおりは1の後・4の前、新着区切りは4の前
    assert html.index("resnum:1") < html.index("BOOKMARK") \
        < html.index("resnum:4")
    assert html.index("BOOKMARK") < html.index("NEWMARK") \
        < html.index("resnum:4")
    # 表示が境界より前だけなら末尾に出る
    html = skin.render_thread(
        _thread([1]), {1: "a"}, bookmark_at=2, total_count=100)
    assert html.index("resnum:1") < html.index("BOOKMARK")
    # ツリー表示でも消えない
    html = skin.render_thread(
        _thread([1, 4]), {1: "a", 4: "d"},
        bookmark_at=2, view_mode="tree", total_count=100)
    assert "BOOKMARK" in html


def test_aboon_popup_keeps_mark_labels():
    from openjane.model import Res
    from openjane.skin import aboon_label, id_popup_html
    # 境界マーカー付き（「このレスを全部選択」用、文字なし）
    assert aboon_label(3, my_post=True) == \
        '<a name="ojresstart3"></a><b>3</b> あぼーん' \
        '（自分の書き込み）<a name="ojresend3"></a>'
    assert aboon_label(3) == \
        '<a name="ojresstart3"></a><b>3</b> あぼーん' \
        '<a name="ojresend3"></a>'
    res_list = [Res(number=3, name="名無し", mail="",
                    date_id="ID:abc", body="秘密", title="")]
    html = id_popup_html(
        res_list, "abc", [], is_ng=lambda r: True,
        my_post_numbers={3}, reply_numbers=set(),
        marked_numbers=set())
    assert "自分の書き込み" in html
    assert "秘密" not in html  # 本文は漏れない
    popupops = _src("popupops.py")
    assert popupops.count("aboon_label(") >= 2


def test_pending_my_post_kept_on_stale_fetch():
    """304・取得失敗の古いログ表示で保留を捨てない配線。

    threadops は Qt 依存でこのVMでは import できないため
    配線の確認に留める（GUI実機未確認）。
    """
    threadops = _src("threadops.py")
    assert "fresh: bool = True" in threadops
    assert "elif number is None and not fresh:" in threadops
    assert "fresh=result.status in (200, 206) and not fail_note" \
        in threadops


def test_save_failure_paths_wiring():
    contextmenus = _src("contextmenus.py")
    assert "未読に戻しましたが保存できませんでした" in contextmenus
    threadops = _src("threadops.py")
    assert threadops.count("既読を保存できませんでした") >= 2
