"""スレ一覧の仮想化（QTableView＋モデル）。

基ソース（Delphi OpenJane）は OwnerData の仮想リストで
見えている行だけ文字列を作る。ここも同じ形にする:
全件は軽い行レコードで保持し、セル文字列・色・フォントは
モデルが表示中の行についてだけ作る。過去ログ19万件でも
セルを19万×12個作らないので、起動・板オープン・描画が
件数に引きずられない。

行レコードの表示材料（values / sort_values / tooltips）は
provider が初回アクセス時に作ってキャッシュする。絞り込みは
タイトルだけ、ソートは現行グループだけ材料を引くので、
過去ログ全件の材料生成は起きない。

既存コードが QTableWidget 前提で使っていた API
（item / currentRow / setCurrentCell / sortItems 等）は
ビュー側の互換メソッドで受ける。行番号は常に「表示中の
行」（絞り込みで隠れた行はモデル行として存在しない）。
"""

from __future__ import annotations

from PySide6.QtCore import (QAbstractTableModel, QItemSelection,
                            QItemSelectionModel, QModelIndex, Qt)
from PySide6.QtGui import QBrush, QColor, QFont, QIcon
from PySide6.QtWidgets import (QHeaderView, QStyle,
                               QStyleOptionHeader, QTableView)

from .listcolumns import COL_MOMENTUM, momentum_highlighted
from .list_order import past_log_date_key

_ALIGN_RIGHT = (Qt.AlignmentFlag.AlignRight
                | Qt.AlignmentFlag.AlignVCenter)
_ALIGN_CENTER = (Qt.AlignmentFlag.AlignCenter
                 | Qt.AlignmentFlag.AlignVCenter)
_ALIGN_LEFT = (Qt.AlignmentFlag.AlignLeft
               | Qt.AlignmentFlag.AlignVCenter)
_ROW_FLAGS = (Qt.ItemFlag.ItemIsEnabled
              | Qt.ItemFlag.ItemIsSelectable)


class ThreadListRow:
    """一覧1行分の軽いレコード（セルは作らない）。

    19万件作るのでフィールドは最小限にし、表示材料・上書きは
    必要になった行だけ _cache / _extra に持つ。
    """

    __slots__ = ("thread", "number", "tie", "fetched_unread",
                 "past", "hidden", "_cache", "_extra")

    def __init__(self, thread, number, tie, fetched_unread=False,
                 past=None):
        self.thread = thread
        self.number = number
        self.tie = tie
        self.fetched_unread = fetched_unread
        self.past = bool(getattr(thread, "past_log", False)) \
            if past is None else past
        self.hidden = False
        self._cache = None
        self._extra = None

    @property
    def date_key(self) -> int:
        """過去ログの日付順キー（ソート判定時だけ計算）。"""
        return past_log_date_key(
            getattr(self.thread, "dat_name", "")) if self.past else 0

    @property
    def title(self) -> str:
        if self._extra is not None:
            override = self._extra.get("title")
            if override is not None:
                return override
        return getattr(self.thread, "title", "") or ""

    def materialize(self, provider):
        """表示材料を作ってキャッシュする（表示・ソート時だけ）。"""
        if self._cache is None:
            values, sort_values, tooltips = provider(self)
            values = list(values)
            if self._extra is not None:
                override = self._extra.get("title")
                if override is not None:
                    values[1] = override
            self._cache = (values, list(sort_values),
                           dict(tooltips or {}))
        return self._cache


