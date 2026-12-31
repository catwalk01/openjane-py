"""ログ検索結果をスレビュー形式のHTMLへ整形する。

1行リスト（[板] タイトル >>N 名前: スニペット）は改行が
潰れて読みにくいため、スレ見出し＋レス見出し（番号・名前・
日付ID）＋本文（改行保持）の形にする。見出しのリンク
（hit:<番号>）でそのレスを開ける。表示専用で、本文中の
URLやアンカーはリンク化しない（誤クリックで外部へ飛ばない）。

並びは関連度順（bm25）のため同一スレのレスが他スレを
挟んで散らばる。そのまま出すとスレ見出しが何度も繰り返され
スレビューとして読めないので、スレごとにまとめ、スレ内は
レス番号順にする。リンク先の番号は元のヒット順のまま保つ。
"""

from __future__ import annotations

import html
import re

from .query import parse_query


def _terms_by_field(query: str) -> dict[str, list[str]]:
    """強調する語をフィールド別に分ける。

    否定語（!〜）は「含まない」条件なので強調しない。
    title:〜 はタイトルだけ、name:〜 は名前だけを強調し、
    本文に同じ語があっても当たりのように見せない。
    正規表現モードの語もここを通るが、メタ文字入りの語は
    本文にそのまま現れないので強調されないだけになる。
    """
    terms: dict[str, list[str]] = {}
    try:
        parsed = parse_query(query or "")
    except Exception:  # noqa: BLE001 - 強調なしで表示を続ける
        return terms
    for group in parsed.groups:
        for term in group:
            if term.negate or term.field == "ext" or not term.text:
                continue
            bucket = terms.setdefault(term.field, [])
            if term.text not in bucket:
                bucket.append(term.text)
    return terms


def _highlight(text: str, terms: list[str]) -> str:
    """生テキストへ強調を入れつつHTMLエスケープする。

    エスケープ済み文字列へ後から置換すると、検索語が
    「span」「background」「amp」等のとき強調タグ自身や
    実体参照（&amp; 等）の中身に当たってHTMLが壊れる。
    生テキスト上で一度だけ走査し、区間ごとに逃がす。
    """
    if not terms:
        return html.escape(text)
    pattern = re.compile(
        "|".join(re.escape(t) for t in
                 sorted(set(terms), key=len, reverse=True)),
        re.IGNORECASE)
    parts = []
    pos = 0
    for match in pattern.finditer(text):
        parts.append(html.escape(text[pos:match.start()]))
        parts.append(
            "<span style='background:#ffe58a;color:#1c1e21'>"
            + html.escape(match.group(0)) + "</span>")
        pos = match.end()
    parts.append(html.escape(text[pos:]))
    return "".join(parts)


def render_hits_html(hits, query: str = "",
                     foreground: str = "",
                     muted: str = "#888888",
                     name_color: str = "green") -> str:
    """検索ヒット一覧のHTML。hits は search.Hit の並び。"""
    from .ng import clean_ng_name

    terms = _terms_by_field(query)
    plain = terms.get("", [])
    # 色は設定由来なので、属性を割れないよう逃がしてから埋める
    color = (f"color:{html.escape(foreground, quote=True)};"
             if foreground else "")
    muted = html.escape(muted, quote=True)
    name_color = html.escape(name_color, quote=True)
    parts = [f"<html><body style='{color}'>"]
    # スレごとにまとめる（初出順）。スレ内はレス番号順
    groups: dict[tuple, list] = {}
    for index, hit in enumerate(hits):
        thread_key = (getattr(hit, "board_path", "") or hit.board,
                      hit.dat_name)
        groups.setdefault(thread_key, []).append((index, hit))
    for group in groups.values():
        group.sort(key=lambda pair: pair[1].res_number or 0)
        first_index, first = group[0]
        board_parts = (getattr(first, "board_path", "")
                       or "").split("/")
        board_label = first.board or ""
        if len(board_parts) >= 3 and board_parts[0] == "2ch":
            board_label = f"{board_label}（{board_parts[1]}）"
        title = _highlight(first.title or "（タイトルなし）",
                           plain + terms.get("title", []))
        parts.append(
            "<p style='margin:14px 0 2px 0'>"
            f"<span style='color:{muted}'>"
            f"[{_highlight(board_label, plain + terms.get('board', []))}]"
            "</span> "
            f"<a href='hit:{first_index}' "
            f"style='text-decoration:none;{color}'>"
            f"<b>{title}</b></a></p>")
        for index, hit in group:
            name = _highlight(clean_ng_name(hit.name or ""),
                              plain + terms.get("name", []))
            date_id = _highlight(
                getattr(hit, "date_id", "") or "",
                plain + terms.get("id", []))
            body = getattr(hit, "body", "") or ""
            if not body:
                # 旧経路のヒットはスニペットだけ（強調括弧を外す）
                body = (hit.snippet or "").replace("[", "").replace(
                    "]", "")
            body_html = _highlight(body, plain)
            body_html = body_html.replace("\n", "<br>")
            parts.append(
                "<p style='margin:8px 0 0 0'>"
                f"<a href='hit:{index}' "
                f"style='text-decoration:none;{color}'>"
                f"<b>{hit.res_number or 0}</b></a> "
                f"<span style='color:{name_color}'><b>{name}</b></span> "
                f"<span style='color:{muted}'>{date_id}</span></p>"
                f"<p style='margin:2px 0 0 24px'>{body_html}</p>")
    parts.append("</body></html>")
    return "".join(parts)
