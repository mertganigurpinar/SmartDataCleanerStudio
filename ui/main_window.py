"""Minimalist, calm dark studio MainWindow for Smart Data Cleaner & Auto-EDA Studio."""

from __future__ import annotations

import os
from enum import IntEnum
from typing import Any, Callable, Optional

import pandas as pd
from PyQt6.QtCore import QSignalBlocker, Qt, QTimer
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QFont,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.analyzer import AnalysisReport, DataAnalyzer, format_analysis_number
from core.cleaner import DataCleaner, PipelineManager
from core.code_generator import generate_python_code
from core.data_loader import DataLoader, EXCEL_EXTENSIONS, ImportOptions, LoadResult, normalize_column_names
from core.jobs import matching_rows, write_atomic, write_csv, write_xlsx
from core.recipe_manager import (
    RecipeExecutionResult,
    RecipeValidationResult,
    load_recipe,
    save_recipe,
    validate_recipe,
)
from core.worker import AnalysisWorker, CleaningWorker, FileLoadWorker, RecipeWorker, TaskWorker
from core.structured_source import SQL_EXTENSIONS, query_tables
from core.workspace import WorkspaceTable, workspace_name
from styles import COLORS, make_icon, resource_path
from ui.charts import AnalysisNote, CorrelationHeatmapWidget, VariableChartWidget
from ui.cleaning_dialogs import CleaningImpactDialog, KnnFeaturesDialog
from ui.code_preview_dialog import CodePreviewDialog
from ui.import_dialog import ImportDialog
from ui.sql_query_dialog import SqlQueryDialog
from ui.table_model import PandasTableModel, ResponsiveTableView
from localization import LANGUAGES, active_language, retranslate, save_language, set_language, tr
from ui.text_bindings import TextBindings


class Page(IntEnum):
    DATA = 0
    ANALYSIS = 1
    SQL = 2


