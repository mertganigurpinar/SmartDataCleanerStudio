"""QThread workers for non-blocking file loading, Auto-EDA, cleaning, and recipe execution."""

from __future__ import annotations

from typing import Any, Callable, Optional

import pandas as pd
from PyQt6.QtCore import QThread, pyqtSignal

from core.analyzer import DataAnalyzer
from core.data_loader import DataLoader, ImportOptions, LoadResult
from core.jobs import OperationCancelled
from core.recipe_manager import (
    RecipeValidationResult,
    execute_validated_recipe,
)
from localization import tr


class FileLoadWorker(QThread):
    """Loads CSV or Excel files asynchronously with encoding/delimiter auto-detection."""

    progress = pyqtSignal(object)
    completed = pyqtSignal(object)  # LoadResult
    sheets_found = pyqtSignal(str, object)  # file path, list of sheet names
    failed = pyqtSignal(str)

    def __init__(
        self, file_path: str, sheet_name: Optional[str] = None, parent=None,
        *, choose_excel_sheet: bool = False, options: Optional[ImportOptions] = None,
    ) -> None:
        super().__init__(parent)
        self._file_path = file_path
        self._sheet_name = sheet_name
        self._choose_excel_sheet = choose_excel_sheet
        self._options = options

    def run(self) -> None:
        try:
            self.progress.emit(tr("Dosya analiz ediliyor ve yükleniyor..."))
            if self._choose_excel_sheet:
                sheets = DataLoader.get_excel_sheet_names(self._file_path)
                if len(sheets) > 1:
                    self.sheets_found.emit(self._file_path, sheets)
                    return
            result: LoadResult = DataLoader.load_file(
                self._file_path, sheet_name=self._sheet_name, options=self._options
            )
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class TaskWorker(QThread):
    progress = pyqtSignal(object)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, task, parent=None) -> None:
        super().__init__(parent)
        self._task = task

    def checkpoint(self) -> None:
        if self.isInterruptionRequested():
            raise OperationCancelled

    def run(self) -> None:
        try:
            self.checkpoint()
            self.completed.emit(self._task(self.checkpoint, self.progress.emit))
        except OperationCancelled:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class AnalysisWorker(TaskWorker):
    def __init__(self, df: pd.DataFrame, parent=None) -> None:
        super().__init__(lambda check, progress: DataAnalyzer.analyze(df, checkpoint=check, progress=progress), parent)


class CleaningWorker(TaskWorker):
    """Executes cleaning operations (including KNNImputer) off the UI thread."""

    def __init__(
        self,
        func: Callable[..., tuple[pd.DataFrame, dict[str, Any]]],
        df: pd.DataFrame,
        status_message: str = "Veri temizleme uygulanıyor...",
        parent=None,
        **kwargs: Any,
    ) -> None:
        def clean(check, progress):
            progress(status_message)
            result = func(df, checkpoint=check, **kwargs)
            check()
            return result

        super().__init__(clean, parent)


class RecipeWorker(TaskWorker):
    def __init__(
        self,
        df: pd.DataFrame,
        validation: RecipeValidationResult,
        parent=None,
    ) -> None:
        super().__init__(
            lambda check, progress: execute_validated_recipe(
                df, validation, progress_callback=progress, checkpoint=check
            ),
            parent,
        )
