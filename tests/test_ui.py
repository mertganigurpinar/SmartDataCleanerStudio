"""Headless regressions for import preview and destructive cleaning."""

from __future__ import annotations

import os
import sqlite3
import tempfile
from threading import Event
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox
import numpy as np
import pandas as pd

from core.worker import TaskWorker
from PyQt6.QtCore import QSettings, Qt
from localization import active_language, preferred_language, set_language, tr
from styles import build_dark_stylesheet
from ui.cleaning_dialogs import CleaningImpactDialog
from ui.import_dialog import ImportDialog
from ui.main_window import MainWindow, Page
from ui.sql_query_dialog import SqlQueryDialog


class DesktopFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def wait_until(self, condition):
        deadline = time.monotonic() + 10
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(15)
        self.assertTrue(condition(), "Timed out waiting for a background UI operation.")

    def test_language_switch_updates_live_workspace_and_preserves_work(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "inventory.csv")
            source.write_text("name,quantity,price\nbolt,4,12\nbolt,4,12\nnut,7,25\n", encoding="utf-8")
            second = Path(folder, "orders.csv")
            second.write_text("id,amount\n1,30\n2,40\n", encoding="utf-8")
            store = QSettings(str(Path(folder, "preferences.ini")), QSettings.Format.IniFormat)
            with patch("localization.language_settings", return_value=store):
                window = MainWindow()
                try:
                    window.resize(900, 620)
                    window.show()
                    window.open_file_path(str(source))
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                    with patch.object(CleaningImpactDialog, "exec", return_value=QDialog.DialogCode.Accepted):
                        window.btn_drop_dups.click()
                        self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                    self.assertEqual(window.pipeline.step_count, 1)
                    window.open_file_path(str(second))
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                    window.dataset_picker.setCurrentIndex(0)
                    window.preview_search.setText("nut")
                    self.wait_until(lambda: window.table_model.visible_rows == 1 and not window._active_workers)
                    window.clean_page_btn.click()
                    window.clean_seg_buttons[1].click()
                    window.chk_missing_all_cols.setChecked(False)
                    window.missing_col_list.item(1).setSelected(True)
                    window.missing_method_combo.setCurrentIndex(window.missing_method_combo.findData("constant"))
                    window.constant_input.setText("42")
                    window.data_splitter.moveSplitter(window.data_splitter.sizes()[0] - 40, 1)
                    window.eda_table.setCurrentCell(1, 0)
                    window.chart_var_list.setCurrentRow(1)
                    window.corr_widget.method_combo.setCurrentIndex(1)
                    pipeline = window.pipeline
                    frame = pipeline.current_df
                    step = pipeline.steps[0]
                    report = window.current_report
                    panel_width = window.data_panel.width()
                    for language, data_label, median, history_text in (
                        ("en", "Data", "Median", "Removed 1 duplicate rows"),
                        ("tr", "Veri", "Medyan", "1 tekrar eden satır silindi"),
                        ("en", "Data", "Median", "Removed 1 duplicate rows"),
                    ):
                        window.language_picker.setCurrentIndex(window.language_picker.findData(language))
                        window.language_picker.activated.emit(window.language_picker.currentIndex())
                        self.assertEqual(active_language(), language)
                        self.assertEqual(preferred_language(), language)
                        self.assertEqual(window.page_buttons[0].text(), data_label)
                        self.assertEqual(window.missing_method_combo.itemText(2), median)
                        self.assertIn(history_text, window.pipeline_list.item(0).text())
                        self.assertIs(window.pipeline, pipeline)
                        self.assertIs(window.pipeline.current_df, frame)
                        self.assertIs(window.pipeline.steps[0], step)
                        self.assertIs(window.current_report, report)
                        self.assertEqual(window._workspace_index, 0)
                        self.assertEqual(len(window._workspace_tables), 2)
                        self.assertEqual(window.preview_search.text(), "nut")
                        self.assertEqual(window.table_model.visible_rows, 1)
                        self.assertEqual(window.data_panel.width(), panel_width)
                        self.assertEqual(window.clean_stack.currentIndex(), 1)
                        self.assertTrue(window.missing_col_list.item(1).isSelected())
                        self.assertEqual(window.missing_method_combo.currentData(), "constant")
                        self.assertEqual(window.constant_input.text(), "42")
                        self.assertEqual(window.eda_table.currentRow(), 1)
                        self.assertEqual(window.chart_var_list.currentRow(), 1)
                        self.assertEqual(window.corr_widget.method_combo.currentData(), "spearman")
                    window.preview_search.clear()
                    window.undo_btn.click()
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                    self.assertEqual(window.pipeline.step_count, 0)
                    self.assertEqual(len(window.pipeline.current_df), 3)
                finally:
                    with patch.object(window, "_confirm_discard_pipeline", return_value=True):
                        window.close()
                    set_language("tr")

                set_language(preferred_language())
                reopened = MainWindow()
                try:
                    self.assertEqual([button.text() for button in reopened.page_buttons],
                                     ["Data", "Analysis", "Tables and SQL"])
                    self.assertEqual(reopened.language_picker.currentData(), "en")
                finally:
                    reopened.close()
                    set_language("tr")

    def test_language_switch_does_not_interrupt_running_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            store = QSettings(str(Path(folder, "preferences.ini")), QSettings.Format.IniFormat)
            release_worker = Event()
            emitted = Event()
            completed = []

            def task(check, progress):
                progress(tr("Dosya analiz ediliyor ve yükleniyor..."))
                emitted.set()
                release_worker.wait(5)
                check()
                return "finished"

            with patch("localization.language_settings", return_value=store):
                window = MainWindow()
                worker = TaskWorker(task, window)
                worker.completed.connect(completed.append)
                try:
                    window._start_task(worker, tr("İstatistikler güncelleniyor..."))
                    self.wait_until(lambda: emitted.is_set() and window.status_label.text().startswith("Dosya"))
                    window.language_picker.setCurrentIndex(window.language_picker.findData("en"))
                    window.language_picker.activated.emit(window.language_picker.currentIndex())
                    self.assertIs(window._operation_worker, worker)
                    self.assertEqual(window.status_label.text(), "Analyzing and loading the file...")
                    self.assertFalse(worker.isInterruptionRequested())
                finally:
                    release_worker.set()
                    self.wait_until(lambda: not window._active_workers)
                    window.close()
                    set_language("tr")
                self.assertEqual(completed, ["finished"])

    def test_wide_columns_scroll_with_cleaning_panel_open_in_both_languages(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "wide.csv")
            first = "measurement_" * 12
            names = [first] + [f"column_{i:02d}_measurement" for i in range(1, 41)]
            source.write_text(",".join(names) + "\n" + ",".join(["1"] * len(names)), encoding="utf-8")
            for language in ("tr", "en"):
                with self.subTest(language=language):
                    set_language(language)
                    window = MainWindow()
                    try:
                        window.setStyleSheet(build_dark_stylesheet())
                        window.resize(900, 620)
                        window.show()
                        window.open_file_path(str(source))
                        self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                        window.clean_page_btn.click()
                        self.app.processEvents()
                        self.assertEqual(window.data_panel.width(), 300)
                        table = window.data_table
                        self.assertGreater(table.columnWidth(0), table.viewport().width())
                        scroll = table.horizontalScrollBar()
                        scroll.setValue(50)
                        self.assertEqual(table.columnViewportPosition(0), -50)
                        scroll.setValue(scroll.maximum())
                        last_cell = window.table_model.index(0, len(names) - 1)
                        self.assertTrue(table.viewport().rect().intersects(table.visualRect(last_cell)))
                        self.assertIn(first, window.missing_col_list.item(0).toolTip())
                        self.assertEqual(window.missing_col_list.horizontalScrollBarPolicy(),
                                         Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                        window.data_splitter.moveSplitter(window.data_splitter.sizes()[0] - 70, 1)
                        window.clean_page_btn.click()
                        self.assertTrue(window.data_panel.isHidden())
                        window.clean_page_btn.click()
                        self.app.processEvents()
                        self.assertEqual(window.data_panel.width(), 370)
                    finally:
                        window.close()
                        set_language("tr")

    def test_narrow_table_columns_fill_the_window_and_keep_small_window_scrolling(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "catalog.csv")
            source.write_text(
                "id,marka,model,donanim,motor,yakit,vites,fiyat,websitesi\n"
                + "1,Marka,Model,Uzun model ve donanım açıklaması,2000,Benzin,Otomatik,100000,"
                + "https://example.com/urunler/araba-modeli/teknik-ozellikler\n",
                encoding="utf-8",
            )
            window = MainWindow()
            table = window.data_table
            try:
                window.resize(1920, 900)
                window.show()
                window.open_file_path(str(source))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.wait_until(lambda: table.horizontalHeader().length() == table.viewport().width())
                self.assertGreater(table.columnWidth(8), table.columnWidth(0))
                self.assertEqual(table.horizontalScrollBar().maximum(), 0)
                window.clean_page_btn.click()
                self.wait_until(lambda: table.horizontalHeader().length() == table.viewport().width())
                window.resize(900, 620)
                self.wait_until(lambda: table.horizontalScrollBar().maximum() > 0)
                table.horizontalScrollBar().setValue(table.horizontalScrollBar().maximum())
                self.assertTrue(table.viewport().rect().intersects(table.visualRect(window.table_model.index(0, 8))))
                window.resize(1920, 900)
                self.wait_until(lambda: table.horizontalHeader().length() == table.viewport().width())
                self.assertTrue(window.data_panel.isVisible())
            finally:
                window.close()

    def test_mysql_table_picker_opens_each_table_in_its_own_workspace_tab(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "magaza.sql")
            source.write_text(
                "-- MySQL dump\nCREATE TABLE `markalar` (`marka` varchar(30)) ENGINE=InnoDB;\n"
                "INSERT INTO `markalar` VALUES ('Örnek');\n"
                "CREATE TABLE `stok` (`adet` int) ENGINE=InnoDB; INSERT INTO `stok` VALUES (12),(24);\n"
                "CREATE TABLE `taslak` (`fiyat` int) ENGINE=InnoDB;\n",
                encoding="utf-8",
            )
            window = MainWindow()
            selection = [("stok", 2), ("taslak", 0), ("markalar", 1)]

            def choose_table(dialog):
                name, count = selection.pop(0)
                dialog.show()
                self.wait_until(dialog.open_btn.isEnabled)
                self.assertEqual([dialog.sheet_combo.itemText(index)
                                  for index in range(dialog.sheet_combo.count())], ["markalar", "stok", "taslak"])
                dialog.sheet_combo.setCurrentIndex(dialog.sheet_combo.findData(name))
                self.wait_until(dialog.open_btn.isEnabled)
                self.assertEqual(dialog.loaded_sheet, name)
                self.assertEqual(dialog.model.rowCount(), count)
                self.assertTrue(dialog._pick_db.isHidden())
                dialog.open_btn.click()
                return dialog.result()

            try:
                window.show()
                with patch.object(ImportDialog, "exec", choose_table):
                    window.open_file_path(str(source))
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                    window.switch_sheet_action.trigger()
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                    window.switch_sheet_action.trigger()
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertFalse(selection)
                self.assertEqual(window.workspace_tabs.count(), 3)
                self.assertEqual([table.source.sheet_name for table in window._workspace_tables],
                                 ["stok", "taslak", "markalar"])
                window.dataset_picker.setCurrentIndex(0)
                self.assertEqual(window.pipeline.current_df["adet"].tolist(), [12, 24])
                window.dataset_picker.setCurrentIndex(1)
                self.assertEqual(window.pipeline.current_df.shape, (0, 1))
                window.dataset_picker.setCurrentIndex(2)
                self.assertEqual(window.pipeline.current_df["marka"].tolist(), ["Örnek"])
            finally:
                window.close()

    def test_mysql_batch_picker_opens_subset_or_all_and_preserves_existing_tabs(self):
        with tempfile.TemporaryDirectory() as folder:
            existing = Path(folder, "existing.csv")
            existing.write_text("name\nEarlier data\n", encoding="utf-8")
            dump = Path(folder, "shop.sql")
            dump.write_text(
                "-- MySQL dump\n"
                "CREATE TABLE customers (name varchar(30)) ENGINE=InnoDB;\n"
                "INSERT INTO customers VALUES ('Örnek');\n"
                "CREATE TABLE orders (code varchar(12)) ENGINE=InnoDB;\n"
                "INSERT INTO orders VALUES ('00123'),('00456');\n"
                "CREATE TABLE draft (id int) ENGINE=InnoDB;\n",
                encoding="utf-8",
            )
            window = MainWindow()
            try:
                window.show()
                window.open_file_path(str(existing))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                previous = window._workspace_tables[0]

                def choose_subset(dialog):
                    dialog.show()
                    self.wait_until(dialog.open_btn.isEnabled)
                    items = {dialog.mysql_table_list.item(i).text(): dialog.mysql_table_list.item(i)
                             for i in range(dialog.mysql_table_list.count())}
                    items["orders"].setCheckState(Qt.CheckState.Checked)
                    dialog.sheet_combo.setCurrentIndex(dialog.sheet_combo.findData("orders"))
                    self.wait_until(dialog.open_btn.isEnabled)
                    dialog.column_combo.setCurrentIndex(dialog.column_combo.findData("code"))
                    dialog.type_combo.setCurrentIndex(dialog.type_combo.findData("number"))
                    self.wait_until(dialog.open_btn.isEnabled)
                    dialog.sheet_combo.setCurrentIndex(dialog.sheet_combo.findData("draft"))
                    self.wait_until(dialog.open_btn.isEnabled)
                    self.assertEqual(dialog.loaded_sheet, "draft")
                    self.assertEqual(dialog.open_btn.text(), "2 tablo aç")
                    dialog.open_btn.click()
                    return dialog.result()

                with patch.object(ImportDialog, "exec", choose_subset):
                    window.open_file_path(str(dump))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertEqual(window.workspace_tabs.count(), 3)
                self.assertIs(window._workspace_tables[0], previous)
                self.assertEqual(window.current_load.sheet_name, "customers")
                self.assertEqual(window._workspace_tables[2].pipeline.current_df["code"].tolist(), [123, 456])

                def choose_all(dialog):
                    dialog.show()
                    self.wait_until(dialog.open_btn.isEnabled)
                    dialog.mysql_select_all_btn.click()
                    self.assertEqual(dialog.open_btn.text(), "3 tablo aç")
                    dialog.mysql_select_all_btn.click()
                    self.assertFalse(dialog.open_btn.isEnabled())
                    dialog.mysql_select_all_btn.click()
                    dialog.open_btn.click()
                    return dialog.result()

                with patch.object(ImportDialog, "exec", choose_all):
                    window.open_file_path(str(dump))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertEqual(window.workspace_tabs.count(), 6)
                self.assertEqual([tab.source.sheet_name for tab in window._workspace_tables[3:]],
                                 ["customers", "draft", "orders"])
                self.assertEqual(window._workspace_tables[4].pipeline.current_df.shape, (0, 1))
                self.assertEqual(window._workspace_tables[5].pipeline.current_df["code"].tolist(), ["00123", "00456"])
            finally:
                window.close()

    def test_import_preview_updates_when_column_type_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "ids.csv")
            source.write_text("Kimlik;Tutar\n00123;42\nNA;10\nNULL;12\nN/A;3\n", encoding="utf-8")
            dialog = ImportDialog(str(source))
            try:
                dialog.show()
                self.wait_until(dialog.open_btn.isEnabled)
                self.assertEqual(dialog.model.index(0, 0).data(), "123")
                dialog.column_combo.setCurrentIndex(dialog.column_combo.findData("Kimlik"))
                dialog.type_combo.setCurrentIndex(dialog.type_combo.findData("text"))
                self.wait_until(dialog.open_btn.isEnabled)
                self.assertEqual(dialog.model.index(0, 0).data(), "00123")
                self.assertEqual([dialog.model.index(row, 0).data() for row in range(1, 4)],
                                 ["NA", "NULL", "N/A"])
                self.assertEqual(dialog.loaded_options.column_types, {"Kimlik": "text"})
            finally:
                dialog.reject()
                self.wait_until(lambda: not dialog.isVisible())

    def test_rejecting_impact_keeps_dataset_and_history(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "duplicates.csv")
            source.write_text("A,B\n1,2\n1,2\n", encoding="utf-8")
            window = MainWindow()
            try:
                window.resize(900, 620)
                window.show()
                window.open_file_path(str(source))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertFalse(window.data_panel.isVisible())
                window.clean_page_btn.click()
                self.assertTrue(window.data_panel.isVisible())

                with patch.object(CleaningImpactDialog, "exec", return_value=QDialog.DialogCode.Rejected) as confirm:
                    window._on_drop_duplicates()
                    self.wait_until(lambda: not window._active_workers and not window._is_busy)
                self.assertEqual(confirm.call_count, 1)
                self.assertEqual(window.pipeline.step_count, 0)
                self.assertEqual(len(window.pipeline.current_df), 2)
            finally:
                window.close()
                self.wait_until(lambda: not window.isVisible())

    def test_sqlite_import_previews_a_query_and_loads_its_result(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "sales.sqlite")
            connection = sqlite3.connect(source)
            try:
                connection.executescript(
                    "CREATE TABLE sales (net INTEGER); INSERT INTO sales VALUES (4), (8);"
                )
            finally:
                connection.close()
            window = MainWindow()
            dialog = ImportDialog(str(source), window)
            try:
                window.show()
                dialog.show()
                self.wait_until(dialog.open_btn.isEnabled)
                self.assertEqual(dialog.sheet_combo.currentText(), "sales")
                dialog._sql_editor.setPlainText("SELECT SUM(net) AS total FROM sales")
                self.wait_until(dialog.open_btn.isEnabled)
                self.assertEqual(dialog.model.index(0, 0).data(), "12")
                window._start_file_load(str(source), dialog.loaded_sheet, options=dialog.loaded_options)
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertEqual(window.pipeline.current_df["total"].tolist(), [12])
                self.assertFalse(window.sql_table_btn.isVisible())
                window.page_buttons[Page.SQL].click()
                self.assertTrue(window.sql_table_btn.isVisible())
                self.assertTrue(window.sql_table_btn.isEnabled())
                self.assertFalse(window.workspace_sql_btn.isEnabled())
            finally:
                dialog.reject()
                self.wait_until(lambda: not dialog.isVisible())
                window.close()
                self.wait_until(lambda: not window.isVisible())

    def test_workspace_example_joins_into_a_new_tab(self):
        window = MainWindow()
        try:
            window.show()
            self.assertEqual(window.main_stack.currentIndex(), Page.DATA)
            self.assertTrue(window.btn_open_sample.isVisible())
            self.assertFalse(window.btn_open_workspace_sample.isVisible())
            window.page_buttons[Page.SQL].click()
            self.assertTrue(window.btn_open_workspace_sample.isVisible())
            window.btn_open_workspace_sample.click()
            self.wait_until(lambda: window.workspace_tabs.count() == 2 and not window._active_workers)
            self.assertEqual([window.workspace_tabs.tabText(i) for i in range(2)], ["customers", "orders"])
            self.assertFalse(window.btn_open_workspace_sample.isVisible())
            self.assertEqual(len(window.pipeline.current_df), 4)
            original_query = window._ask_sql_query

            def use_example(title, note, query, tables):
                self.assertIn('LEFT JOIN "orders"', query)
                self.assertEqual(set(tables), {"customers", "orders"})
                return query

            with patch.object(window, "_ask_sql_query", side_effect=use_example):
                window.workspace_sql_btn.click()
                self.wait_until(lambda: window.workspace_tabs.count() == 3 and not window._active_workers)
            self.assertEqual(window.pipeline.current_df["toplam_tutar"].tolist(), [1050, 400, 320, 0])
            self.assertEqual(window.current_load.file_type, "workspace")
            self.assertEqual(window._ask_sql_query, original_query)
            self.assertEqual(window.main_stack.currentIndex(), Page.SQL)
            self.assertEqual(window.workspace_preview_model.rowCount(), 4)

            window.edit_workspace_table_btn.click()
            self.assertEqual(window.main_stack.currentIndex(), Page.DATA)
            self.assertEqual(window.dataset_picker.currentIndex(), 2)
            self.assertFalse(window.workspace_sql_btn.isVisible())
            self.assertFalse(window.data_panel.isVisible())
            self.assertEqual(window.table_model.rowCount(), 4)

            window.dataset_picker.setCurrentIndex(1)
            self.wait_until(lambda: not window._active_workers and not window._is_busy)
            self.assertEqual(len(window.pipeline.current_df), 5)
            window.page_buttons[Page.SQL].click()
            self.assertEqual(window.workspace_tabs.currentIndex(), 1)
            window.workspace_tabs.tabCloseRequested.emit(0)
            self.assertEqual(window.workspace_tabs.currentIndex(), 0)
            self.assertEqual(window.workspace_tabs.tabText(0), "orders")
            self.assertEqual(len(window.pipeline.current_df), 5)
        finally:
            window.close()

    def test_workspace_sample_button_returns_only_when_no_data_is_open(self):
        window = MainWindow()
        try:
            window.show()
            window.page_buttons[Page.SQL].click()
            self.assertTrue(window.btn_open_workspace_sample.isVisible())
            window._on_open_sample_dataset()
            self.assertTrue(window._is_busy)
            self.assertFalse(window.btn_open_workspace_sample.isVisible())
            self.wait_until(lambda: not window._active_workers and window.current_report is not None)
            self.assertEqual(window.current_load.file_name, "sample_data.csv")
            self.assertFalse(window.btn_open_workspace_sample.isVisible())
            window.page_buttons[Page.ANALYSIS].click()
            window.page_buttons[Page.SQL].click()
            self.assertFalse(window.btn_open_workspace_sample.isVisible())
            window._on_close_file()
            window.page_buttons[Page.SQL].click()
            self.assertTrue(window.btn_open_workspace_sample.isVisible())
        finally:
            window.close()

    def test_batch_mysql_joins_preview_and_open_independent_result_tabs(self):
        source = Path(__file__).resolve().parents[1] / "workspace_examples" / "mysql_sales.sql"
        window = MainWindow()
        join = (
            "SELECT m.ad, s.siparis_id, s.tutar "
            "FROM musteriler AS m {kind} JOIN siparisler AS s ON m.musteri_id = s.musteri_id "
            "ORDER BY m.musteri_id, s.siparis_id"
        )
        try:
            window.show()

            def select_all(dialog):
                dialog.show()
                self.wait_until(dialog.open_btn.isEnabled)
                dialog.mysql_select_all_btn.click()
                dialog.open_btn.click()
                return dialog.result()

            with patch.object(ImportDialog, "exec", select_all):
                window.open_file_path(str(source))
            self.wait_until(lambda: not window._active_workers and window.current_report is not None)
            sources = tuple(window._workspace_tables)
            self.assertEqual([table.name for table in sources], ["musteriler", "siparisler"])
            original_frames = [table.pipeline.current_df.copy(deep=True) for table in sources]
            window.page_buttons[Page.SQL].click()

            for kind, expected in (("INNER", ["Ada", "Ada", "Deniz"]), ("LEFT", ["Ada", "Ada", "Deniz", "Ece"])):
                def preview_and_run(dialog):
                    dialog.show()
                    self.assertGreaterEqual(dialog.schema.topLevelItemCount(), 2)
                    dialog.editor.setPlainText(join.format(kind=kind))
                    dialog.preview_button.click()
                    self.wait_until(lambda: dialog.run_button.isEnabled() and dialog.preview_model.rowCount() > 0)
                    self.assertEqual(dialog.preview_model.rowCount(), len(expected))
                    self.assertEqual(dialog.preview_model.index(0, 1).data(), "9007199254740993")
                    self.assertTrue(dialog.result_tabs.isTabVisible(dialog._join_tab_index))
                    self.assertIn("1 eşleşmeyen satır", dialog.join_counts[0].text())
                    self.assertIn("0 eşleşmeyen satır", dialog.join_counts[1].text())
                    self.assertEqual(dialog.join_keys_model.rowCount(), 1)
                    self.assertEqual(dialog.join_keys_model.index(0, 1).data(), "musteri_id = 1")
                    self.assertEqual(dialog.join_keys_model.index(0, 3).data(), "2")
                    dialog.run_button.click()
                    return dialog.result()

                with patch.object(SqlQueryDialog, "exec", preview_and_run):
                    window.workspace_sql_btn.click()
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                result = window.pipeline.current_df
                self.assertEqual(result["ad"].tolist(), expected)
                self.assertEqual(int(result["siparis_id"].iloc[0]), 9007199254740993)
                if kind == "LEFT":
                    self.assertTrue(pd.isna(result["siparis_id"].iloc[-1]))
                self.assertEqual(window.current_load.file_type, "workspace")
                self.assertEqual(window.workspace_tabs.currentIndex(), window.workspace_tabs.count() - 1)
                self.assertEqual(window.main_stack.currentIndex(), Page.SQL)

            self.assertEqual([window.workspace_tabs.tabText(i) for i in range(2, 4)],
                             ["sorgu_sonucu", "sorgu_sonucu_2"])
            for index, original in enumerate(original_frames):
                self.assertIs(window._workspace_tables[index], sources[index])
                pd.testing.assert_frame_equal(sources[index].pipeline.current_df, original)
        finally:
            window.close()
            self.wait_until(lambda: not window.isVisible())

    def test_cleaning_history_and_analysis_have_independent_views(self):
        window = MainWindow()
        try:
            window.resize(900, 620)
            window.show()
            window.btn_open_sample.click()
            self.wait_until(lambda: not window._active_workers and window.current_report is not None)
            self.assertTrue(window.data_table.isVisible())
            self.assertFalse(window.data_panel.isVisible())
            self.assertFalse(window.eda_table.isVisible())
            self.assertFalse(window.btn_apply_recipe.isVisible())

            window.clean_page_btn.click()
            self.assertTrue(window.btn_drop_dups.isVisible())
            self.assertFalse(window.btn_apply_recipe.isVisible())
            window.history_page_btn.click()
            self.assertTrue(window.btn_apply_recipe.isVisible())
            self.assertFalse(window.btn_drop_dups.isVisible())
            window.history_page_btn.click()
            self.assertFalse(window.data_panel.isVisible())

            window.page_buttons[Page.ANALYSIS].click()
            self.assertTrue(window.eda_table.isVisible())
            self.assertFalse(window.data_table.isVisible())
            self.assertFalse(window.clean_page_btn.isVisible())
            window.eda_table.cellDoubleClicked.emit(0, 0)
            self.assertTrue(window.var_chart_widget.isVisible())
            window._focus_preview_search()
            self.assertEqual(window.main_stack.currentIndex(), Page.DATA)
            self.assertTrue(window.data_table.isVisible())
            self.assertFalse(window.data_panel.isVisible())
        finally:
            window.close()
            self.wait_until(lambda: not window.isVisible())

    def test_analysis_notes_follow_selected_column_and_charts_use_horizontal_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder, "rapor.csv")
            dataset.write_text("Tutar,Adet,Şehir\n2,6,Ankara\n3,5,Ankara\n4,4,İzmir\n5,3,İzmir\n80,1,Ankara\n",
                               encoding="utf-8")
            window = MainWindow()
            try:
                window.resize(900, 620)
                window.show()
                window.open_file_path(str(dataset))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                window.page_buttons[Page.ANALYSIS].click()
                self.assertIn("çarpıklık", window.table_note.comment.text())
                window.eda_table.setCurrentCell(2, 0)
                self.assertIn("“Ankara”", window.column_note.comment.text())
                window.eda_table.setCurrentCell(0, 0)
                self.assertIn("sağa çarpık", window.column_note.comment.text())
                window.eda_table.cellDoubleClicked.emit(0, 0)
                chart = window.var_chart_widget
                self.assertIn("sağa çarpık", chart.note.comment.text())
                labels = {ax.get_ylabel(): ax.yaxis.label.get_rotation() for ax in chart.figure.axes}
                self.assertEqual(labels, {"Frekans": 0.0, "Değer": 0.0, "Yoğunluk (KDE)": 0.0})
                legend = chart.figure.legends[0]
                renderer = chart.canvas.get_renderer()
                self.assertLess(legend.get_window_extent(renderer).y1, chart.figure.axes[0].bbox.y0)

                window.analysis_buttons[2].click()
                heatmap = window.corr_widget
                self.assertIn("“Tutar” ile “Adet”", heatmap.note.comment.text())
                pearson = heatmap.note.comment.text()
                heatmap.method_combo.setCurrentIndex(1)
                self.assertNotEqual(heatmap.note.comment.text(), pearson)
                self.assertIn("-1,00", heatmap.note.comment.text())
            finally:
                window.close()
                self.wait_until(lambda: not window.isVisible())

    def test_long_chart_title_fits_and_full_name_is_accessible(self):
        name = "W" * 65 + " — aylık ölçüm"
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder, "olcum.csv")
            pd.DataFrame({name: [1, 2, 5, 6], "Adet": [4, 5, 7, 8]}).to_csv(dataset, index=False)
            window = MainWindow()
            try:
                window.resize(900, 620)
                window.show()
                window.open_file_path(str(dataset))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                window.page_buttons[Page.ANALYSIS].click()
                self.assertIn(name, window.eda_table.item(0, 0).toolTip())
                window.eda_table.cellDoubleClicked.emit(0, 0)
                QTest.qWait(40)
                title = window.var_chart_widget.title_label
                self.assertIn(name, title.toolTip())
                self.assertIn("…", title.text())
                self.assertLessEqual(title.fontMetrics().horizontalAdvance(title.text()), title.width() + 1)
            finally:
                window.close()
                self.wait_until(lambda: not window.isVisible())

    def test_category_labels_with_same_prefix_are_distinguishable(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder, "kategoriler.csv")
            categories = [f"İstanbul Avrupa Bölgesi Satış Ürün Grubu {i:02}" for i in range(1, 18)]
            pd.DataFrame({"Kategori": [name for i, name in enumerate(categories) for _ in range(20 - i)]}
                         ).to_csv(dataset, index=False)
            window = MainWindow()
            try:
                window.resize(900, 620)
                window.show()
                window.open_file_path(str(dataset))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                window.page_buttons[Page.ANALYSIS].click()
                window.analysis_buttons[1].click()
                chart = window.var_chart_widget
                labels = [tick.get_text() for tick in chart.figure.axes[0].get_yticklabels()]
                self.assertEqual(len(set(labels)), 15)
                self.assertCountEqual([" ".join(label.split()) for label in labels], categories[:15])
                self.wait_until(lambda: chart.chart_scroll.verticalScrollBar().maximum() > 0)
            finally:
                window.close()
                self.wait_until(lambda: not window.isVisible())

    def test_dense_heatmap_reflows_after_window_shrinks(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder, "matris.csv")
            names = [f"WWWWWWWWWWWWWWWWWWWWWWWWWWWWWWW{i:02}" for i in range(1, 17)]
            sample = np.random.default_rng(24041).normal(size=(120, len(names)))
            pd.DataFrame(sample, columns=names).to_csv(dataset, index=False)
            window = MainWindow()
            try:
                window.resize(1440, 900)
                window.show()
                window.open_file_path(str(dataset))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                window.page_buttons[Page.ANALYSIS].click()
                window.analysis_buttons[2].click()
                chart = window.corr_widget
                self.wait_until(lambda: len(chart.figure.axes) == 2 and len(chart.figure.axes[0].texts) == 256)
                original = chart.figure.axes[0]
                window.resize(900, 620)
                self.wait_until(lambda: chart.figure.axes and chart.figure.axes[0] is not original
                                and not chart._resize_timer.isActive())
                axes = chart.figure.axes[0]
                row_labels = [label.get_text() for label in axes.get_yticklabels()]
                column_labels = [label.get_text() for label in axes.get_xticklabels()]
                self.assertEqual(len(row_labels), len(set(row_labels)))
                self.assertEqual(len(column_labels), len(set(column_labels)))
                bounds = chart.figure.bbox
                renderer = chart.canvas.get_renderer()
                x_bounds = [label.get_window_extent(renderer) for label in axes.get_xticklabels()]
                self.assertTrue(all(left.x1 <= right.x0 for left, right in zip(x_bounds, x_bounds[1:])))
                y_bounds = [label.get_window_extent(renderer) for label in reversed(axes.get_yticklabels())]
                self.assertTrue(all(lower.y1 <= upper.y0 for lower, upper in zip(y_bounds, y_bounds[1:])))
                for label in (axes.title, *axes.get_xticklabels(), *axes.get_yticklabels()):
                    box = label.get_window_extent(renderer)
                    self.assertGreaterEqual(box.x0, bounds.x0 - 1, label.get_text())
                    self.assertGreaterEqual(box.y0, bounds.y0 - 1, label.get_text())
                    self.assertLessEqual(box.x1, bounds.x1 + 1, label.get_text())
                    self.assertLessEqual(box.y1, bounds.y1 + 1, label.get_text())
            finally:
                window.close()
                self.wait_until(lambda: not window.isVisible())

    def test_sql_editor_preview_is_bounded_and_invalidated_after_edits(self):
        table = pd.DataFrame({"tutar": range(75)})
        dialog = SqlQueryDialog("SQL", "", "SELECT tutar FROM veri ORDER BY tutar", {"veri": table})
        try:
            dialog.show()
            dialog.preview_button.click()
            self.wait_until(lambda: dialog._worker is None)
            self.assertEqual(dialog.preview_model.rowCount(), 50)
            self.assertIn("İlk 50", dialog.preview_status.text())
            self.assertEqual(len(table), 75)
            dialog.editor.setPlainText("SELECT tutar FROM veri WHERE tutar < 3 ORDER BY tutar")
            self.assertEqual(dialog.preview_model.rowCount(), 0)
            dialog.preview_button.click()
            self.wait_until(lambda: dialog._worker is None)
            self.assertEqual(dialog.preview_model.rowCount(), 3)
            self.assertEqual(dialog.preview_model.index(2, 0).data(), "2")
        finally:
            dialog.reject()
            self.wait_until(lambda: not dialog.isVisible())

    def test_sql_editor_inserts_quoted_columns_and_roundtrips_files(self):
        frame = pd.DataFrame({'satış "tutarı"': [5]})
        dialog = SqlQueryDialog("SQL", "", "", {"siparişler": frame})
        try:
            column = dialog.schema.topLevelItem(0).child(0)
            dialog.schema.itemDoubleClicked.emit(column, 0)
            self.assertEqual(dialog.query, '"siparişler"."satış ""tutarı"""')
            query = 'SELECT * FROM "siparişler";'
            dialog.editor.setPlainText(query)
            with tempfile.TemporaryDirectory() as folder:
                target = Path(folder, "örnek")
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                    dialog.save_button.click()
                sql_path = target.with_suffix(".sql")
                self.assertEqual(sql_path.read_text(encoding="utf-8"), query + "\n")
                dialog.editor.clear()
                with patch.object(QFileDialog, "getOpenFileName", return_value=(str(sql_path), "")):
                    dialog.open_button.click()
                self.assertEqual(dialog.query, query)
        finally:
            dialog.reject()

    def test_workspace_keeps_each_tables_history_and_report(self):
        with tempfile.TemporaryDirectory() as folder:
            left = Path(folder, "dosya.csv")
            right = Path(folder, "dosya.json")
            left.write_text("id\n1\n1\n2\n", encoding="utf-8")
            right.write_text('[{"id":7}]', encoding="utf-8")
            window = MainWindow()
            try:
                window.show()
                window.open_file_path(str(left))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                with patch.object(CleaningImpactDialog, "exec", return_value=QDialog.DialogCode.Accepted):
                    window._on_drop_duplicates()
                    self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                report = window.current_report
                window.open_file_path(str(right))
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertEqual(window.workspace_tabs.tabText(1), "dosya_2")
                self.assertEqual(window.pipeline.step_count, 0)
                window.workspace_tabs.setCurrentIndex(0)
                self.assertIs(window.current_report, report)
                self.assertEqual(window.pipeline.step_count, 1)
                self.assertEqual(window.pipeline.current_df["id"].tolist(), [1, 2])
                window._on_undo_step()
                self.wait_until(lambda: not window._active_workers and window.current_report is not None)
                self.assertEqual(window.pipeline.current_df["id"].tolist(), [1, 1, 2])
                window.workspace_tabs.setCurrentIndex(1)
                self.assertEqual(window.pipeline.current_df["id"].tolist(), [7])
            finally:
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    window.close()
                    self.wait_until(lambda: not window.isVisible())
