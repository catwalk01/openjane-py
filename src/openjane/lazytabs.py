"""起動時復元の遅延ロード判定（純粋ロジック）。

タブ枠（タイトル・未読状態・復元メタデータ）だけ先に作り、
本文（.dat 読み込み・スキンHTML構築・サムネイル枠・位置復元）は
表示されるタブだけ即時ロードする。非表示タブはクリックされて
初めて読み込む。

即時ロード対象は「各グループで表示中のタブ」だけ:
- group 0（メイン）と group 1（分割側）はそれぞれ選択中タブが
  画面に出るので、その2件（未分割なら1件）だけ即時。
- group -1（分離中だったもの）はタブで復元されメイン側に入る
  ので、メイン側の選択中として選ばれていれば即時、そうで
  なければ遅延。
- 選択中インデックスが壊れている／グループと食い違う場合は、
  そのグループで最初に表示されるタブ（先頭）を即時にする
  （QTabWidget は追加直後の先頭が現在タブになるため、画面に
  出るタブを未読込のまま残さない）。
"""

from __future__ import annotations


def _placement_group(group) -> int:
    """復元先グループ。分離中(-1)・壊れた値はメイン側(0)。"""
    return 1 if group == 1 else 0


def eager_tab_indices(tabs, active_tabs) -> set[int]:
    """即時ロードするタブのインデックス集合を返す。

    tabs は {"group": int, ...} の列、active_tabs はグループ
    ごとの選択中インデックス（セッション全体の通し番号）。
    """
    tabs = list(tabs or [])
    active_tabs = list(active_tabs or [])
    eager: set[int] = set()
    for group in (0, 1):
        members = [i for i, item in enumerate(tabs)
                   if _placement_group(
                       item.get("group", 0)
                       if isinstance(item, dict) else 0) == group]
        if not members:
            continue
        active = active_tabs[group] if group < len(active_tabs) \
            else -1
        # 選択中がこのグループのタブを指していればそれ、
        # そうでなければ先頭（画面に出るタブ）を即時にする
        eager.add(active if active in members else members[0])
    return eager


def lazy_tab_indices(tabs, active_tabs) -> set[int]:
    """遅延ロード（クリック時に読み込む）タブのインデックス集合。"""
    tabs = list(tabs or [])
    return set(range(len(tabs))) - eager_tab_indices(
        tabs, active_tabs)
