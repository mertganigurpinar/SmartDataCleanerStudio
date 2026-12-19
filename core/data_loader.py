"""Load tabular data with a shared preview and normalization flow."""

from __future__ import annotations

import codecs
import csv
import os
import re
import warnings
from contextlib import closing
from dataclasses import dataclass, field
from typing import Any, Optional

import chardet
import pandas as pd

from core.structured_source import SQLITE_EXTENSIONS, SQL_EXTENSIONS, read_mysql_tables, read_records, read_sql_source
from core.mysql_dump import MySQLDumpError
from localization import tr

EXCEL_EXTENSIONS = (".xlsx", ".xls")
RECORD_FORMATS = {".json": "json", ".jsonl": "jsonl", ".ndjson": "jsonl", ".parquet": "parquet"}
SUPPORTED_EXTENSIONS = {".csv", *EXCEL_EXTENSIONS, *RECORD_FORMATS, *SQL_EXTENSIONS}
CANDIDATE_DELIMITERS = [",", ";", "\t", "|"]
TURKISH_FALLBACK_ENCODINGS = ["utf-8-sig", "utf-8", "cp1254", "iso-8859-9", "latin-1"]

# Turkish-style numbers: "1.234,50", "980,25", "-0,5" (comma is the decimal separator)
_DECIMAL_COMMA_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?$")
_DAY_FIRST_DATE_RE = r"^(\d{1,2})[./-](0?[1-9]|1[0-2])[./-](\d{4})(?=$|[ T])"
_DAY_FIRST_DATE_REPLACEMENT = r"\3-\2-\1"

# Keep the usual CSV/Excel missing markers in automatic, numeric and date columns.
# Pandas applies its defaults to every column, so text overrides need per-column values.
DEFAULT_MISSING_MARKERS = (
    "", "#N/A", "#N/A N/A", "#NA", "-1.#IND", "-1.#QNAN", "-NaN", "-nan",
    "1.#IND", "1.#QNAN", "<NA>", "N/A", "NA", "NULL", "NaN", "None", "n/a", "nan", "null",
)

def convert_decimal_comma_series(series: pd.Series) -> pd.Series:
    """Convert '1.234,50' style text to float. Expression is mirrored by the code generator."""
    return pd.to_numeric(
        series.astype(str)
        .str.strip()
        .str.replace(".", "", regex=False)
        .str.replace(",", ".", regex=False),
        errors="coerce",
    )


def normalize_column_names(columns) -> list[str]:
    """Ensure all column names are unique non-empty stripped strings."""
    bases = [
        ("" if col is None else str(col).strip()) or f"Sütun_{idx + 1}"
        for idx, col in enumerate(columns)
    ]
    reserved = set(bases)
    suffixes: dict[str, int] = {}
    new_cols: list[str] = []
    for base in bases:
        name = base
        if base in suffixes:
            suffix = suffixes[base]
            while f"{base}_{suffix}" in reserved:
                suffix += 1
            name = f"{base}_{suffix}"
            reserved.add(name)
            suffixes[base] = suffix + 1
        else:
            suffixes[base] = 1
        new_cols.append(name)
    return new_cols


def find_decimal_comma_columns(df: pd.DataFrame, exclude: Optional[dict[str, str]] = None) -> list[str]:
    """Detect text columns that hold Turkish-formatted numbers (decimal comma)."""
    found: list[str] = []
    for col in df.columns:
        if exclude and col in exclude:
            continue
        series = df[col]
        if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
            continue
        non_null = series.dropna()
        if non_null.empty:
            continue
        text = non_null.astype(str).str.strip()
        text = text[text != ""]
        if text.empty:
            continue
        if text.str.contains(",", regex=False).any() and text.str.match(_DECIMAL_COMMA_RE).all():
            found.append(str(col))
    return found


@dataclass
class ImportOptions:
    encoding: Optional[str] = None
    delimiter: Optional[str] = None
    column_types: dict[str, str] = field(default_factory=dict)
    sql_query: Optional[str] = None
    sqlite_database: Optional[str] = None


