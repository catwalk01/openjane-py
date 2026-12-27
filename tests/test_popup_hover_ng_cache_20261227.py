"""ID/レス番号ポップアップ・ヒントが一切出なくなった件の回帰テスト。

真因: Thread は slots dataclass なのに、連鎖NG判定
(threadops._is_ng_res) が未宣言の _ng_numbers_cache へ
代入していた。ホバー経路で AttributeError が出て Qt 側に
飲まれ、ID・レス番号・アンカーのポップアップが全部
無反応になった（2026-12-27 実機報告、実Qtで再現確認）。

モックやソース照合では slots の代入可否が見えないため、
実 Thread オブジェクトで固定する。
"""

from openjane.model import Res, Thread


def _thread():
    thread = Thread(
        board_url="https://hayabusa9.5ch.io/news4vip/",
        dat_name="1700000000", title="テスト")
    thread.res_list = [
        Res(1, "名無し", "",
            "2026/12/27(日) 10:00:00.00 ID:abcd1234", "本文1"),
        Res(2, "名無し", "",
            "2026/12/27(日) 10:01:00.00 ID:abcd1234",
            "&gt;&gt;1 本文2"),
    ]
    return thread


def test_thread_ng_cache_attribute_is_assignable():
    thread = _thread()
    assert thread._ng_numbers_cache is None
    cache = (("key",), thread.res_list, {2})
    # _is_ng_res と同じ代入が slots でも通ること
    thread._ng_numbers_cache = cache
    assert thread._ng_numbers_cache is cache
    assert thread._ng_numbers_cache[1] is thread.res_list


def test_thread_ng_cache_not_in_repr_or_equality():
    first = _thread()
    second = _thread()
    first._ng_numbers_cache = (("key",), first.res_list, {1})
    assert "_ng_numbers_cache" not in repr(first)
    # キャッシュの有無でスレの同一性判定が変わらない
    assert first == second