class KpiCell(QWidget):
    """Clean, borderless metric cell inside the unified KPI ribbon."""

    def __init__(self, title: str, icon: str, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("transparentSurface", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 10, 12)
        layout.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("KpiLabel")
        heading = QHBoxLayout()
        heading.setSpacing(6)
        glyph = QLabel()
        glyph.setPixmap(make_icon(icon, COLORS["accent_light"], 14).pixmap(14, 14))
        heading.addWidget(glyph)
        heading.addWidget(self.title_lbl, 1)
        layout.addLayout(heading)

        self.value_lbl = QLabel("—")
        self.value_lbl.setObjectName("KpiValue")
        layout.addWidget(self.value_lbl)

    def set_metrics(
        self,
        value: str,
        subtext: str = "",
        value_color: Optional[str] = None,
    ) -> None:
        self.value_lbl.setText(value)
        self.setToolTip(f"{self.title_lbl.text()} · {value}\n{subtext}".strip())
        color = value_color or "#EDEDED"
        self.value_lbl.setStyleSheet(f"font-size: 20px; font-weight: 600; color: {color};")


class SheetSelectionDialog(QDialog):
    """Dialog prompting the user to select a sheet when an Excel workbook has multiple sheets."""

    def __init__(self, file_name: str, sheet_names: list[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr('Excel Sayfası Seçin'))
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(22, 20, 22, 20)

        info = QLabel(
            tr('<b>{}</b> dosyasında {} sayfa bulundu.<br>Yüklemek istediğiniz çalışma sayfasını seçin:', file_name, len(sheet_names))
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.sheet_list = QListWidget()
        for name in sheet_names:
            self.sheet_list.addItem(name)
        if sheet_names:
            self.sheet_list.setCurrentRow(0)
        self.sheet_list.itemDoubleClicked.connect(self.accept)
        layout.addWidget(self.sheet_list)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr('Yükle'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('İptal'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def selected_sheet(self) -> Optional[str]:
        item = self.sheet_list.currentItem()
        return item.text() if item else None


class RecipeValidationDialog(QDialog):
    """Clean dark modal summarizing JSON recipe compatibility before execution."""

    def __init__(
        self,
        recipe_name: str,
        validation: RecipeValidationResult,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._validation = validation
        self.setWindowTitle(tr('JSON Şablon Doğrulama'))
        self.resize(620, 460)
        self.setMinimumSize(520, 380)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)

        title = QLabel(tr('Şablon: {}', recipe_name))
        title.setStyleSheet("font-size: 16px; font-weight: 600; color: #EDEDED;")
        layout.addWidget(title)

        summary_lbl = QLabel(
            tr("Toplam <b>{}</b> adım  ·  <span style='color:{};'>Uygulanabilir: {}</span>  ·  <span style='color:{};'>Kısmi: {}</span>  ·  <span style='color:{};'>Atlanacak: {}</span>", validation.total_steps, COLORS['success'], validation.applicable_steps, COLORS['warning'], validation.partial_steps, COLORS['danger'], validation.skipped_steps)
        )
        layout.addWidget(summary_lbl)

        if validation.all_warnings:
            warn_banner = QLabel(
                tr('Bazı adımlardaki sütunlar bu veri setinde eksik veya farklı veri tipinde. Uyumlu adımları uygulayıp uyumsuz sütunları atlayabilirsiniz.')
            )
            warn_banner.setObjectName("WarningBadge")
            warn_banner.setWordWrap(True)
            layout.addWidget(warn_banner)

        step_list = QListWidget()
        step_list.setWordWrap(True)
        for sv in validation.step_results:
            step = sv.step
            cols_str = ", ".join(step["columns"]) if step["columns"] else tr('Tüm uygun sütunlar')
            if sv.status == "valid":
                tag = tr('UYUMLU')
                color = COLORS["success"]
            elif sv.status == "partial":
                tag = tr('KISMİ (Eksik/uyumsuz sütun atlanacak)')
                color = COLORS["warning"]
            else:
                tag = tr('ATLANACAK')
                color = COLORS["danger"]

            lines = [f"#{sv.step_index}  [{tag}]  {step['action']}  ({cols_str})"]
            if step.get("summary"):
                lines.append(f"    {step['summary']}")
            for w in sv.warnings:
                lines.append(f"    ↳ {w}")

            item = QListWidgetItem("\n".join(lines))
            item.setForeground(QBrush(QColor(color)))
            step_list.addItem(item)
        layout.addWidget(step_list, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        cancel_btn = QPushButton(tr('İptal'))
        cancel_btn.setProperty("variant", "ghost")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        confirm_text = (
            tr('Uyumlu Adımları Uygula, Eksik Sütunları Atla')
            if (validation.partial_steps > 0 or validation.skipped_steps > 0)
            else tr('Tüm Adımları Uygula')
        )
        self.apply_btn = QPushButton(confirm_text)
        self.apply_btn.setProperty("variant", "primary")
        self.apply_btn.setIcon(make_icon("play", COLORS["bg_main"], 14))
        self.apply_btn.setEnabled(validation.has_runnable_steps)
        self.apply_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.apply_btn)

        layout.addLayout(btn_row)


class MainWindow(QMainWindow):
    """Primary desktop window for Smart Data Cleaner & Auto-EDA Studio."""

    def __init__(self, initial_file: Optional[str] = None) -> None:
        super().__init__()
        self.setWindowTitle("Smart Data Cleaner Studio")
        self.resize(1180, 760)
        self.setMinimumSize(900, 620)
        self.setAcceptDrops(True)

        self.pipeline = PipelineManager()
        self.current_load: Optional[LoadResult] = None
        self.current_report: Optional[AnalysisReport] = None
        self._workspace_tables: list[WorkspaceTable] = []
        self._workspace_index = -1
        self._workspace_example: tuple[WorkspaceTable, WorkspaceTable] | None = None
        self._active_workers: list[Any] = []
        self._is_busy = False
        self._operation_worker = None
        self._search_worker = None
        self._search_request = None
        self._search_delivered = False
        self._close_pending = False
        self._knn_features: Optional[list[str]] = None
        self._load_notes: list[str] = []
        self._status_message = tr('Hazır')
        self._text = TextBindings()

        self.table_model = PandasTableModel(missing_background=COLORS["border"])

        # Debounce table filtering so every keystroke does not rescan the whole DataFrame
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(250)
        self._filter_timer.timeout.connect(self._apply_preview_filter)

        self._build_ui()
        self._setup_shortcuts()
        self._select_page(Page.DATA)
        self._select_analysis_page(0)
        self._select_clean_segment(0)
        self._show_data_panel(None)
        self._update_controls_state()

        if initial_file:
            QTimer.singleShot(0, lambda: self.open_file_path(initial_file))

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._on_open_file_dialog)
        QShortcut(QKeySequence("Ctrl+W"), self, activated=self._on_close_file)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self._on_undo_step)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_preview_search)
        QShortcut(QKeySequence("Ctrl+Shift+T"), self, activated=lambda: self._toggle_data_panel(0))

    def _focus_preview_search(self) -> None:
        if self.pipeline.has_data:
            self._select_page(Page.DATA)
            self.preview_search.setFocus()

    @staticmethod
    def _h_divider() -> QFrame:
        line = QFrame()
        line.setObjectName("HDivider")
        return line

    @staticmethod
    def _v_divider() -> QFrame:
        line = QFrame()
        line.setObjectName("VDivider")
        return line

    # ==================== Top-Level UI Construction ====================

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.main_stack = QStackedWidget()
        root.addWidget(self._build_app_bar())
        self.main_stack.addWidget(self._build_data_page())
        self.main_stack.addWidget(self._build_analysis_page())
        self.main_stack.addWidget(self._build_sql_page())
        root.addWidget(self.main_stack, stretch=1)

        status_bar = QFrame()
        status_bar.setObjectName("StudioStatus")
        status_bar.setFixedHeight(28)
        status = QHBoxLayout(status_bar)
        status.setContentsMargins(12, 0, 12, 0)
        status.setSpacing(8)
        self.status_label = QLabel(self._status_message)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        status.addWidget(self.status_label, 1)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedWidth(112)
        self.progress_bar.setVisible(False)
        status.addWidget(self.progress_bar)
        self.stop_btn = QPushButton()
        self._text.bind(self.stop_btn.setText, 'İptal')
        self.stop_btn.setFixedHeight(24)
        self.stop_btn.setProperty("variant", "ghost")
        self.stop_btn.setVisible(False)
        self.stop_btn.clicked.connect(self._cancel_operation)
        status.addWidget(self.stop_btn)
        self.preview_info_lbl = QLabel()
        self.preview_info_lbl.setProperty("muted", True)
        status.addWidget(self.preview_info_lbl)
        root.addWidget(status_bar)

    def _build_app_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("AppBar")
        bar.setFixedHeight(46)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)

        branding = QHBoxLayout()
        branding.setSpacing(8)
        logo = QLabel()
        logo.setFixedSize(24, 24)
        image = QPixmap(resource_path(os.path.join("assets", "app_icon.ico")))
        if image.isNull():
            image = make_icon("sparkle", COLORS["accent_light"], 24).pixmap(24, 24)
        logo.setPixmap(image.scaled(
            24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        ))
        branding.addWidget(logo)
        self.dataset_title = QLabel("Data Cleaner Studio")
        self.dataset_title.setObjectName("AppBrand")
        self.dataset_title.setTextFormat(Qt.TextFormat.PlainText)
        self.dataset_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        branding.addWidget(self.dataset_title, 1)
        self.dataset_picker = QComboBox()
        self.dataset_picker.setObjectName("AppDatasetPicker")
        self._text.bind(self.dataset_picker.setAccessibleName, 'Aktif tablo')
        self.dataset_picker.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.dataset_picker.setMinimumContentsLength(12)
        self.dataset_picker.currentIndexChanged.connect(self._activate_workspace_table)
        branding.addWidget(self.dataset_picker, 1)
        layout.addLayout(branding, 1)

        track = QFrame()
        track.setObjectName("SegmentTrack")
        sections = QHBoxLayout(track)
        sections.setContentsMargins(3, 3, 3, 3)
        sections.setSpacing(3)
        self.page_buttons = []
        for page, label, icon in (
            (Page.DATA, 'Veri', "table"),
            (Page.ANALYSIS, 'Analiz', "stats"),
            (Page.SQL, 'Tablolar ve SQL', "code"),
        ):
            button = QPushButton()
            self._text.bind(button.setText, label)
            button.setObjectName("SegmentBtn")
            button.setCheckable(True)
            button.setIcon(make_icon(icon, COLORS["text_secondary"], 15))
            button.clicked.connect(lambda _checked=False, target=page: self._select_page(target))
            sections.addWidget(button)
            self.page_buttons.append(button)
        layout.addWidget(track)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        self.language_picker = QComboBox()
        self._text.bind(self.language_picker.setAccessibleName, "Arayüz dili")
        self._text.bind(self.language_picker.setToolTip, "Arayüz dili")
        self.language_picker.setFixedWidth(88)
        for code, label in LANGUAGES:
            self.language_picker.addItem(label, code)
        self.language_picker.setCurrentIndex(self.language_picker.findData(active_language()))
        self.language_picker.activated.connect(self._save_language_choice)
        actions.addWidget(self.language_picker)
        self.export_btn = QPushButton()
        self._text.bind(self.export_btn.setText, 'Dışa aktar')
        self.export_btn.setObjectName("ExportBtn")
        self.export_btn.setProperty("variant", "primary")
        self.export_btn.setIcon(make_icon("export", COLORS["bg_main"], 15))
        export_menu = QMenu(self.export_btn)
        self._text.add_action(export_menu, 'CSV dosyası', self._on_export_csv)
        self._text.add_action(export_menu, 'Excel dosyası', self._on_export_xlsx)
        export_menu.addSeparator()
        self.report_btn = self._text.add_action(export_menu, 'HTML analiz raporu', self._on_export_html_report)
        self.export_btn.setMenu(export_menu)
        self.header_open_btn = QPushButton()
        self.header_open_btn.setIcon(make_icon("upload", COLORS["text_secondary"], 15))
        self._text.bind(self.header_open_btn.setToolTip, 'Dosya seç (Ctrl+O)')
        self.header_open_btn.clicked.connect(self._on_open_file_dialog)
        actions.addWidget(self.header_open_btn)
        actions.addWidget(self.export_btn)
        layout.addLayout(actions, 1)
        return bar

    def _save_language_choice(self) -> None:
        language = self.language_picker.currentData()
        if language == active_language():
            return
        if not save_language(language):
            self.language_picker.setCurrentIndex(self.language_picker.findData(active_language()))
            QMessageBox.warning(self, tr("Arayüz dili"), tr("Dil tercihi kaydedilemedi."))
            return
        set_language(language)
        self._refresh_language()

    def _refresh_language(self) -> None:
        self._text.refresh()
        self.table_note.refresh_heading()
        self.column_note.refresh_heading()
        self.var_chart_widget.refresh_language()
        self.corr_widget.refresh_language()
        self._update_controls_state()
        self._update_knn_button()
        self._update_workspace_preview_label()
        if self.pipeline.has_data:
            if self.search_stop_btn.isHidden():
                self._update_preview_info_label()
            else:
                self.preview_info_lbl.setText(tr('Aranıyor…'))
        self._set_status(self._status_message)
        self._update_source_tooltip()

        report = self.current_report
        if report is not None:
            self._populate_summary_cards(report)
            self._refresh_analysis_language(report)
            self._update_missing_hint()
        self._refresh_history_language()

    def _build_table_toolbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TableToolbar")
        bar.setFixedHeight(40)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)

        self.preview_search = QLineEdit()
        self._text.bind(self.preview_search.setPlaceholderText, 'Tabloda ara...')
        self.preview_search.setClearButtonEnabled(True)
        self.preview_search.setMinimumWidth(128)
        self.preview_search.setMaximumWidth(300)
        self._text.bind(self.preview_search.setAccessibleName, 'Veri tablosunda ara')
        self.preview_search.textChanged.connect(self._on_preview_filter_changed)
        layout.addWidget(self.preview_search, 1)
        legend = QLabel()
        self._text.bind(legend.setText, '● Eksik')
        legend.setProperty("muted", True)
        self._text.bind(legend.setToolTip, 'Vurgulu hücrelerde eksik değer var.')
        layout.addWidget(legend)
        self.search_stop_btn = QPushButton()
        self._text.bind(self.search_stop_btn.setText, 'Aramayı iptal et')
        self.search_stop_btn.setProperty("variant", "ghost")
        self.search_stop_btn.hide()
        self.search_stop_btn.clicked.connect(self.preview_search.clear)
        layout.addWidget(self.search_stop_btn)
        layout.addStretch(1)

        self.clean_page_btn = QPushButton()
        self._text.bind(self.clean_page_btn.setText, 'Temizle')
        self.clean_page_btn.setIcon(make_icon("sliders", COLORS["accent_light"], 15))
        self.clean_page_btn.setObjectName("PageNavBtn")
        self.clean_page_btn.setCheckable(True)
        self._text.bind(self.clean_page_btn.setToolTip, 'Temizleme seçenekleri (Ctrl+Shift+T)')
        self.clean_page_btn.clicked.connect(lambda: self._toggle_data_panel(0))

        self.undo_btn = QPushButton()
        self._text.bind(self.undo_btn.setText, 'Geri al')
        self.undo_btn.setProperty("variant", "ghost")
        self.undo_btn.setIcon(make_icon("undo", COLORS["text_secondary"], 14))
        self._text.bind(self.undo_btn.setToolTip, 'Son işlemi geri al (Ctrl+Z)')
        self.undo_btn.clicked.connect(self._on_undo_step)
        layout.addWidget(self.undo_btn)

        self.history_page_btn = QPushButton()
        self._text.bind(self.history_page_btn.setText, 'Geçmiş')
        self.history_page_btn.setObjectName("PageNavBtn")
        self.history_page_btn.setCheckable(True)
        self.history_page_btn.clicked.connect(lambda: self._toggle_data_panel(1))
        layout.addWidget(self.history_page_btn)

        self.dataset_menu_btn = QPushButton()
        self._text.bind(self.dataset_menu_btn.setText, 'Diğer')
        self.dataset_menu_btn.setObjectName("DatasetMenuBtn")
        menu = QMenu(self.dataset_menu_btn)
        self.switch_sheet_action = self._text.add_action(menu, 'Excel sayfasını değiştir', self._on_switch_excel_sheet)
        self.close_file_btn = self._text.add_action(menu, 'Tabloyu kapat', self._on_close_file)
        self.dataset_menu_btn.setMenu(menu)
        layout.addWidget(self.dataset_menu_btn)

        layout.addWidget(self.clean_page_btn)
        return bar

    def _build_welcome_screen(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 30)
        layout.addStretch(1)

        self.drop_zone = QFrame()
        self.drop_zone.setObjectName("DropZone")
        self.drop_zone.setMinimumWidth(520)
        drop = QVBoxLayout(self.drop_zone)
        drop.setContentsMargins(44, 36, 44, 34)
        drop.setSpacing(12)

        icon = QLabel()
        icon.setObjectName("UploadGlyph")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(54, 54)
        icon.setPixmap(make_icon("upload", COLORS["accent_light"], 26).pixmap(26, 26))
        drop.addWidget(icon, alignment=Qt.AlignmentFlag.AlignHCenter)
        title = QLabel()
        self._text.bind(title.setText, 'Veri dosyanızı açın')
        title.setObjectName("PageTitle")
        drop.addWidget(title, alignment=Qt.AlignmentFlag.AlignHCenter)
        hint = QLabel()
        self._text.bind(hint.setText, 'Dosyanızı buraya sürükleyin veya bilgisayarınızdan seçin.\nCSV, Excel, JSON, Parquet, SQLite ve SQL desteklenir.')
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setProperty("muted", True)
        drop.addWidget(hint)
        drop.addSpacing(8)

        self.welcome_open_btn = QPushButton()
        self._text.bind(self.welcome_open_btn.setText, 'Dosya seç')
        self.welcome_open_btn.setProperty("variant", "primary")
        self.welcome_open_btn.setMinimumSize(152, 38)
        self.welcome_open_btn.clicked.connect(self._on_open_file_dialog)
        drop.addWidget(self.welcome_open_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.btn_open_sample = QPushButton()
        self._text.bind(self.btn_open_sample.setText, 'Örnek veriyi aç')
        self.btn_open_sample.setProperty("variant", "ghost")
        self.btn_open_sample.clicked.connect(self._on_open_sample_dataset)
        self.btn_open_sample.setVisible(self._find_sample_csv() is not None)
        drop.addWidget(self.btn_open_sample, alignment=Qt.AlignmentFlag.AlignHCenter)

        layout.addWidget(self.drop_zone, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(2)
        return page

    def _build_data_page(self) -> QWidget:
        self.data_stack = QStackedWidget()
        self.data_stack.addWidget(self._build_welcome_screen())

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.table_toolbar = self._build_table_toolbar()
        layout.addWidget(self.table_toolbar)
        self.data_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.data_splitter.setObjectName("DataSplitter")
        self.data_splitter.setHandleWidth(7)
        self.data_splitter.setChildrenCollapsible(False)

        self.data_table = ResponsiveTableView()
        self.data_table.setObjectName("DataTable")
        self._configure_table(self.data_table, self.table_model)
        self.data_table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.data_table.horizontalHeader().setSortIndicatorClearable(True)
        self.data_table.setSortingEnabled(True)
        self.data_splitter.addWidget(self.data_table)
        self.data_panel = QStackedWidget()
        self.data_panel.setObjectName("DataPanel")
        self.data_panel.setMinimumWidth(270)
        self.data_panel.setMaximumWidth(450)
        self.data_panel.addWidget(self._build_cleaning_tools())
        self.data_panel.addWidget(self._build_history_panel())
        self.data_splitter.addWidget(self.data_panel)
        self.data_splitter.setStretchFactor(0, 1)
        self.data_splitter.setStretchFactor(1, 0)
        self._data_panel_width = 300
        self.data_splitter.splitterMoved.connect(self._remember_data_panel_width)
        layout.addWidget(self.data_splitter, 1)
        self.data_stack.addWidget(page)
        return self.data_stack

    def _build_analysis_page(self) -> QWidget:
        self.analysis_stack = QStackedWidget()
        self.analysis_stack.addWidget(self._empty_state(
            'Önce bir tablo açın',
            'Bir dosya açtığınızda sütun profili, dağılımlar ve korelasyonlar burada görünür.',
        ))

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 14, 24, 18)
        layout.setSpacing(14)

        self.analysis_metrics = QFrame()
        self.analysis_metrics.setObjectName("KpiRibbon")
        metrics = QHBoxLayout(self.analysis_metrics)
        metrics.setContentsMargins(8, 0, 8, 0)
        self.card_rows = KpiCell("", "rows")
        self._text.bind(self.card_rows.title_lbl.setText, 'Satır')
        self.card_cols = KpiCell("", "cols")
        self._text.bind(self.card_cols.title_lbl.setText, 'Sütun')
        self.card_dups = KpiCell("", "dups")
        self._text.bind(self.card_dups.title_lbl.setText, 'Tekrar')
        self.card_missing = KpiCell("", "missing")
        self._text.bind(self.card_missing.title_lbl.setText, 'Eksik oranı')
        self.card_memory = KpiCell("", "memory")
        self._text.bind(self.card_memory.title_lbl.setText, 'Bellek')
        cards = (self.card_rows, self.card_cols, self.card_dups, self.card_missing, self.card_memory)
        for index, card in enumerate(cards):
            if index:
                metrics.addWidget(self._v_divider())
            metrics.addWidget(card, 1)
        layout.addWidget(self.analysis_metrics)

        tabs = QHBoxLayout()
        self.analysis_buttons = []
        for index, title in enumerate(('Sütun profili', 'Dağılımlar', 'Korelasyon')):
            button = QPushButton()
            self._text.bind(button.setText, title)
            button.setObjectName("SegmentBtn")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, target=index: self._select_analysis_page(target))
            tabs.addWidget(button)
            self.analysis_buttons.append(button)
        tabs.addStretch(1)
        self.restart_analysis_btn = QPushButton()
        self._text.bind(self.restart_analysis_btn.setText, 'Analizi yenile')
        self.restart_analysis_btn.setIcon(make_icon("reset", COLORS["text_secondary"], 14))
        self.restart_analysis_btn.clicked.connect(lambda: self._refresh_data_view_and_analyze())
        tabs.addWidget(self.restart_analysis_btn)
        layout.addLayout(tabs)

        self.analysis_views = QStackedWidget()
        self.analysis_views.addWidget(self._build_eda_page())
        self.analysis_views.addWidget(self._build_var_charts_page())
        self.analysis_views.addWidget(self._build_corr_page())
        layout.addWidget(self._surface(self.analysis_views), 1)
        self.analysis_stack.addWidget(page)
        return self.analysis_stack

    def _build_sql_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)

        toolbar = QHBoxLayout()
        heading = QLabel()
        self._text.bind(heading.setText, 'Açık tablolar')
        heading.setObjectName("PageTitle")
        toolbar.addWidget(heading)
        toolbar.addStretch(1)

        self.btn_open_workspace_sample = QPushButton()
        self._text.bind(self.btn_open_workspace_sample.setText, 'Çok tablolu örneği aç')
        self.btn_open_workspace_sample.clicked.connect(self._on_open_workspace_sample)
        toolbar.addWidget(self.btn_open_workspace_sample)
        self.sql_table_btn = QPushButton()
        self._text.bind(self.sql_table_btn.setText, 'Bu tabloda SQL')
        self.sql_table_btn.clicked.connect(self._on_query_table)
        toolbar.addWidget(self.sql_table_btn)
        self.workspace_sql_btn = QPushButton()
        self._text.bind(self.workspace_sql_btn.setText, 'Tablolar arası SQL')
        self.workspace_sql_btn.setProperty("variant", "primary")
        self.workspace_sql_btn.clicked.connect(self._on_query_workspace)
        toolbar.addWidget(self.workspace_sql_btn)
        layout.addLayout(toolbar)

        self.workspace_help = QLabel()
        self.workspace_help.setProperty("muted", True)
        self.workspace_help.setWordWrap(True)
        layout.addWidget(self.workspace_help)

        self.sql_preview_stack = QStackedWidget()
        self.sql_preview_stack.addWidget(self._empty_state(
            'Bir SQL örneği deneyin',
            'Müşteri ve sipariş tablolarını açıp hazır sorguyla müşteriye göre sipariş toplamlarını görün.',
        ))
        content = QWidget()
        content.setProperty("transparentSurface", True)
        body = QVBoxLayout(content)
        body.setContentsMargins(14, 12, 14, 14)
        body.setSpacing(10)

        self.workspace_tabs = QTabBar()
        self.workspace_tabs.setObjectName("WorkspaceTabs")
        self.workspace_tabs.setDrawBase(False)
        self.workspace_tabs.setTabsClosable(True)
        self.workspace_tabs.setExpanding(False)
        self.workspace_tabs.setUsesScrollButtons(True)
        self.workspace_tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self._text.bind(self.workspace_tabs.setAccessibleName, 'SQL sorgularında kullanılabilen tablolar')
        self.workspace_tabs.currentChanged.connect(self._activate_workspace_table)
        self.workspace_tabs.tabCloseRequested.connect(self._close_workspace_table)
        body.addWidget(self.workspace_tabs)

        preview_bar = QHBoxLayout()
        self.workspace_preview_label = QLabel()
        self.workspace_preview_label.setProperty("muted", True)
        preview_bar.addWidget(self.workspace_preview_label)
        preview_bar.addStretch(1)
        self.edit_workspace_table_btn = QPushButton()
        self._text.bind(self.edit_workspace_table_btn.setText, 'Veri sayfasında aç')
        self.edit_workspace_table_btn.setProperty("variant", "ghost")
        self.edit_workspace_table_btn.clicked.connect(lambda: self._select_page(Page.DATA))
        preview_bar.addWidget(self.edit_workspace_table_btn)
        body.addLayout(preview_bar)

        self.workspace_preview_model = PandasTableModel(parent=self)
        self.workspace_preview_table = ResponsiveTableView()
        self._configure_table(self.workspace_preview_table, self.workspace_preview_model)
        body.addWidget(self.workspace_preview_table, 1)
        self.sql_preview_stack.addWidget(self._surface(content))
        layout.addWidget(self.sql_preview_stack, 1)
        return page

    @staticmethod
    def _surface(content: QWidget) -> QFrame:
        frame = QFrame()
        frame.setObjectName("WorkspaceCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.addWidget(content)
        return frame

    def _empty_state(self, title: str, description: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(8)
        layout.addStretch(2)
        heading = QLabel()
        self._text.bind(heading.setText, title)
        heading.setObjectName("PageTitle")
        layout.addWidget(heading, alignment=Qt.AlignmentFlag.AlignHCenter)
        hint = QLabel()
        self._text.bind(hint.setText, description)
        hint.setProperty("muted", True)
        hint.setWordWrap(True)
        hint.setMaximumWidth(420)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(3)
        return page

    @staticmethod
    def _configure_table(table: QTableView, model: PandasTableModel) -> None:
        table.setModel(model)
        table.setShowGrid(False)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setWordWrap(False)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.verticalHeader().setDefaultSectionSize(31)
        table.verticalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.horizontalHeader().setMinimumSectionSize(80)
        table.horizontalHeader().setDefaultSectionSize(118)

    def _build_eda_page(self) -> QWidget:
        page = QWidget()
        page.setProperty("transparentSurface", True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.table_note = AnalysisNote('Tablo yorumu')
        layout.addWidget(self.table_note)

        headers = [
            'Değişken',
            'Veri Tipi',
            'Eksik',
            'Eksik %',
            'Benzersiz',
            'Ortalama',
            'Std. Sapma',
            'Medyan',
            "IQR",
            "Min",
            'Maks',
            'Çarpıklık',
            'Basıklık',
            'Normallik (p)',
            'Aykırı (IQR)',
            'Aykırı (Z>3)',
            'Öneri / Durum',
        ]
        self.eda_table = QTableWidget(0, len(headers))
        self.eda_table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        for index, heading in enumerate(headers):
            item = QTableWidgetItem()
            self.eda_table.setHorizontalHeaderItem(index, item)
            self._text.bind(item.setText, heading)
        self.eda_table.setShowGrid(False)
        self.eda_table.setAlternatingRowColors(True)
        self.eda_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.eda_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._text.bind(self.eda_table.setAccessibleDescription, 'Grafiğini açmak için sütun satırına çift tıklayın.')
        self.eda_table.verticalHeader().setVisible(False)
        self.eda_table.verticalHeader().setDefaultSectionSize(33)
        self.eda_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.eda_table.cellDoubleClicked.connect(self._on_eda_row_double_clicked)
        self.eda_table.currentCellChanged.connect(self._update_column_note)
        layout.addWidget(self.eda_table, stretch=1)
        self.column_note = AnalysisNote('Sütun yorumu')
        layout.addWidget(self.column_note)
        return page

    def _build_var_charts_page(self) -> QWidget:
        page = QWidget()
        page.setProperty("transparentSurface", True)
        layout = QHBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        left_box = QWidget()
        left_box.setProperty("transparentSurface", True)
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(4, 2, 6, 4)
        left_lay.setSpacing(8)

        var_lbl = QLabel()
        self._text.bind(var_lbl.setText, 'Değişkenler')
        var_lbl.setObjectName("SectionHeader")
        left_lay.addWidget(var_lbl)

        self.chart_var_search = QLineEdit()
        self._text.bind(self.chart_var_search.setPlaceholderText, 'Değişken ara...')
        self.chart_var_search.setClearButtonEnabled(True)
        self.chart_var_search.textChanged.connect(self._on_chart_var_filter)
        left_lay.addWidget(self.chart_var_search)

        self.chart_var_list = QListWidget()
        self.chart_var_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.chart_var_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chart_var_list.currentItemChanged.connect(self._on_chart_variable_selected)
        left_lay.addWidget(self.chart_var_list, stretch=1)

        left_box.setMinimumWidth(190)
        left_box.setMaximumWidth(265)
        splitter.addWidget(left_box)

        self.var_chart_widget = VariableChartWidget()
        splitter.addWidget(self.var_chart_widget)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([205, 765])

        layout.addWidget(splitter)
        return page

    def _build_corr_page(self) -> QWidget:
        page = QWidget()
        page.setProperty("transparentSurface", True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 4, 4, 4)
        self.corr_widget = CorrelationHeatmapWidget()
        layout.addWidget(self.corr_widget)
        return page

    def _build_cleaning_tools(self) -> QWidget:
        page = QWidget()
        page.setProperty("transparentSurface", True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)
        title = QLabel()
        self._text.bind(title.setText, 'Temizleme seçenekleri')
        title.setObjectName("SectionHeader")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(self._panel_close_button())
        layout.addLayout(header)

        track = QFrame()
        track.setObjectName("SegmentTrack")
        tabs = QHBoxLayout(track)
        tabs.setContentsMargins(3, 3, 3, 3)
        tabs.setSpacing(3)
        self.clean_seg_buttons = []
        for index, label in enumerate(('Genel', 'Eksik değerler', 'Aykırı değerler')):
            button = QPushButton()
            self._text.bind(button.setText, label)
            button.setObjectName("SegmentBtn")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, target=index: self._select_clean_segment(target))
            tabs.addWidget(button, 1)
            self.clean_seg_buttons.append(button)
        layout.addWidget(track)

        self.clean_stack = QStackedWidget()
        self.clean_stack.addWidget(self._build_hygiene_panel())
        self.clean_stack.addWidget(self._build_missing_panel())
        self.clean_stack.addWidget(self._build_outlier_panel())
        layout.addWidget(self.clean_stack, 1)
        return page

    def _build_history_panel(self) -> QWidget:
        page = QWidget()
        page.setProperty("transparentSurface", True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.pipeline_header_lbl = QLabel()
        self.pipeline_header_lbl.setObjectName("SectionHeader")
        header.addWidget(self.pipeline_header_lbl, 1)
        self.reset_btn = QPushButton()
        self._text.bind(self.reset_btn.setText, 'Ham veriye dön')
        self.reset_btn.setProperty("variant", "ghost")
        self.reset_btn.clicked.connect(self._on_reset_pipeline)
        header.addWidget(self.reset_btn)
        header.addWidget(self._panel_close_button())
        layout.addLayout(header)

        self.pipeline_list = QListWidget()
        self.pipeline_list.setWordWrap(True)
        self._text.bind(self.pipeline_list.setAccessibleName, 'Uygulanan temizleme işlemleri')
        layout.addWidget(self.pipeline_list, 1)

        recipes = QHBoxLayout()
        self.btn_save_recipe = QPushButton()
        self._text.bind(self.btn_save_recipe.setText, 'Şablon kaydet')
        self._text.bind(self.btn_save_recipe.setToolTip, 'Temizleme adımlarını JSON şablonu olarak kaydet')
        self.btn_save_recipe.clicked.connect(self._on_save_recipe)
        recipes.addWidget(self.btn_save_recipe, 1)
        self.btn_apply_recipe = QPushButton()
        self._text.bind(self.btn_apply_recipe.setText, 'Şablon uygula')
        self._text.bind(self.btn_apply_recipe.setToolTip, 'Kayıtlı bir JSON şablonunu açık tabloya uygula')
        self.btn_apply_recipe.clicked.connect(self._on_apply_recipe_dialog)
        recipes.addWidget(self.btn_apply_recipe, 1)
        layout.addLayout(recipes)

        self.btn_gen_code = QPushButton()
        self._text.bind(self.btn_gen_code.setText, 'Python betiği oluştur')
        self.btn_gen_code.clicked.connect(self._on_generate_python_code)
        layout.addWidget(self.btn_gen_code)
        return page

    def _section_label(self, title: str, subtitle: str = "") -> QWidget:
        box = QWidget()
        box.setProperty("transparentSurface", True)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(2)
        t = QLabel()
        self._text.bind(t.setText, title)
        t.setStyleSheet("font-size: 12.5px; font-weight: 600; color: #EDEDED;")
        lay.addWidget(t)
        if subtitle:
            s = QLabel()
            self._text.bind(s.setText, subtitle)
            s.setWordWrap(True)
            s.setStyleSheet("font-size: 11px; color: #8E8E93;")
            lay.addWidget(s)
        return box

    def _build_hygiene_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 4, 6, 8)
        layout.setSpacing(12)

        layout.addWidget(
            self._section_label(
                'Tekrar Eden Satırlar',
                'Birebir aynı satır kopyalarını kaldırır.',
            )
        )
        self.btn_drop_dups = QPushButton()
        self._text.bind(self.btn_drop_dups.setText, 'Tekrarları kaldır')
        self.btn_drop_dups.clicked.connect(self._on_drop_duplicates)
        layout.addWidget(self.btn_drop_dups)

        layout.addWidget(self._h_divider())

        layout.addWidget(
            self._section_label(
                'Metin Boşluk Temizliği',
                'Metin sütunlarındaki baş/son boşlukları siler.',
            )
        )
        self.btn_trim_ws = QPushButton()
        self._text.bind(self.btn_trim_ws.setText, 'Boşlukları temizle')
        self.btn_trim_ws.clicked.connect(self._on_trim_whitespace)
        layout.addWidget(self.btn_trim_ws)

        layout.addWidget(self._h_divider())

        layout.addWidget(self._section_label('Boş ve Sabit Sütunlar'))
        self.chk_drop_empty = QCheckBox()
        self._text.bind(self.chk_drop_empty.setText, 'Tamamen boş sütunları kaldır')
        self.chk_drop_empty.setChecked(True)
        layout.addWidget(self.chk_drop_empty)

        self.chk_drop_constant = QCheckBox()
        self._text.bind(self.chk_drop_constant.setText, 'Eksiksiz sabit sütunları kaldır')
        self._text.bind(self.chk_drop_constant.setToolTip, 'Tüm satırları dolu ve aynı değeri taşıyan sütunları kaldırır.')
        self.chk_drop_constant.setChecked(True)
        layout.addWidget(self.chk_drop_constant)

        self.btn_drop_cols = QPushButton()
        self._text.bind(self.btn_drop_cols.setText, 'Seçilen kuralları uygula')
        self.btn_drop_cols.clicked.connect(self._on_drop_empty_constant_cols)
        layout.addWidget(self.btn_drop_cols)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    def _build_missing_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 4, 6, 8)
        layout.setSpacing(10)

        layout.addWidget(self._section_label('Hedef Sütunlar'))
        self.chk_missing_all_cols = QCheckBox()
        self._text.bind(self.chk_missing_all_cols.setText, 'Tüm uygun sütunlara uygula')
        self.chk_missing_all_cols.setChecked(True)
        self.chk_missing_all_cols.toggled.connect(self._on_missing_scope_toggled)
        layout.addWidget(self.chk_missing_all_cols)

        self.missing_col_list = QListWidget()
        self.missing_col_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.missing_col_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.missing_col_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.missing_col_list.setMaximumHeight(112)
        self.missing_col_list.setEnabled(False)
        self.missing_col_list.itemSelectionChanged.connect(self._update_missing_hint)
        layout.addWidget(self.missing_col_list)

        layout.addWidget(self._h_divider())
        layout.addWidget(self._section_label('Doldurma Yöntemi'))

        self.missing_method_combo = QComboBox()
        self._text.add_choice(self.missing_method_combo, 'Eksik satırları kaldır', "dropna")
        self._text.add_choice(self.missing_method_combo, 'Ortalama', "mean")
        self._text.add_choice(self.missing_method_combo, 'Medyan', "median")
        self._text.add_choice(self.missing_method_combo, 'En sık değer', "mode")
        self._text.add_choice(self.missing_method_combo, 'Sabit değer', "constant")
        self._text.add_choice(self.missing_method_combo, 'Benzer satırlardan doldur (KNN)', "knn")
        self.missing_method_combo.setCurrentIndex(2)
        self.missing_method_combo.currentIndexChanged.connect(self._on_missing_method_changed)
        layout.addWidget(self.missing_method_combo)

        self.constant_container = QWidget()
        const_lay = QHBoxLayout(self.constant_container)
        const_lay.setContentsMargins(0, 2, 0, 0)
        value_label = QLabel()
        self._text.bind(value_label.setText, 'Değer:')
        const_lay.addWidget(value_label)
        self.constant_input = QLineEdit()
        self._text.bind(self.constant_input.setPlaceholderText, 'Örn: 0 veya Bilinmiyor')
        const_lay.addWidget(self.constant_input, stretch=1)
        self.constant_container.setVisible(False)
        layout.addWidget(self.constant_container)

        self.knn_container = QWidget()
        knn_lay = QHBoxLayout(self.knn_container)
        knn_lay.setContentsMargins(0, 2, 0, 0)
        neighbors_label = QLabel()
        self._text.bind(neighbors_label.setText, 'Komşu Sayısı (k):')
        knn_lay.addWidget(neighbors_label)
        self.knn_k_spin = QSpinBox()
        self.knn_k_spin.setRange(1, 50)
        self.knn_k_spin.setValue(5)
        knn_lay.addWidget(self.knn_k_spin)
        self.knn_features_btn = QPushButton()
        self._text.bind(self.knn_features_btn.setText, 'Özellikler…')
        self.knn_features_btn.clicked.connect(self._on_choose_knn_features)
        knn_lay.addWidget(self.knn_features_btn, 1)
        self.knn_container.setVisible(False)
        layout.addWidget(self.knn_container)

        self.missing_hint_lbl = QLabel("")
        self.missing_hint_lbl.setObjectName("WarningBadge")
        self.missing_hint_lbl.setWordWrap(True)
        self.missing_hint_lbl.setVisible(False)
        layout.addWidget(self.missing_hint_lbl)

        self.btn_apply_missing = QPushButton()
        self._text.bind(self.btn_apply_missing.setText, 'Eksik değerleri işle')
        self.btn_apply_missing.setProperty("variant", "primary")
        self.btn_apply_missing.clicked.connect(self._on_apply_missing)
        layout.addWidget(self.btn_apply_missing)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    def _build_outlier_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 4, 6, 8)
        layout.setSpacing(10)

        layout.addWidget(self._section_label('Sayısal Sütunlar'))
        self.chk_outlier_all_cols = QCheckBox()
        self._text.bind(self.chk_outlier_all_cols.setText, 'Tüm sayısal sütunlara uygula')
        self.chk_outlier_all_cols.setChecked(True)
        self.chk_outlier_all_cols.toggled.connect(
            lambda checked: self.outlier_col_list.setEnabled(not checked)
        )
        layout.addWidget(self.chk_outlier_all_cols)

        self.outlier_col_list = QListWidget()
        self.outlier_col_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.outlier_col_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.outlier_col_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.outlier_col_list.setMaximumHeight(112)
        self.outlier_col_list.setEnabled(False)
        layout.addWidget(self.outlier_col_list)

        layout.addWidget(self._h_divider())
        layout.addWidget(self._section_label('Yöntem ve işlem'))

        self.outlier_method_combo = QComboBox()
        self.outlier_method_combo.addItem("IQR (1.5 × IQR)", "iqr")
        self._text.add_choice(self.outlier_method_combo, 'Z-Skoru (|z| > 3)', "zscore")
        layout.addWidget(self.outlier_method_combo)

        self.outlier_action_combo = QComboBox()
        self._text.add_choice(self.outlier_action_combo, 'Değerleri sınırlara çek', "clip")
        self._text.add_choice(self.outlier_action_combo, 'Aykırı Satırları Sil', "drop")
        self._text.add_choice(self.outlier_action_combo, 'Medyan ile Değiştir', "median")
        layout.addWidget(self.outlier_action_combo)

        self.btn_apply_outlier = QPushButton()
        self._text.bind(self.btn_apply_outlier.setText, 'Aykırı değerleri işle')
        self.btn_apply_outlier.setProperty("variant", "primary")
        self.btn_apply_outlier.clicked.connect(self._on_apply_outliers)
        layout.addWidget(self.btn_apply_outlier)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    # ==================== Navigation & Drawer State ====================

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _select_page(self, page: Page) -> None:
        self.main_stack.setCurrentIndex(page)
        self._highlight_button(self.page_buttons, page)
        self._update_page_context()

    def _select_analysis_page(self, index: int) -> None:
        self.analysis_metrics.setVisible(index == 0)
        self.analysis_views.setCurrentIndex(index)
        self._highlight_button(self.analysis_buttons, index)

    def _select_clean_segment(self, index: int) -> None:
        self.clean_stack.setCurrentIndex(index)
        self._highlight_button(self.clean_seg_buttons, index)

    def _highlight_button(self, buttons: list[QPushButton], index: int | None) -> None:
        for position, button in enumerate(buttons):
            button.setChecked(position == index)

    def _toggle_data_panel(self, index: int) -> None:
        if not self.pipeline.has_data:
            return
        panel_open = (
            self.main_stack.currentIndex() == Page.DATA
            and not self.data_panel.isHidden()
            and self.data_panel.currentIndex() == index
        )
        self._select_page(Page.DATA)
        self._show_data_panel(None if panel_open else index)

    def _panel_close_button(self) -> QPushButton:
        button = QPushButton("×")
        button.setObjectName("PanelCloseBtn")
        button.setProperty("variant", "ghost")
        self._text.bind(button.setAccessibleName, 'Paneli kapat')
        self._text.bind(button.setToolTip, 'Paneli kapat')
        button.clicked.connect(lambda: self._show_data_panel(None))
        return button

    def _remember_data_panel_width(self, _position: int, _index: int) -> None:
        width = self.data_splitter.sizes()[1]
        if width:
            self._data_panel_width = width

    def _show_data_panel(self, index: int | None) -> None:
        was_hidden = self.data_panel.isHidden()
        if index is not None:
            self.data_panel.setCurrentIndex(index)
        self.data_panel.setVisible(index is not None)
        if index is not None and was_hidden:
            width = self._data_panel_width
            self.data_splitter.setSizes([self.data_splitter.width() - self.data_splitter.handleWidth() - width, width])
        self._highlight_button([self.clean_page_btn, self.history_page_btn], index)

    def _update_page_context(self) -> None:
        has_data = self.pipeline.has_data
        page = self.main_stack.currentIndex()
        self.data_stack.setCurrentIndex(int(has_data))
        self.analysis_stack.setCurrentIndex(int(has_data))
        self.sql_preview_stack.setCurrentIndex(int(has_data))
        self.dataset_title.setVisible(len(self._workspace_tables) <= 1)
        self.dataset_picker.setVisible(len(self._workspace_tables) > 1)

    # ==================== Drag & Drop ====================

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and DataLoader.is_supported_file(url.toLocalFile()):
                    event.acceptProposedAction()
                    self._set_drop_zone_active(True)
                    return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._set_drop_zone_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drop_zone_active(False)
        for url in event.mimeData().urls():
            if url.isLocalFile():
                file_path = url.toLocalFile()
                if DataLoader.is_supported_file(file_path):
                    self.open_file_path(file_path, preview=True)
                    event.acceptProposedAction()
                    return
        QMessageBox.warning(
            self,
            tr('Desteklenmeyen Dosya'),
            tr('CSV, Excel, JSON, Parquet, SQLite veya SQL dosyası sürükleyin.'),
        )

    def _set_drop_zone_active(self, active: bool) -> None:
        if hasattr(self, "drop_zone"):
            self.drop_zone.setProperty("dragActive", active)
            self._repolish(self.drop_zone)

    # ==================== Busy & Worker Management ====================

    def _set_busy(self, busy: bool, message: Optional[str] = None) -> None:
        self._is_busy = busy
        if not busy:
            self._operation_worker = None
        self.progress_bar.setVisible(busy)
        self.stop_btn.setVisible(busy and self._operation_worker is not None)
        self.stop_btn.setEnabled(True)
        if message:
            self._set_status(message)
        self._update_controls_state()

    def _set_status(self, message: str) -> None:
        self._status_message = message
        self.status_label.setText(retranslate(message))

    def _cancel_operation(self) -> None:
        if self._operation_worker is not None:
            self._operation_worker.requestInterruption()
            self.stop_btn.setEnabled(False)
            self._set_status(tr('İptal ediliyor…'))

    def _start_task(self, worker: TaskWorker, message: str, on_cancel=None) -> None:
        self._operation_worker = worker
        self._set_busy(True, message)
        worker.progress.connect(self._on_operation_progress)
        worker.cancelled.connect(on_cancel or self._on_operation_cancelled)
        self._register_worker(worker)
        worker.start()

    def _on_operation_progress(self, message: str) -> None:
        if self._operation_worker is not None and not self._operation_worker.isInterruptionRequested():
            self._set_status(message)

    def _on_operation_cancelled(self) -> None:
        self._set_busy(False, tr('İşlem iptal edildi.'))

    def _update_controls_state(self) -> None:
        has_data = self.pipeline.has_data
        can_act = has_data and not self._is_busy

        self._update_page_context()
        self.header_open_btn.setText(tr('Dosya ekle') if has_data else tr('Dosya aç'))
        self.header_open_btn.setEnabled(not self._is_busy)
        self.welcome_open_btn.setEnabled(not self._is_busy)
        self.btn_open_sample.setEnabled(not self._is_busy)
        self.btn_open_workspace_sample.setVisible(not has_data and not self._is_busy)
        self.workspace_tabs.setEnabled(not self._is_busy)
        self.dataset_picker.setEnabled(not self._is_busy)
        can_join = len(self._workspace_tables) > 1
        self.workspace_sql_btn.setEnabled(can_act and can_join)
        if can_join:
            workspace_hint = tr('Sorgularda sekmelerdeki tablo adlarını kullanın. Birleştirme sonucu yeni bir sekmede açılır.')
        elif has_data:
            workspace_hint = tr('Birleştirme yapmak için Dosya ekle ile ikinci bir tablo açın.')
        else:
            workspace_hint = tr('Kendi verinizle başlamak için Dosya aç seçeneğini kullanın.')
        self.workspace_help.setText(workspace_hint)
        self.close_file_btn.setEnabled(can_act)
        source = self.current_load
        is_sql = source is not None and source.file_type in ("sqlite", "sql")
        if is_sql:
            label = 'Bu dosyadan tablo aç' if source.sql_dialect == "mysql" else 'Tablo veya sorguyu değiştir'
        else:
            label = 'Excel sayfasını değiştir'
        self.switch_sheet_action.setText(tr(label))
        self.switch_sheet_action.setVisible(is_sql or (source is not None and len(source.sheet_names) > 1))
        self.switch_sheet_action.setEnabled(can_act)
        self.sql_table_btn.setEnabled(can_act)
        self.export_btn.setVisible(has_data)
        self.export_btn.setEnabled(can_act)
        self.report_btn.setEnabled(can_act and self.current_report is not None)
        self.restart_analysis_btn.setEnabled(can_act)

        self.btn_drop_dups.setEnabled(can_act)
        self.btn_trim_ws.setEnabled(can_act)
        self.btn_drop_cols.setEnabled(can_act)
        self.btn_apply_missing.setEnabled(can_act)
        self.btn_apply_outlier.setEnabled(can_act)
        self.knn_features_btn.setEnabled(can_act)

        self.undo_btn.setEnabled(can_act and self.pipeline.can_undo)
        self.reset_btn.setEnabled(can_act and self.pipeline.can_undo)
        has_source_file = source is not None and source.file_type != "workspace"
        self.btn_gen_code.setEnabled(can_act and self.pipeline.can_undo and has_source_file)
        self.btn_gen_code.setToolTip(
            tr('Çalışma alanı sonucunu CSV olarak kaydedip yeniden açarak kaynak dosya olarak kullanabilirsiniz.')
            if source is not None and not has_source_file else tr('Temizleme adımlarından çalıştırılabilir Python kodu üret')
        )
        self.btn_save_recipe.setEnabled(can_act and self.pipeline.can_undo)
        self.btn_apply_recipe.setEnabled(can_act)

    def _register_worker(self, worker) -> None:
        self._active_workers.append(worker)

        def _cleanup() -> None:
            if worker in self._active_workers:
                self._active_workers.remove(worker)
            worker.deleteLater()
            if self._close_pending and not self._active_workers:
                QTimer.singleShot(0, self.close)

        worker.finished.connect(_cleanup)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        """Never destroy the window while a QThread is still running."""
        if self._active_workers:
            self._close_pending = True
            if self._operation_worker is not None:
                self._operation_worker.requestInterruption()
            if self._search_worker is not None:
                self._search_worker.requestInterruption()
            self._set_status(tr('Arka plan işlemleri tamamlanıyor, uygulama kapatılıyor...'))
            event.ignore()
            return
        self._close_pending = False
        if not self._confirm_discard_pipeline(
            tr('Uygulamayı Kapat'), sum(table.pipeline.step_count for table in self._workspace_tables)
        ):
            event.ignore()
            return
        super().closeEvent(event)

    # ==================== File Loading & Closing ====================

    def _find_sample_csv(self) -> Optional[str]:
        candidates = [
            resource_path("sample_data.csv"),
            os.path.join(os.getcwd(), "sample_data.csv"),
        ]
        for path in candidates:
            norm = os.path.abspath(path)
            if os.path.exists(norm):
                return norm
        return None

    def _on_open_sample_dataset(self) -> None:
        sample = self._find_sample_csv()
        if sample:
            self.open_file_path(sample)

    def _on_open_workspace_sample(self) -> None:
        if self.pipeline.has_data or self._is_busy or self._close_pending:
            return

        def load_samples(check, _progress):
            results = []
            for filename in ("customers.csv", "orders.csv"):
                check()
                results.append(DataLoader.load_file(resource_path(os.path.join("workspace_examples", filename))))
            return results

        def show_samples(results):
            if self._close_pending:
                self._set_busy(False)
                return
            customers = self._append_workspace_table(results[0])
            orders = self._append_workspace_table(results[1])
            self._workspace_example = (customers, orders)
            self._activate_workspace_table(len(self._workspace_tables) - 2)

        worker = TaskWorker(load_samples, self)
        worker.completed.connect(show_samples)
        worker.failed.connect(self._on_worker_error)
        self._start_task(worker, tr('Müşteri ve sipariş tabloları açılıyor…'))

    def _on_open_file_dialog(self) -> None:
        if self._is_busy or self._close_pending:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr('Veri Dosyası Aç'),
            "",
            tr('Veri dosyaları (*.csv *.xlsx *.xls *.json *.jsonl *.ndjson *.parquet *.sqlite *.sqlite3 *.db *.sql);;Tablolar (*.csv *.xlsx *.xls *.json *.jsonl *.ndjson *.parquet);;SQLite ve SQL (*.sqlite *.sqlite3 *.db *.sql)'),
        )
        if path:
            self.open_file_path(path, preview=True)

    def open_file_path(
        self, file_path: str, sheet_name: Optional[str] = None, *, preview: bool = False,
        options: Optional[ImportOptions] = None,
    ) -> None:
        if self._is_busy or self._close_pending:
            return
        if not DataLoader.is_supported_file(file_path):
            QMessageBox.warning(
                self, tr('Hata'), tr('CSV, Excel, JSON, Parquet, SQLite veya SQL dosyası seçin.')
            )
            return

        file_path = os.path.abspath(file_path)
        ext = os.path.splitext(file_path)[1].lower()
        if preview or (ext in SQL_EXTENSIONS and sheet_name is None and options is None):
            dialog = ImportDialog(file_path, self, sheet_name=sheet_name, options=options)
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            selections = dialog.selected_mysql_tables
            if accepted:
                sheet_name, options = dialog.loaded_sheet, dialog.loaded_options
            dialog.deleteLater()
            if not accepted:
                return
            if len(selections) > 1:
                self._start_mysql_table_load(file_path, selections)
                return
            if selections:
                sheet_name, options = next(iter(selections.items()))

        self._start_file_load(
            file_path, sheet_name, options=options,
            choose_excel_sheet=ext in EXCEL_EXTENSIONS and sheet_name is None
        )

    def _start_mysql_table_load(self, file_path: str, selections: dict[str, ImportOptions]) -> None:
        worker = TaskWorker(lambda check, _progress: DataLoader.load_mysql_tables(file_path, selections, check), self)
        worker.completed.connect(self._on_files_loaded)
        worker.failed.connect(self._on_worker_error)
        self._start_task(worker, tr('{} tablo yükleniyor…', len(selections)))

    def _start_file_load(
        self, file_path: str, sheet_name: Optional[str], *, choose_excel_sheet: bool = False,
        options: Optional[ImportOptions] = None,
    ) -> None:
        message = tr('Yükleniyor: {}...', os.path.basename(file_path))
        if os.path.splitext(file_path)[1].lower() in SQL_EXTENSIONS:
            worker = TaskWorker(
                lambda check, _progress: DataLoader.load_file(
                    file_path, sheet_name, options=options, checkpoint=check,
                ),
                self,
            )
            worker.completed.connect(self._on_file_loaded)
            worker.failed.connect(self._on_worker_error)
            self._start_task(worker, message)
            return
        self._set_busy(True, message)
        worker = FileLoadWorker(
            file_path, sheet_name=sheet_name, parent=self, choose_excel_sheet=choose_excel_sheet,
            options=options,
        )
        worker.progress.connect(self._set_status)
        worker.sheets_found.connect(self._on_excel_sheets_found)
        worker.completed.connect(self._on_file_loaded)
        worker.failed.connect(self._on_worker_error)
        self._register_worker(worker)
        worker.start()

    def _on_excel_sheets_found(self, file_path: str, sheets: list[str]) -> None:
        if not self._close_pending:
            dlg = SheetSelectionDialog(os.path.basename(file_path), sheets, self)
            if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_sheet:
                self._start_file_load(file_path, dlg.selected_sheet)
                return
        self._set_busy(False, tr('Excel dosyası açılmadı.'))

    def _confirm_discard_pipeline(self, title: str, step_count: int) -> bool:
        if not step_count:
            return True
        reply = QMessageBox.question(
            self,
            title,
            tr('{} temizleme adımı kapanan tablolarla birlikte kaybolacak.\nDevam etmek istiyor musunuz?', step_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _on_close_file(self, skip_confirm: bool = False) -> None:
        self._close_workspace_table(self._workspace_index, skip_confirm)

    def _close_workspace_table(self, index: int, skip_confirm: bool = False) -> None:
        if self._is_busy or self._close_pending or not 0 <= index < len(self._workspace_tables):
            return
        table = self._workspace_tables[index]
        if not skip_confirm and not self._confirm_discard_pipeline(
            tr('{} tablosunu kapat', table.name), table.pipeline.step_count
        ):
            return
        if self._workspace_example and any(table is sample for sample in self._workspace_example):
            self._workspace_example = None
        self._workspace_tables.pop(index)
        with QSignalBlocker(self.dataset_picker):
            self.dataset_picker.removeItem(index)
        self.workspace_tabs.blockSignals(True)
        self.workspace_tabs.removeTab(index)
        if index != self._workspace_index:
            if index < self._workspace_index:
                self._workspace_index -= 1
            self.workspace_tabs.setCurrentIndex(self._workspace_index)
            self.workspace_tabs.blockSignals(False)
            with QSignalBlocker(self.dataset_picker):
                self.dataset_picker.setCurrentIndex(self._workspace_index)
            self._update_controls_state()
            return
        self.workspace_tabs.blockSignals(False)
        self._workspace_index = -1
        if self._workspace_tables:
            self._activate_workspace_table(min(index, len(self._workspace_tables) - 1))
            return

        self.pipeline = PipelineManager()
        self.current_load = None
        self._knn_features = None

        self.table_model.set_dataframe(pd.DataFrame())
        self._preview_columns = ()
        self.preview_search.clear()
        self.table_model.set_filter("")
        self.preview_info_lbl.setText("")
        self.chart_var_search.clear()
        self._clear_analysis_views(tr('Grafik görüntülemek için bir veri seti yükleyin.'))

        self.dataset_title.setText("Data Cleaner Studio")
        self.dataset_title.setToolTip("")
        self.workspace_preview_model.set_dataframe(pd.DataFrame())
        self._select_analysis_page(0)
        self._show_data_panel(None)

        self._refresh_pipeline_log()
        self._update_controls_state()
        self._set_status(
            tr('Dosya kapatıldı. Yeni bir veri dosyası açabilirsiniz.')
        )
        self.status_label.setToolTip("")
        self._load_notes.clear()

    def _on_switch_excel_sheet(self) -> None:
        source = self.current_load
        if source is None:
            return
        if source.file_type == "excel" and len(source.sheet_names) > 1:
            self.open_file_path(source.file_path, source.sheet_name, preview=True)
        elif source.file_type in ("sqlite", "sql"):
            options = ImportOptions(sql_query=source.sql_query, sqlite_database=source.sqlite_database)
            self.open_file_path(source.file_path, source.sheet_name, preview=True, options=options)

    def _on_file_loaded(self, result: LoadResult) -> None:
        self._on_files_loaded([result])

    def _on_files_loaded(self, results: list[LoadResult]) -> None:
        if self._close_pending:
            self._set_busy(False, tr('Yeni veri seti açılmadı.'))
            return
        first = len(self._workspace_tables)
        for result in results:
            self._append_workspace_table(result)
        self._activate_workspace_table(first)

    def _append_workspace_table(self, result: LoadResult) -> WorkspaceTable:
        name = workspace_name(result, {table.name for table in self._workspace_tables})
        table = WorkspaceTable(name, result)
        self._workspace_tables.append(table)
        self.workspace_tabs.blockSignals(True)
        index = self.workspace_tabs.addTab(name)
        self.workspace_tabs.setTabToolTip(index, f"{name} · {result.file_name}")
        self.workspace_tabs.blockSignals(False)
        display_name = self._dataset_display_name(table)
        with QSignalBlocker(self.dataset_picker):
            self.dataset_picker.addItem(display_name)
            self.dataset_picker.setItemData(index, result.file_path, Qt.ItemDataRole.ToolTipRole)
        return table

    @staticmethod
    def _dataset_display_name(table: WorkspaceTable) -> str:
        source = table.source
        if source.file_type == "workspace":
            return table.name.replace("_", " ").capitalize()
        if source.sheet_name:
            return f"{source.file_name} · {source.sheet_name}"
        return source.file_name

    def _activate_workspace_table(self, index: int) -> None:
        if index == self._workspace_index or not 0 <= index < len(self._workspace_tables):
            return
        if self._workspace_index >= 0:
            previous = self._workspace_tables[self._workspace_index]
            previous.search = self.preview_search.text()
            previous.chart_search = self.chart_var_search.text()
            previous.analysis_page = self.analysis_views.currentIndex()
            previous.knn_features = self._knn_features
            header = self.data_table.horizontalHeader()
            previous.sort_column = header.sortIndicatorSection()
            previous.sort_descending = header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
        self._workspace_index = index
        table = self._workspace_tables[index]
        self.workspace_tabs.blockSignals(True)
        self.workspace_tabs.setCurrentIndex(index)
        self.workspace_tabs.blockSignals(False)
        with QSignalBlocker(self.dataset_picker):
            self.dataset_picker.setCurrentIndex(index)
        self.pipeline = table.pipeline
        result = table.source
        self.current_load = result
        self._knn_features = table.knn_features
        self._update_knn_button()
        self._clear_analysis_views(tr('Veri seti analiz ediliyor...'))

        notes = []
        if result.decimal_comma_columns:
            notes.append(
                tr('{} sütun ondalık virgüllü sayıdan sayısala çevrildi', len(result.decimal_comma_columns))
            )
        if result.infinite_replaced:
            notes.append(tr('sonsuz (inf) değerler eksik veri yapıldı'))
        if len(result.df) == 0:
            notes.append(tr('dosyada başlık var ancak veri satırı yok'))
        self._load_notes = notes

        display_name = self._dataset_display_name(table)
        self.dataset_title.setText(display_name)
        self.dataset_title.setToolTip(result.file_path)
        self.dataset_picker.setToolTip(result.file_path)
        self._update_source_tooltip()
        self.preview_search.setText(table.search)
        self.chart_var_search.setText(table.chart_search)
        header = self.data_table.horizontalHeader()
        sort_order = Qt.SortOrder.DescendingOrder if table.sort_descending else Qt.SortOrder.AscendingOrder
        header.blockSignals(True)
        header.setSortIndicator(table.sort_column, sort_order)
        header.blockSignals(False)
        self._select_analysis_page(table.analysis_page)
        self._refresh_pipeline_log()
        if table.report is None:
            self._refresh_data_view_and_analyze(tr('{} analiz ediliyor…', table.name))
        else:
            self._set_active_dataframe(table.pipeline.current_df)
            self._on_analysis_completed(table.report)

    # ==================== Analysis & View Refresh ====================

    def _clear_analysis_views(self, message: str) -> None:
        self.current_report = None
        for card in (self.card_rows, self.card_cols, self.card_dups, self.card_missing, self.card_memory):
            card.set_metrics("—", "")
        self.btn_drop_dups.setText(tr('Tekrarları kaldır'))
        self.eda_table.setRowCount(0)
        self.table_note.set_comment("")
        self.column_note.set_comment("")
        self.chart_var_list.clear()
        self.var_chart_widget.show_placeholder(message)
        self.corr_widget.set_correlations(pd.DataFrame(), pd.DataFrame())
        self.missing_col_list.clear()
        self.outlier_col_list.clear()
        self.missing_hint_lbl.setVisible(False)

    def _set_active_dataframe(self, df: pd.DataFrame) -> None:
        header = self.data_table.horizontalHeader()
        sort = (header.sortIndicatorSection(), header.sortIndicatorOrder())
        self.table_model.set_dataframe(df, keep_filter=False, sort=sort)
        labels = tuple(str(name) for name in df.columns)
        columns_changed = labels != getattr(self, "_preview_columns", ())
        self._preview_columns = labels
        row_header = self.data_table.verticalHeader()
        row_header.setFixedWidth(max(36, row_header.fontMetrics().horizontalAdvance(str(len(df))) + 14))
        self.data_table.fit_columns(reset_manual=columns_changed)
        if self.preview_search.text().strip():
            self._on_preview_filter_changed()
        self._update_preview_info_label()
        self.workspace_preview_model.set_dataframe(df.head(50), keep_filter=False)
        self.workspace_preview_table.fit_columns(reset_manual=columns_changed)
        self._update_workspace_preview_label()

    def _update_workspace_preview_label(self) -> None:
        df = self.pipeline.current_df
        if df is not None:
            rows = tr('İlk 50 / {} satır', f'{len(df):,}') if len(df) > 50 else tr('{} satır', f'{len(df):,}')
            self.workspace_preview_label.setText(tr('{}  ·  {} sütun', rows, len(df.columns)))

    def _refresh_data_view_and_analyze(self, status_msg: str | None = None) -> None:
        if status_msg is None:
            status_msg = tr("İstatistikler güncelleniyor...")
        df = self.pipeline.current_df
        if df is None:
            return
        self.current_report = None
        for note in (self.table_note, self.column_note, self.var_chart_widget.note, self.corr_widget.note):
            note.set_comment("")
        if self._workspace_index >= 0:
            self._workspace_tables[self._workspace_index].report = None
        self._set_active_dataframe(df)
        worker = AnalysisWorker(df, parent=self)
        worker.completed.connect(self._on_analysis_completed)
        worker.failed.connect(self._on_analysis_failed)
        self._start_task(worker, status_msg, self._on_analysis_cancelled)

    def _on_analysis_cancelled(self) -> None:
        self._clear_analysis_views(tr('Analiz iptal edildi. İsterseniz yeniden çalıştırabilirsiniz.'))
        self._on_operation_cancelled()

    def _on_analysis_completed(self, report: AnalysisReport) -> None:
        if not self.pipeline.has_data:
            self._set_busy(False)
            return

        self.current_report = report
        if self._workspace_index >= 0:
            self._workspace_tables[self._workspace_index].report = report
        self._populate_summary_cards(report)
        self._populate_eda_table(report)
        self._populate_chart_controls(report)
        self._populate_cleaning_column_lists(report)
        self._update_missing_hint()

        metadata = self._source_metadata()
        self._update_source_tooltip()
        self._set_busy(False, tr('Hazır · {}', metadata) if metadata else tr('Hazır'))

    def _source_metadata(self) -> str:
        source = self.current_load
        if source is None:
            return ""
        if source.file_type == "csv":
            delimiter = tr('Sekme') if source.delimiter == "\t" else source.delimiter or ","
            return tr('CSV · {} · Ayraç: {}', source.encoding or tr("bilinmiyor"), delimiter)
        return source.metadata_summary(" · ")

    def _update_source_tooltip(self) -> None:
        metadata = self._source_metadata()
        notes = "; ".join(retranslate(note) for note in self._load_notes)
        self.status_label.setToolTip(" · ".join(part for part in (metadata, notes) if part))

    def _populate_summary_cards(self, report: AnalysisReport) -> None:
        s = report.summary
        raw_df = self.pipeline.raw_df
        row_sub = tr('Ham veri ile aynı')
        col_sub = tr('{} sayısal · {} kat. · {} tarih', s.numeric_cols, s.categorical_cols, s.datetime_cols)
        if raw_df is not None and len(raw_df) != s.total_rows:
            delta = s.total_rows - len(raw_df)
            row_sub = tr('Ham veriye göre: {}', f'{delta:+,}')

        self.card_rows.set_metrics(f"{s.total_rows:,}", row_sub)
        self.card_cols.set_metrics(f"{s.total_columns:,}", col_sub)

        dup_color = COLORS["warning"] if s.duplicate_rows > 0 else COLORS["success"]
        dup_sub = tr('Temizlenebilir') if s.duplicate_rows > 0 else tr('Tekrar yok')
        self.card_dups.set_metrics(f"{s.duplicate_rows:,}", dup_sub, dup_color)

        miss_color = (
            COLORS["danger"]
            if s.missing_ratio_pct >= 10
            else (COLORS["warning"] if s.total_missing_cells > 0 else COLORS["success"])
        )
        self.card_missing.set_metrics(
            f"%{s.missing_ratio_pct:.2f}",
            tr('{} eksik hücre', f'{s.total_missing_cells:,}'),
            miss_color,
        )

        self.card_memory.set_metrics(f"{s.memory_usage_mb:.2f} MB", tr('Pandas bellek içi'))

        self.btn_drop_dups.setText(
            tr('Tekrarları kaldır ({})', f'{s.duplicate_rows:,}')
            if s.duplicate_rows > 0
            else tr('Tekrarları kaldır (0)')
        )

    def _populate_eda_table(self, report: AnalysisReport) -> None:
        self.table_note.set_comment(report.interpret())
        self.eda_table.setSortingEnabled(False)
        self.eda_table.setRowCount(len(report.columns))

        warn_bg = QBrush(QColor(COLORS["warning_bg"]))
        warn_fg = QBrush(QColor(COLORS["warning"]))
        danger_fg = QBrush(QColor(COLORS["danger"]))
        accent_fg = QBrush(QColor(COLORS["accent_light"]))
        bold_font = QFont()
        bold_font.setBold(True)

        for row_idx, col in enumerate(report.columns):
            values = [
                col.name,
                tr(col.inferred_type),
                f"{col.missing_count:,}",
                f"%{col.missing_pct:.1f}",
                f"{col.unique_count:,}",
                format_analysis_number(col.mean),
                format_analysis_number(col.std),
                format_analysis_number(col.median),
                format_analysis_number(col.iqr),
                format_analysis_number(col.min_val),
                format_analysis_number(col.max_val),
                format_analysis_number(col.skewness, 4),
                format_analysis_number(col.kurtosis, 4),
                self._normality_text(col.normality_p),
                f"{col.outliers_iqr:,}" if col.inferred_type == "Sayısal" else "—",
                f"{col.outliers_zscore:,}" if col.inferred_type == "Sayısal" else "—",
                tr(col.recommendation),
            ]

            for col_idx, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if col_idx == 0:
                    item.setFont(bold_font)
                    item.setToolTip(tr('{}\nDağılım grafiğini açmak için çift tıklayın.', text))
                elif col_idx == 1:
                    item.setForeground(accent_fg)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif 2 <= col_idx <= 15 and col_idx != 13:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )

                if col_idx in (2, 3) and col.missing_count > 0:
                    item.setForeground(danger_fg if col.missing_pct >= 15 else warn_fg)

                if col.is_skewed and col_idx in (11, 16):
                    item.setBackground(warn_bg)
                    item.setForeground(warn_fg)
                    item.setFont(bold_font)

                if col_idx == 14 and col.outliers_iqr > 0:
                    item.setForeground(warn_fg)
                if col_idx == 15 and col.outliers_zscore > 0:
                    item.setForeground(danger_fg)

                self.eda_table.setItem(row_idx, col_idx, item)

        self.eda_table.resizeColumnsToContents()
        for i in range(self.eda_table.columnCount()):
            if self.eda_table.columnWidth(i) > 290:
                self.eda_table.setColumnWidth(i, 290)
        if report.columns and self.eda_table.currentRow() < 0:
            self.eda_table.setCurrentCell(0, 0)
        self._update_column_note(self.eda_table.currentRow())

    @staticmethod
    def _normality_text(p_value: float | None) -> str:
        if p_value is None:
            return "—"
        label = "Normal" if p_value >= 0.05 else tr('Normal Değil')
        return f"{label} ({p_value:.4f})"

    def _refresh_analysis_language(self, report: AnalysisReport) -> None:
        self.table_note.set_comment(report.interpret())
        for row, profile in enumerate(report.columns):
            name_item = self.eda_table.item(row, 0)
            name_item.setToolTip(tr('{}\nDağılım grafiğini açmak için çift tıklayın.', profile.name))
            for column, text in ((1, tr(profile.inferred_type)),
                                 (13, self._normality_text(profile.normality_p)),
                                 (16, tr(profile.recommendation))):
                cell = self.eda_table.item(row, column)
                cell.setText(text)
                cell.setToolTip(text)
            chart_item = self.chart_var_list.item(row)
            chart_text = self._chart_column_text(profile)
            chart_item.setText(chart_text)
            chart_item.setToolTip(chart_text)
            missing_item = self.missing_col_list.item(row)
            missing_text = self._missing_column_text(profile)
            missing_item.setText(missing_text)
            missing_item.setToolTip(missing_text)
        self._update_column_note(self.eda_table.currentRow())
        scrollbar = self.var_chart_widget.chart_scroll.verticalScrollBar()
        position = scrollbar.value()
        self._render_selected_variable_chart()
        scrollbar.setValue(position)

    def _update_column_note(self, row: int) -> None:
        report = self.current_report
        item = self.eda_table.item(row, 0) if row >= 0 else None
        profile = report.get_column_profile(item.text()) if report is not None and item is not None else None
        text = profile.interpret(report.summary.total_rows) if profile is not None else ""
        self.column_note.set_comment(text)

    def _populate_chart_controls(self, report: AnalysisReport) -> None:
        prev_selected = None
        curr_item = self.chart_var_list.currentItem()
        if curr_item is not None:
            prev_selected = curr_item.data(Qt.ItemDataRole.UserRole)

        self.chart_var_list.blockSignals(True)
        self.chart_var_list.clear()

        target_row = 0
        for idx, col in enumerate(report.columns):
            label = self._chart_column_text(col)
            item = QListWidgetItem(label)
            item.setToolTip(label)
            item.setData(Qt.ItemDataRole.UserRole, col.name)
            if col.is_skewed:
                item.setForeground(QBrush(QColor(COLORS["warning"])))
            self.chart_var_list.addItem(item)
            if col.name == prev_selected:
                target_row = idx

        if self.chart_var_list.count() > 0:
            self.chart_var_list.setCurrentRow(target_row)
        self.chart_var_list.blockSignals(False)
        self._on_chart_var_filter(self.chart_var_search.text(), render_current=True)

        self.corr_widget.set_correlations(report.pearson_corr, report.spearman_corr)

    @staticmethod
    def _chart_column_text(profile) -> str:
        skew_tag = tr('  · Çarpık') if profile.is_skewed else ""
        return f"{profile.name}  ({tr(profile.inferred_type)}){skew_tag}"

    def _on_chart_var_filter(self, text: str, render_current: bool = False) -> None:
        normalize = self.table_model.normalize_search_text
        query = normalize(text.strip())
        first_visible = None
        for i in range(self.chart_var_list.count()):
            item = self.chart_var_list.item(i)
            col_name = normalize(str(item.data(Qt.ItemDataRole.UserRole) or ""))
            hidden = query not in col_name
            item.setHidden(hidden)
            if not hidden and first_visible is None:
                first_visible = item

        current = self.chart_var_list.currentItem()
        if first_visible is None:
            self.chart_var_list.setCurrentRow(-1)
            self.var_chart_widget.show_placeholder(tr('Görüntülenecek değişken bulunamadı.'))
        elif current is None or current.isHidden():
            self.chart_var_list.setCurrentItem(first_visible)
        elif render_current:
            self._render_selected_variable_chart()

    def _populate_cleaning_column_lists(self, report: AnalysisReport) -> None:
        self.missing_col_list.clear()
        for col in report.columns:
            item = QListWidgetItem(self._missing_column_text(col))
            item.setToolTip(item.text())
            item.setData(Qt.ItemDataRole.UserRole, col.name)
            if col.missing_count > 0:
                item.setForeground(QBrush(QColor(COLORS["missing_cell_fg"])))
            self.missing_col_list.addItem(item)

        self.outlier_col_list.clear()
        for col in report.columns:
            if col.inferred_type == "Sayısal":
                item = QListWidgetItem(
                    f"{col.name} (IQR:{col.outliers_iqr}, Z:{col.outliers_zscore})"
                )
                item.setToolTip(item.text())
                item.setData(Qt.ItemDataRole.UserRole, col.name)
                if col.outliers_iqr > 0 or col.outliers_zscore > 0:
                    item.setForeground(QBrush(QColor(COLORS["warning"])))
                self.outlier_col_list.addItem(item)

    @staticmethod
    def _missing_column_text(profile) -> str:
        suffix = tr(' ({} eksik)', f'{profile.missing_count:,}') if profile.missing_count > 0 else ""
        return f"{profile.name} [{tr(profile.inferred_type)}]{suffix}"

    @staticmethod
    def _history_item_text(step) -> str:
        return (
            f"#{step.step_id}  {retranslate(step.action_name)}  ({step.timestamp})\n"
            f"   {retranslate(step.description)}"
        )

    def _refresh_history_language(self) -> None:
        steps = self.pipeline.steps
        self.pipeline_header_lbl.setText(tr('İşlem geçmişi ({})', len(steps)))
        if steps:
            for row, step in enumerate(steps):
                self.pipeline_list.item(row).setText(self._history_item_text(step))
        elif self.pipeline_list.count():
            self.pipeline_list.item(0).setText(tr('Henüz işlem uygulanmadı.'))

    def _refresh_pipeline_log(self) -> None:
        steps = self.pipeline.steps
        self.pipeline_header_lbl.setText(tr('İşlem geçmişi ({})', len(steps)))
        self.pipeline_list.clear()

        if not steps:
            empty_item = QListWidgetItem(tr('Henüz işlem uygulanmadı.'))
            empty_item.setFlags(Qt.ItemFlag.NoItemFlags)
            empty_item.setForeground(QBrush(QColor(COLORS["text_muted"])))
            self.pipeline_list.addItem(empty_item)
        else:
            for step in steps:
                item = QListWidgetItem(self._history_item_text(step))
                self.pipeline_list.addItem(item)
            self.pipeline_list.scrollToBottom()

        self._update_controls_state()

    # ==================== Preview & Chart Interactions ====================

    def _on_preview_filter_changed(self, _text: str = "") -> None:
        if self._search_worker is not None:
            self._search_worker.requestInterruption()
        self._filter_timer.start()

    def _apply_preview_filter(self) -> None:
        df = self.pipeline.current_df
        query = self.preview_search.text().strip()
        if not query or df is None:
            self.table_model.set_filter("")
            self.search_stop_btn.hide()
            self._update_preview_info_label()
            return
        if self._search_worker is not None or self._close_pending:
            return

        self._search_request = (df, query)
        self._search_delivered = False
        self.preview_info_lbl.setText(tr('Aranıyor…'))
        self.search_stop_btn.show()
        worker = TaskWorker(lambda check, _progress: matching_rows(df, query, check), self)
        self._search_worker = worker
        worker.completed.connect(self._on_search_completed)
        worker.failed.connect(self._on_search_failed)
        worker.finished.connect(self._on_search_finished)
        self._register_worker(worker)
        worker.start()

    def _on_search_completed(self, indices) -> None:
        self._search_delivered = True
        df, query = self._search_request
        if df is self.pipeline.current_df and query == self.preview_search.text().strip():
            self.table_model.set_filter_result(query, indices)
            self._update_preview_info_label()

    def _on_search_failed(self, message: str) -> None:
        self._search_delivered = True
        self._set_status(tr('Arama yapılamadı. {}', message))
        self._update_preview_info_label()

    def _on_search_finished(self) -> None:
        self._search_worker = None
        self.search_stop_btn.hide()
        df, query = self._search_request
        if not self._close_pending and (
            not self._search_delivered or df is not self.pipeline.current_df
            or query != self.preview_search.text().strip()
        ):
            self._filter_timer.start(0)

    def _update_preview_info_label(self) -> None:
        vis = self.table_model.visible_rows
        tot = self.table_model.total_rows
        cols = self.table_model.columnCount()
        if vis != tot:
            self.preview_info_lbl.setText(tr('{} / {} satır · {} sütun', f'{vis:,}', f'{tot:,}', cols))
        else:
            self.preview_info_lbl.setText(tr('{} satır · {} sütun', f'{tot:,}', cols))

    def _on_eda_row_double_clicked(self, row: int, _column: int) -> None:
        item = self.eda_table.item(row, 0)
        if not item:
            return
        col_name = item.text()
        self.chart_var_search.clear()
        for i in range(self.chart_var_list.count()):
            list_item = self.chart_var_list.item(i)
            if list_item.data(Qt.ItemDataRole.UserRole) == col_name:
                self._select_analysis_page(1)
                self.chart_var_list.setCurrentRow(i)
                break

    def _on_chart_variable_selected(self, current: Optional[QListWidgetItem], _prev) -> None:
        if current is not None:
            self._render_selected_variable_chart()

    def _render_selected_variable_chart(self) -> None:
        df = self.pipeline.current_df
        report = self.current_report
        item = self.chart_var_list.currentItem()
        if df is None or report is None or item is None:
            return

        col_name = item.data(Qt.ItemDataRole.UserRole)
        if col_name not in df.columns:
            return
        profile = report.get_column_profile(col_name)
        if profile is None:
            return
        self.var_chart_widget.plot_variable(df[col_name], profile)

    # ==================== Cleaning Controls Helpers ====================

    def _on_missing_scope_toggled(self, checked: bool) -> None:
        self.missing_col_list.setEnabled(not checked)
        self._update_missing_hint()

    def _on_missing_method_changed(self) -> None:
        method = self.missing_method_combo.currentData()
        self.constant_container.setVisible(method == "constant")
        self.knn_container.setVisible(method == "knn")
        self._update_missing_hint()

    def _on_choose_knn_features(self) -> None:
        df = self.pipeline.current_df
        if df is None or self._is_busy:
            return
        dialog = KnnFeaturesDialog(df, self._knn_features, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._knn_features = dialog.features
            self._update_knn_button()
        dialog.deleteLater()

    def _update_knn_button(self) -> None:
        features = self._knn_features
        self.knn_features_btn.setText(tr('Özellikler · otomatik') if features is None else tr('Özellikler · {}', len(features)))

    def _update_missing_hint(self) -> None:
        if self.current_report is None:
            self.missing_hint_lbl.setVisible(False)
            return

        method = self.missing_method_combo.currentData()
        if method != "mean":
            self.missing_hint_lbl.setVisible(False)
            return

        target_cols = self._get_selected_missing_columns()
        skewed_targets = [
            c.name
            for c in self.current_report.columns
            if c.is_skewed
            and c.missing_count > 0
            and (target_cols is None or c.name in target_cols)
        ]
        if skewed_targets:
            preview = ", ".join(skewed_targets[:3])
            self.missing_hint_lbl.setText(
                tr('Çarpık dağılımlı sütun(lar) ({}) için Ortalama yerine Medyan veya KNNImputer önerilir.', preview)
            )
            self.missing_hint_lbl.setVisible(True)
        else:
            self.missing_hint_lbl.setVisible(False)

    def _get_selected_missing_columns(self) -> Optional[list[str]]:
        if self.chk_missing_all_cols.isChecked():
            return None
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.missing_col_list.selectedItems()
        ]

    def _get_selected_outlier_columns(self) -> Optional[list[str]]:
        if self.chk_outlier_all_cols.isChecked():
            return None
        return [
            item.data(Qt.ItemDataRole.UserRole)
            for item in self.outlier_col_list.selectedItems()
        ]

    # ==================== Cleaning Actions (via QThread) ====================

    def _on_query_table(self) -> None:
        if self._is_busy or not self.pipeline.has_data:
            return
        frame = self.pipeline.current_df
        query = self._ask_sql_query(
            tr('Açık tabloda SQL sorgula'),
            tr('Açık tabloya "veri" adıyla erişebilirsin. Sonuç, geri alınabilir bir temizleme adımı olarak eklenir.'),
            "SELECT * FROM veri LIMIT 100;",
            {"veri": frame},
        )
        if query:
            self._run_cleaning_async(
                DataCleaner.apply_step, tr('SQL sorgusu çalışıyor…'),
                step={"action": "sql_query", "params": {"query": query}},
            )

    def _on_query_workspace(self) -> None:
        if self._is_busy or len(self._workspace_tables) < 2:
            return
        tables = {}
        for table in self._workspace_tables:
            frame = table.pipeline.current_df
            if frame is not None and len(frame.columns):
                tables[table.name] = frame
        if not tables:
            QMessageBox.warning(self, tr('Sorgulanacak tablo yok'), tr('En az bir açık tabloda sütun bulunmalı.'))
            return
        active_name = self._workspace_tables[self._workspace_index].name
        if active_name not in tables:
            active_name = next(iter(tables))
        example = f'SELECT * FROM "{active_name}" LIMIT 100;'
        if self._workspace_example and all(table.name in tables for table in self._workspace_example):
            customers, orders = self._workspace_example
            example = (
                'SELECT m.ad, m.sehir, COUNT(s.siparis_id) AS siparis_sayisi,\n'
                '       COALESCE(SUM(s.tutar), 0) AS toplam_tutar\n'
                f'FROM "{customers.name}" AS m\n'
                f'LEFT JOIN "{orders.name}" AS s ON m.musteri_id = s.musteri_id\n'
                'GROUP BY m.musteri_id, m.ad, m.sehir\n'
                'ORDER BY toplam_tutar DESC;'
            )
        query = self._ask_sql_query(
            tr('Tablolar arası SQL'),
            tr('Sekmelerdeki tablo adlarını kullanın. Sonuç bu sayfada yeni bir sekmede açılır.'),
            example, tables,
        )
        if not query:
            return

        def run(check, _progress):
            frame = query_tables(tables, query, check)
            check()
            frame.columns = normalize_column_names(frame.columns)
            return LoadResult(frame, "sorgu_sonucu", "workspace")

        worker = TaskWorker(run, self)
        worker.completed.connect(self._on_file_loaded)
        worker.failed.connect(self._on_worker_error)
        self._start_task(worker, tr('Çalışma alanı sorgusu çalışıyor…'))

    def _ask_sql_query(self, title, description, initial_query, tables):
        dialog = SqlQueryDialog(title, description, initial_query, tables, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        query = dialog.query
        dialog.deleteLater()
        return query if accepted else ""

    def _run_cleaning_async(
        self,
        func: Callable[..., tuple[pd.DataFrame, dict[str, Any]]],
        status_message: str,
        **kwargs: Any,
    ) -> None:
        if self._is_busy or not self.pipeline.has_data:
            return
        df = self.pipeline.current_df
        assert df is not None

        worker = CleaningWorker(
            func, df, status_message=status_message, parent=self, **kwargs
        )
        worker.completed.connect(lambda result: self._on_cleaning_completed(*result))
        worker.failed.connect(self._on_worker_error)
        self._start_task(worker, status_message)

    def _on_cleaning_completed(self, new_df: pd.DataFrame, meta: dict[str, Any]) -> None:
        if not meta.get("changed", False):
            self._set_busy(False, meta.get("description", tr('Değişiklik yapılmadı.')))
            if not self._close_pending:
                QMessageBox.information(
                    self, tr('Bilgi'), meta.get("description", tr('Uygulanacak değişiklik bulunamadı.'))
                )
            return

        if not self._confirm_cleaning_impact(new_df):
            self._on_operation_cancelled()
            return
        step = self.pipeline.commit_step(new_df, meta)
        self._refresh_pipeline_log()
        status = tr('Uygulandı: {}', step.action_name) if step else tr('Temizleme tamamlandı.')
        self._refresh_data_view_and_analyze(tr('{} — istatistikler yenileniyor...', status))

    def _confirm_cleaning_impact(self, after: pd.DataFrame) -> bool:
        before = self.pipeline.current_df
        if before is None:
            return False
        if len(after) >= len(before) and len(after.columns) >= len(before.columns):
            return True
        if self._close_pending:
            return False
        dialog = CleaningImpactDialog(before, after, self)
        confirmed = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        return confirmed

    def _on_drop_duplicates(self) -> None:
        self._run_cleaning_async(
            DataCleaner.apply_step,
            tr('Tekrar eden satırlar temizleniyor...'),
            step={"action": "drop_duplicates", "columns": [], "params": {}},
        )

    def _on_trim_whitespace(self) -> None:
        self._run_cleaning_async(
            DataCleaner.apply_step,
            tr('Metin sütunlarındaki boşluklar temizleniyor...'),
            step={"action": "strip_whitespace", "columns": [], "params": {}},
        )

    def _on_drop_empty_constant_cols(self) -> None:
        drop_empty = self.chk_drop_empty.isChecked()
        drop_const = self.chk_drop_constant.isChecked()
        if not drop_empty and not drop_const:
            QMessageBox.warning(self, tr('Uyarı'), tr('En az bir seçenek işaretlenmelidir.'))
            return
        self._run_cleaning_async(
            DataCleaner.apply_step,
            tr('Boş ve sabit sütunlar kontrol ediliyor...'),
            step={
                "action": "drop_empty_or_constant",
                "columns": [],
                "params": {"drop_empty": drop_empty, "drop_constant": drop_const},
            },
        )

    def _on_apply_missing(self) -> None:
        cols = self._get_selected_missing_columns()
        if cols is not None and len(cols) == 0:
            QMessageBox.warning(
                self,
                tr('Sütun Seçilmedi'),
                tr("Lütfen listeden en az bir sütun seçin veya 'Tüm uygun sütunlara uygula' kutucuğunu işaretleyin."),
            )
            return

        method = self.missing_method_combo.currentData()
        const_val = self.constant_input.text().strip() if method == "constant" else None
        if method == "constant" and not const_val:
            QMessageBox.warning(self, tr('Eksik Değer'), tr('Lütfen doldurma için sabit bir değer girin.'))
            return

        k_val = int(self.knn_k_spin.value())
        if method == "dropna":
            step_spec = {"action": "drop_missing", "columns": cols or [], "params": {}}
            msg = tr('Eksik değerli satırlar kaldırılıyor...')
        elif method == "knn":
            params = {"n_neighbors": k_val, "scale": True}
            if self._knn_features is not None:
                params["feature_columns"] = self._knn_features
            step_spec = {
                "action": "impute_knn",
                "columns": cols or [],
                "params": params,
            }
            msg = tr('StandardScaler + KNNImputer (k={}) ile eksik değerler dolduruluyor...', k_val)
        else:
            params: dict[str, Any] = {"strategy": method}
            if method == "constant":
                params["fill_value"] = const_val
            step_spec = {"action": "impute_stat", "columns": cols or [], "params": params}
            msg = tr('Eksik değer işlemi uygulanıyor...')

        self._run_cleaning_async(DataCleaner.apply_step, msg, step=step_spec)

    def _on_apply_outliers(self) -> None:
        cols = self._get_selected_outlier_columns()
        if cols is not None and len(cols) == 0:
            QMessageBox.warning(
                self,
                tr('Sütun Seçilmedi'),
                tr("Lütfen listeden en az bir sayısal sütun seçin veya 'Tüm sayısal sütunlara uygula' kutucuğunu işaretleyin."),
            )
            return

        method = self.outlier_method_combo.currentData()
        strategy = self.outlier_action_combo.currentData()
        self._run_cleaning_async(
            DataCleaner.apply_step,
            tr('Aykırı değerler işleniyor...'),
            step={
                "action": "handle_outliers",
                "columns": cols or [],
                "params": {"method": method, "strategy": strategy},
            },
        )

    # ==================== Python Code Generation & JSON Recipes ====================

    def _on_generate_python_code(self) -> None:
        if self.current_load is None or self.current_load.file_type == "workspace":
            return
        if not self.pipeline.can_undo:
            return
        code = generate_python_code(self.pipeline.steps, self.current_load)
        default_name = f"{self._default_export_stem()}_pipeline.py"
        dlg = CodePreviewDialog(
            code=code,
            default_filename=default_name,
            step_count=self.pipeline.step_count,
            parent=self,
        )
        dlg.exec()

    def _on_save_recipe(self) -> None:
        if not self.pipeline.can_undo:
            return
        default_name = f"{self._default_export_stem()}_sablon.json"
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr('Temizleme Şablonunu Kaydet (.JSON)'),
            default_name,
            tr('JSON Şablonu (*.json)'),
        )
        if not path:
            return
        try:
            save_recipe(path, self.pipeline.raw_df, self.pipeline.steps)
            self._set_status(tr('Temizleme şablonu kaydedildi: {}', path))
            QMessageBox.information(
                self,
                tr('Şablon Kaydedildi'),
                tr('{} adımlık temizleme şablonu JSON olarak kaydedildi:\n{}', self.pipeline.step_count, path),
            )
        except Exception as exc:
            QMessageBox.critical(self, tr('Kayıt Hatası'), tr('Şablon kaydedilemedi:\n{}', exc))

    def _on_apply_recipe_dialog(self) -> None:
        if self._is_busy or not self.pipeline.has_data:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr('JSON Temizleme Şablonu Seç'),
            "",
            tr('JSON Şablonları (*.json)'),
        )
        if path:
            self.apply_recipe_file(path, interactive=True)

    def apply_recipe_file(self, file_path: str, interactive: bool = True) -> None:
        """Load, validate, optionally preview, and execute a JSON recipe via QThread."""
        if self._is_busy or not self.pipeline.has_data:
            return
        df = self.pipeline.current_df
        assert df is not None

        try:
            recipe = load_recipe(file_path)
            validation = validate_recipe(df, recipe)
        except Exception as exc:
            if interactive:
                QMessageBox.critical(self, tr('Şablon Okuma Hatası'), str(exc))
            else:
                raise
            return

        if interactive:
            dlg = RecipeValidationDialog(os.path.basename(file_path), validation, self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
        elif not validation.has_runnable_steps:
            return

        worker = RecipeWorker(df, validation, parent=self)
        worker.completed.connect(
            lambda res: self._on_recipe_completed(res, show_dialog=interactive)
        )
        worker.failed.connect(self._on_worker_error)
        self._start_task(worker, tr('JSON şablonu uygulanıyor…'))

    def _on_recipe_completed(
        self, result: RecipeExecutionResult, show_dialog: bool = True
    ) -> None:
        if show_dialog and not self._confirm_cleaning_impact(result.final_df):
            self._on_operation_cancelled()
            return
        for step_df, meta in result.executed_steps:
            self.pipeline.commit_step(step_df, meta)

        self._refresh_pipeline_log()
        summary_msg = result.summary_message()

        if result.applied_count > 0:
            self._refresh_data_view_and_analyze(
                tr('{} İstatistikler güncelleniyor...', summary_msg)
            )
        else:
            self._set_busy(False, summary_msg)

        if show_dialog and not self._close_pending:
            details = summary_msg
            if result.skipped_reasons:
                details += tr('\n\nAtlanan adım detayları:\n• ') + "\n• ".join(
                    result.skipped_reasons[:8]
                )
            QMessageBox.information(self, tr('Şablon Uygulama Özeti'), details)

    # ==================== Undo & Reset ====================

    def _on_undo_step(self) -> None:
        if self._is_busy or not self.pipeline.can_undo:
            return
        reverted = self.pipeline.undo()
        self._refresh_pipeline_log()
        if reverted:
            self._refresh_data_view_and_analyze(
                tr('Geri alındı: {} — istatistikler güncelleniyor...', reverted.action_name)
            )

    def _on_reset_pipeline(self) -> None:
        if self._is_busy or not self.pipeline.can_undo:
            return
        reply = QMessageBox.question(
            self,
            tr('Ham Veriye Dön'),
            tr('Uygulanan {} temizleme adımı geri alınıp ham veriye dönülecek.\nDevam etmek istiyor musunuz?', self.pipeline.step_count),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self.pipeline.reset()
        self._refresh_pipeline_log()
        self._refresh_data_view_and_analyze(tr('Ham veriye dönüldü — istatistikler güncelleniyor...'))

    # ==================== Export & HTML Report ====================

    def _default_export_stem(self) -> str:
        if self.current_load:
            stem = os.path.splitext(self.current_load.file_name)[0]
            return f"{stem}_temiz"
        return "temiz_veri"

    def _on_export_csv(self) -> None:
        self._export_data("csv", "CSV", write_csv)

    def _on_export_xlsx(self) -> None:
        self._export_data("xlsx", "Excel", write_xlsx)

    def _export_data(self, extension: str, label: str, write) -> None:
        df = self.pipeline.current_df
        if df is None or self._is_busy:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr('{} olarak dışa aktar', label),
            f"{self._default_export_stem()}.{extension}", tr('{} dosyası (*.{})', label, extension),
        )
        if path:
            self._start_export(path, lambda output, check, progress: write(df, output, check, progress))

    def _start_export(self, path: str, write) -> None:
        def export(check, progress):
            write_atomic(path, lambda output: write(output, check, progress), check)
            return path

        worker = TaskWorker(export, self)
        worker.completed.connect(self._on_export_completed)
        worker.failed.connect(self._on_worker_error)
        self._start_task(worker, tr('Dışa aktarım hazırlanıyor…'))

    def _on_export_completed(self, path: str) -> None:
        self._set_busy(False, tr('Kaydedildi · {}', path))

    def _on_export_html_report(self) -> None:
        report = self.current_report
        if report is None or self._is_busy:
            return
        dataset_name = self.current_load.file_name if self.current_load else tr('Veri Seti')
        stem = os.path.splitext(dataset_name)[0]
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr('Auto-EDA Analiz Raporunu Kaydet'),
            f"{stem}_eda_raporu.html",
            tr('HTML Raporu (*.html)'),
        )
        if not path:
            return
        steps = self.pipeline.steps

        def write(output, check, progress):
            progress(tr('HTML raporu oluşturuluyor…'))
            content = DataAnalyzer.generate_html_report(report, dataset_name=dataset_name, pipeline_steps=steps)
            check()
            output.write_text(content, encoding="utf-8")

        self._start_export(path, write)

    # ==================== Error Handling ====================

    def _on_worker_error(self, error_message: str) -> None:
        self._set_busy(False, tr('Hata: {}', error_message))
        if not self._close_pending:
            QMessageBox.critical(self, tr('İşlem Hatası'), error_message)

    def _on_analysis_failed(self, error_message: str) -> None:
        self._clear_analysis_views(tr('Güncel analiz oluşturulamadı.'))
        self._on_worker_error(error_message)
