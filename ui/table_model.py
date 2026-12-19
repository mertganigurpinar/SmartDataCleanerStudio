"""High-performance Pandas-backed QAbstractTableModel for large datasets."""

from __future__ import annotations

from typing import Any, Optional

import numpy as np
import pandas as pd
from PyQt6.QtCore import QAbstractTableModel, QEvent, QModelIndex, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PyQt6.QtWidgets import QTableView

from core.jobs import matching_rows, normalize_search_text
from styles import COLORS
from localization import tr


def fit_column_headers(table: QTableView) -> None:
    for index, width in enumerate(_column_header_widths(table)):
        table.horizontalHeader().resizeSection(index, width)


def _column_header_widths(table: QTableView) -> list[int]:
    header = table.horizontalHeader()
    font = QFont(header.font())
    font.setBold(True)
    metrics = QFontMetrics(font)
    model = table.model()
    return [
        max(header.defaultSectionSize(),
            metrics.horizontalAdvance(str(model.headerData(index, Qt.Orientation.Horizontal))) + 36)
        for index in range(header.count())
    ]


class ResponsiveTableView(QTableView):
    """Grow columns into unused space while keeping their natural minimum widths."""

    def __init__(self):
        self._base_widths: list[int] = []
        self._content_widths: list[int] = []
        self._manual_widths: dict[int, int] = {}
        self._applying_widths = False
        super().__init__()
        self.horizontalHeader().sectionResized.connect(self._remember_width)

    def fit_columns(self, *, reset_manual: bool) -> None:
        if reset_manual:
            self._manual_widths.clear()
        self._base_widths = _column_header_widths(self)
        self._content_widths = self._base_widths.copy()
        # Only narrow schemas can have spare space at ordinary desktop widths.
        model = self.model()
        if 0 < len(self._base_widths) <= 40 and model.rowCount():
            metrics = QFontMetrics(self.font())
            sample = np.linspace(0, model.rowCount() - 1, min(32, model.rowCount()), dtype=int)
            for column, base in enumerate(self._base_widths):
                widest = max(metrics.horizontalAdvance(str(model.index(int(row), column).data())[:300])
                             for row in sample)
                self._content_widths[column] = max(base, min(480, widest + 24))
        self._expand_columns()

    def viewportEvent(self, event):
        handled = super().viewportEvent(event)
        if event.type() == QEvent.Type.Resize:
            self._expand_columns()
        return handled

    def _remember_width(self, index: int, _old_width: int, width: int) -> None:
        if not self._applying_widths and width > 0 and index < len(self._base_widths):
            self._manual_widths[index] = width

    def _expand_columns(self) -> None:
        if self._applying_widths or not self._base_widths:
            return
        header = self.horizontalHeader()
        if header.count() != len(self._base_widths):
            return
        widths = [self._manual_widths.get(index, width) for index, width in enumerate(self._base_widths)]
        available = self.viewport().width() - sum(widths)
        automatic = [index for index in range(len(widths)) if index not in self._manual_widths]
        if available > 0 and automatic:
            needs = [max(0, self._content_widths[index] - widths[index]) for index in automatic]
            total = sum(needs)
            growth = min(available, total)
            if growth:
                cumulative = allocated = 0
                for index, need in zip(automatic, needs):
                    cumulative += need
                    next_total = growth * cumulative // total
                    widths[index] += next_total - allocated
                    allocated = next_total
            equal, remainder = divmod(available - growth, len(automatic))
            for position, index in enumerate(automatic):
                widths[index] += equal + (position < remainder)
        self._applying_widths = True
        try:
            for index, width in enumerate(widths):
                if header.sectionSize(index) != width:
                    header.resizeSection(index, width)
        finally:
            self._applying_widths = False


