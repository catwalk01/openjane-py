"""タブホバー時のツールチップ文字が見えない件の回帰テスト。

QToolTip の地色を指定しないと既定の白地のまま、ダーク／黒板の
明るい文字色だけが乗って読めなくなる（多段タブの全文ツール
チップが白い帯に見えた）。全テーマで地色と文字色を対で指定し、
コントラスト比を固定する。
"""
import re

from openjane.theme import THEMES


def _rule(qss, selector):
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", qss)
    assert match, selector
    return match.group(1)


def _color(rule, prop):
    match = re.search(prop + r":\s*(#[0-9a-f]{6})", rule)
    assert match, (prop, rule)
    return match.group(1)


def _luminance(hex_color):
    channels = [int(hex_color[i:i + 2], 16) / 255
                for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928
              else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] \
        + 0.0722 * linear[2]


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_tooltip_colors_readable_all_themes():
    for name, qss in THEMES.items():
        rule = _rule(qss, "QToolTip")
        background = _color(rule, "background")
        foreground = _color(rule, "color")
        assert _contrast(background, foreground) >= 4.5, name


def test_checked_button_hover_readable_all_themes():
    # 多段タブのアクティブボタン（checked）をホバーしても、
    # テーマ既定の文字色が地色に埋もれない
    for name, qss in THEMES.items():
        foreground = _color(_rule(qss, "QMainWindow, QWidget"),
                            "color")
        for selector in ("QPushButton:checked",
                         "QPushButton:checked:hover"):
            background = _color(_rule(qss, selector), "background")
            assert _contrast(background, foreground) >= 4.5, \
                (name, selector)
