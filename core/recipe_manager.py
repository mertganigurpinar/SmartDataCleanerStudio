"""Reusable JSON cleaning recipe manager with schema validation and safe execution."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional, Sequence, Union

import pandas as pd

from core.analyzer import infer_column_type, is_true_numeric_series
from core.cleaner import DataCleaner, PipelineStep, SUPPORTED_ACTIONS
from localization import tr


RECIPE_SCHEMA_VERSION = "1.0"
APP_NAME = "Smart Data Cleaner & Auto-EDA Studio"


@dataclass
class StepValidation:
    """Validation result for a single recipe step against a target DataFrame."""

    step_index: int
    step: dict[str, Any]
    status: str  # "valid", "partial", "skipped"
    valid_columns: list[str] = field(default_factory=list)
    missing_columns: list[str] = field(default_factory=list)
    type_mismatch_columns: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    effective_step: Optional[dict[str, Any]] = None


@dataclass
class RecipeValidationResult:
    """Aggregate schema & step compatibility check result for a JSON recipe."""

    total_steps: int
    applicable_steps: int
    partial_steps: int
    skipped_steps: int
    step_results: list[StepValidation] = field(default_factory=list)
    all_warnings: list[str] = field(default_factory=list)
    missing_expected_columns: list[str] = field(default_factory=list)
    recipe_meta: dict[str, Any] = field(default_factory=dict)

    @property
    def is_fully_valid(self) -> bool:
        return self.partial_steps == 0 and self.skipped_steps == 0 and not self.all_warnings

    @property
    def has_runnable_steps(self) -> bool:
        return self.applicable_steps > 0

    def summary_text(self) -> str:
        lines = [
            f"Toplam adım: {self.total_steps} | "
            f"Uygulanabilir: {self.applicable_steps} "
            f"(Kısmi: {self.partial_steps}) | "
            f"Atlanacak: {self.skipped_steps}"
        ]
        if self.all_warnings:
            lines.append("")
            lines.append("Uyarılar:")
            for warn in self.all_warnings:
                lines.append(f"• {warn}")
        return "\n".join(lines)


@dataclass
class RecipeExecutionResult:
    """Result bundle produced after executing a validated JSON recipe."""

    final_df: pd.DataFrame
    executed_steps: list[tuple[pd.DataFrame, dict[str, Any]]]
    total_steps: int
    applied_count: int
    skipped_count: int
    unchanged_count: int
    skipped_reasons: list[str] = field(default_factory=list)

    @staticmethod
    def _tr_possessive(n: int) -> str:
        """Return Turkish 3rd-person possessive suffix for an integer (e.g., 3'ü, 4'ü, 5'i)."""
        last_digit = abs(n) % 10
        if last_digit in (1, 5, 8):
            return f"{n}'i"
        if last_digit in (2, 7):
            return f"{n}'si"
        if last_digit in (3, 4):
            return f"{n}'ü"
        if last_digit == 6:
            return f"{n}'sı"
        if last_digit == 9:
            return f"{n}'u"
        # Multiples of 10
        last_two = abs(n) % 100
        if last_two in (10, 30):
            return f"{n}'u"
        if last_two in (20, 50):
            return f"{n}'si"
        if last_two in (40, 60, 90):
            return f"{n}'ı"
        if last_two in (70, 80):
            return f"{n}'i"
        return f"{n}'ü"

    def summary_message(self) -> str:
        summary = tr(
            "{0} adımdan {1} uygulandı", self.total_steps,
            self._tr_possessive(self.applied_count), self.applied_count,
        )
        if self.skipped_count > 0:
            summary = tr("{}, {}", summary, tr("{} adım atlandı", self.skipped_count))
        if self.unchanged_count > 0:
            summary = tr("{}, {}", summary, tr("{} adım değişiklik oluşturmadığı için geçildi", self.unchanged_count))
        return tr("{}.", summary)


def build_recipe(
    df: Optional[pd.DataFrame],
    steps: Sequence[Union[PipelineStep, dict[str, Any]]],
) -> dict[str, Any]:
    """Build a versioned JSON recipe dictionary from a DataFrame schema and pipeline steps."""
    expected_columns: dict[str, dict[str, str]] = {}
    if df is not None:
        for col in df.columns:
            series = df[col]
            expected_columns[str(col)] = {
                "dtype": str(series.dtype),
                "inferred_type": infer_column_type(series),
            }

    serialized_steps: list[dict[str, Any]] = []
    for idx, step in enumerate(steps, start=1):
        if isinstance(step, PipelineStep):
            item = step.to_dict()
        else:
            item = {
                "step_id": int(step.get("step_id", idx)),
                "action": str(step.get("action", "")),
                "columns": [str(c) for c in (step.get("columns") or [])],
                "params": dict(step.get("params") or {}),
                "summary": str(step.get("summary", "")),
            }
        item["step_id"] = idx
        serialized_steps.append(item)

    return {
        "schema_version": RECIPE_SCHEMA_VERSION,
        "app_name": APP_NAME,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "expected_columns": expected_columns,
        "steps": serialized_steps,
    }


def save_recipe(
    file_path: str,
    df: Optional[pd.DataFrame],
    steps: Sequence[Union[PipelineStep, dict[str, Any]]],
) -> dict[str, Any]:
    """Serialize and save pipeline steps as a UTF-8 JSON recipe file."""
    recipe = build_recipe(df, steps)
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(recipe, f, ensure_ascii=False, indent=2)
    return recipe


def load_recipe(file_path: str) -> dict[str, Any]:
    """Load and structurally validate a JSON recipe file."""
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Geçersiz JSON şablon dosyası: {exc}") from exc

    if not isinstance(data, dict):
        raise ValueError("Şablon kökü geçerli bir JSON nesnesi olmalıdır.")
    if "steps" not in data or not isinstance(data["steps"], list):
        raise ValueError("Şablon dosyasında geçerli bir 'steps' listesi bulunamadı.")
    if not data["steps"]:
        raise ValueError("Şablon dosyasında uygulanacak herhangi bir adım bulunmuyor.")

    _validate_recipe_header(data)
    return data


def _validate_recipe_header(recipe: dict[str, Any]) -> None:
    version = recipe.get("schema_version", RECIPE_SCHEMA_VERSION)
    if version != RECIPE_SCHEMA_VERSION:
        raise ValueError(f"Desteklenmeyen şablon sürümü: {version}")
    if not isinstance(recipe.get("steps"), list):
        raise ValueError("Şablon dosyasında geçerli bir 'steps' listesi bulunamadı.")
    if recipe.get("expected_columns") is not None and not isinstance(recipe["expected_columns"], dict):
        raise ValueError("Şablondaki 'expected_columns' alanı bir JSON nesnesi olmalıdır.")


def _step_parameter_error(action: str, params: dict[str, Any]) -> str:
    if action == "sql_query":
        query = params.get("query")
        if not isinstance(query, str) or not query.strip():
            return "SQL sorgusu eksik."
    elif action == "impute_stat":
        strategy = str(params.get("strategy", "median")).lower().strip()
        if strategy not in {"mean", "median", "mode", "constant"}:
            return "Geçersiz eksik veri doldurma yöntemi."
        if strategy == "constant" and (params.get("fill_value") is None or params["fill_value"] == ""):
            return "Sabit doldurma değeri eksik."
    elif action == "impute_knn":
        features = params.get("feature_columns")
        if features is not None and (
            not isinstance(features, list) or not all(isinstance(col, str) for col in features)
        ):
            return "KNN özellik sütunları bir sütun adı listesi olmalıdır."
        value = params.get("n_neighbors", params.get("k", 5))
        try:
            if isinstance(value, bool) or int(value) < 1 or float(value) != int(value):
                return "KNN komşu sayısı pozitif bir tam sayı olmalıdır."
        except (TypeError, ValueError, OverflowError):
            return "KNN komşu sayısı pozitif bir tam sayı olmalıdır."
    elif action == "handle_outliers":
        method = str(params.get("method", "iqr")).lower().strip()
        strategy = str(params.get("strategy", params.get("action", "clip"))).lower().strip()
        if method not in {"iqr", "zscore"} or strategy not in {"drop", "clip", "median"}:
            return "Geçersiz aykırı değer yöntemi veya işlemi."
    return ""


def _is_text_like(series: pd.Series) -> bool:
    return bool(
        pd.api.types.is_string_dtype(series)
        or pd.api.types.is_object_dtype(series)
        or isinstance(series.dtype, pd.CategoricalDtype)
    )


def validate_recipe(df: pd.DataFrame, recipe: dict[str, Any]) -> RecipeValidationResult:
    """Validate recipe steps against a target DataFrame's columns and data types."""
    _validate_recipe_header(recipe)
    steps = recipe["steps"]
    expected_cols = recipe.get("expected_columns") or {}

    df_cols = set(df.columns)
    missing_expected = [
        str(col) for col in expected_cols.keys() if str(col) not in df_cols
    ]

    has_any_numeric = any(is_true_numeric_series(df[c]) for c in df.columns)
    has_any_text = any(_is_text_like(df[c]) for c in df.columns)

    step_results: list[StepValidation] = []
    all_warnings: list[str] = []
    applicable = 0
    partial = 0
    skipped = 0

    for idx, raw_step in enumerate(steps, start=1):
        reason = ""
        if not isinstance(raw_step, dict):
            reason = "Adım bir JSON nesnesi olmalıdır."
            raw_step = {}

        cols = raw_step.get("columns")
        params = raw_step.get("params")
        if cols is not None and (
            not isinstance(cols, list) or not all(isinstance(col, str) for col in cols)
        ):
            reason = "Hedef sütunlar metinlerden oluşan bir liste olmalıdır."
            cols = None
        if params is not None and not isinstance(params, dict):
            reason = "Adım parametreleri bir JSON nesnesi olmalıdır."
            params = None

        step_dict = {
            "step_id": idx,
            "action": str(raw_step.get("action", "")).strip(),
            "columns": list(dict.fromkeys(cols or [])),
            "params": params or {},
            "summary": str(raw_step.get("summary", "")),
        }
        action = step_dict["action"]
        cols = step_dict["columns"]
        params = step_dict["params"]

        sv = StepValidation(step_index=idx, step=step_dict, status="valid")

        if not reason:
            if action not in SUPPORTED_ACTIONS:
                reason = f"Desteklenmeyen işlem tipi ('{action}')."
            else:
                reason = _step_parameter_error(action, params)

        if reason:
            sv.status = "skipped"
            msg = f"Adım #{idx} atlanacak. {reason}"
            sv.warnings.append(msg)
            all_warnings.append(msg)
            skipped += 1
            step_results.append(sv)
            continue

        features = params.get("feature_columns") if action == "impute_knn" else None
        if features:
            invalid = [c for c in features if c not in df_cols or not is_true_numeric_series(df[c])]
            if invalid:
                message = f"Adım #{idx}: Kullanılamayan KNN özellikleri → {', '.join(invalid)}"
                sv.warnings.append(message)
                all_warnings.append(message)

        requires_numeric = action in ("impute_knn", "handle_outliers") or (
            action == "impute_stat"
            and str(params.get("strategy", "median")).lower().strip() in ("mean", "median")
        )
        requires_text = action == "strip_whitespace"
        is_constant_impute = (
            action == "impute_stat"
            and str(params.get("strategy", "")).lower().strip() == "constant"
        )

        # Global step (no explicit columns listed)
        if not cols:
            if requires_numeric and not has_any_numeric:
                sv.status = "skipped"
                msg = f"Adım #{idx} ({action}): Veri setinde uygun sayısal sütun olmadığı için atlanacak."
                sv.warnings.append(msg)
                all_warnings.append(msg)
                skipped += 1
            elif requires_text and not has_any_text:
                sv.status = "skipped"
                msg = f"Adım #{idx} ({action}): Veri setinde metin sütunu olmadığı için atlanacak."
                sv.warnings.append(msg)
                all_warnings.append(msg)
                skipped += 1
            else:
                sv.status = "valid"
                sv.effective_step = dict(step_dict)
                applicable += 1
            step_results.append(sv)
            continue

        # Explicit column list validation
        for col in cols:
            if col not in df_cols:
                sv.missing_columns.append(col)
                continue

            series = df[col]
            if requires_numeric and not is_true_numeric_series(series):
                sv.type_mismatch_columns.append(col)
                continue
            if requires_text and not _is_text_like(series):
                sv.type_mismatch_columns.append(col)
                continue
            if is_constant_impute and is_true_numeric_series(series):
                fill_val = params.get("fill_value")
                try:
                    if not math.isfinite(float(str(fill_val).replace(",", "."))):
                        raise ValueError
                except (ValueError, TypeError):
                    sv.type_mismatch_columns.append(col)
                    continue

            sv.valid_columns.append(col)

        if sv.missing_columns:
            miss_str = ", ".join(sv.missing_columns)
            msg = f"Adım #{idx} ({action}): Bulunamayan sütunlar → {miss_str}"
            sv.warnings.append(msg)
            all_warnings.append(msg)

        if sv.type_mismatch_columns:
            mis_str = ", ".join(sv.type_mismatch_columns)
            msg = f"Adım #{idx} ({action}): Veri tipi uyumsuz sütun(lar) → {mis_str}"
            sv.warnings.append(msg)
            all_warnings.append(msg)

        if not sv.valid_columns:
            sv.status = "skipped"
            sv.effective_step = None
            skipped += 1
        elif sv.missing_columns or sv.type_mismatch_columns:
            sv.status = "partial"
            adj_step = dict(step_dict)
            adj_step["columns"] = list(sv.valid_columns)
            sv.effective_step = adj_step
            applicable += 1
            partial += 1
        else:
            sv.status = "valid"
            sv.effective_step = dict(step_dict)
            applicable += 1

        step_results.append(sv)

    return RecipeValidationResult(
        total_steps=len(steps),
        applicable_steps=applicable,
        partial_steps=partial,
        skipped_steps=skipped,
        step_results=step_results,
        all_warnings=all_warnings,
        missing_expected_columns=missing_expected,
        recipe_meta={
            "schema_version": recipe.get("schema_version", "1.0"),
            "app_name": recipe.get("app_name", APP_NAME),
            "created_at": recipe.get("created_at", ""),
        },
    )


def execute_validated_recipe(
    df: pd.DataFrame,
    validation: RecipeValidationResult,
    progress_callback: Optional[Callable[[str], None]] = None,
    checkpoint: Optional[Callable[[], None]] = None,
) -> RecipeExecutionResult:
    """Apply all valid/partial steps from a validated recipe deterministically."""
    check = checkpoint or (lambda: None)
    working_df = df
    executed_records: list[tuple[pd.DataFrame, dict[str, Any]]] = []
    skipped_reasons: list[str] = []

    applied_count = 0
    skipped_count = 0
    unchanged_count = 0

    total = validation.total_steps
    for sv in validation.step_results:
        check()
        if sv.status == "skipped" or sv.effective_step is None:
            skipped_count += 1
            if sv.warnings:
                skipped_reasons.extend(sv.warnings)
            continue

        step_spec = sv.effective_step
        if progress_callback is not None:
            progress_callback(
                tr("Şablon uygulanıyor ({}/{}): {}...", sv.step_index, total, step_spec["action"])
            )

        if len(working_df.columns) == 0 or (
            step_spec["action"] == "handle_outliers"
            and not step_spec["columns"]
            and not any(is_true_numeric_series(working_df[c]) for c in working_df.columns)
        ):
            skipped_count += 1
            skipped_reasons.append(
                f"Adım #{sv.step_index}: Önceki adımlardan sonra uygun sütun kalmadı."
            )
            continue

        # Re-check that columns still exist (in case an earlier step dropped empty/constant columns)
        if step_spec["columns"]:
            remaining_cols = [c for c in step_spec["columns"] if c in working_df.columns]
            if not remaining_cols:
                skipped_count += 1
                skipped_reasons.append(
                    f"Adım #{sv.step_index}: Hedef sütunlar önceki adımlarda kaldırıldığı için atlandı."
                )
                continue
            step_spec = dict(step_spec)
            step_spec["columns"] = remaining_cols

        new_df, meta = DataCleaner.apply_step(working_df, step_spec, checkpoint=checkpoint)
        check()
        if meta.get("changed", False):
            working_df = new_df
            executed_records.append((new_df, meta))
            applied_count += 1
        else:
            unchanged_count += 1

    return RecipeExecutionResult(
        final_df=working_df,
        executed_steps=executed_records,
        total_steps=total,
        applied_count=applied_count,
        skipped_count=skipped_count,
        unchanged_count=unchanged_count,
        skipped_reasons=skipped_reasons,
    )
