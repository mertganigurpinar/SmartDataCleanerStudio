"""Cancellable table search and atomic export operations."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font


# Excel stores at most 15 significant digits in a numeric cell.
EXCEL_INTEGER_TEXT_THRESHOLD = 10 ** 15


class OperationCancelled(Exception):
    pass


def normalize_search_text(text: str) -> str:
    return text.replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")


def matching_rows(
    df: pd.DataFrame, query: str, checkpoint: Callable[[], None] = lambda: None,
) -> np.ndarray:
    query = normalize_search_text(query.strip())
    if not query:
        return np.arange(len(df), dtype=np.intp)

    mask = np.zeros(len(df), dtype=bool)
    for start in range(0, len(df), 25_000):
        rows = df.iloc[start:start + 25_000]
        matches = mask[start:start + len(rows)]
        for _, column in rows.items():
            checkpoint()
            text = (
                column.astype("string").str.replace("İ", "i", regex=False)
                .str.replace("I", "ı", regex=False).str.lower().str.replace("\u0307", "", regex=False)
            )
            matches |= text.str.contains(query, regex=False, na=False).to_numpy(dtype=bool)
            if matches.all():
                break
    return np.flatnonzero(mask)


def write_atomic(path: str, write: Callable[[Path], None], checkpoint: Callable[[], None]) -> None:
    target = Path(path)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".data-cleaner-") as folder:
        output = Path(folder) / target.name
        checkpoint()
        write(output)
        checkpoint()
        os.replace(output, target)


def write_csv(df: pd.DataFrame, path: Path, checkpoint, progress) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        df.head(0).to_csv(stream, index=False)
        for start in range(0, len(df), 20_000):
            checkpoint()
            stop = min(start + 20_000, len(df))
            df.iloc[start:stop].to_csv(stream, index=False, header=False)
            progress(f"CSV yazılıyor · {stop:,} / {len(df):,} satır")


def write_xlsx(df: pd.DataFrame, path: Path, checkpoint, progress) -> None:
    if len(df) >= 1_048_576 or len(df.columns) > 16_384:
        raise ValueError("Veri Excel sayfa sınırını aşıyor. CSV biçimini seçebilirsiniz.")
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Veri")
    sheet.freeze_panes = "A2"

    def cell(value, header=False):
        if pd.isna(value):
            return None
        if isinstance(value, (int, np.integer)) and abs(int(value)) >= EXCEL_INTEGER_TEXT_THRESHOLD:
            value = str(value)
        if isinstance(value, pd.Timestamp):
            value = value.to_pydatetime(warn=False)
        if getattr(value, "tzinfo", None) is not None:
            value = value.isoformat()
        if isinstance(value, (float, np.floating)) and not np.isfinite(value):
            value = str(value)
        if header or (isinstance(value, str) and value.startswith(("=", "#"))):
            item = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                item.data_type = "s"
            if header:
                item.font = Font(bold=True)
            return item
        return value

    try:
        sheet.append([cell(name, header=True) for name in df.columns])
        for index, row in enumerate(df.itertuples(index=False, name=None)):
            if index % 1024 == 0:
                checkpoint()
                progress(f"Excel yazılıyor · {index:,} / {len(df):,} satır")
            sheet.append(cell(value) for value in row)
        checkpoint()
        workbook.save(path)
    finally:
        if not sheet.closed:
            sheet.close()
        # A cancelled write-only workbook can still own its temporary XML file.
        if sheet._writer is not None and os.path.exists(sheet._writer.out):
            sheet._writer.cleanup()
        workbook.close()