class ThreadListModel(QAbstractTableModel):
    """全件保持・表示行だけ描画するスレ一覧モデル。"""

    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self._columns = list(columns)
        self._header_tips = {}
        self._records: list[ThreadListRow] = []
        self._visible: list[int] = []
        self._by_key: dict[tuple, list[ThreadListRow]] | None = None
        self._hidden_count = 0
        self._partitioned = False
        self._current_count = 0
        self._past_sorted = False
        self._find_calls = 0
        self._provider = lambda row: (
            [""] * len(self._columns),
            [None] * len(self._columns), {})
        # ソート値だけを材料生成なしで引く任意の provider。
        # ログ一覧のように現行扱いが19万件ある一覧をソートすると
        # 全件の表示材料（日時文字列等）生成で固まるため
        self._sort_provider = None
        # 行色まわり（_refresh_thread_row_colors が当てる）
        self._style: dict = {}
        self._theme = "light"
        self._matcher = None
        self._base_font = None
        self._bold_font = None
        self._plain_font = None
        self._parity_brushes: list[QBrush] = []
        self._filter_bg = None
        self._filter_fg = None
        self._unread_fg = None
        self._momentum_enabled = True
        self._momentum_threshold = 10000
        self._momentum_fg = None
        self._momentum_tip = ""

    # --- 基本 ---
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._visible)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._columns)

    def flags(self, index):
        # ヘッダ描画の列選択判定等で全セル分呼ばれることが
        # あるため、列挙値の合成を毎回しない
        return _ROW_FLAGS if index.isValid() \
            else Qt.ItemFlag.NoItemFlags

    def headerData(self, section, orientation,
                   role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self._columns):
                return self._columns[section]
        elif role == Qt.ItemDataRole.ToolTipRole:
            return self._header_tips.get(section)
        return None

    def set_header_labels(self, labels):
        self._columns = list(labels)
        self.headerDataChanged.emit(
            Qt.Orientation.Horizontal, 0, len(self._columns) - 1)

    def set_header_tooltip(self, section, tip):
        self._header_tips[section] = tip
        self.headerDataChanged.emit(
            Qt.Orientation.Horizontal, section, section)

    def header_tooltip(self, section):
        return self._header_tips.get(section, "")

    # --- 行の保持 ---
    @property
    def records(self):
        return self._records

    def record_at(self, visible_row):
        if 0 <= visible_row < len(self._visible):
            return self._records[self._visible[visible_row]]
        return None

    def visible_row_of(self, record):
        if record is None or record.hidden:
            return -1
        # 19万件の辞書は作らず、少数件の問い合わせは
        # C実装の index 探索で済ませる
        try:
            index = self._records.index(record)
        except ValueError:
            return -1
        if not self._hidden_count:
            return index
        return index - sum(
            1 for r in self._records[:index] if r.hidden)

    def visible_candidates_for_keys(self, keys):
        """指定キー群の表示行候補を1回の走査で集める。

        大量選択の復元用。全件のキー索引を構築・保持すると
        19万件で数百msと数十MBかかるため、欲しいキーだけを
        表示行の走査で拾い、結果は呼び出し側で捨てる。
        返り値は {キー: [(表示行, レコード), ...]}。
        """
        wanted = set(keys)
        result: dict[tuple, list] = {}
        if not wanted:
            return result
        for pos, i in enumerate(self._visible):
            record = self._records[i]
            thread = record.thread
            key = (getattr(thread, "board_url", ""),
                   getattr(thread, "dat_name", ""))
            if key in wanted:
                result.setdefault(key, []).append((pos, record))
        return result

    def find_records(self, board_url, dat_name):
        if self._by_key is None:
            self._find_calls += 1
            if self._find_calls < 3:
                # 少数回の問い合わせは全件索引を作らず走査で済ます
                # （再fill時の選択復元1件で19万件辞書を作らない）
                return [record for record in self._records
                        if record.thread.board_url == board_url
                        and record.thread.dat_name == dat_name]
            by_key: dict[tuple, list[ThreadListRow]] = {}
            for record in self._records:
                thread = record.thread
                key = (getattr(thread, "board_url", ""),
                       getattr(thread, "dat_name", ""))
                by_key.setdefault(key, []).append(record)
            self._by_key = by_key
        return list(self._by_key.get((board_url, dat_name), ()))

    def set_rows(self, rows, provider, current_count=None,
                 sort_provider=None):
        """全件を差し替える（セルは作らない）。

        current_count を渡すと「現行→過去ログ（日付降順）」に
        分割済みとして扱い、ソート時の再判定を省く。
        sort_provider(record, column) はソート値だけを材料生成
        なしで返す任意の関数（None を返した列は材料から引く）。
        """
        self.beginResetModel()
        self._records = list(rows)
        self._provider = provider
        self._sort_provider = sort_provider
        self._by_key = None
        self._find_calls = 0
        self._hidden_count = 0
        if current_count is None:
            self._partitioned = False
            self._current_count = 0
            self._past_sorted = False
        else:
            self._partitioned = True
            self._current_count = current_count
            self._past_sorted = True
        self._rebuild_visible()
        self.endResetModel()

    def _rebuild_visible(self):
        if not self._hidden_count:
            self._visible = list(range(len(self._records)))
        else:
            self._visible = [
                i for i, record in enumerate(self._records)
                if not record.hidden]

    def _layout_change(self, mutate):
        """並び・表示行の変更で選択（persistent index）を保つ。"""
        old_visible = [self._records[i] for i in self._visible]
        self.layoutAboutToBeChanged.emit()
        # 選択モデルの persistent index はこのシグナルを受けて
        # 作られる。emit 前に取得すると複数選択が付け替え対象に
        # 入らず、絞り込み・ソートで選択が消える／ずれる
        persistent = self.persistentIndexList()
        mutate()
        self._rebuild_visible()
        if persistent:
            # persistent index は選択セル数分（行×列）作られる。
            # 1件ごとに visible_row_of の線形走査をすると
            # 「選択行数×全件数」の二乗コストになり、19万件
            # 一覧で100行選択してソートするだけで数秒固まる。
            # 多いときは表示位置の辞書を1回だけ作って引く
            pos_by_id = None
            if len(persistent) > 32:
                pos_by_id = {
                    id(self._records[i]): pos
                    for pos, i in enumerate(self._visible)}
            new_indexes = []
            for index in persistent:
                record = old_visible[index.row()] \
                    if 0 <= index.row() < len(old_visible) else None
                if record is None or record.hidden:
                    pos = -1
                elif pos_by_id is not None:
                    pos = pos_by_id.get(id(record), -1)
                else:
                    pos = self.visible_row_of(record)
                new_indexes.append(
                    self.index(pos, index.column())
                    if pos >= 0 else QModelIndex())
            self.changePersistentIndexList(persistent, new_indexes)
        self.layoutChanged.emit()

    def reorder(self, order, preserve_partition=False):
        """records の並びを order（旧位置の列）へ変える。"""
        if order == list(range(len(self._records))):
            return False
        old = self._records
        self._layout_change(
            lambda: setattr(self, "_records",
                            [old[i] for i in order]))
        if not preserve_partition:
            self._partitioned = False
            self._past_sorted = False
        return True

    def apply_list_order(self, unread_first):
        """現行（新着上位は設定オン時）→過去ログ日付順へ寄せる。"""
        if not unread_first and self._partitioned \
                and self._past_sorted:
            return False
        if unread_first and self._partitioned \
                and self._past_sorted:
            # 現行区間だけ安定分割し、過去ログ区間は触らない
            current = self._records[:self._current_count]
            order = ([i for i, r in enumerate(current)
                      if r.fetched_unread]
                     + [i for i, r in enumerate(current)
                        if not r.fetched_unread]
                     + list(range(self._current_count,
                                  len(self._records))))
            return self.reorder(order, preserve_partition=True)
        from .list_order import list_row_order
        order = list_row_order(
            [record.past for record in self._records],
            [record.fetched_unread for record in self._records],
            [record.date_key for record in self._records],
            bool(unread_first))
        changed = self.reorder(order, preserve_partition=True)
        self._partitioned = True
        self._current_count = sum(
            1 for record in self._records if not record.past)
        self._past_sorted = True
        return changed

    def set_hidden_flags(self, flags):
        """絞り込み: records 順の隠す／出すを一括で当てる。"""
        if len(flags) != len(self._records):
            return False
        if all(record.hidden == bool(flag)
               for record, flag in zip(self._records, flags)):
            return False

        def mutate():
            for record, flag in zip(self._records, flags):
                record.hidden = bool(flag)
            self._hidden_count = sum(1 for flag in flags if flag)
        self._layout_change(mutate)
        return True

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        """現行グループだけ並べ替え、過去ログは下・日付順に固定。

        Jane式に dat落ち過去ログは現行のソートへ混ぜない。
        同値は元の行順（tie）で決め、降順でも tie は昇順に保つ
        （押すたび順序がばらつかないため）。
        """
        if not (0 <= column < len(self._columns)):
            return
        if self._partitioned:
            current = self._records[:self._current_count]
            past = self._records[self._current_count:]
        else:
            current = [r for r in self._records if not r.past]
            past = [r for r in self._records if r.past]
        if not self._past_sorted:
            keys = [r.date_key for r in past]
            if any(a < b for a, b in zip(keys, keys[1:])):
                past.sort(key=lambda r: r.date_key, reverse=True)
            self._past_sorted = True

        def sort_key(record):
            if column == 0:
                value = record.number
                return -1 if value is None else value
            if column == 1:
                return record.title
            if self._sort_provider is not None and (
                    record._cache is None or column == 6):
                # 材料未生成の行はソート値だけ引く（全件の
                # 表示材料生成とキャッシュ保持を避ける）。
                # 生成済みの行は当て直し済みキャッシュを正と
                # するが、勢い（6）は時間で減るため表示済み行
                # の古い値と未表示行の最新値を混ぜないよう
                # 常に現在値で引く
                value = self._sort_provider(record, column)
                if value is not None:
                    return value
            values, sort_values, _tips = record.materialize(
                self._provider)
            if column == 7:
                return values[7]
            value = sort_values[column]
            if value is None:
                # 数値列の空欄（番号なし等）は最下位側へ
                return -1
            return value

        current.sort(key=lambda r: r.tie)
        current.sort(
            key=sort_key,
            reverse=order == Qt.SortOrder.DescendingOrder)
        new_records = current + past
        self._partitioned = True
        self._current_count = len(current)
        if new_records == self._records:
            return
        self._layout_change(
            lambda: setattr(self, "_records", new_records))

    def update_record(self, record):
        pos = self.visible_row_of(record)
        if pos >= 0:
            self.dataChanged.emit(
                self.index(pos, 0),
                self.index(pos, len(self._columns) - 1))

    # --- 行色・フォント（表示行についてだけ作る） ---
    def set_row_style(self, style, theme, matcher, base_font,
                      momentum_enabled, momentum_threshold,
                      momentum_color):
        from .colors import (list_filter_match_colors,
                             resolved_row_background)
        self._style = dict(style or {})
        self._theme = theme or "light"
        self._matcher = matcher
        self._parity_brushes = [
            QBrush(QColor(resolved_row_background(
                self._style, parity, self._theme)))
            for parity in (0, 1)]
        filter_bg, filter_fg = list_filter_match_colors(
            self._style, self._theme)
        self._filter_bg = QBrush(QColor(filter_bg))
        self._filter_fg = QBrush(QColor(filter_fg))
        self._unread_fg = QBrush(QColor(
            "#f2b8c6" if self._theme == "blackboard"
            else "#ff8a80" if self._theme == "dark" else "#c62828"))
        self._momentum_enabled = momentum_enabled
        self._momentum_threshold = momentum_threshold
        self._momentum_fg = QBrush(QColor(momentum_color))
        self._momentum_tip = f"勢い {momentum_threshold} 以上"
        if base_font is not None:
            self._base_font = QFont(base_font)
            bold = QFont(base_font)
            bold.setBold(True)
            bold.setItalic(base_font.italic())
            self._bold_font = bold
            plain = QFont(base_font)
            plain.setBold(base_font.bold())
            plain.setItalic(base_font.italic())
            self._plain_font = plain

    def _momentum_hot(self, record):
        _values, sort_values, _tips = record.materialize(
            self._provider)
        return momentum_highlighted(
            sort_values[COL_MOMENTUM], self._momentum_enabled,
            self._momentum_threshold)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        record = self.record_at(index.row())
        if record is None:
            return None
        col = index.column()
        if record._extra is not None:
            overrides = record._extra.get("overrides")
            if overrides:
                cell = overrides.get(col)
                if cell is not None and role in cell:
                    return cell[role]
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 1:
                return record.title
            values, _sort, _tips = record.materialize(
                self._provider)
            return values[col]
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if col in (0, 2, 3, 4, 6, 8):
                return _ALIGN_RIGHT
            if col == 11:
                return _ALIGN_CENTER
            return _ALIGN_LEFT
        if role == Qt.ItemDataRole.ToolTipRole:
            if col == COL_MOMENTUM and self._momentum_hot(record):
                return self._momentum_tip
            _values, _sort, tips = record.materialize(
                self._provider)
            return tips.get(col)
        if role == Qt.ItemDataRole.UserRole:
            return record.thread if col == 1 else None
        if role == Qt.ItemDataRole.UserRole + 1:
            _values, sort_values, _tips = record.materialize(
                self._provider)
            return sort_values[col]
        if role == Qt.ItemDataRole.UserRole + 2:
            return record.tie
        if role == Qt.ItemDataRole.UserRole + 3:
            return record.fetched_unread
        if role == Qt.ItemDataRole.BackgroundRole:
            if col == 1 and self._matcher is not None \
                    and self._matcher.matches(record.title):
                return self._filter_bg
            if self._parity_brushes:
                return self._parity_brushes[index.row() % 2]
            return None
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == 1 and self._matcher is not None \
                    and self._matcher.matches(record.title):
                return self._filter_fg
            if record.fetched_unread and col == 4:
                return self._unread_fg
            if col == COL_MOMENTUM and self._momentum_hot(record):
                return self._momentum_fg
            return None
        if role == Qt.ItemDataRole.FontRole:
            if col not in (1, 4, COL_MOMENTUM) \
                    or self._base_font is None:
                return None
            hot = self._momentum_hot(record) \
                if col == COL_MOMENTUM else record.fetched_unread
            if self._base_font.bold() or hot:
                return self._bold_font
            return self._plain_font
        return None