def _import_column_options(columns, column_types: dict[str, str]) -> dict[str, Any]:
    overrides = {
        raw: column_types[normalized]
        for raw, normalized in zip(columns, normalize_column_names(columns))
        if normalized in column_types
    }
    settings: dict[str, Any] = {"dtype": dict.fromkeys(overrides, "string")}
    text_columns = {raw for raw, kind in overrides.items() if kind == "text"}
    if text_columns:
        settings["keep_default_na"] = False
        settings["na_values"] = {
            raw: ("",) if raw in text_columns else DEFAULT_MISSING_MARKERS
            for raw in columns
        }
    return settings


def parse_date_series(series: pd.Series, *, errors: str = "raise") -> pd.Series:
    """Read date text with the same day-first rules used by import and analysis."""
    dates = series.astype("string").str.strip().str.replace(
        _DAY_FIRST_DATE_RE, _DAY_FIRST_DATE_REPLACEMENT, regex=True
    )
    try:
        return pd.to_datetime(dates, format="mixed", errors=errors)
    except ValueError:
        if errors != "coerce":
            raise
        return pd.to_datetime(dates, format="mixed", errors=errors, utc=True)


def apply_import_types(df: pd.DataFrame, column_types: dict[str, str]) -> None:
    for column, kind in column_types.items():
        if column not in df.columns:
            raise ValueError(tr('Türü seçilen sütun bulunamadı: {}', column))
        try:
            if kind == "text":
                df[column] = df[column].astype("string")
            elif kind == "number":
                series = df[column].astype("string").str.strip()
                locale_mask = series.str.contains(",", regex=False, na=False)
                locale_values = series.loc[locale_mask]
                if not locale_values.str.fullmatch(_DECIMAL_COMMA_RE).all():
                    raise ValueError(tr('Ondalık virgül biçimi geçersiz.'))
                series.loc[locale_mask] = locale_values.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
                df[column] = pd.to_numeric(series.replace("", pd.NA), errors="raise")
            elif kind == "date":
                df[column] = parse_date_series(df[column])
            else:
                raise ValueError(tr('Desteklenmeyen sütun türü.'))
        except (ValueError, TypeError) as exc:
            raise ValueError(tr("'{}' sütunu seçilen türe dönüştürülemedi. {}", column, exc)) from exc


@dataclass
class LoadResult:
    """Container for loaded DataFrame and detected file metadata."""

    df: pd.DataFrame
    file_path: str
    file_type: str
    encoding: Optional[str] = None
    delimiter: Optional[str] = None
    sheet_name: Optional[str] = None
    sheet_names: list[str] = field(default_factory=list)
    decimal_comma_columns: list[str] = field(default_factory=list)
    columns_renamed: bool = False
    infinite_replaced: bool = False
    import_types: dict[str, str] = field(default_factory=dict)
    read_dtypes: dict[Any, str] = field(default_factory=dict)
    sql_query: Optional[str] = None
    sqlite_database: Optional[str] = None
    sql_dialect: Optional[str] = None

    @property
    def file_name(self) -> str:
        return os.path.basename(self.file_path)

    def metadata_summary(self, separator: str = " | ") -> str:
        if self.file_type == "csv":
            delim_label = {
                ",": tr('Virgül (,)'),
                ";": tr('Noktalı Virgül (;)'),
                "\t": tr("Sekme (TAB)"),
                "|": tr('Dikey çizgi (|)'),
            }.get(self.delimiter or ",", repr(self.delimiter))
            return tr('{}{}{}{}{}', 'CSV', separator, tr('Kodlama: {}', self.encoding or tr("bilinmiyor")),
                      separator, tr('Ayraç: {}', delim_label))
        if self.file_type in ("sqlite", "sql"):
            label = "SQLite" if self.file_type == "sqlite" or self.sqlite_database else tr('SQLite veri dökümü')
            if self.sql_dialect == "mysql":
                label = tr('MySQL veri dökümü')
            detail = tr("Tablo: {}", self.sheet_name) if self.sheet_name is not None else tr("Sorgu sonucu")
            return tr('{}{}{}', label, separator, detail)
        if self.file_type == "excel":
            if self.sheet_name:
                return tr('{}{}{}', 'Excel', separator, tr('Sayfa: {}', self.sheet_name))
            return "Excel"
        if self.file_type == "workspace":
            return tr('{}{}{}', tr('Çalışma alanı'), separator, tr('SQL sonucu'))
        return {"json": "JSON", "jsonl": "JSON Lines", "parquet": "Parquet"}[self.file_type]


