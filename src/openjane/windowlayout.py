"""ウィンドウ配置の初期化とツールバー配置（純粋ロジック）。

メニューバー／ツールバーは QMainWindow のツールバー領域へ
ドラッグ配置できる。左・右領域では縦表示になる。配置は
window_state.txt（saveState）に加え、設定画面で選べるよう
config の menubar_area / toolbar_area にも持つ。
"""

from __future__ import annotations

# 配置名 → 設定画面のラベル（並び順もこの順）
TOOLBAR_AREAS: dict[str, str] = {
    "top": "上（横表示）",
    "left": "左（縦表示）",
    "right": "右（縦表示）",
    "bottom": "下（横表示）",
}

DEFAULT_WINDOW_SIZE = (1400, 900)
DEFAULT_PANE_SIZES = [260, 420]


def sanitize_toolbar_area(value: object) -> str:
    """手編集等で壊れた配置名を上（既定）へ寄せる。"""
    return value if isinstance(value, str) and value in TOOLBAR_AREAS \
        else "top"


def is_vertical_area(area: object) -> bool:
    return sanitize_toolbar_area(area) in ("left", "right")


def menubar_vertical_width(label_widths) -> int:
    """縦表示メニューバーの幅。最長ラベルが1行に収まる幅。

    QMenuBar には向き指定が無く、幅を絞ると項目が折り返して
    1列に並ぶ。狭すぎるとラベルが切れ、広すぎると2列になる
    ため、最長項目＋余白に合わせる。
    """
    widths = [int(w) for w in label_widths
              if isinstance(w, (int, float))
              and not isinstance(w, bool) and w > 0]
    if not widths:
        return 110
    return max(72, min(220, max(widths) + 28))


def reset_layout_settings(settings) -> None:
    """配置に関わる設定値だけを既定へ戻す（他の設定は触らない）。

    終了時の取り込み（ペイン幅・分割比率・メモ欄・ビューア
    位置）で旧配置が書き戻らないよう、保存値もここで戻す。
    """
    settings.pane_layout = "normal"
    settings.pane_right_side = "list"
    settings.pane_normal_sizes = list(DEFAULT_PANE_SIZES)
    settings.pane_columns3_widths = list(DEFAULT_PANE_SIZES)
    settings.split_ratio = 0.5
    settings.menubar_area = "top"
    settings.toolbar_area = "top"
    settings.memo_panel_height = 260
    settings.memo_panel_list_width = 260
    settings.image_viewer_geometry = []
    settings.video_viewer_geometry = []
    settings.video_viewer_in_window = False
