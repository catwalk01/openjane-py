"""次スレ／前スレ候補検索のテスト。

subject のタイトル類似度で候補を選ぶ。連番表記の揺れ
（そのN／partN／★N／第Nスレ／【N】／末尾数字／漢数字）を
正規化し、連番と dat の前後で方向を絞る。DAT落ちで
subject に自分が無くても探せる。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.model import SubjectEntry, Thread
from openjane.nextthread import (blocked_reason, find_candidates,
                                 normalize_title, title_similarity)

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return (ROOT / "src" / "openjane" / name).read_text(
        encoding="utf-8")


def _entries():
    return [
        SubjectEntry("1699999000", "【雑談】テストスレ その11", 1000),
        SubjectEntry("1700000000", "【雑談】テストスレ その12 ★3", 1000),
        SubjectEntry("1700001000", "【雑談】テストスレ その13", 10),
        SubjectEntry("1700002000", "【雑談】テストスレ その14", 5),
        SubjectEntry("1700003000", "全然関係ないスレッド", 10),
        SubjectEntry("1700004000", "【雑談】テストスレ その10", 1000),
    ]


def test_normalize_part_variants():
    cases = {
        "テストスレ その12": ("テストスレ", 12),
        "テストスレ part13": ("テストスレ", 13),
        "テストスレ Part 3": ("テストスレ", 3),
        "テストスレ2": ("テストスレ", 2),
        "★テストスレ★ 4": ("テストスレ", 4),
        "テストスレ 【6】": ("テストスレ", 6),
        "テストスレ 第5スレ": ("テストスレ", 5),
        "その二 テストスレ": ("テストスレ", 2),
        "テストスレ その二十三": ("テストスレ", 23),
        # 二重表記は最初を連番にし、残りも本体から落とす
        "【雑談】テストスレ その12 ★3": ("雑談テストスレ", 12),
        # 連番なし・意味ある数字はそのまま
        "テストスレ": ("テストスレ", None),
        "1000レス目指すスレ": ("1000レス目指すスレ", None),
    }
    for title, (base, part) in cases.items():
        got = normalize_title(title)
        assert (got.base, got.part) == (base, part), title
    # 全半角・大小・空白・装飾の違いは吸収する
    assert normalize_title("ＴＥＳＴ スレ その２").base == \
        normalize_title("testスレ その3").base


def test_next_candidates_order_and_direction():
    got = find_candidates("【雑談】テストスレ その12 ★3",
                          "1700000000", _entries(), "next")
    # その13（隣）が先、その14が次。自分・前方向・無関係は除く。
    # その10は dat が新しくても連番が前なので次スレにしない
    assert [c.part for c in got] == [13, 14]
    assert got[0].score >= got[1].score


def test_prev_candidates_and_dat_dropped_source():
    # 自分が subject に無い（DAT落ち）でも dat の前後で探せる
    entries = [e for e in _entries() if e.dat_name != "1700000000"]
    got = find_candidates("【雑談】テストスレ その12",
                          "1700000000", entries, "prev")
    assert [c.part for c in got] == [11]
    got = find_candidates("【雑談】テストスレ その12",
                          "1700000000", entries, "next")
    assert [c.part for c in got] == [13, 14]


def test_no_part_and_first_thread():
    entries = [
        SubjectEntry("1700001000", "同名スレ その2", 3),
        SubjectEntry("1700002000", "同名スレ", 3),
        SubjectEntry("1699999000", "同名スレ", 1000),
    ]
    # 連番なし（1本目）の次は その2 が最有力、同名立て直しも候補
    got = find_candidates("同名スレ", "1700000000", entries, "next")
    assert [c.dat_name for c in got] == ["1700001000", "1700002000"]
    # その2 の前は連番なし（1本目）
    got = find_candidates("同名スレ その2", "1700001000",
                          entries, "prev")
    assert [c.dat_name for c in got] == ["1699999000"]


def test_similarity_and_no_candidates():
    assert title_similarity("テストスレ", "テストスレ") == 1.0
    assert title_similarity("テストスレ", "全然違う") < 0.55
    assert find_candidates("存在しないタイトルxyz", "1700000000",
                           _entries(), "next") == []
    assert find_candidates("", "1700000000", _entries(), "next") == []
    # 短い本体は偶然一致を拾わない
    entries = [SubjectEntry("1700001000", "猫 その2", 1),
               SubjectEntry("1700002000", "犬猫鳥 その2", 1)]
    got = find_candidates("猫", "1700000000", entries, "next")
    assert [c.dat_name for c in got] == ["1700001000"]


def test_blocked_reason():
    assert blocked_reason(None)
    local = Thread(board_url="local://search", dat_name="1",
                   title="検索結果")
    assert "板が分からない" in blocked_reason(local)
    no_key = Thread(board_url="https://h.example/board/",
                    dat_name="", title="x")
    assert blocked_reason(no_key)
    # DAT落ち・取得失敗でも探せる（止めない）
    dropped = Thread(board_url="https://h.example/board/",
                     dat_name="1700000000", title="落ちたスレ",
                     dat_dropped=True, log_broken=True)
    assert blocked_reason(dropped) == ""


def test_wiring_menus_actions_and_sample():
    from openjane.keyconf import DEFAULT_ACTIONS
    for name in ("next_thread_search", "open_next_thread",
                 "prev_thread_search", "open_prev_thread"):
        # 既定未割り当てで追加（保存済み割り当てを変えない）
        assert DEFAULT_ACTIONS[name][0] == ""
    menus = _src("menus.py")
    for name in ("next_thread_search", "open_next_thread",
                 "prev_thread_search", "open_prev_thread"):
        assert f'a["{name}"]' in menus
        # triggered(bool) を対象として受け取らない lambda 経由
        assert f'"{name}": lambda:' in menus
    # 右クリック3か所（スレタブ／スレ一覧／スレビュー）
    assert _src("contextmenus.py").count(
        "_add_next_thread_menu(menu, thread)") == 3
    ops = _src("nextthreadops.py")
    # ジェスチャ元スレを対象にする（分割・分離・重複タブ）。
    # 一覧上では選択中スレ、板一覧上では対象なし
    assert "_next_thread_target" in ops
    assert 'source == "list"' in ops
    assert 'source == "board"' in ops
    # 右クリック対象は既定引数で束縛し bool で化けない
    assert "_checked=False, t=thread" in ops
    # subject 未取得でも取得してから探し、失敗・候補なしは理由表示
    assert "fetch(board.subject_url" in ops
    assert "候補は" in ops and "見つかりませんでした" in ops
    assert "キャッシュのスレ一覧で検索しました" in ops
    # 古い検索結果を捨てる世代番号
    assert "_next_thread_generation" in ops
    sample = (ROOT / "sample" / "keyconf.ini").read_text(
        encoding="utf-8")
    for name in ("next_thread_search", "open_next_thread",
                 "prev_thread_search", "open_prev_thread"):
        assert f"{name} = " in sample
    assert "NextThreadMixin" in _src("app.py")