class DataLoader:
    """Handles smart loading of CSV and Excel datasets."""

    SAMPLE_BYTES = 256 * 1024  # 256 KB sample for fast, accurate detection

    @staticmethod
    def is_supported_file(file_path: str) -> bool:
        ext = os.path.splitext(file_path)[1].lower()
        return ext in SUPPORTED_EXTENSIONS

    @staticmethod
    def detect_encoding(file_path: str) -> str:
        """Detect CSV file encoding using BOM checks and chardet with Turkish fallbacks."""
        with open(file_path, "rb") as f:
            raw = f.read(DataLoader.SAMPLE_BYTES)

        if not raw:
            return "utf-8"

        # 1. Explicit BOM detection first
        if raw.startswith(codecs.BOM_UTF8):
            return "utf-8-sig"
        if raw.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            return "utf-32"
        if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return "utf-16"

        # 1b. Strict UTF-8 check. The sample may cut a multi-byte character in half, so use an
        # incremental decoder (final=False). Valid multi-byte UTF-8 is practically never produced
        # by accident in cp1254/iso-8859-9 text, so a clean pass is conclusive.
        try:
            codecs.getincrementaldecoder("utf-8")(errors="strict").decode(raw, final=False)
            return "utf-8"
        except UnicodeDecodeError:
            pass

        # 2. chardet statistical detection
        detected = chardet.detect(raw) or {}
        enc = (detected.get("encoding") or "").strip().lower()

        # Normalize common encoding aliases
        alias_map = {
            "utf-8-sig": "utf-8-sig",
            "utf8": "utf-8",
            "utf-8": "utf-8",
            "ascii": "utf-8",
            "windows-1254": "cp1254",
            "cp1254": "cp1254",
            "iso-8859-9": "iso-8859-9",
            "latin5": "iso-8859-9",
        }
        normalized = alias_map.get(enc, enc)

        # If chardet detected a Turkish-specific encoding, trust it
        if normalized in ("cp1254", "iso-8859-9"):
            return normalized

        # For Windows Turkish CSVs, chardet sometimes mistakes cp1254 for iso-8859-1/windows-1252
        if normalized in ("iso-8859-1", "windows-1252", "latin-1"):
            try:
                text_tr = raw.decode("cp1254")
                if any(ch in text_tr for ch in "ğĞşŞıİçÇöÖüÜ"):
                    return "cp1254"
            except UnicodeDecodeError:
                pass

        # Verify detected encoding decodes cleanly
        if normalized:
            try:
                raw.decode(normalized)
                return normalized
            except (UnicodeDecodeError, LookupError):
                pass

        # Fallback sequence prioritizing Turkish encodings
        for fallback in TURKISH_FALLBACK_ENCODINGS:
            try:
                raw.decode(fallback)
                return fallback
            except UnicodeDecodeError:
                continue

        return "latin-1"

    @staticmethod
    def detect_delimiter(file_path: str, encoding: str) -> str:
        """Detect a supported CSV delimiter using csv.Sniffer with heuristic fallback."""
        sample_lines: list[str] = []
        with open(file_path, "r", encoding=encoding, errors="replace", newline="") as f:
            for _ in range(40):
                line = f.readline()
                if not line:
                    break
                if line.strip():
                    sample_lines.append(line)

        if not sample_lines:
            return ","

        sample_text = "".join(sample_lines)

        # Primary: csv.Sniffer
        try:
            dialect = csv.Sniffer().sniff(sample_text, delimiters="".join(CANDIDATE_DELIMITERS))
            if dialect.delimiter in CANDIDATE_DELIMITERS:
                return dialect.delimiter
        except csv.Error:
            pass

        # A separator must normally also separate fields in the header.
        # Count fields rather than characters so quoted values don't distort the score.
        best_delim = ","
        best_score = (0.0, 0)
        for delim in CANDIDATE_DELIMITERS:
            try:
                widths = [len(row) for row in csv.reader(sample_lines, delimiter=delim) if row]
            except csv.Error:
                continue
            if not widths or widths[0] < 2:
                continue
            width = widths[0]
            consistency = sum(count == width for count in widths) / len(widths)
            score = (consistency, width)
            if score > best_score:
                best_score = score
                best_delim = delim

        return best_delim

    @staticmethod
    def get_excel_sheet_names(file_path: str) -> list[str]:
        """Return list of sheet names in an Excel workbook."""
        with DataLoader._open_excel(file_path) as workbook:
            return list(workbook.sheet_names)

    @staticmethod
    def _open_excel(file_path: str) -> pd.ExcelFile:
        ext = os.path.splitext(file_path)[1].lower()
        engine = "openpyxl" if ext == ".xlsx" else "xlrd"
        try:
            return pd.ExcelFile(file_path, engine=engine)
        except ImportError as exc:
            if ext == ".xls":
                raise RuntimeError(
                    "Eski .xls dosyalarını okumak için 'xlrd' paketi gereklidir. "
                    "Lütfen dosyayı .xlsx olarak kaydedin veya `pip install xlrd` komutunu çalıştırın."
                ) from exc
            raise

    @classmethod
    def _finalize(
        cls, df: pd.DataFrame, is_csv: bool, options: ImportOptions,
    ) -> tuple[pd.DataFrame, dict]:
        """Shared post-processing; every step is mirrored by the generated Python script."""
        if df.shape[1] == 0:
            raise ValueError(tr('Dosyada okunabilir sütun/veri bulunamadı (dosya boş görünüyor).'))

        original_cols = list(df.columns)
        normalized = normalize_column_names(df.columns)
        columns_renamed = normalized != original_cols
        df = df.copy()
        df.columns = normalized
        apply_import_types(df, options.column_types)

        decimal_cols: list[str] = []
        if is_csv:
            decimal_cols = find_decimal_comma_columns(df, exclude=options.column_types)
            for col in decimal_cols:
                df[col] = convert_decimal_comma_series(df[col])

        # +/-inf breaks scaling, KNN and statistics: treat it as missing
        numeric_part = df.select_dtypes(include="number")
        infinite_replaced = bool(
            not numeric_part.empty and numeric_part.isin([float("inf"), float("-inf")]).any().any()
        )
        if infinite_replaced:
            df = df.replace([float("inf"), float("-inf")], float("nan"))

        return df, {
            "decimal_comma_columns": decimal_cols,
            "columns_renamed": columns_renamed,
            "infinite_replaced": infinite_replaced,
        }

    @classmethod
    def load_file(
        cls, file_path: str, sheet_name: Optional[str] = None, *,
        options: Optional[ImportOptions] = None, nrows: Optional[int] = None, checkpoint=None,
    ) -> LoadResult:
        """Load tabular data or read a bounded preview."""
        if not os.path.exists(file_path):
            raise FileNotFoundError(tr('Dosya bulunamadı: {}', file_path))

        ext = os.path.splitext(file_path)[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(tr("Desteklenmeyen dosya formatı: '{}'.", ext))

        options = options or ImportOptions()
        if ext == ".csv":
            return cls._load_csv(file_path, options, nrows)
        if ext in EXCEL_EXTENSIONS:
            return cls._load_excel(file_path, sheet_name, options, nrows)
        if ext in RECORD_FORMATS:
            kind = RECORD_FORMATS[ext]
            df = read_records(file_path, kind, nrows)
            return cls._new_source_result(df, file_path, kind, options, checkpoint)

        database = options.sqlite_database
        if database and os.path.splitext(database)[1].lower() not in SQLITE_EXTENSIONS:
            raise ValueError(tr('Sorgu için bir SQLite dosyası (.db, .sqlite veya .sqlite3) seçin.'))
        kind = "sql" if ext == ".sql" else "sqlite"
        try:
            df, tables, selected, dialect = read_sql_source(
                file_path, table=sheet_name, query=options.sql_query, database=database,
                nrows=nrows, checkpoint=checkpoint,
            )
        except MySQLDumpError as exc:
            raise ValueError(tr("MySQL veri dökümü okunamadı. {}", exc)) from exc
        return cls._new_source_result(
            df, file_path, kind, options, checkpoint, sheet_name=selected, sheet_names=tables,
            sql_query=options.sql_query, sqlite_database=database, sql_dialect=dialect,
        )

    @classmethod
    def load_mysql_tables(cls, path: str, selections: dict[str, ImportOptions], checkpoint=None) -> list[LoadResult]:
        """Prepare the entire selection before the workspace is updated."""
        results = []
        try:
            with closing(read_mysql_tables(path, selections, checkpoint)) as tables:
                for name, frame, names in tables:
                    results.append(cls._new_source_result(
                        frame, path, "sql", selections[name], checkpoint,
                        sheet_name=name, sheet_names=names, sql_dialect="mysql",
                    ))
        except MySQLDumpError as exc:
            raise ValueError(tr("MySQL veri dökümü okunamadı. {}", exc)) from exc
        if checkpoint is not None:
            checkpoint()
        return results

    @classmethod
    def _new_source_result(cls, df, path, kind, options, checkpoint, **details) -> LoadResult:
        if checkpoint is not None:
            checkpoint()
        clean, info = cls._finalize(df, is_csv=False, options=options)
        return LoadResult(clean, path, kind, import_types=dict(options.column_types), **details, **info)

    @classmethod
    def _load_csv(cls, file_path: str, options: ImportOptions, nrows: Optional[int]) -> LoadResult:
        encoding = options.encoding or cls.detect_encoding(file_path)
        delimiter = options.delimiter or cls.detect_delimiter(file_path, encoding)

        tried_encodings = [encoding]
        if not options.encoding:
            tried_encodings.extend(enc for enc in TURKISH_FALLBACK_ENCODINGS if enc != encoding)

        last_error: Optional[Exception] = None
        for enc in tried_encodings:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", pd.errors.ParserWarning)
                    settings = dict(encoding=enc, sep=delimiter, index_col=False, low_memory=False)
                    column_options = {}
                    if options.column_types:
                        header = pd.read_csv(file_path, nrows=0, **settings)
                        column_options = _import_column_options(header.columns, options.column_types)
                    df = pd.read_csv(file_path, nrows=nrows, **settings, **column_options)
                df, info = cls._finalize(df, is_csv=True, options=options)
                return LoadResult(
                    df=df,
                    file_path=file_path,
                    file_type="csv",
                    encoding=enc,
                    delimiter=delimiter,
                    import_types=dict(options.column_types),
                    read_dtypes=column_options.get("dtype", {}),
                    **info,
                )
            except UnicodeDecodeError as exc:
                last_error = exc
                continue
            except pd.errors.EmptyDataError as exc:
                raise ValueError(tr('CSV dosyası boş: okunacak sütun veya veri bulunamadı.')) from exc
            except (pd.errors.ParserError, pd.errors.ParserWarning) as exc:
                raise ValueError(
                    tr('CSV yapısı geçersiz. Sütun sayısını, ayıracı ve tırnakları kontrol edin.\n{}', exc)
                ) from exc

        raise RuntimeError(tr('CSV dosyası okunamadı: {}', last_error))

    @classmethod
    def _load_excel(
        cls, file_path: str, sheet_name: Optional[str], options: ImportOptions, nrows: Optional[int],
    ) -> LoadResult:
        with cls._open_excel(file_path) as workbook:
            sheet_names = list(workbook.sheet_names)
            if not sheet_names:
                raise ValueError(tr('Excel dosyasında okunabilir bir sayfa bulunamadı.'))
            if sheet_name is not None and sheet_name not in sheet_names:
                raise ValueError(tr("Excel sayfası bulunamadı: '{}'", sheet_name))
            target_sheet = sheet_name if sheet_name is not None else sheet_names[0]
            column_options = {}
            if options.column_types:
                header = pd.read_excel(workbook, sheet_name=target_sheet, nrows=0)
                column_options = _import_column_options(header.columns, options.column_types)
            df = pd.read_excel(workbook, sheet_name=target_sheet, nrows=nrows, **column_options)
        df, info = cls._finalize(df, is_csv=False, options=options)

        return LoadResult(
            df=df,
            file_path=file_path,
            file_type="excel",
            sheet_name=target_sheet,
            sheet_names=sheet_names,
            import_types=dict(options.column_types),
            read_dtypes=column_options.get("dtype", {}),
            **info,
        )
