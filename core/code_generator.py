"""Standalone PEP-8 Python script generator for deterministic cleaning pipelines."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence, Union

from core.cleaner import PipelineStep
from core.data_loader import (
    DEFAULT_MISSING_MARKERS,
    LoadResult,
    _DAY_FIRST_DATE_RE,
    _DAY_FIRST_DATE_REPLACEMENT,
    _DECIMAL_COMMA_RE,
)


def _normalize_step(step: Union[PipelineStep, dict[str, Any]], idx: int) -> dict[str, Any]:
    if isinstance(step, PipelineStep):
        d = step.to_dict()
    else:
        d = {
            "step_id": int(step.get("step_id", idx)),
            "action": str(step.get("action", "")),
            "columns": [str(c) for c in (step.get("columns") or [])],
            "params": dict(step.get("params") or {}),
            "summary": str(step.get("summary", "")),
        }
    d["step_id"] = idx
    return d


def _normalize_source_info(
    source_file_info: Optional[Union[LoadResult, dict[str, Any]]]
) -> dict[str, Any]:
    if source_file_info is None:
        return {
            "file_path": "input.csv",
            "file_name": "input.csv",
            "file_type": "csv",
            "encoding": "utf-8-sig",
            "delimiter": ",",
            "sheet_name": None,
            "decimal_comma_columns": [],
            "columns_renamed": False,
            "infinite_replaced": False,
        }

    if isinstance(source_file_info, LoadResult):
        return {
            "file_path": source_file_info.file_path,
            "file_name": source_file_info.file_name,
            "file_type": source_file_info.file_type,
            "encoding": source_file_info.encoding or "utf-8-sig",
            "delimiter": source_file_info.delimiter or ",",
            "sheet_name": source_file_info.sheet_name,
            "decimal_comma_columns": list(source_file_info.decimal_comma_columns),
            "columns_renamed": bool(source_file_info.columns_renamed),
            "infinite_replaced": bool(source_file_info.infinite_replaced),
            "import_types": dict(source_file_info.import_types),
            "read_dtypes": dict(source_file_info.read_dtypes),
            "sql_query": source_file_info.sql_query,
            "sqlite_database": source_file_info.sqlite_database,
        }

    fp = str(source_file_info.get("file_path") or "input.csv")
    return {
        "file_path": fp,
        "file_name": str(source_file_info.get("file_name") or os.path.basename(fp) or "input.csv"),
        "file_type": str(source_file_info.get("file_type") or "csv").lower(),
        "encoding": str(source_file_info.get("encoding") or "utf-8-sig"),
        "delimiter": str(source_file_info.get("delimiter") or ","),
        "sheet_name": source_file_info.get("sheet_name"),
        "decimal_comma_columns": list(source_file_info.get("decimal_comma_columns") or []),
        "columns_renamed": bool(source_file_info.get("columns_renamed", False)),
        "infinite_replaced": bool(source_file_info.get("infinite_replaced", False)),
        "import_types": dict(source_file_info.get("import_types") or {}),
        "read_dtypes": dict(source_file_info.get("read_dtypes") or {}),
        "sql_query": source_file_info.get("sql_query"),
        "sqlite_database": source_file_info.get("sqlite_database"),
    }


def _default_output_path(input_path: str) -> str:
    stem, _ext = os.path.splitext(input_path)
    if not stem:
        return "cleaned_output.csv"
    return f"{stem}_temiz.csv"


def _step_comment_title(step: dict[str, Any]) -> str:
    action = step["action"]
    params = step["params"]
    if action == "sql_query":
        return "Veri üzerinde salt okunur SQL sorgusu"
    if action == "drop_duplicates":
        return "Tekrar eden satırların kaldırılması"
    if action == "strip_whitespace":
        return "Metin sütunlarındaki baş ve son boşlukların temizlenmesi"
    if action == "drop_empty_or_constant":
        return "Tamamen boş veya tüm satırları aynı değerle dolu sütunların kaldırılması"
    if action == "drop_missing":
        return "Eksik değer içeren satırların kaldırılması (dropna)"
    if action == "impute_stat":
        strategy_labels = {
            "mean": "Ortalama (Mean)",
            "median": "Medyan (Median)",
            "mode": "Mod (En sık değer)",
            "constant": f"Sabit değer ({params.get('fill_value', '')})",
        }
        strat = strategy_labels.get(str(params.get("strategy", "")), str(params.get("strategy", "")))
        return f"Eksik değerlerin {strat} ile doldurulması"
    if action == "impute_knn":
        k = params.get("n_neighbors", 5)
        scaled = "StandardScaler + " if params.get("scale", True) else ""
        return f"Eksik değerlerin {scaled}KNNImputer (k={k}) ile doldurulması"
    if action == "handle_outliers":
        method_lbl = "IQR 1.5x" if params.get("method", "iqr") == "iqr" else "Z-Skoru > 3"
        strat_lbl = {
            "drop": "satır silme",
            "clip": "Winsorize / baskılama (clip)",
            "median": "medyan ile değiştirme",
        }.get(str(params.get("strategy", "clip")), str(params.get("strategy", "clip")))
        return f"Aykırı değer işleme ({method_lbl} — {strat_lbl})"
    return action


def _emit_step_code(step: dict[str, Any], idx: int) -> list[str]:
    """Generate indented Python code lines for a single deterministic pipeline step."""
    action = step["action"]
    cols = step["columns"]
    params = step["params"]
    title = " ".join(_step_comment_title(step).splitlines())
    lines: list[str] = [f"    # Adım {idx}: {title}"]

    if action == "sql_query":
        lines.extend([f"    df = query_dataframe(df, {params['query']!r})",
                      "    df.columns = normalize_column_names(df.columns)"])
        return lines

    if action == "drop_duplicates":
        if cols:
            lines.append(f"    dup_subset_{idx} = [c for c in {cols!r} if c in df.columns]")
            lines.append(
                f"    if dup_subset_{idx}:"
            )
            lines.append(f"        df = df.drop_duplicates(subset=dup_subset_{idx}).reset_index(drop=True)")
        else:
            lines.append("    df = df.drop_duplicates().reset_index(drop=True)")
        return lines

    if action == "strip_whitespace":
        if cols:
            lines.append(f"    text_cols_{idx} = [c for c in {cols!r} if c in df.columns]")
        else:
            lines.append(f"    text_cols_{idx} = list(df.columns)")
        lines.extend(
            [
                f"    for col in text_cols_{idx}:",
                "        series = df[col]",
                "        if (",
                "            pd.api.types.is_string_dtype(series)",
                "            or pd.api.types.is_object_dtype(series)",
                "            or isinstance(series.dtype, pd.CategoricalDtype)",
                "        ):",
                "            s_obj = series.astype('object') if isinstance(series.dtype, pd.CategoricalDtype) else series",
                "            non_null = s_obj.notna()",
                "            if non_null.any():",
                "                stripped = s_obj[non_null].map(lambda v: v.strip() if isinstance(v, str) else v)",
                "                if (s_obj[non_null] != stripped).fillna(False).any():",
                "                    updated = s_obj.copy()",
                "                    updated.loc[non_null] = stripped",
                "                    df[col] = updated",
            ]
        )
        return lines

    if action == "drop_empty_or_constant":
        conditions = []
        if params.get("drop_empty", True):
            conditions.append("non_null_count == 0")
        if params.get("drop_constant", True):
            conditions.append("(non_null_count == len(df) and df[col].nunique() == 1)")
        if not conditions:
            return lines
        lines.append(f"    cols_to_drop_{idx} = []")
        lines.append("    for col in df.columns:")
        lines.append("        non_null_count = int(df[col].notna().sum())")
        lines.append(f"        if {' or '.join(conditions)}:")
        lines.append(f"            cols_to_drop_{idx}.append(col)")
        lines.append(f"    if cols_to_drop_{idx}:")
        lines.append(f"        df = df.drop(columns=cols_to_drop_{idx})")
        return lines

    if action == "drop_missing":
        if cols:
            lines.append(f"    drop_na_cols_{idx} = [c for c in {cols!r} if c in df.columns]")
            lines.append(f"    if drop_na_cols_{idx}:")
            lines.append(f"        df = df.dropna(subset=drop_na_cols_{idx}).reset_index(drop=True)")
        else:
            lines.append("    df = df.dropna().reset_index(drop=True)")
        return lines

    if action == "impute_stat":
        strategy = str(params.get("strategy", "median")).lower().strip()
        fill_value = params.get("fill_value")
        if cols:
            lines.append(f"    target_cols_{idx} = [c for c in {cols!r} if c in df.columns]")
        else:
            lines.append(f"    target_cols_{idx} = list(df.columns)")

        if strategy in ("mean", "median"):
            agg_call = "mean()" if strategy == "mean" else "median()"
            lines.extend(
                [
                    f"    for col in target_cols_{idx}:",
                    "        if (",
                    "            df[col].isna().any()",
                    "            and pd.api.types.is_numeric_dtype(df[col])",
                    "            and not pd.api.types.is_bool_dtype(df[col])",
                    "        ):",
                    "            numeric_s = pd.to_numeric(df[col], errors='coerce')",
                    "            valid = numeric_s.dropna()",
                    "            if not valid.empty:",
                    f"                df[col] = numeric_s.astype('float64').fillna(float(valid.{agg_call}))",
                ]
            )
        elif strategy == "mode":
            lines.extend(
                [
                    f"    for col in target_cols_{idx}:",
                    "        if df[col].isna().any():",
                    "            modes = df[col].mode(dropna=True)",
                    "            if not modes.empty:",
                    "                df[col] = df[col].fillna(modes.iloc[0])",
                ]
            )
        elif strategy == "constant":
            fill_repr = repr(str(fill_value) if fill_value is not None else "")
            lines.extend(
                [
                    f"    fill_val_{idx} = {fill_repr}",
                    f"    for col in target_cols_{idx}:",
                    "        if df[col].isna().any():",
                    "            if pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col]):",
                ]
            )
            if not cols:
                lines.extend(
                    [
                        "                try:",
                        f"                    parsed_num = float(fill_val_{idx}.replace(',', '.'))",
                        "                except ValueError:",
                        "                    continue",
                        "                if not math.isfinite(parsed_num):",
                        "                    continue",
                    ]
                )
            else:
                lines.append(f"                parsed_num = float(fill_val_{idx}.replace(',', '.'))")
            lines.extend(
                [
                    "                df[col] = pd.to_numeric(df[col], errors='coerce').astype('float64').fillna(parsed_num)",
                    "            else:",
                    "                if isinstance(df[col].dtype, pd.CategoricalDtype):",
                    "                    df[col] = df[col].astype('object')",
                    f"                df[col] = df[col].fillna(fill_val_{idx})",
                ]
            )
        return lines

    if action == "impute_knn":
        k = int(params.get("n_neighbors", params.get("k", 5)))
        scale = bool(params.get("scale", True))
        lines.extend(
            [
                f"    eligible_{idx} = [",
                "        c for c in df.columns",
                "        if pd.api.types.is_numeric_dtype(df[c])",
                "        and not pd.api.types.is_bool_dtype(df[c])",
                "        and df[c].notna().any()",
                "    ]",
            ]
        )
        features = params.get("feature_columns")
        if features is None:
            lines.extend(
                [
                    f"    numeric_cols_{idx} = [",
                    f"        c for c in eligible_{idx}",
                    "        if not (pd.api.types.is_integer_dtype(df[c]) and len(df) > 1",
                    "                and df[c].notna().all() and df[c].nunique() == len(df))",
                    "    ]",
                ]
            )
        else:
            lines.append(f"    numeric_cols_{idx} = [c for c in eligible_{idx} if c in {features!r}]")
        if cols:
            lines.append(
                f"    knn_targets_{idx} = [c for c in {cols!r} if c in eligible_{idx} and df[c].isna().any()]"
            )
        else:
            lines.append(
                f"    knn_targets_{idx} = [c for c in eligible_{idx} if df[c].isna().any()]"
            )
        lines.extend(
            [
                f"    if knn_targets_{idx}:",
                f"        numeric_cols_{idx} = list(dict.fromkeys(numeric_cols_{idx} + knn_targets_{idx}))",
                f"        matrix_{idx} = df[numeric_cols_{idx}].to_numpy(dtype=np.float64, na_value=np.nan)",
                f"        effective_k_{idx} = min({k}, max(1, len(df) - 1))",
                f"        imputer_{idx} = KNNImputer(n_neighbors=effective_k_{idx})",
            ]
        )
        if scale:
            lines.extend(
                [
                    f"        scaler_{idx} = StandardScaler()",
                    f"        scaled_{idx} = scaler_{idx}.fit_transform(matrix_{idx})",
                    f"        imputed_scaled_{idx} = imputer_{idx}.fit_transform(scaled_{idx})",
                    f"        imputed_{idx} = scaler_{idx}.inverse_transform(imputed_scaled_{idx})",
                ]
            )
        else:
            lines.append(f"        imputed_{idx} = imputer_{idx}.fit_transform(matrix_{idx})")

        lines.extend(
            [
                f"        for col in knn_targets_{idx}:",
                f"            col_idx = numeric_cols_{idx}.index(col)",
                "            na_mask = df[col].isna().to_numpy()",
                "            if na_mask.any():",
                "                updated_arr = pd.to_numeric(df[col], errors='coerce').astype('float64').to_numpy(copy=True)",
                f"                updated_arr[na_mask] = imputed_{idx}[na_mask, col_idx]",
                "                df[col] = updated_arr",
            ]
        )
        return lines

    if action == "handle_outliers":
        method = str(params.get("method", "iqr")).lower().strip()
        strategy = str(params.get("strategy", params.get("action", "clip"))).lower().strip()
        if cols:
            lines.extend(
                [
                    f"    outlier_cols_{idx} = [",
                    f"        c for c in {cols!r}",
                    "        if c in df.columns",
                    "        and pd.api.types.is_numeric_dtype(df[c])",
                    "        and not pd.api.types.is_bool_dtype(df[c])",
                    "    ]",
                ]
            )
        else:
            lines.extend(
                [
                    f"    outlier_cols_{idx} = [",
                    "        c for c in df.columns",
                    "        if pd.api.types.is_numeric_dtype(df[c])",
                    "        and not pd.api.types.is_bool_dtype(df[c])",
                    "    ]",
                ]
            )

        if strategy == "drop":
            lines.append(f"    combined_mask_{idx} = pd.Series(False, index=df.index)")
            lines.append(f"    for col in outlier_cols_{idx}:")
            lines.extend(_emit_outlier_bounds_block(method, indent="        "))
            lines.append("        mask = ((numeric_s < lower) | (numeric_s > upper)).fillna(False)")
            lines.append(f"        combined_mask_{idx} |= mask")
            lines.append(f"    if combined_mask_{idx}.any():")
            lines.append(f"        df = df.loc[~combined_mask_{idx}].reset_index(drop=True)")
        else:
            lines.append(f"    for col in outlier_cols_{idx}:")
            lines.extend(_emit_outlier_bounds_block(method, indent="        "))
            lines.append("        mask = ((numeric_s < lower) | (numeric_s > upper)).fillna(False)")
            lines.append("        if mask.any():")
            lines.append("            float_s = numeric_s.astype('float64')")
            if strategy == "clip":
                lines.append("            df[col] = float_s.clip(lower=lower, upper=upper)")
            elif strategy == "median":
                lines.append("            med_val = float(float_s.dropna().median())")
                lines.append("            updated_s = float_s.copy()")
                lines.append("            updated_s.loc[mask] = med_val")
                lines.append("            df[col] = updated_s")
        return lines

    lines.append("    # Desteklenmeyen işlem atlandı.")
    return lines


def _emit_outlier_bounds_block(method: str, indent: str = "        ") -> list[str]:
    lines = [
        f"{indent}numeric_s = pd.to_numeric(df[col], errors='coerce')",
        f"{indent}vals = numeric_s.dropna().to_numpy(dtype=np.float64)",
        f"{indent}vals = vals[np.isfinite(vals)]",
    ]
    if method == "iqr":
        lines.extend(
            [
                f"{indent}if vals.size == 0:",
                f"{indent}    continue",
                f"{indent}q1, q3 = np.percentile(vals, [25, 75])",
                f"{indent}iqr = float(q3 - q1)",
                f"{indent}lower = float(q1) - 1.5 * iqr",
                f"{indent}upper = float(q3) + 1.5 * iqr",
            ]
        )
    else:
        lines.extend(
            [
                f"{indent}if vals.size < 2:",
                f"{indent}    continue",
                f"{indent}mean_val = float(np.mean(vals))",
                f"{indent}std_val = float(np.std(vals, ddof=1))",
                f"{indent}if std_val == 0.0 or not np.isfinite(std_val):",
                f"{indent}    continue",
                f"{indent}lower = mean_val - 3.0 * std_val",
                f"{indent}upper = mean_val + 3.0 * std_val",
            ]
        )
    return lines


def generate_python_code(
    steps: Sequence[Union[PipelineStep, dict[str, Any]]],
    source_file_info: Optional[Union[LoadResult, dict[str, Any]]] = None,
) -> str:
    """Generate a standalone, PEP-8 compliant Pandas/Scikit-learn cleaning script."""
    normalized_steps = [_normalize_step(s, idx) for idx, s in enumerate(steps, start=1)]
    src = _normalize_source_info(source_file_info)
    kind = src["file_type"]
    structured = kind in ("json", "jsonl", "parquet", "sqlite", "sql")
    typed_tabular = kind in ("csv", "excel") and bool(src.get("import_types"))

    actions_used = {s["action"] for s in normalized_steps}
    uses_source_helpers = structured or "sql_query" in actions_used
    uses_numpy = bool(actions_used & {"impute_knn", "handle_outliers"})
    uses_knn = "impute_knn" in actions_used
    uses_scaler = any(
        s["action"] == "impute_knn" and bool(s["params"].get("scale", True))
        for s in normalized_steps
    )
    uses_math = any(
        s["action"] == "impute_stat"
        and str(s["params"].get("strategy", "")).lower().strip() == "constant"
        and not s["columns"]
        for s in normalized_steps
    )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    input_path = src["file_path"]
    output_path = _default_output_path(input_path)

    lines: list[str] = [
        '"""Smart Data Cleaner & Auto-EDA Studio — Otomatik Üretilen Veri Temizleme Betiği."""',
        f"# Kaynak dosya: {' '.join(src['file_name'].splitlines())}",
        f"# Oluşturulma: {now_str}",
        f"# Adım sayısı: {len(normalized_steps)}",
        "",
    ]
    if uses_math:
        lines.append("import math")
    lines.append("import sys")
    if kind == "csv":
        lines.append("import warnings")
    lines.append("")

    # Minimal required imports only
    if not uses_source_helpers:
        if uses_numpy:
            lines.append("import numpy as np")
        lines.append("import pandas as pd")
    if uses_knn:
        lines.append("from sklearn.impute import KNNImputer")
    if uses_scaler:
        lines.append("from sklearn.preprocessing import StandardScaler")
    if uses_source_helpers:
        for helper in ("mysql_dump.py", "structured_source.py"):
            source = Path(__file__).with_name(helper).read_text(encoding="utf-8")
            lines.extend(line for line in source.splitlines()[2:] if not line.startswith("from core.mysql_dump import "))
            lines.append("")

    lines.extend(
        [
            "",
            "",
            f"INPUT_PATH = {input_path!r}",
            f"OUTPUT_PATH = {output_path!r}",
        ]
    )
    decimal_cols = src.get("decimal_comma_columns") or []
    if decimal_cols:
        lines.append("# Ondalık ayıracı virgül olan (örn. 1.234,50) metin sütunları")
        lines.append(f"DECIMAL_COMMA_COLUMNS = {list(decimal_cols)!r}")
    lines.extend(["", ""])

    if src.get("columns_renamed") or typed_tabular or "sql_query" in actions_used:
        lines.extend(
            [
                "def normalize_column_names(columns):",
                '    """Sütun adlarını temizler: boşluğu alır, boş ve tekrar eden adları benzersizleştirir."""',
                "    bases = [",
                '        ("" if col is None else str(col).strip()) or f"Sütun_{idx + 1}"',
                "        for idx, col in enumerate(columns)",
                "    ]",
                "    reserved = set(bases)",
                "    suffixes = {}",
                "    result = []",
                "    for base in bases:",
                "        name = base",
                "        if base in suffixes:",
                "            suffix = suffixes[base]",
                '            while f"{base}_{suffix}" in reserved:',
                "                suffix += 1",
                '            name = f"{base}_{suffix}"',
                "            reserved.add(name)",
                "            suffixes[base] = suffix + 1",
                "        else:",
                "            suffixes[base] = 1",
                "        result.append(name)",
                "    return result",
                "",
                "",
            ]
        )

    if typed_tabular:
        lines.extend([
            "def import_column_options(columns):",
            f"    types = {src['import_types']!r}",
            "    overrides = {",
            "        raw: types[name]",
            "        for raw, name in zip(columns, normalize_column_names(columns))",
            "        if name in types",
            "    }",
            '    settings = {"dtype": dict.fromkeys(overrides, "string")}',
            '    text_columns = {raw for raw, kind in overrides.items() if kind == "text"}',
            "    if text_columns:",
            f"        markers = {DEFAULT_MISSING_MARKERS!r}",
            '        settings["keep_default_na"] = False',
            '        settings["na_values"] = {',
            '            raw: ("",) if raw in text_columns else markers for raw in columns',
            "        }",
            "    return settings",
            "",
            "",
        ])

    # Data loader function matching detected format (mirrors DataLoader post-processing exactly)
    read_dtypes = src.get("read_dtypes") or {}
    dtype_arg = f", dtype={read_dtypes!r}" if read_dtypes else ""
    lines.append("def load_data(path: str) -> pd.DataFrame:")
    if kind == "excel":
        sheet = src.get("sheet_name")
        ext = os.path.splitext(input_path)[1].lower()
        lines.append('    """Veri setini kaynak Excel dosyasından yükler."""')
        engine = "xlrd" if ext == ".xls" else "openpyxl"
        engine_arg = f", engine={engine!r}"
        if typed_tabular:
            target = sheet if sheet is not None else 0
            lines.extend([
                f"    with pd.ExcelFile(path{engine_arg}) as workbook:",
                f"        columns = pd.read_excel(workbook, sheet_name={target!r}, nrows=0).columns",
                "        settings = import_column_options(columns)",
                f"        df = pd.read_excel(workbook, sheet_name={target!r}, **settings)",
            ])
        elif sheet is not None:
            lines.append(f"    df = pd.read_excel(path, sheet_name={sheet!r}{engine_arg}{dtype_arg})")
        else:
            lines.append(f"    df = pd.read_excel(path{engine_arg}{dtype_arg})")
    elif kind == "csv":
        enc = src["encoding"]
        delim = src["delimiter"]
        lines.append('    """Veri setini tespit edilen kodlama ve ayraç ile yükler."""')
        lines.extend([
            f"    settings = dict(encoding={enc!r}, sep={delim!r}, index_col=False, low_memory=False)",
            "    with warnings.catch_warnings():",
            '        warnings.simplefilter("error", pd.errors.ParserWarning)',
        ])
        if typed_tabular:
            lines.extend([
                "        columns = pd.read_csv(path, nrows=0, **settings).columns",
                "        settings.update(import_column_options(columns))",
            ])
        elif read_dtypes:
            lines.append(f'        settings["dtype"] = {read_dtypes!r}')
        lines.append("        df = pd.read_csv(path, **settings)")
    elif kind in ("sqlite", "sql"):
        lines.extend([
            "    df, _, _, _ = read_sql_source(",
            f"        path, table={src.get('sheet_name')!r}, query={src.get('sql_query')!r},",
            f"        database={src.get('sqlite_database')!r},",
            "    )",
        ])
    else:
        lines.append(f"    df = read_records(path, {kind!r})")

    if src.get("columns_renamed") or typed_tabular:
        lines.append("    df.columns = normalize_column_names(df.columns)")
    if src.get("import_types"):
        lines.extend(
            [
                f"    for col, kind in {src['import_types']!r}.items():",
                '        if kind == "text":',
                '            df[col] = df[col].astype("string")',
                '        elif kind == "number":',
                '            series = df[col].astype("string").str.strip()',
                '            comma = series.str.contains(",", regex=False, na=False)',
                "            values = series.loc[comma]",
                f"            if not values.str.fullmatch({_DECIMAL_COMMA_RE.pattern!r}).all():",
                '                raise ValueError(f"{col}: Ondalık virgül biçimi geçersiz.")',
                '            series.loc[comma] = values.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)',
                '            df[col] = pd.to_numeric(series.replace("", pd.NA), errors="raise")',
                '        elif kind == "date":',
                "            dates = df[col].astype('string').str.strip().str.replace(",
                f"                {_DAY_FIRST_DATE_RE!r}, {_DAY_FIRST_DATE_REPLACEMENT!r}, regex=True",
                "            )",
                '            df[col] = pd.to_datetime(dates, format="mixed", errors="raise")',
            ]
        )
    if decimal_cols:
        lines.extend(
            [
                "    for col in DECIMAL_COMMA_COLUMNS:",
                "        if col in df.columns:",
                "            df[col] = pd.to_numeric(",
                "                df[col].astype(str)",
                "                .str.strip()",
                '                .str.replace(".", "", regex=False)',
                '                .str.replace(",", ".", regex=False),',
                '                errors="coerce",',
                "            )",
            ]
        )
    if src.get("infinite_replaced"):
        lines.append('    df = df.replace([float("inf"), float("-inf")], float("nan"))')
    lines.append("    return df")

    lines.extend(
        [
            "",
            "",
            "def clean_data(df: pd.DataFrame) -> pd.DataFrame:",
            '    """Kaydedilen temizleme boru hattını sırasıyla uygular."""',
            "    df = df.copy()",
        ]
    )

    if not normalized_steps:
        lines.append("    # Uygulanan temizleme adımı yok.")
    else:
        for idx, step in enumerate(normalized_steps, start=1):
            lines.append("")
            lines.extend(_emit_step_code(step, idx))

    lines.extend(
        [
            "",
            "    return df",
            "",
            "",
            'if __name__ == "__main__":',
            '    if hasattr(sys.stdout, "reconfigure"):',
            '        sys.stdout.reconfigure(errors="backslashreplace")',
            "    raw_df = load_data(INPUT_PATH)",
            "    rows_before, cols_before = raw_df.shape",
            '    print(f"Ham veri yüklendi: {rows_before:,} satır x {cols_before:,} sütun")',
            "",
            "    cleaned_df = clean_data(raw_df)",
            "    rows_after, cols_after = cleaned_df.shape",
            '    cleaned_df.to_csv(OUTPUT_PATH, index=False, encoding="utf-8-sig")',
            "",
            '    print(f"Temiz veri kaydedildi: {OUTPUT_PATH}")',
            "    print(",
            '        f"Sonuç: {rows_after:,} satır ({rows_after - rows_before:+,}) x "',
            '        f"{cols_after:,} sütun ({cols_after - cols_before:+,})"',
            "    )",
            "",
        ]
    )

    return "\n".join(lines)