class _ItemProxy:
    """QTableWidgetItem 互換の軽い代理（セル実体は作らない）。"""

    __slots__ = ("_view", "_row", "_col")

    def __init__(self, view, row, col):
        self._view = view
        self._row = row
        self._col = col

    def row(self):
        return self._row

    def column(self):
        return self._col

    def _record(self):
        return self._view.thread_model.record_at(self._row)

    def text(self):
        value = self._view.thread_model.data(
            self._view.thread_model.index(self._row, self._col),
            Qt.ItemDataRole.DisplayRole)
        return "" if value is None else str(value)

    def data(self, role):
        return self._view.thread_model.data(
            self._view.thread_model.index(self._row, self._col),
            role)

    def setText(self, text):
        record = self._record()
        if record is None:
            return
        if self._col == 1:
            if record._extra is None:
                record._extra = {}
            record._extra["title"] = text
        # 未生成の行でも捨てられないよう、その行だけ材料を作る
        record.materialize(self._view.thread_model._provider)
        record._cache[0][self._col] = text
        self._view.thread_model.update_record(record)

    def setData(self, role, value):
        record = self._record()
        if record is None:
            return
        model = self._view.thread_model
        if role == Qt.ItemDataRole.UserRole + 3:
            record.fetched_unread = bool(value)
        elif role == Qt.ItemDataRole.UserRole + 1:
            record.materialize(model._provider)
            record._cache[1][self._col] = value
        elif role == Qt.ItemDataRole.UserRole and self._col == 1:
            record.thread = value
        else:
            if record._extra is None:
                record._extra = {}
            overrides = record._extra.setdefault("overrides", {})
            overrides.setdefault(self._col, {})[role] = value
        model.update_record(record)

    def toolTip(self):
        value = self.data(Qt.ItemDataRole.ToolTipRole)
        return "" if value is None else str(value)

    def setToolTip(self, tip):
        record = self._record()
        if record is None:
            return
        record.materialize(self._view.thread_model._provider)
        if tip:
            record._cache[2][self._col] = tip
        else:
            record._cache[2].pop(self._col, None)
        self._view.thread_model.update_record(record)

    def background(self):
        return self.data(Qt.ItemDataRole.BackgroundRole) or QBrush()

    def foreground(self):
        return self.data(Qt.ItemDataRole.ForegroundRole) or QBrush()

    def font(self):
        return self.data(Qt.ItemDataRole.FontRole) \
            or self._view.font()

    def setBackground(self, brush):
        self.setData(Qt.ItemDataRole.BackgroundRole, brush)

    def setForeground(self, brush):
        self.setData(Qt.ItemDataRole.ForegroundRole, brush)

    def setFont(self, font):
        self.setData(Qt.ItemDataRole.FontRole, font)

    def setTextAlignment(self, alignment):
        self.setData(Qt.ItemDataRole.TextAlignmentRole, alignment)