class PandasTableModel(QAbstractTableModel):
    """Virtual table model rendering DataFrames in milliseconds with missing-cell highlights."""

    def __init__(
        self, df: Optional[pd.DataFrame] = None, parent=None, *, missing_background: str = COLORS["missing_cell_bg"]
    ) -> None:
        super().__init__(parent)
        self._df: pd.DataFrame = df if df is not None else pd.DataFrame()
        self._visible_indices: np.ndarray = np.arange(len(self._df), dtype=np.int64)
        self._filter_text: str = ""
        self._sort_column = -1
        self._sort_order = Qt.SortOrder.AscendingOrder

        self._missing_bg = QBrush(QColor(missing_background))
        self._missing_fg = QBrush(QColor(COLORS["missing_cell_fg"]))
        self._missing_font = QFont()
        self._missing_font.setItalic(True)

    @property
    def total_rows(self) -> int:
        return len(self._df)

    @property
    def visible_rows(self) -> int:
        return int(len(self._visible_indices))

    def set_dataframe(
        self, df: pd.DataFrame, *, keep_filter: bool = True,
        sort: tuple[int, Qt.SortOrder] | None = None,
    ) -> None:
        self.beginResetModel()
        self._df = df
        if sort is not None:
            self._sort_column, self._sort_order = sort
        if not keep_filter:
            self._filter_text = ""
        self._apply_filter_internal(self._filter_text)
        self._sort_visible_rows()
        self.endResetModel()

    def set_filter(self, text: str) -> None:
        cleaned = text.strip()
        if cleaned == self._filter_text:
            return
        self.beginResetModel()
        self._filter_text = cleaned
        self._apply_filter_internal(cleaned)
        self._sort_visible_rows()
        self.endResetModel()

    normalize_search_text = staticmethod(normalize_search_text)

    def set_filter_result(self, text: str, indices: np.ndarray) -> None:
        self.beginResetModel()
        self._filter_text = text
        self._visible_indices = indices
        self._sort_visible_rows()
        self.endResetModel()

    def _apply_filter_internal(self, text: str) -> None:
        self._visible_indices = matching_rows(self._df, text)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return int(len(self._visible_indices))

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return int(self._df.shape[1])

    def _format_value(self, val: Any) -> str:
        if pd.isna(val):
            return "NaN"
        if isinstance(val, (bool, np.bool_)):
            return "True" if val else "False"
        if isinstance(val, (int, np.integer)):
            return str(int(val))
        if isinstance(val, (float, np.floating)):
            fval = float(val)
            if not np.isfinite(fval):
                return str(fval)
            if fval != 0.0 and (abs(fval) >= 1e9 or abs(fval) < 1e-4):
                return f"{fval:.3e}"
            formatted = f"{fval:.4f}".rstrip("0").rstrip(".")
            return "0" if formatted == "-0" else formatted
        if isinstance(val, pd.Timestamp):
            if val.hour == 0 and val.minute == 0 and val.second == 0:
                return val.strftime("%Y-%m-%d")
            return val.strftime("%Y-%m-%d %H:%M")
        return str(val)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None

        vis_row = index.row()
        col = index.column()
        if vis_row < 0 or vis_row >= len(self._visible_indices) or col < 0 or col >= self._df.shape[1]:
            return None

        actual_row = int(self._visible_indices[vis_row])
        val = self._df.iat[actual_row, col]
        is_missing = bool(pd.isna(val))

        if role == Qt.ItemDataRole.DisplayRole:
            return self._format_value(val)

        if role == Qt.ItemDataRole.BackgroundRole:
            if is_missing:
                return self._missing_bg
            return None

        if role == Qt.ItemDataRole.ForegroundRole:
            if is_missing:
                return self._missing_fg
            return None

        if role == Qt.ItemDataRole.FontRole:
            if is_missing:
                return self._missing_font
            return None

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if is_missing:
                return int(Qt.AlignmentFlag.AlignCenter)
            if isinstance(val, (int, float, np.integer, np.floating)) and not isinstance(
                val, (bool, np.bool_)
            ):
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.ToolTipRole:
            if is_missing:
                return tr('Sütun: {} — Eksik Değer (NaN)', self._df.columns[col])
            return str(val)

        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Horizontal:
                if 0 <= section < self._df.shape[1]:
                    return str(self._df.columns[section])
            else:
                if 0 <= section < len(self._visible_indices):
                    return str(int(self._visible_indices[section]) + 1)
        elif role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal:
            if 0 <= section < self._df.shape[1]:
                col_name = self._df.columns[section]
                series = self._df[col_name]
                return tr('{}\nTip: {}', col_name, series.dtype)
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.layoutAboutToBeChanged.emit()
        previous = self.persistentIndexList()
        source_rows = [self._visible_indices[index.row()] for index in previous]
        self._sort_column = column
        self._sort_order = order
        self._visible_indices.sort()
        self._sort_visible_rows()
        if previous:
            positions = {source: row for row, source in enumerate(self._visible_indices)}
            self.changePersistentIndexList(
                previous,
                [self.index(positions[source], index.column()) for source, index in zip(source_rows, previous)],
            )
        self.layoutChanged.emit()

    def _sort_visible_rows(self) -> None:
        column = self._sort_column
        if not 0 <= column < self._df.shape[1] or len(self._visible_indices) <= 1:
            return
        series = self._df.iloc[self._visible_indices, column].reset_index(drop=True)
        ascending = self._sort_order == Qt.SortOrder.AscendingOrder
        try:
            sorted_series = series.sort_values(ascending=ascending, kind="stable")
        except TypeError:
            sorted_series = series.astype("string").sort_values(ascending=ascending, kind="stable")
        self._visible_indices = self._visible_indices[sorted_series.index.to_numpy()]
