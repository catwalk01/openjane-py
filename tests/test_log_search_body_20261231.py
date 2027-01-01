"""ログ検索の本文ヒット／本文検索で落ちる件の回帰テスト。

スレタイは当たるが本文が当たらず、「本文のみ」にすると
落ちることがあった。範囲指定・日付・演算子のたび本文
LIKE の全レス走査へ落ち、キャンセルも SQL 実行中には
効かなかったため、入力のたび走査が積み重なっていた。
あわせて結果のスレビュー形式整形も確認する。
"""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import Hit, LogSearch
from openjane.searchhits import render_hits_html

ROOT = Path(__file__).resolve().parents[1] / "src" / "openjane"


def _make_logs(tmp_path):
    board = tmp_path / "2ch" / "雑談系2" / "板A"
    board.mkdir(parents=True)
    # タイトルに語があるスレ（本文には無い）と、
    # 本文にだけ語があるスレ
    lines = [
        "名無し<>sage<>2026/01/01(木) 00:00:00 ID:Aaa<>"
        "関係ない本文<>コンコンダンス祭り",
        "名無し<>sage<>2026/01/01(木) 00:01:00 ID:Bbb<>"
        "別の本文<>\n",
    ]
    (board / "1700000000.dat").write_bytes(
        "\n".join(lines).encode("cp932"))
    (board / "1700000001.dat").write_bytes(
        "コテ<>sage<>2026/01/02(金) 00:00:00 ID:Ccc<>"
        "今日はコンコンダンスを踊った<br>二行目です<>別スレ\n"
        .encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    return searcher


def test_body_only_hits_body_not_title(tmp_path):
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search("コンコンダンス", scope="body")
    assert [(h.dat_name, h.res_number) for h in hits] == [
        ("1700000001", 1)]
    assert "踊った" in hits[0].body
    assert hits[0].date_id.startswith("2026/01/02")


def test_all_scope_body_hit_not_buried(tmp_path):
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search("コンコンダンス", scope="all")
    assert any(h.dat_name == "1700000001" for h in hits)
    # 本文一致がタイトル一致より前に来る
    assert hits[0].dat_name == "1700000001"


def test_body_search_with_date_and_operator(tmp_path):
    searcher = _make_logs(tmp_path)
    hits = searcher.instant_search(
        "コンコンダンス", scope="body",
        date_from=datetime.date(2026, 1, 1),
        date_to=datetime.date(2026, 1, 31))
    assert len(hits) == 1
    hits = searcher.instant_search(
        "コンコンダンス !祭り", scope="body")
    assert len(hits) == 1
    hits = searcher.instant_search(
        "踊った|祭り", scope="body")
    assert len(hits) == 1
    # IDだけで当たる行も候補から落とさない
    assert searcher.instant_search("Ccc", scope="body")


def test_cancelled_body_search_returns_empty(tmp_path):
    searcher = _make_logs(tmp_path)
    assert searcher.instant_search(
        "コンコンダンス", scope="body",
        is_cancelled=lambda: True) == []
    assert searcher.instant_search(
        "コ", scope="body", is_cancelled=lambda: True) == []


def test_hits_html_thread_view_format():
    hits = [
        Hit(board="板A", dat_name="1", res_number=3,
            title="タイトル<危険>", name="名無し",
            snippet="…", board_path="2ch/雑談系2/板A",
            body="一行目コンコンダンス\n二行目<script>",
            date_id="2026/01/02 ID:Ccc"),
        Hit(board="板A", dat_name="1", res_number=5,
            title="タイトル<危険>", name="コテ",
            snippet="…", board_path="2ch/雑談系2/板A",
            body="同じスレの続き", date_id="2026/01/02 ID:Ddd"),
    ]
    page = render_hits_html(hits, "コンコンダンス")
    # スレ見出しは1回だけ、レス見出し＋本文（改行保持）
    assert page.count("タイトル") == 1
    assert "板A（雑談系2）" in page
    assert "<b>3</b>" in page and "<b>5</b>" in page
    assert "一行目" in page and "<br>二行目" in page
    assert "2026/01/02 ID:Ccc" in page
    assert "hit:0" in page and "hit:1" in page
    # 本文・タイトルの生タグは実行させない
    assert "<script>" not in page
    assert "&lt;危険&gt;" in page
    # 検索語の強調
    assert "background:#ffe58a" in page


def test_dialog_results_are_thread_view():
    body = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    assert "QTextBrowser" in body
    assert "render_hits_html" in body
    assert "anchorClicked" in body
    assert "setOpenLinks(False)" in body


def test_hits_html_groups_interleaved_threads():
    # bm25順では同一スレのレスが他スレを挟んで散らばる。
    # 見出しを繰り返さずスレごとにまとめ、スレ内は番号順、
    # リンク先は元のヒット番号のままにする
    def hit(dat, num, title):
        return Hit(board="板A", dat_name=dat, res_number=num,
                   title=title, name="名無し", snippet="…",
                   board_path="2ch/雑談系2/板A",
                   body=f"{title}の{num}", date_id="2026/01/02")
    page = render_hits_html(
        [hit("1", 5, "甲スレ"), hit("2", 1, "乙スレ"),
         hit("1", 3, "甲スレ")], "")
    assert page.count("甲スレ</b>") == 1
    assert page.count("乙スレ</b>") == 1
    # 甲スレ内は 3 → 5 の順、リンクは元の番号（2 と 0）
    assert page.index("<b>3</b>") < page.index("<b>5</b>")
    assert "hit:2" in page and "hit:0" in page
    # 甲グループが乙より前にまとまって出る
    assert page.index("甲スレの5") < page.index("乙スレの1")


def test_hits_html_highlight_does_not_break_markup():
    # 検索語が強調タグ・実体参照の中身（span/background/amp）
    # でもHTMLが壊れない。否定語・フィールド指定の語は
    # 対象外の場所を強調しない
    hits = [Hit(board="板A", dat_name="1", res_number=1,
                title="題名です", name="名無し", snippet="…",
                board_path="2ch/雑談系2/板A",
                body="A & B span background 祭りと題名",
                date_id="2026/01/02 ID:Ccc")]
    page = render_hits_html(hits, "span background amp")
    assert "&amp;" in page
    assert page.count("<span style='background:#ffe58a") == 2
    page = render_hits_html(hits, "background !祭り title:題名")
    # 強調は本文の background とタイトルの題名だけ
    assert page.count("background:#ffe58a") == 2
    assert "祭りと題名" in page


def test_weekday_term_hits_date_id(tmp_path):
    # 「(木)」は date_id だけで当たる。日付指定の有無で
    # 結果が食い違わないこと
    searcher = _make_logs(tmp_path)
    assert len(searcher.instant_search("(木)")) == 2
    assert len(searcher.instant_search(
        "(木)", date_from=datetime.date(2026, 1, 1))) == 2


def test_fts_candidate_skips_date_id_scan_for_kana(tmp_path):
    # かな語は date_id に現れないので res_meta 全走査の
    # LIKE を添えない。id: 明示指定は従来通り拾う
    from openjane.query import parse_query
    searcher = _make_logs(tmp_path)
    _sql, params = searcher._fts_candidate(
        parse_query("コンコンダンス !祭り"), "body")
    assert not any("Ccc" in str(p) or "%" in str(p)
                   for p in params)
    _sql, params = searcher._fts_candidate(
        parse_query("id:Ccc コンコンダンス"), "body")
    assert any("%Ccc%" == p for p in params)


def test_mid_cancel_returns_empty_not_partial(tmp_path,
                                              monkeypatch):
    # 途中キャンセルで集まった分だけを「検索結果」として
    # 返さない
    import openjane.search as search_mod
    board = tmp_path / "2ch" / "雑談系2" / "板A"
    board.mkdir(parents=True)
    lines = [
        f"名無し<>sage<>2026/01/01(木) 00:00:00 ID:Aaa<>"
        f"本文{i}<>題名" if i == 0 else
        f"名無し<>sage<>2026/01/01(木) 00:00:00 ID:Aaa<>"
        f"本文{i}<>"
        for i in range(2500)]
    (board / "1700000000.dat").write_bytes(
        ("\n".join(lines) + "\n").encode("cp932"))
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    searcher.index_all()
    state = {"cancel": False, "seen": 0}
    real_parse = search_mod.parse_query

    def wrapped_parse(text, regex_mode=False,
                      case_sensitive=False):
        query = real_parse(text, regex_mode, case_sensitive)
        real_matches = query.matches

        def matches(fields):
            state["seen"] += 1
            if state["seen"] >= 1200:
                state["cancel"] = True
            return real_matches(fields)
        query.matches = matches
        return query

    monkeypatch.setattr(search_mod, "parse_query", wrapped_parse)
    hits = searcher.instant_search(
        "本文", regex_mode=True, limit=10000,
        is_cancelled=lambda: state["cancel"])
    assert hits == []


def test_search_threads_tolerates_null_columns(tmp_path):
    searcher = _make_logs(tmp_path)
    searcher.db.execute(
        "INSERT INTO threads "
        "(board, dat_name, title, res_count, board_path) "
        "VALUES (NULL, '9', NULL, NULL, 'x')")
    searcher.db.commit()
    # 否定だけのクエリは候補絞り込みなしで全行が判定へ来る
    rows = searcher.search_threads("!存在しない語")
    assert any(r[2] == "別スレ" for r in rows)
    assert ("", "9", "", 0) in rows


def test_dialog_adjacent_wiring():
    body = (ROOT / "search_dialog.py").read_text(encoding="utf-8")
    # エラー文面は選択・コピーできる
    assert "TextSelectableByMouse" in body
    # 設定変更後の開き直しで色・フォントを当て直す
    reopen = body[body.index("def refresh_on_reopen"):]
    reopen = reopen[:reopen.index("def _hit_colors")]
    assert "_apply_extract_style" in reopen
    # 逆転した期間は理由表示、使わない日付欄は無効化
    assert "開始日が終了日より後" in body
    assert "_sync_period_edits" in body
    # ログ一括削除で実行中検索が結果を戻さない
    clean = (ROOT / "logcleanops.py").read_text(encoding="utf-8")
    assert "_search_generation += 1" in clean
    assert "cancel.set()" in clean
