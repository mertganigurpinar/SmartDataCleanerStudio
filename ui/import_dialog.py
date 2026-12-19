"""Source settings and a bounded table preview."""

from __future__ import annotations

import os

from PyQt6.QtCore import QSignalBlocker, Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QTableView, QVBoxLayout, QWidget,
)

from core.data_loader import DataLoader, EXCEL_EXTENSIONS, ImportOptions, LoadResult
from core.structured_source import SQL_EXTENSIONS
from core.worker import TaskWorker
from ui.table_model import PandasTableModel, fit_column_headers
from localization import tr


class ImportDialog(QDialog):
    PREVIEW_ROWS = 40

    def __init__(self, path: str, parent=None, sheet_name=None, options=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('Veri içe aktar'))
        self.resize(900, 540)
        self.setMinimumSize(690, 450)
        self.path = path
        self._worker = None
        self._current_request = None
        self._closing = False
        self._column_types = dict(options.column_types) if options else {}
        self.loaded_options = ImportOptions()
        self.loaded_sheet = None
        self._database = options.sqlite_database if options else None
        self._dump_dialect = None
        self._sql_editor = None
        self._mysql_picker = None
        self._mysql_tables: list[str] = []
        self._mysql_column_types: dict[str, dict[str, str]] = {}
        self._explicit_table_selection = False
        self._preview_ready = False
        self._preview_cancelled = False
        self.selected_mysql_tables: dict[str, ImportOptions] = {}
        extension = os.path.splitext(path)[1].lower()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        title = QLabel(tr('İçe aktarmayı önizle'))
        title.setObjectName("PageTitle")
        filename = QLabel(os.path.basename(path))
        filename.setTextFormat(Qt.TextFormat.PlainText)
        filename.setProperty("muted", True)
        layout.addWidget(title)
        layout.addWidget(filename)

        body = QHBoxLayout()
        body.setSpacing(16)
        settings = QFrame()
        settings.setObjectName("ImportSettings")
        settings_scroll = QScrollArea()
        settings_scroll.setFixedWidth(220)
        settings_scroll.setFrameShape(QFrame.Shape.NoFrame)
        settings_scroll.setWidgetResizable(True)
        settings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        settings_scroll.setWidget(settings)
        form = QVBoxLayout(settings)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(9)

        self.delimiter_combo = QComboBox()
        self.encoding_combo = QComboBox()
        self.sheet_combo = QComboBox()
        if extension == ".csv":
            self._add_option(form, tr('Ayraç'), self.delimiter_combo, [
                (tr('Otomatik'), None), (tr('Virgül'), ","), (tr('Noktalı virgül'), ";"),
                (tr('Sekme'), "\t"), (tr('Dikey çizgi'), "|"),
            ])
            self._add_option(form, tr('Karakter kodlaması'), self.encoding_combo, [
                (tr('Otomatik'), None), ("UTF-8", "utf-8-sig"), ("UTF-16", "utf-16"),
                ("UTF-32", "utf-32"), (tr('Windows Türkçe'), "cp1254"),
                ("ISO-8859-9", "iso-8859-9"), ("Windows-1252", "cp1252"),
            ])
            self.delimiter_combo.currentIndexChanged.connect(self._source_changed)
            self.encoding_combo.currentIndexChanged.connect(self._source_changed)
        elif extension in EXCEL_EXTENSIONS:
            self._add_option(form, tr('Excel sayfası'), self.sheet_combo, [(tr('İlk sayfa'), sheet_name)])
            self.sheet_combo.currentIndexChanged.connect(self._source_changed)
        elif extension in SQL_EXTENSIONS:
            self._table_label = self._add_option(
                form, tr('Tablo veya görünüm'), self.sheet_combo, [(tr('İlk tablo'), sheet_name)]
            )
            self.sheet_combo.currentIndexChanged.connect(self._source_changed)
            if extension == ".sql":
                self._database_label = QLabel()
                self._database_label.setTextFormat(Qt.TextFormat.PlainText)
                self._database_label.setWordWrap(True)
                self._show_database()
                form.addWidget(self._database_label)
                self._pick_db = QPushButton(tr('SQLite veritabanı seç…'))
                self._pick_db.clicked.connect(self._choose_database)
                form.addWidget(self._pick_db)
                self._clear_db = QPushButton(tr('Veri dökümü olarak aç'))
                self._clear_db.clicked.connect(self._clear_database)
                form.addWidget(self._clear_db)
                form.addWidget(self._build_mysql_picker())

        self.column_combo = QComboBox()
        self.column_combo.setMinimumContentsLength(8)
        self.column_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._add_option(form, tr('Sütun'), self.column_combo, [])
        self.type_combo = QComboBox()
        self._add_option(form, tr('Sütun türü'), self.type_combo, [
            (tr('Otomatik'), None), (tr('Metin'), "text"), (tr('Sayı'), "number"), (tr('Tarih'), "date"),
        ])
        self.column_combo.currentIndexChanged.connect(self._show_column_type)
        self.type_combo.currentIndexChanged.connect(self._save_column_type)
        tip = QLabel(tr('00123, NA ve N/A gibi kodları korumak için Metin seçin.'))
        tip.setProperty("muted", True)
        tip.setWordWrap(True)
        form.addWidget(tip)
        form.addStretch()
        body.addWidget(settings_scroll)

        preview = QVBoxLayout()
        if extension in SQL_EXTENSIONS:
            self._sql_editor = QPlainTextEdit()
            self._sql_editor.setMaximumHeight(94)
            self._sql_editor.setPlaceholderText(
                tr('İsteğe bağlı salt okunur sorgu, ör. SELECT * FROM "satislar" LIMIT 100')
            )
            if options and options.sql_query:
                self._sql_editor.setPlainText(options.sql_query)
            self._sql_editor.textChanged.connect(self._source_changed)
            preview.addWidget(QLabel(tr('SQL sorgusu')))
            preview.addWidget(self._sql_editor)
        self.preview_label = QLabel(tr('Önizleme hazırlanıyor…'))
        self.preview_label.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_label.setWordWrap(True)
        preview.addWidget(self.preview_label)
        self.model = PandasTableModel()
        self.preview_table = QTableView()
        self.preview_table.setModel(self.model)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setShowGrid(False)
        self.preview_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.preview_table.horizontalHeader().setDefaultSectionSize(124)
        self.preview_table.verticalHeader().setDefaultSectionSize(29)
        preview.addWidget(self.preview_table)
        body.addLayout(preview, 1)
        layout.addLayout(body, 1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel
        )
        self.open_btn = self.buttons.button(QDialogButtonBox.StandardButton.Open)
        self.open_btn.setText(tr('Veriyi aç'))
        self.open_btn.setProperty("variant", "primary")
        self.open_btn.setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('Vazgeç'))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self._timer = QTimer(self, singleShot=True, interval=180)
        self._timer.timeout.connect(self._refresh)
        self._show_column_type()
        self._timer.start(0)

    @staticmethod
    def _add_option(layout, label, combo, choices) -> QLabel:
        title = QLabel(label)
        title.setBuddy(combo)
        layout.addWidget(title)
        for name, value in choices:
            combo.addItem(name, value)
        layout.addWidget(combo)
        return title

    def _build_mysql_picker(self) -> QWidget:
        self._mysql_picker = QWidget()
        layout = QVBoxLayout(self._mysql_picker)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        heading = QLabel(tr('Açılacak tablolar'))
        layout.addWidget(heading)
        self.mysql_table_list = QListWidget()
        self.mysql_table_list.setAccessibleName(heading.text())
        self.mysql_table_list.setFixedHeight(106)
        self.mysql_table_list.itemChanged.connect(self._mysql_selection_changed)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        self.mysql_select_all_btn = QPushButton(tr('Tümünü seç'))
        self.mysql_select_all_btn.clicked.connect(self._toggle_mysql_selection)
        footer.addWidget(self.mysql_select_all_btn)
        self.mysql_selection_count = QLabel()
        self.mysql_selection_count.setProperty("muted", True)
        footer.addWidget(self.mysql_selection_count)
        layout.addLayout(footer)
        layout.addWidget(self.mysql_table_list)
        self._mysql_picker.hide()
        return self._mysql_picker

    def _is_mysql_table_selection(self) -> bool:
        return (
            self._dump_dialect == "mysql" and len(self._mysql_tables) > 1
            and self._database is None and not self._sql_editor.toPlainText().strip()
        )

    def _checked_mysql_tables(self) -> list[str]:
        return [
            self.mysql_table_list.item(index).text()
            for index in range(self.mysql_table_list.count())
            if self.mysql_table_list.item(index).checkState() == Qt.CheckState.Checked
        ]

    def _mysql_selection_changed(self) -> None:
        self._explicit_table_selection = True
        self._update_open_controls()

    def _toggle_mysql_selection(self) -> None:
        all_selected = len(self._checked_mysql_tables()) == len(self._mysql_tables)
        state = Qt.CheckState.Unchecked if all_selected else Qt.CheckState.Checked
        with QSignalBlocker(self.mysql_table_list):
            for index in range(self.mysql_table_list.count()):
                self.mysql_table_list.item(index).setCheckState(state)
        self._mysql_selection_changed()

    def _sync_mysql_picker(self) -> None:
        if self._mysql_picker is None:
            return
        enabled = self._is_mysql_table_selection()
        self._mysql_picker.setVisible(enabled)
        self._table_label.setText(tr('Önizlenecek tablo') if enabled else tr('Tablo veya görünüm'))
        if enabled and not self._explicit_table_selection:
            current = self.sheet_combo.currentData()
            with QSignalBlocker(self.mysql_table_list):
                for index in range(self.mysql_table_list.count()):
                    item = self.mysql_table_list.item(index)
                    item.setCheckState(Qt.CheckState.Checked if item.text() == current else Qt.CheckState.Unchecked)

    def _update_open_controls(self) -> None:
        if self._is_mysql_table_selection():
            count = len(self._checked_mysql_tables())
            all_selected = count == len(self._mysql_tables)
            self.mysql_select_all_btn.setText(tr('Seçimi temizle') if all_selected else tr('Tümünü seç'))
            self.mysql_selection_count.setText(tr('{} seçili', count))
            self.open_btn.setText(tr('{} tablo aç', count) if count > 1 else tr('Veriyi aç'))
            self.open_btn.setEnabled(self._preview_ready and count > 0)
        else:
            self.open_btn.setText(tr('Veriyi aç'))
            self.open_btn.setEnabled(self._preview_ready)

    def _request(self):
        query = None
        if self._sql_editor is not None:
            query = self._sql_editor.toPlainText().strip() or None
        opts = ImportOptions(
            self.encoding_combo.currentData(), self.delimiter_combo.currentData(),
            dict(self._column_types), sql_query=query, sqlite_database=self._database,
        )
        return self.sheet_combo.currentData(), opts

    def _source_changed(self) -> None:
        if self._is_mysql_table_selection():
            if self.sheet_combo.currentData() is None:
                with QSignalBlocker(self.sheet_combo):
                    self.sheet_combo.setCurrentIndex(0)
            self._column_types = dict(self._mysql_column_types.get(self.sheet_combo.currentData(), {}))
        else:
            self._column_types.clear()
        self._sync_mysql_picker()
        self._show_column_type()
        if self._sql_editor is not None and self._worker is not None:
            self._worker.requestInterruption()
        self._queue_refresh()

    def _show_database(self) -> None:
        if self._database:
            self._database_label.setText(tr('Sorgu veritabanı: {}', os.path.basename(self._database)))
            self._database_label.setToolTip(self._database)
        else:
            label = tr('MySQL veri dökümü') if self._dump_dialect == "mysql" else tr('SQL veri dökümü')
            self._database_label.setText(tr('Açma biçimi: {}', label))
            self._database_label.setToolTip("")

    def _choose_database(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr('Sorgu için SQLite veritabanı seç'), os.path.dirname(self.path),
            "SQLite (*.sqlite *.sqlite3 *.db)",
        )
        if path:
            self._change_database(path)

    def _clear_database(self) -> None:
        if self._database:
            self._change_database(None)

    def _change_database(self, path) -> None:
        self._database = path
        self._show_database()
        self.sheet_combo.setCurrentIndex(-1)
        self._source_changed()

    def _show_column_type(self) -> None:
        name = self.column_combo.currentData()
        self.type_combo.setEnabled(name is not None)
        self.type_combo.blockSignals(True)
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(self._column_types.get(name))))
        self.type_combo.blockSignals(False)

    def _save_column_type(self) -> None:
        name = self.column_combo.currentData()
        if name is None:
            return
        kind = self.type_combo.currentData()
        if kind:
            self._column_types[name] = kind
        else:
            self._column_types.pop(name, None)
        if self._is_mysql_table_selection():
            self._mysql_column_types[self.sheet_combo.currentData()] = dict(self._column_types)
        self._queue_refresh()

    def _queue_refresh(self) -> None:
        self._preview_ready = False
        self._update_open_controls()
        self.preview_label.setText(tr('Önizleme güncelleniyor…'))
        self._timer.start()

    def _refresh(self) -> None:
        if self._worker is not None or self._closing:
            return
        sheet, options = self._request()
        self.sheet_combo.setEnabled(not (options.sql_query or options.sqlite_database))
        self._current_request = (sheet, options)
        self._preview_cancelled = False
        self._worker = TaskWorker(
            lambda check, _progress: DataLoader.load_file(
                self.path, sheet, options=options, nrows=self.PREVIEW_ROWS, checkpoint=check
            ),
            self,
        )
        self._worker.completed.connect(self._show_preview)
        self._worker.failed.connect(self._show_error)
        self._worker.cancelled.connect(self._mark_preview_cancelled)
        self._worker.finished.connect(self._finished)
        self._worker.start()

    def _show_preview(self, result: LoadResult) -> None:
        if self._closing or self._current_request != self._request():
            return
        if hasattr(self, "_database_label"):
            self._dump_dialect = result.sql_dialect
            self._show_database()
            self._pick_db.setVisible(result.sql_dialect != "mysql")
            self._clear_db.setVisible(result.sql_dialect != "mysql")
        if result.sheet_names:
            self.sheet_combo.blockSignals(True)
            self.sheet_combo.clear()
            for name in result.sheet_names:
                self.sheet_combo.addItem(name, name)
            self.sheet_combo.setCurrentIndex(self.sheet_combo.findData(result.sheet_name))
            self.sheet_combo.blockSignals(False)
            self._current_request = self._request()
        if result.sql_dialect == "mysql" and self._mysql_tables != result.sheet_names:
            self._mysql_tables = list(result.sheet_names)
            self._explicit_table_selection = False
            with QSignalBlocker(self.mysql_table_list):
                self.mysql_table_list.clear()
                for name in self._mysql_tables:
                    item = QListWidgetItem(name)
                    item.setToolTip(name)
                    item.setCheckState(Qt.CheckState.Unchecked)
                    self.mysql_table_list.addItem(item)
        self._sync_mysql_picker()
        previous = self.column_combo.currentData()
        self.column_combo.blockSignals(True)
        self.column_combo.clear()
        for column in result.df.columns:
            self.column_combo.addItem(column, column)
        self.column_combo.setCurrentIndex(max(0, self.column_combo.findData(previous)))
        self.column_combo.blockSignals(False)
        self._show_column_type()
        self.model.set_dataframe(result.df)
        fit_column_headers(self.preview_table)
        self.loaded_sheet, self.loaded_options = self._request()
        if self._is_mysql_table_selection() and self.loaded_sheet is not None:
            self._mysql_column_types[self.loaded_sheet] = dict(self.loaded_options.column_types)
        used = result.metadata_summary()
        self.preview_label.setText(tr('{} örnek satır · {} sütun\n{}', len(result.df), len(result.df.columns), used))
        self._preview_ready = True
        self._update_open_controls()

    def accept(self) -> None:
        if not self.open_btn.isEnabled():
            return
        if self._is_mysql_table_selection():
            self.selected_mysql_tables = {
                name: ImportOptions(column_types=dict(self._mysql_column_types.get(name, {})))
                for name in self._checked_mysql_tables()
            }
        super().accept()

    def _show_error(self, message: str) -> None:
        if not self._closing and self._current_request == self._request():
            self.preview_label.setText(message)

    def _mark_preview_cancelled(self) -> None:
        self._preview_cancelled = True

    def _finished(self) -> None:
        self._worker.deleteLater()
        self._worker = None
        if self._closing:
            super().reject()
        elif self._preview_cancelled or self._current_request != self._request():
            self._timer.start(0)

    def reject(self) -> None:
        self._timer.stop()
        if self._worker is not None:
            self._closing = True
            self.open_btn.setEnabled(False)
            self._worker.requestInterruption()
            return
        super().reject()