class _HeaderItemProxy:
    __slots__ = ("_model", "_section")

    def __init__(self, model, section):
        self._model = model
        self._section = section

    def text(self):
        return self._model.headerData(
            self._section, Qt.Orientation.Horizontal) or ""

    def toolTip(self):
        return self._model.header_tooltip(self._section)

    def setToolTip(self, tip):
        self._model.set_header_tooltip(self._section, tip)


class ThreadListHeader(QHeaderView):
    """スレ一覧の横見出し。

    Qt既定の initStyleOptionForIndex は見出し1列ごとに
    isColumnSelected（その列の全行×選択判定＋モデルへの
    Pythonコールバック）を呼ぶため、19万件一覧で全選択
    すると見出しの再描画（選択変更・ウィンドウリサイズ・
    列幅ドラッグ・ソートクリック）のたびに数十秒固まる
    （実Qt・190,600行で確認。highlightSections を切っても
    判定自体は走る）。ここでは選択状態（全行選択時の
    見出しハイライト）だけを落として、他はQt既定と同じ
    材料で描く。ホバー／押下は自前で追う。
    """

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._hover_section = -1
        self._pressed_section = -1

    def mouseMoveEvent(self, event):
        self._hover_section = self.logicalIndexAt(
            event.position().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_section = -1
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        self._pressed_section = self.logicalIndexAt(
            event.position().toPoint())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed_section = -1
        super().mouseReleaseEvent(event)

    def initStyleOptionForIndex(self, option, logical_index):
        option.initFrom(self)
        # Qt既定は Enabled を立てず Active だけを立てる
        # （実Qtで確認）。見た目を変えないよう合わせる
        option.state = QStyle.StateFlag.State_Active \
            if self.window().isActiveWindow() \
            else QStyle.StateFlag.State_None
        option.section = logical_index
        option.orientation = self.orientation()
        model = self.model()
        if model is not None:
            text = model.headerData(
                logical_index, self.orientation(),
                Qt.ItemDataRole.DisplayRole)
            option.text = "" if text is None else str(text)
            icon = model.headerData(
                logical_index, self.orientation(),
                Qt.ItemDataRole.DecorationRole)
            if isinstance(icon, QIcon):
                option.icon = icon
            align = model.headerData(
                logical_index, self.orientation(),
                Qt.ItemDataRole.TextAlignmentRole)
            if align is None:
                option.textAlignment = \
                    Qt.AlignmentFlag.AlignCenter
            elif isinstance(align, Qt.AlignmentFlag):
                option.textAlignment = align
            else:
                option.textAlignment = Qt.AlignmentFlag(int(align))
        option.iconAlignment = Qt.AlignmentFlag.AlignVCenter
        # 位置（先頭／中間／末尾）は隠れた列を除いて決める
        # （Qt既定と同じ。実Qtで確認）
        visible = [self.logicalIndex(i)
                   for i in range(self.count())
                   if not self.isSectionHidden(self.logicalIndex(i))]
        position = QStyleOptionHeader.SectionPosition
        if len(visible) <= 1:
            option.position = position.OnlyOneSection
        elif logical_index == visible[0]:
            option.position = position.Beginning
        elif logical_index == visible[-1]:
            option.position = position.End
        else:
            option.position = position.Middle
        option.selectedPosition = \
            QStyleOptionHeader.SelectedPosition.NotAdjacent
        if self.isSortIndicatorShown() \
                and self.sortIndicatorSection() == logical_index:
            option.sortIndicator = (
                QStyleOptionHeader.SortIndicator.SortDown
                if self.sortIndicatorOrder()
                == Qt.SortOrder.DescendingOrder
                else QStyleOptionHeader.SortIndicator.SortUp)
        else:
            option.sortIndicator = \
                QStyleOptionHeader.SortIndicator.None_
        if logical_index == self._hover_section:
            option.state |= QStyle.StateFlag.State_MouseOver
        if logical_index == self._pressed_section:
            option.state |= QStyle.StateFlag.State_Sunken


class ThreadListView(QTableView):
    """QTableWidget 互換 API を持つ仮想化スレ一覧。"""

    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.thread_model = ThreadListModel(columns, self)
        self.setModel(self.thread_model)
        # 全選択時の見出し再描画フリーズ対策（ThreadListHeader
        # 参照）。差し替えると setSortingEnabled(True) でも
        # sectionsClickable が立たない（実Qtで確認）ため、
        # ここで明示する。以後の sorting 有効／無効の
        # 切り替えでは clickable は消えない
        header = ThreadListHeader(self)
        self.setHorizontalHeader(header)
        header.setSectionsClickable(True)
        self._wheel_scroll_remainder = 0.0
        self._large_selection_snapshot = None
        # Qt の persistent index による選択保持は、選択が
        # 大きいと範囲の角だけに切り替わり、絞り込みで角の
        # 行が隠れると選択全体が消えてしまう（実Qtで確認:
        # 90行前後以上の選択＋角を隠す絞り込み）。大きい
        # 選択だけレコード基準で覚えて付け替える
        self.thread_model.layoutAboutToBeChanged.connect(
            self._snapshot_large_selection)
        self.thread_model.layoutChanged.connect(
            self._restore_large_selection)
        self.thread_model.modelReset.connect(
            self._discard_large_selection_snapshot)

    def _discard_large_selection_snapshot(self):
        self._large_selection_snapshot = None

    def _snapshot_large_selection(self):
        self._large_selection_snapshot = None
        selection = self.selectionModel()
        if selection is None:
            return
        ranges = list(selection.selection())
        total = sum(rng.bottom() - rng.top() + 1
                    for rng in ranges)
        if total <= 64:
            return
        model = self.thread_model
        records = []
        for rng in ranges:
            for row in range(rng.top(), rng.bottom() + 1):
                record = model.record_at(row)
                if record is not None:
                    records.append(record)
        current_row = self.currentRow()
        current = model.record_at(current_row) \
            if current_row >= 0 else None
        self._large_selection_snapshot = (
            records, current, self.currentColumn())

    def _restore_large_selection(self):
        snapshot = self._large_selection_snapshot
        self._large_selection_snapshot = None
        if snapshot is None:
            return
        records, current, column = snapshot
        model = self.thread_model
        pos_by_id = {id(model.records[i]): pos
                     for pos, i in enumerate(model._visible)}
        positions = sorted(
            pos for record in records
            if (pos := pos_by_id.get(id(record))) is not None)
        selection = self.selectionModel()
        if selection is None:
            return
        self.clearSelection()
        if positions:
            # 連続区間へまとめて1回で選択する（1行ずつの
            # select は選択モデル側で二乗コストになる）
            item_selection = QItemSelection()
            last_col = model.columnCount() - 1
            start = prev = positions[0]
            for pos in positions[1:]:
                if pos == prev + 1:
                    prev = pos
                    continue
                item_selection.select(
                    model.index(start, 0),
                    model.index(prev, last_col))
                start = prev = pos
            item_selection.select(
                model.index(start, 0),
                model.index(prev, last_col))
            selection.select(
                item_selection,
                QItemSelectionModel.SelectionFlag.Select)
        current_pos = pos_by_id.get(id(current)) \
            if current is not None else None
        if current_pos is not None:
            self.setCurrentCell(
                current_pos, column if column >= 0 else 1,
                QItemSelectionModel.SelectionFlag.NoUpdate)
        else:
            # 現在行が隠れた場合は現在行なしに戻す
            # （小さい選択の persistent index 付け替えと同じ）。
            # ビューの setCurrentIndex は選択まで消すので、
            # 選択モデルへ NoUpdate で直接当てる
            selection.setCurrentIndex(
                QModelIndex(),
                QItemSelectionModel.SelectionFlag.NoUpdate)

    # --- QTableWidget 互換 ---
    def rowCount(self):
        return self.thread_model.rowCount()

    def columnCount(self):
        return self.thread_model.columnCount()

    def item(self, row, col):
        if 0 <= row < self.rowCount() \
                and 0 <= col < self.columnCount():
            return _ItemProxy(self, row, col)
        return None

    def itemAt(self, pos):
        index = self.indexAt(pos)
        if not index.isValid():
            return None
        return _ItemProxy(self, index.row(), index.column())

    def currentRow(self):
        return self.currentIndex().row()

    def currentColumn(self):
        return self.currentIndex().column()

    def setCurrentCell(self, row, col, flags=None):
        if row < 0 or col < 0:
            self.setCurrentIndex(QModelIndex())
            return
        index = self.thread_model.index(row, col)
        if flags is None:
            flags = (QItemSelectionModel.SelectionFlag.ClearAndSelect
                     | QItemSelectionModel.SelectionFlag.Rows)
        selection = self.selectionModel()
        if selection is not None:
            selection.setCurrentIndex(index, flags)
        else:
            self.setCurrentIndex(index)

    def isRowHidden(self, row):
        # 表示行はモデル行として存在する。隠れた行は行番号を
        # 持たないので、表示行については常に False
        return not (0 <= row < self.rowCount())

    def setRowHidden(self, row, hidden):
        record = self.thread_model.record_at(row)
        if record is None or record.hidden == bool(hidden):
            return
        flags = [r.hidden for r in self.thread_model.records]
        # record は表示行なので records 内の位置を探す
        for i, cand in enumerate(self.thread_model.records):
            if cand is record:
                flags[i] = bool(hidden)
                break
        self.thread_model.set_hidden_flags(flags)

    def sortItems(self, column, order=Qt.SortOrder.AscendingOrder):
        self.thread_model.sort(column, order)

    def setHorizontalHeaderLabels(self, labels):
        self.thread_model.set_header_labels(labels)

    def horizontalHeaderItem(self, section):
        if 0 <= section < self.columnCount():
            return _HeaderItemProxy(self.thread_model, section)
        return None

    def scrollToItem(self, item):
        if item is None:
            return
        self.scrollTo(self.thread_model.index(
            item.row(), item.column()))

    def keyPressEvent(self, event):
        # Home/End は先頭／末尾の行へ。Qt既定の QTableView は
        # 列の先頭／末尾へ動くだけで、行選択の一覧では
        # 19万件の末尾へ行く手段が Ctrl+End しか無かった。
        # Shift 併用は現在行（選択範囲の反対端）を起点に
        # 先頭／末尾まで選択を伸ばす。Ctrl 併用はQt既定の
        # まま（Ctrl+Home/End は行ジャンプする）
        key = event.key()
        modifiers = event.modifiers() \
            & ~Qt.KeyboardModifier.KeypadModifier
        if key in (Qt.Key.Key_Home, Qt.Key.Key_End) and modifiers in (
                Qt.KeyboardModifier.NoModifier,
                Qt.KeyboardModifier.ShiftModifier):
            total = self.rowCount()
            if not total:
                return
            target = 0 if key == Qt.Key.Key_Home else total - 1
            column = self.currentColumn()
            if column < 0:
                column = 1
            if modifiers == Qt.KeyboardModifier.ShiftModifier:
                current = self.currentRow()
                anchor = current if current >= 0 else target
                selection = self.selectionModel()
                if selection is not None and current >= 0:
                    # 既に伸ばした選択では反対端を起点に保つ
                    for rng in selection.selection():
                        if rng.top() <= current <= rng.bottom() \
                                and rng.bottom() > rng.top():
                            anchor = rng.bottom() \
                                if current == rng.top() else rng.top()
                            break
                lo, hi = min(anchor, target), max(anchor, target)
                item_selection = QItemSelection()
                item_selection.select(
                    self.thread_model.index(lo, 0),
                    self.thread_model.index(
                        hi, self.columnCount() - 1))
                if selection is not None:
                    selection.select(
                        item_selection,
                        QItemSelectionModel.SelectionFlag
                        .ClearAndSelect)
                self.setCurrentCell(
                    target, column,
                    QItemSelectionModel.SelectionFlag.NoUpdate)
            else:
                self.setCurrentCell(target, column)
            self.scrollTo(self.thread_model.index(target, column))
            event.accept()
            return
        super().keyPressEvent(event)

    def keyboardSearch(self, search):
        """文字入力ジャンプはタイトル列だけを探す。

        Qt既定は現在列の DisplayRole を全行引くため、番号列等
        では19万件全部の材料生成が走ってしまう。タイトルは
        材料生成なしで引ける。
        """
        if not search:
            return
        model = self.thread_model
        total = model.rowCount()
        if not total:
            return
        needle = search.casefold()
        start = self.currentRow() + 1
        for offset in range(total):
            row = (start + offset) % total
            record = model.record_at(row)
            if record is not None and \
                    record.title.casefold().startswith(needle):
                self.setCurrentCell(row, 1)
                self.scrollTo(model.index(row, 1))
                return

    def setRowCount(self, count):
        if count == 0:
            self.thread_model.set_rows(
                [], self.thread_model._provider)
