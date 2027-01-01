"""検索窓の立ち上げ・索引構築速度の回帰テスト（2027-01-01）。

事前インデックス式DBで、初回構築と無変更の再走査が dat ごとの
Path 演算・削除照会・MAX(rowid) 採番で遅かった。走査は
scandir＋文字列の相対パス、挿入は一括、既存行がある分だけ
旧索引を消す形へ変えた。合成5万件では構築約83秒→約4秒、
無変更の再走査約5秒→約0.4秒（このVM、:memory: 実測）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from openjane.search import LogSearch

ROOT = Path(__file__).resolve().parents[1]


def _write_dat(folder: Path, key: str, body: str, title="題"):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.dat").write_bytes(
        f"名無し<><>2026/01/01 ID:X<> {body} <>{title}\n"
        .encode("cp932"))


def test_index_batch_new_changed_deleted_and_excluded(tmp_path):
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    _write_dat(board, "1700000000", "コンコンダンス本文")
    _write_dat(board, "1700000001", "別の本文")
    # ログでない場所の dat は索引しない
    _write_dat(tmp_path / "VwCache", "1700000002", "キャッシュ本文")
    _write_dat(tmp_path / "skin", "1700000003", "スキン本文")
    (tmp_path / "mouse.dat").write_bytes(b"gesture")
    config = tmp_path / "config"
    _write_dat(config, "1700000004", "設定本文")
    searcher = LogSearch(tmp_path, tmp_path / "search.db",
                         config_dir=config)
    assert searcher.index_all() == 2
    assert searcher.index_all() == 0  # 無変更は再構築しない
    hits = searcher.instant_search("コンコンダンス")
    assert len(hits) == 1
    assert hits[0].board_path == "2ch/カテゴリ/板A"
    assert not searcher.instant_search("キャッシュ本文")
    assert not searcher.instant_search("設定本文")
    # 変更分は旧本文が残らず、新本文だけ当たる
    _write_dat(board, "1700000000", "差し替え後の本文です")
    assert searcher.index_all() == 1
    assert not searcher.instant_search("コンコンダンス")
    assert len(searcher.instant_search("差し替え後")) == 1
    # 削除分は幽霊ヒットを残さない
    (board / "1700000001.dat").unlink()
    assert searcher.index_all() == 1
    assert not searcher.instant_search("別の本文")
    assert searcher.index_stats() == (1, 1)


def test_index_many_files_without_duplicate_rows(tmp_path):
    # 一括挿入の境界（2000件）を超えても重複・欠落しない
    board = tmp_path / "2ch" / "カテゴリ" / "板A"
    for i in range(2100):
        _write_dat(board, str(1700000000 + i), f"共通本文{i}")
    searcher = LogSearch(tmp_path, tmp_path / "search.db")
    assert searcher.index_all() == 2100
    assert searcher.index_stats() == (2100, 1 * 2100)
    assert searcher.index_all() == 0
    assert len(searcher.instant_search("共通本文2099")) == 1


def test_no_other_product_name_in_ui_docs_code():
    # 他製品名で機能を呼ばない（仕組みの説明で書く）
    word = "every" + "thing"
    targets = [ROOT / "src", ROOT / "docs", ROOT / "sample",
               ROOT / "skins", ROOT / "packaging", ROOT / "tests"]
    files = [ROOT / "README.md", ROOT / "WINDOWS-CHECK.md"]
    for target in targets:
        files += [p for p in target.rglob("*")
                  if p.is_file() and "__pycache__" not in p.parts
                  and p.suffix in (".py", ".md", ".txt", ".ini",
                                   ".html", ".dat", ".toml", ".spec")]
    offenders = [str(p) for p in files
                 if word in p.read_text(
                     encoding="utf-8", errors="ignore").lower()]
    assert offenders == []
    # 仕組みの説明は事前インデックス式で正確に書く
    spec = (ROOT / "docs" / "spec.md").read_text(encoding="utf-8")
    assert "事前インデックス式のDB検索" in spec
    assert "まだ索引されていない dat は" in spec


def test_dialog_reopen_reuses_cache_and_throttles_index():
    dialog = (ROOT / "src" / "openjane" / "search_dialog.py") \
        .read_text(encoding="utf-8")
    reopen = dialog[dialog.index("def refresh_on_reopen"):
                    dialog.index("def _hit_colors")]
    # 開き直しで板一覧キャッシュを捨てない（読み直しは後回し）
    assert "_log_choices_cache = None" not in reopen
    assert "_board_rescan_pending" in reopen
    assert "_last_index_done_at" in reopen
    # 索引済み件数は0件のときだけ数える
    assert "if not hits and hasattr(searcher" in dialog
