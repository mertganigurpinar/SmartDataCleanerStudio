"""Controls for KNN inputs and reviewing destructive cleaning results."""

from __future__ import annotations

import pandas as pd
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout,
)

from core.analyzer import is_identifier_like, is_true_numeric_series
from core.jobs import normalize_search_text
from localization import tr


def _buttons(dialog, accept_text):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    accept = buttons.button(QDialogButtonBox.StandardButton.Ok)
    accept.setText(accept_text)
    accept.setProperty("variant", "primary")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Vazgeç'))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


class CleaningImpactDialog(QDialog):
    def __init__(self, before: pd.DataFrame, after: pd.DataFrame, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('Temizleme etkisini incele'))
        self.resize(520, 310)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        title = QLabel(tr('Bu işlem veriyi küçültecek'))
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        removed = [column for column in before.columns if column not in after.columns]
        summary = QLabel(
            tr('{} satır ve {} sütun kaldırılacak.\nKalan veri · {} satır × {} sütun', f'{len(before) - len(after):,}', f'{len(removed):,}', f'{len(after):,}', f'{len(after.columns):,}')
        )
        summary.setWordWrap(True)
        layout.addWidget(summary)
        if removed:
            layout.addWidget(QLabel(tr('Kaldırılacak sütunlar')))
            names = QListWidget()
            names.addItems(removed)
            layout.addWidget(names, 1)
        else:
            layout.addStretch(1)
        layout.addWidget(_buttons(self, tr('Değişikliği uygula')))


class KnnFeaturesDialog(QDialog):
    def __init__(self, df: pd.DataFrame, selected: list[str] | None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('KNN özellik sütunları'))
        self.resize(485, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        title = QLabel(tr('KNN hangi sütunları kullansın?'))
        title.setObjectName("PageTitle")
        layout.addWidget(title)
        note = QLabel(tr('Doldurulacak hedef sütunlar hesaplamaya eklenir. Aşağıdan komşu aramasına katılacak diğer sütunları seçebilirsiniz.'))
        note.setWordWrap(True)
        note.setProperty("muted", True)
        layout.addWidget(note)
        self.auto = QCheckBox(tr('Otomatik seç · benzersiz tam sayı kimlikleri hariç'))
        self.auto.setChecked(selected is None)
        layout.addWidget(self.auto)
        search = QLineEdit()
        search.setPlaceholderText(tr('Sütun ara…'))
        search.setClearButtonEnabled(True)
        layout.addWidget(search)
        self.columns = QListWidget()
        for name in df.columns:
            series = df[name]
            if not is_true_numeric_series(series) or not series.notna().any():
                continue
            identifier = is_identifier_like(series)
            item = QListWidgetItem(tr('{} · olası kimlik', name) if identifier else name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            checked = name in selected if selected is not None else not identifier
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.columns.addItem(item)
        layout.addWidget(self.columns, 1)
        search.textChanged.connect(self._filter_columns)
        self.auto.toggled.connect(lambda enabled: self.columns.setEnabled(not enabled))
        self.columns.setEnabled(not self.auto.isChecked())
        layout.addWidget(_buttons(self, tr('Seçimi kaydet')))

    def _filter_columns(self, query: str) -> None:
        query = normalize_search_text(query.strip())
        for index in range(self.columns.count()):
            item = self.columns.item(index)
            item.setHidden(query not in normalize_search_text(item.data(Qt.ItemDataRole.UserRole)))

    @property
    def features(self) -> list[str] | None:
        if self.auto.isChecked():
            return None
        items = (self.columns.item(index) for index in range(self.columns.count()))
        return [item.data(Qt.ItemDataRole.UserRole) for item in items if item.checkState() == Qt.CheckState.Checked]
