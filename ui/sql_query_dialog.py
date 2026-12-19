"""SQL editor with schema navigation and a read-only result preview."""

from pathlib import Path

import pandas as pd
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QTableView, QTabWidget, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core.data_loader import normalize_column_names
from core.join_preview import KEY_LIMIT_PER_SIDE, preview_workspace_query
from core.jobs import normalize_search_text, write_atomic
from core.worker import TaskWorker
from ui.table_model import PandasTableModel, fit_column_headers
from localization import tr


class SqlQueryDialog(QDialog):
    PREVIEW_ROWS = 50

    def __init__(self, title, description, initial_query, tables, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(990, 610)
        self.setMinimumSize(670, 450)
        self._tables = tables
        self._worker = None
        self._revision = 0
        self._closing = False
        self._cancelling = False
        self._file_path = None
        self._result_split_sizes = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        heading = QLabel(title)
        heading.setObjectName("PageTitle")
        layout.addWidget(heading)
        description_label = QLabel(description)
        description_label.setProperty("muted", True)
        description_label.setWordWrap(True)
        layout.addWidget(description_label)

        content = QSplitter(Qt.Orientation.Horizontal)
        content.setChildrenCollapsible(False)
        sidebar = QWidget()
        sidebar.setObjectName("SqlSidebar")
        side_layout = QVBoxLayout(sidebar)
        side_layout.addWidget(QLabel(tr('Tablolar ve sütunlar')))
        search = QLineEdit()
        search.setPlaceholderText(tr('Tablo veya sütun ara'))
        search.setClearButtonEnabled(True)
        side_layout.addWidget(search)
        self.schema = QTreeWidget()
        self.schema.setObjectName("SqlSchema")
        self.schema.setHeaderLabels([tr('Ad'), tr('Tür')])
        self.schema.setAlternatingRowColors(True)
        self.schema.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.schema.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.schema.setToolTip(tr('Bir tablo ya da sütun adını SQL metnine eklemek için çift tıklayın.'))
        side_layout.addWidget(self.schema)
        sidebar.setMinimumWidth(185)
        content.addWidget(sidebar)

        main_area = QWidget()
        main_layout = QVBoxLayout(main_area)
        main_layout.setContentsMargins(0, 0, 0, 0)
        self.editor_splitter = QSplitter(Qt.Orientation.Vertical)
        self.editor_splitter.setChildrenCollapsible(False)
        self.editor = QPlainTextEdit(initial_query)
        self.editor.setObjectName("SqlEditor")
        self.editor.setAccessibleName(tr('SQL sorgusu'))
        self.editor.setTabChangesFocus(True)
        self.editor.setMinimumHeight(110)
        self.editor_splitter.addWidget(self.editor)
        self.preview_model = PandasTableModel(parent=self)
        self.preview_table = QTableView()
        self.preview_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.preview_table.setModel(self.preview_model)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setShowGrid(False)
        self.preview_table.setMinimumHeight(125)
        self.preview_table.setAccessibleName(tr('SQL sonuç önizlemesi'))
        self.preview_table.horizontalHeader().setDefaultSectionSize(135)
        self.result_tabs = QTabWidget()
        self.result_tabs.addTab(self.preview_table, tr('Sonuç önizlemesi'))
        self._join_tab_index = self.result_tabs.addTab(self._build_join_summary(), tr('JOIN özeti'))
        self.result_tabs.setTabVisible(self._join_tab_index, False)
        self.result_tabs.currentChanged.connect(self._resize_preview_for_tab)
        self.editor_splitter.addWidget(self.result_tabs)
        self.editor_splitter.setSizes([210, 225])
        main_layout.addWidget(self.editor_splitter, 1)
        self.preview_status = QLabel(tr('Sorgunun ilk {} satırını önizleyebilirsiniz.', self.PREVIEW_ROWS))
        self.preview_status.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_status.setProperty("muted", True)
        self.preview_status.setWordWrap(True)
        main_layout.addWidget(self.preview_status)
        content.addWidget(main_area)
        content.setSizes([220, 730])
        layout.addWidget(content, 1)

        actions = QHBoxLayout()
        self.open_button = QPushButton(tr('SQL aç…'))
        self.save_button = QPushButton(tr('SQL kaydet…'))
        self.preview_button = QPushButton(tr('Önizle'))
        self.preview_button.setToolTip(tr('Sonucu önizle (Ctrl+Enter)'))
        self.cancel_preview_button = QPushButton(tr('Önizlemeyi durdur'))
        self.cancel_preview_button.hide()
        for button in (self.open_button, self.save_button, self.preview_button, self.cancel_preview_button):
            actions.addWidget(button)
        actions.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.run_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.run_button.setText(tr('Sorguyu çalıştır'))
        self.run_button.setProperty("variant", "primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Vazgeç'))
        actions.addWidget(buttons)
        layout.addLayout(actions)

        self._populate_schema()
        search.textChanged.connect(self._filter_schema)
        self.schema.itemDoubleClicked.connect(self._insert_identifier)
        self.editor.textChanged.connect(self._query_changed)
        self.open_button.clicked.connect(self._open_sql)
        self.save_button.clicked.connect(self._save_sql)
        self.preview_button.clicked.connect(self._preview)
        self.cancel_preview_button.clicked.connect(self._cancel_preview)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._preview)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_sql)
        self._update_buttons()

    @property
    def query(self):
        return self.editor.toPlainText().strip()

    def _build_join_summary(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 6, 8, 6)
        self.join_note = QLabel()
        self.join_note.setWordWrap(True)
        self.join_note.setTextFormat(Qt.TextFormat.PlainText)
        self.join_note.setProperty("muted", True)
        layout.addWidget(self.join_note)
        self.join_counts = [QLabel(), QLabel()]
        for label in self.join_counts:
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(label)
        self.join_keys_model = PandasTableModel(parent=self)
        self.join_keys_table = QTableView()
        self.join_keys_table.setModel(self.join_keys_model)
        self.join_keys_table.setMinimumHeight(95)
        self.join_keys_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.join_keys_table.horizontalHeader().setDefaultSectionSize(88)
        self.join_keys_table.verticalHeader().setVisible(False)
        self.join_keys_table.setAlternatingRowColors(True)
        self.join_keys_table.setShowGrid(False)
        self.join_keys_table.setAccessibleName(tr('Birden çok eşleşen anahtarlar'))
        layout.addWidget(self.join_keys_table, 1)
        self.join_limit = QLabel(tr('Her taraf için ilk {} çoklu eşleşme anahtarı gösteriliyor.', KEY_LIMIT_PER_SIDE))
        self.join_limit.setProperty("muted", True)
        self.join_limit.setWordWrap(True)
        layout.addWidget(self.join_limit)
        scroll.setWidget(panel)
        return scroll

    def _resize_preview_for_tab(self, index):
        if index == self._join_tab_index:
            self._result_split_sizes = self.editor_splitter.sizes()
            height = sum(self._result_split_sizes)
            editor_height = min(self._result_split_sizes[0], max(self.editor.minimumHeight(), height // 3))
            self.editor_splitter.setSizes([editor_height, height - editor_height])
        elif self._result_split_sizes is not None:
            self.editor_splitter.setSizes(self._result_split_sizes)
            self._result_split_sizes = None

    def _clear_join_summary(self):
        self.join_keys_model.set_dataframe(pd.DataFrame())
        self.result_tabs.setTabVisible(self._join_tab_index, False)

    def _show_join_summary(self, sides, unsupported):
        if not sides and not unsupported:
            return
        if unsupported:
            self.join_note.setText(tr(
                'JOIN özeti, iki açık tabloyu eşitlik koşullarıyla birleştiren tek bir ON veya USING JOIN için kullanılabilir.'
            ))
        else:
            self.join_note.setText(tr('Sayılar tüm kaynak satırları kapsar ve WHERE ile LIMIT öncesini gösterir.'))
        rows = []
        for label in self.join_counts:
            label.setVisible(bool(sides))
        for label, side_name, side in zip(self.join_counts, (tr('Sol'), tr('Sağ')), sides):
            source = side.source
            table = source.table if source.alias == source.table else f"{source.table} ({source.alias})"
            label.setText(tr('{} · {} — {} eşleşmeyen satır · {} çoklu eşleşen anahtar',
                             side_name, table, f'{side.unmatched_rows:,}', f'{side.multiple_keys:,}'))
            for example in side.examples:
                key = " · ".join(f"{column} = {value}" for column, value in zip(source.columns, example.values))
                rows.append((side_name, key, example.source_rows, example.matches_per_row))
        columns = [tr('Taraf'), tr('Anahtar'), tr('Kaynak satırı'), tr('Eşleşme/satır')]
        self.join_keys_model.set_dataframe(pd.DataFrame(rows, columns=columns))
        self.join_keys_table.resizeColumnsToContents()
        self.join_keys_table.setColumnWidth(1, min(self.join_keys_table.columnWidth(1), 420))
        self.join_keys_table.setVisible(bool(rows))
        self.join_limit.setVisible(any(side.multiple_keys > KEY_LIMIT_PER_SIDE for side in sides))
        self.result_tabs.setTabVisible(self._join_tab_index, True)

    @staticmethod
    def _quote(name):
        return '"' + name.replace('"', '""') + '"'

    def _populate_schema(self):
        for name, frame in self._tables.items():
            quoted = self._quote(name)
            table = QTreeWidgetItem([name, tr('Tablo')])
            table.setData(0, Qt.ItemDataRole.UserRole, quoted)
            self.schema.addTopLevelItem(table)
            for column, dtype in frame.dtypes.items():
                column = str(column)
                item = QTreeWidgetItem([column, str(dtype)])
                item.setData(0, Qt.ItemDataRole.UserRole, f"{quoted}.{self._quote(column)}")
                table.addChild(item)
        if len(self._tables) == 1:
            self.schema.expandAll()

    def _filter_schema(self, text):
        query = normalize_search_text(text.strip())
        for index in range(self.schema.topLevelItemCount()):
            table = self.schema.topLevelItem(index)
            whole_table = query in normalize_search_text(table.text(0))
            visible = whole_table
            for col in range(table.childCount()):
                item = table.child(col)
                matches = whole_table or query in normalize_search_text(item.text(0))
                item.setHidden(not matches)
                visible |= matches
            table.setHidden(not visible)
            if query and visible:
                table.setExpanded(True)

    def _insert_identifier(self, item, _column):
        self.editor.insertPlainText(item.data(0, Qt.ItemDataRole.UserRole))
        self.editor.setFocus()

    def _update_buttons(self):
        idle = self._worker is None and not self._closing
        self.preview_button.setEnabled(idle and bool(self.query))
        self.run_button.setEnabled(idle and bool(self.query))
        self.open_button.setEnabled(idle)
        self.save_button.setEnabled(not self._closing and bool(self.query))
        self.cancel_preview_button.setVisible(not idle)
        self.cancel_preview_button.setEnabled(not self._cancelling and not self._closing)

    def _query_changed(self):
        self._revision += 1
        self.preview_model.set_dataframe(pd.DataFrame())
        self._clear_join_summary()
        self.preview_status.setText(tr('Sorgu değişti. Sonucu görmek için önizleyin.'))
        self._update_buttons()

    def _preview(self):
        if self._worker is not None or self._closing or not self.query:
            return
        query = self.query
        revision = self._revision
        self.preview_model.set_dataframe(pd.DataFrame())
        self._clear_join_summary()
        self.preview_status.setText(tr('Sorgu önizleniyor…'))
        self._cancelling = False
        self._worker = TaskWorker(
            lambda check, _progress: preview_workspace_query(self._tables, query, self.PREVIEW_ROWS + 1, check), self
        )
        self._worker.completed.connect(lambda result: self._show_preview(revision, result))
        self._worker.failed.connect(lambda error: self._show_preview_error(revision, error))
        self._worker.finished.connect(self._preview_finished)
        self._update_buttons()
        self._worker.start()

    def _show_preview(self, revision, result):
        if self._closing or revision != self._revision:
            return
        frame, sides, unsupported = result
        visible = frame.head(self.PREVIEW_ROWS).copy()
        visible.columns = normalize_column_names(visible.columns)
        self.preview_model.set_dataframe(visible)
        fit_column_headers(self.preview_table)
        self.preview_status.setText(
            tr('İlk {} satır gösteriliyor.', self.PREVIEW_ROWS)
            if len(frame) > self.PREVIEW_ROWS else tr('{} satır · {} sütun', len(frame), len(frame.columns))
        )
        self._show_join_summary(sides, unsupported)

    def _show_preview_error(self, revision, error):
        if not self._closing and revision == self._revision:
            self.preview_status.setText(error)

    def _cancel_preview(self):
        if self._worker is not None:
            self._revision += 1
            self._cancelling = True
            self._worker.requestInterruption()
            self.preview_status.setText(tr('Önizleme durduruluyor…'))
            self._update_buttons()

    def _preview_finished(self):
        self._worker.deleteLater()
        self._worker = None
        if self._closing:
            super().reject()
            return
        if self._cancelling:
            self.preview_status.setText(tr('Önizleme durduruldu.'))
        self._cancelling = False
        self._update_buttons()

    def _open_sql(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('SQL sorgusunu aç'), "", "SQL (*.sql)")
        if path:
            try:
                self.editor.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
                self._file_path = path
            except (OSError, UnicodeError) as exc:
                QMessageBox.warning(self, tr('SQL dosyası okunamadı'), str(exc))

    def _save_sql(self):
        if self._closing or not self.query:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr('SQL sorgusunu kaydet'), self._file_path or "sorgu.sql", "SQL (*.sql)"
        )
        if not path:
            return
        path = Path(path)
        if not path.suffix:
            path = path.with_suffix(".sql")
        sql = self.editor.toPlainText().rstrip() + "\n"
        try:
            write_atomic(str(path), lambda output: output.write_text(sql, encoding="utf-8"), lambda: None)
            self._file_path = str(path)
        except OSError as exc:
            QMessageBox.warning(self, tr('SQL dosyası kaydedilemedi'), str(exc))

    def accept(self):
        if self._worker is None and not self._closing and self.query:
            super().accept()

    def reject(self):
        if self._worker is not None:
            self._closing = True
            self._cancel_preview()
            return
        super().reject()
