"""Deterministic data cleaning operations and serializable undoable PipelineManager."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional, Union

import numpy as np
import pandas as pd
from sklearn.impute import KNNImputer
from sklearn.preprocessing import StandardScaler

from core.analyzer import (
    compute_outlier_bounds,
    compute_outlier_mask,
    is_identifier_like,
    is_true_numeric_series,
)
from core.data_loader import normalize_column_names
from core.structured_source import query_dataframe
from localization import tr


SUPPORTED_ACTIONS = {
    "drop_duplicates",
    "strip_whitespace",
    "drop_empty_or_constant",
    "drop_missing",
    "impute_stat",
    "impute_knn",
    "handle_outliers",
    "sql_query",
}

ACTION_META_LABELS: dict[str, tuple[str, str]] = {
    "drop_duplicates": ("Genel Hijyen", "Tekrar Eden Satırları Sil"),
    "strip_whitespace": ("Genel Hijyen", "Metin Boşluklarını Temizle"),
    "drop_empty_or_constant": ("Genel Hijyen", "Boş/Sabit Sütunları Kaldır"),
    "drop_missing": ("Eksik Veri", "Eksik Satırları Sil (dropna)"),
    "impute_stat": ("Eksik Veri", "İstatistiksel Eksik Veri Doldurma"),
    "impute_knn": ("Eksik Veri", "KNNImputer (ML)"),
    "handle_outliers": ("Aykırı Değer", "Aykırı Değer İşleme"),
    "sql_query": ("SQL", "SQL sorgusu"),
}


def _metadata_text(value: object) -> str:
    return value if isinstance(value, str) else str(value)


@dataclass
class PipelineStep:
    """Single deterministic, serializable, and reversible cleaning step."""

    step_id: int
    action: str
    columns: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    timestamp: str = ""
    category: str = ""
    action_name: str = ""
    rows_before: int = 0
    cols_before: int = 0
    rows_after: int = 0
    cols_after: int = 0
    previous_df: Optional[pd.DataFrame] = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now().strftime("%H:%M:%S")
        default_cat, default_name = ACTION_META_LABELS.get(
            self.action, ("Temizleme", self.action)
        )
        if not self.category:
            self.category = tr(default_cat)
        if not self.action_name:
            self.action_name = tr(default_name)

    @property
    def description(self) -> str:
        """Backward-compatible alias for human-readable summary."""
        return self.summary

    def to_dict(self) -> dict[str, Any]:
        """Serialize step into the canonical deterministic JSON schema."""
        return {
            "step_id": int(self.step_id),
            "action": str(self.action),
            "columns": list(self.columns),
            "params": dict(self.params),
            "summary": str(self.summary),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PipelineStep":
        """Deserialize a canonical step dictionary."""
        return cls(
            step_id=int(data.get("step_id", 0)),
            action=str(data.get("action", "")),
            columns=[str(c) for c in (data.get("columns") or [])],
            params=dict(data.get("params") or {}),
            summary=str(data.get("summary", "")),
        )

    def format_log_entry(self) -> str:
        return f"#{self.step_id} [{self.category}] {self.action_name}\n{self.summary}"


class DataCleaner:
    """Deterministic stateless cleaning transformations routed through apply_step()."""

    @staticmethod
    def _validate_columns(df: pd.DataFrame, columns: Optional[list[str]]) -> list[str]:
        if not columns:
            return list(df.columns)
        valid = [c for c in columns if c in df.columns]
        if not valid:
            raise ValueError(tr('Seçilen sütunların hiçbiri veri setinde bulunamadı.'))
        return valid

    # -------------------- Central Deterministic Dispatcher --------------------

    @classmethod
    def apply_step(
        cls, df: pd.DataFrame, step: Union[PipelineStep, dict[str, Any]], *, checkpoint=None,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        """Execute any standardized cleaning step deterministically on a DataFrame.

        Used identically by both interactive UI actions and JSON recipe execution.
        """
        step_dict = step.to_dict() if isinstance(step, PipelineStep) else dict(step)
        action = str(step_dict.get("action", "")).strip()
        raw_cols = step_dict.get("columns") or []
        columns = [str(c) for c in raw_cols] if raw_cols else None
        params = dict(step_dict.get("params") or {})

        if action == "sql_query":
            sql = params.get("query")
            result = query_dataframe(df, sql, checkpoint)
            result.columns = normalize_column_names(result.columns)
            return result, {
                "action": "sql_query",
                "params": {"query": sql},
                "changed": not result.equals(df),
                "summary": tr('Sorgu sonucu: {} satır, {} sütun.', f'{len(result):,}', f'{len(result.columns):,}'),
            }

        if action == "drop_duplicates":
            return cls.drop_duplicates(df, subset=columns)

        if action == "strip_whitespace":
            return cls.trim_whitespace(df, columns=columns)

        if action == "drop_empty_or_constant":
            return cls.drop_empty_or_constant_columns(
                df,
                drop_empty=bool(params.get("drop_empty", True)),
                drop_constant=bool(params.get("drop_constant", True)),
            )

        if action == "drop_missing":
            return cls.impute_missing(df, method="dropna", columns=columns)

        if action == "impute_stat":
            strategy = str(params.get("strategy", "median")).lower().strip()
            fill_value = params.get("fill_value")
            if fill_value is not None:
                fill_value = str(fill_value)
            return cls.impute_missing(
                df,
                method=strategy,
                columns=columns,
                constant_value=fill_value,
            )

        if action == "impute_knn":
            n_neighbors = int(params.get("n_neighbors", params.get("k", 5)))
            scale = bool(params.get("scale", True))
            return cls.impute_missing(
                df,
                method="knn",
                columns=columns,
                knn_neighbors=n_neighbors,
                scale=scale,
                feature_columns=params.get("feature_columns"),
                checkpoint=checkpoint,
            )

        if action == "handle_outliers":
            method = str(params.get("method", "iqr")).lower().strip()
            strategy = str(params.get("strategy", params.get("action", "clip"))).lower().strip()
            return cls.handle_outliers(
                df,
                method=method,
                action=strategy,
                columns=columns,
            )

        raise ValueError(tr("Desteklenmeyen işlem tipi: '{}'", action))

    # -------------------- 1. General Hygiene --------------------

    @staticmethod
    def drop_duplicates(
        df: pd.DataFrame, subset: Optional[list[str]] = None
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        valid_subset = DataCleaner._validate_columns(df, subset) if subset else None
        before = len(df)
        new_df = df.drop_duplicates(subset=valid_subset).reset_index(drop=True)
        removed = before - len(new_df)
        summary = (
            tr('{} tekrar eden satır silindi ({} -> {} satır).', f'{removed:,}', f'{before:,}', f'{len(new_df):,}')
            if removed > 0
            else tr('Tekrar eden satır bulunamadı.')
        )
        return new_df, {
            "changed": removed > 0,
            "removed_rows": removed,
            "action": "drop_duplicates",
            "columns": valid_subset or [],
            "params": {},
            "summary": summary,
            "description": summary,
            "category": tr('Genel Hijyen'),
            "action_name": tr('Tekrar Eden Satırları Sil'),
        }

    @staticmethod
    def trim_whitespace(
        df: pd.DataFrame, columns: Optional[list[str]] = None
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        new_df = df.copy()
        target_cols = DataCleaner._validate_columns(df, columns)
        explicit_cols = target_cols if columns else []
        modified_cells = 0
        touched_cols: list[str] = []

        for col in target_cols:
            series = new_df[col]
            if (
                pd.api.types.is_string_dtype(series)
                or pd.api.types.is_object_dtype(series)
                or isinstance(series.dtype, pd.CategoricalDtype)
            ):
                if isinstance(series.dtype, pd.CategoricalDtype):
                    series_str = series.astype("object")
                else:
                    series_str = series

                non_null_mask = series_str.notna()
                if not non_null_mask.any():
                    continue

                original_vals = series_str[non_null_mask]
                stripped_vals = original_vals.map(
                    lambda v: v.strip() if isinstance(v, str) else v
                )
                diff_count = int((original_vals != stripped_vals).fillna(False).sum())
                if diff_count > 0:
                    updated = series_str.copy()
                    updated.loc[non_null_mask] = stripped_vals
                    new_df[col] = updated
                    modified_cells += diff_count
                    touched_cols.append(col)

        summary = (
            tr('{} metin sütununda {} hücrenin baş/son boşlukları temizlendi.', len(touched_cols), f'{modified_cells:,}')
            if modified_cells > 0
            else tr('Temizlenecek baş/son boşluk bulunamadı.')
        )
        return new_df, {
            "changed": modified_cells > 0,
            "modified_cells": modified_cells,
            "touched_columns": touched_cols,
            "action": "strip_whitespace",
            "columns": explicit_cols if explicit_cols else [],
            "params": {},
            "summary": summary,
            "description": summary,
            "category": tr('Genel Hijyen'),
            "action_name": tr('Metin Boşluklarını Temizle'),
        }

    @staticmethod
    def drop_empty_or_constant_columns(
        df: pd.DataFrame, drop_empty: bool = True, drop_constant: bool = True
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        to_drop: list[str] = []
        empty_cols: list[str] = []
        constant_cols: list[str] = []

        for col in df.columns:
            non_null_count = int(df[col].notna().sum())
            if drop_empty and non_null_count == 0:
                to_drop.append(col)
                empty_cols.append(col)
            elif drop_constant and non_null_count == len(df) and df[col].nunique() == 1:
                to_drop.append(col)
                constant_cols.append(col)

        new_df = df.drop(columns=to_drop) if to_drop else df.copy()

        if to_drop:
            names_preview = ", ".join(to_drop[:5])
            if len(to_drop) > 5:
                names_preview += f" (+{len(to_drop) - 5})"
            summary = tr('{} sütun kaldırıldı ({}).', len(to_drop), names_preview)
        else:
            summary = tr('Tamamen boş veya sabit sütun bulunamadı.')

        return new_df, {
            "changed": len(to_drop) > 0,
            "dropped_columns": to_drop,
            "empty_columns": empty_cols,
            "constant_columns": constant_cols,
            "action": "drop_empty_or_constant",
            "columns": [],
            "params": {"drop_empty": bool(drop_empty), "drop_constant": bool(drop_constant)},
            "summary": summary,
            "description": summary,
            "category": tr('Genel Hijyen'),
            "action_name": tr('Boş/Sabit Sütunları Kaldır'),
        }

    # -------------------- 2. Missing Value Imputation --------------------

    @staticmethod
    def impute_missing(
        df: pd.DataFrame,
        method: str,
        columns: Optional[list[str]] = None,
        constant_value: Optional[str] = None,
        knn_neighbors: int = 5,
        scale: bool = True,
        feature_columns: Optional[list[str]] = None,
        checkpoint=None,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        """Handle missing values via dropna, mean, median, mode, constant, or KNNImputer."""
        method = method.lower().strip()
        target_cols = DataCleaner._validate_columns(df, columns)
        explicit_cols = target_cols if columns else []
        if not target_cols:
            raise ValueError(tr('İşlem uygulanacak geçerli sütun seçilmedi.'))

        new_df = df.copy()

        if method == "dropna":
            before = len(new_df)
            new_df = new_df.dropna(subset=target_cols).reset_index(drop=True)
            removed = before - len(new_df)
            summary = (
                tr('{} eksik değerli satır silindi ({} -> {} satır).', f'{removed:,}', f'{before:,}', f'{len(new_df):,}')
                if removed > 0
                else tr('Seçili sütunlarda eksik satır bulunamadı.')
            )
            return new_df, {
                "changed": removed > 0,
                "removed_rows": removed,
                "action": "drop_missing",
                "columns": explicit_cols if explicit_cols else [],
                "params": {},
                "summary": summary,
                "description": summary,
                "category": tr('Eksik Veri'),
                "action_name": tr('Eksik Satırları Sil (dropna)'),
            }

        if method == "knn":
            return DataCleaner._impute_knn(
                new_df,
                target_cols=target_cols,
                explicit_cols=explicit_cols,
                n_neighbors=knn_neighbors,
                scale=scale,
                feature_columns=feature_columns,
                checkpoint=checkpoint,
            )

        filled_cells = 0
        filled_cols: list[str] = []
        skipped_cols: list[str] = []

        for col in target_cols:
            na_mask = new_df[col].isna()
            na_count = int(na_mask.sum())
            if na_count == 0:
                continue

            if method in ("mean", "median"):
                if not is_true_numeric_series(new_df[col]):
                    skipped_cols.append(col)
                    continue
                numeric_s = pd.to_numeric(new_df[col], errors="coerce")
                valid = numeric_s.dropna()
                if valid.empty:
                    skipped_cols.append(col)
                    continue
                fill_val = float(valid.mean() if method == "mean" else valid.median())
                new_df[col] = numeric_s.astype("float64").fillna(fill_val)
                filled_cells += na_count
                filled_cols.append(col)

            elif method == "mode":
                modes = new_df[col].mode(dropna=True)
                if modes.empty:
                    skipped_cols.append(col)
                    continue
                fill_val = modes.iloc[0]
                new_df[col] = new_df[col].fillna(fill_val)
                filled_cells += na_count
                filled_cols.append(col)

            elif method == "constant":
                if constant_value is None or constant_value == "":
                    raise ValueError(tr('Sabit değer doldurma için bir değer girmelisiniz.'))
                if is_true_numeric_series(new_df[col]):
                    try:
                        parsed_num = float(str(constant_value).replace(",", "."))
                    except ValueError as exc:
                        if not explicit_cols:
                            skipped_cols.append(col)
                            continue
                        raise ValueError(
                            tr("'{}' sayısal sütunu için '{}' geçerli bir sayı değil.", col, constant_value)
                        ) from exc
                    if not np.isfinite(parsed_num):
                        if not explicit_cols:
                            skipped_cols.append(col)
                            continue
                        raise ValueError(tr("'{}' sayısal sütunu için sonlu bir sayı girin.", col))
                    new_df[col] = (
                        pd.to_numeric(new_df[col], errors="coerce")
                        .astype("float64")
                        .fillna(parsed_num)
                    )
                else:
                    if isinstance(new_df[col].dtype, pd.CategoricalDtype):
                        new_df[col] = new_df[col].astype("object")
                    new_df[col] = new_df[col].fillna(constant_value)
                filled_cells += na_count
                filled_cols.append(col)
            else:
                raise ValueError(tr('Desteklenmeyen doldurma yöntemi: {}', method))

        label_map = {
            "mean": tr('Ortalama (Mean)'),
            "median": tr('Medyan (Median)'),
            "mode": tr('Mod (En Sık Değer)'),
            "constant": tr('Sabit Değer ({})', constant_value),
        }
        action_label = tr('{} ile Doldur', label_map.get(method, method))

        if filled_cells > 0:
            col_preview = ", ".join(filled_cols[:4])
            if len(filled_cols) > 4:
                col_preview += f" (+{len(filled_cols) - 4})"
            summary = tr('{} sütunda ({}) {} eksik hücre dolduruldu.', len(filled_cols), col_preview, f'{filled_cells:,}')
            if skipped_cols:
                summary = tr('{}{}', summary, tr(' ({} uygunsuz sütun atlandı)', len(skipped_cols)))
        else:
            summary = tr('Seçili sütunlarda bu yöntemle doldurulacak eksik hücre bulunamadı.')

        step_params: dict[str, Any] = {"strategy": method}
        if method == "constant":
            step_params["fill_value"] = constant_value

        return new_df, {
            "changed": filled_cells > 0,
            "filled_cells": filled_cells,
            "filled_columns": filled_cols,
            "skipped_columns": skipped_cols,
            "action": "impute_stat",
            "columns": explicit_cols,
            "params": step_params,
            "summary": summary,
            "description": summary,
            "category": tr('Eksik Veri'),
            "action_name": action_label,
        }

    @staticmethod
    def _impute_knn(
        df: pd.DataFrame,
        target_cols: list[str],
        explicit_cols: list[str],
        n_neighbors: int = 5,
        scale: bool = True,
        feature_columns: Optional[list[str]] = None,
        checkpoint=None,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        """Impute missing numeric values via optional StandardScaler + KNNImputer."""
        if n_neighbors < 1:
            raise ValueError(tr('KNN komşu sayısı (k) en az 1 olmalıdır.'))

        eligible = [c for c in df.columns if is_true_numeric_series(df[c]) and df[c].notna().any()]
        if feature_columns is None:
            all_numeric_cols = [c for c in eligible if not is_identifier_like(df[c])]
        else:
            if not isinstance(feature_columns, list) or not all(isinstance(c, str) for c in feature_columns):
                raise ValueError(tr('KNN özellik sütunları bir sütun adı listesi olmalıdır.'))
            all_numeric_cols = [c for c in eligible if c in feature_columns]
        target_numeric = [
            c for c in target_cols
            if c in eligible and df[c].isna().any()
        ]
        # Targets also belong to the imputation matrix, even if the user only
        # picked additional predictors in the feature selector.
        all_numeric_cols = list(dict.fromkeys(all_numeric_cols + target_numeric))
        params = {"n_neighbors": int(n_neighbors), "scale": bool(scale)}
        if feature_columns is not None:
            params["feature_columns"] = list(feature_columns)

        if not target_numeric:
            summary = tr('Seçili sütunlarda KNN ile doldurulacak eksik sayısal veri bulunamadı.')
            return df, {
                "changed": False,
                "filled_cells": 0,
                "action": "impute_knn",
                "columns": explicit_cols,
                "params": params,
                "summary": summary,
                "description": summary,
                "category": tr('Eksik Veri'),
                "action_name": f"KNNImputer (k={n_neighbors})",
            }

        numeric_matrix = (
            df[all_numeric_cols]
            .apply(pd.to_numeric, errors="coerce")
            .to_numpy(dtype=np.float64, na_value=np.nan)
        )

        effective_k = min(int(n_neighbors), max(1, len(df) - 1))
        imputer = KNNImputer(n_neighbors=effective_k)

        if scale:
            scaler = StandardScaler()
            scaled_matrix = scaler.fit_transform(numeric_matrix)
            imputed_scaled = DataCleaner._knn_transform(imputer, scaled_matrix, checkpoint)
            imputed_original = scaler.inverse_transform(imputed_scaled)
        else:
            imputed_original = DataCleaner._knn_transform(imputer, numeric_matrix, checkpoint)

        new_df = df.copy()
        filled_cells = 0
        for col in target_numeric:
            col_idx = all_numeric_cols.index(col)
            na_mask = new_df[col].isna().to_numpy()
            count = int(na_mask.sum())
            if count > 0:
                updated_col = (
                    pd.to_numeric(new_df[col], errors="coerce")
                    .astype("float64")
                    .to_numpy(copy=True)
                )
                updated_col[na_mask] = imputed_original[na_mask, col_idx]
                new_df[col] = updated_col
                filled_cells += count

        col_preview = ", ".join(target_numeric[:4])
        if len(target_numeric) > 4:
            col_preview += f" (+{len(target_numeric) - 4})"

        scale_label = "StandardScaler + " if scale else ""
        summary = (
            tr('{}KNNImputer (k={}) ile {} sütunda ({}) {} eksik hücre dolduruldu.', scale_label, effective_k, len(target_numeric), col_preview, f'{filled_cells:,}')
        )
        return new_df, {
            "changed": filled_cells > 0,
            "filled_cells": filled_cells,
            "filled_columns": target_numeric,
            "effective_k": effective_k,
            "action": "impute_knn",
            "columns": explicit_cols,
            "params": params,
            "summary": summary,
            "description": summary,
            "category": tr('Eksik Veri'),
            "action_name": (
                f"KNNImputer (k={effective_k}, StandardScaler)"
                if scale
                else f"KNNImputer (k={effective_k})"
            ),
        }

    @staticmethod
    def _knn_transform(imputer, matrix: np.ndarray, checkpoint) -> np.ndarray:
        if checkpoint is None or len(matrix) <= 1024:
            return imputer.fit_transform(matrix)
        imputer.fit(matrix)
        output = np.empty_like(matrix)
        for start in range(0, len(matrix), 1024):
            checkpoint()
            end = min(start + 1024, len(matrix))
            output[start:end] = imputer.transform(matrix[start:end])
        return output

    # -------------------- 3. Outlier Treatment --------------------

    @staticmethod
    def handle_outliers(
        df: pd.DataFrame,
        method: str = "iqr",
        action: str = "clip",
        columns: Optional[list[str]] = None,
    ) -> tuple[pd.DataFrame, dict[str, Any]]:
        """Detect outliers via 'iqr' (1.5x) or 'zscore' (>3) and apply 'drop', 'clip', or 'median'."""
        method = method.lower().strip()
        strategy = action.lower().strip()

        candidate_cols = DataCleaner._validate_columns(df, columns)
        explicit_cols = candidate_cols if columns else []
        numeric_cols = [c for c in candidate_cols if is_true_numeric_series(df[c])]

        if not numeric_cols:
            raise ValueError(tr('Aykırı değer işlemi için en az bir sayısal sütun seçilmelidir.'))

        method_label = "IQR 1.5x" if method == "iqr" else "Z-Skoru > 3"
        strategy_labels = {
            "drop": tr('Aykırı Satırları Sil'),
            "clip": tr('Winsorize / Baskılama (Clip)'),
            "median": tr('Medyan ile Değiştir'),
        }
        if strategy not in strategy_labels:
            raise ValueError(tr('Desteklenmeyen aykırı değer aksiyonu: {}', strategy))

        new_df = df.copy()

        if strategy == "drop":
            combined_mask = pd.Series(False, index=new_df.index)
            touched_cols: list[str] = []
            for col in numeric_cols:
                mask = compute_outlier_mask(new_df[col], method=method)
                if mask.any():
                    combined_mask |= mask
                    touched_cols.append(col)

            removed = int(combined_mask.sum())
            if removed > 0:
                new_df = new_df.loc[~combined_mask].reset_index(drop=True)
            summary = (
                tr('{} yöntemine göre {} aykırı satır silindi ({} sütunda tespit edildi).', method_label, f'{removed:,}', len(touched_cols))
                if removed > 0
                else tr('{} yöntemine göre aykırı değer bulunamadı.', method_label)
            )
            return new_df, {
                "changed": removed > 0,
                "affected_count": removed,
                "touched_columns": touched_cols,
                "action": "handle_outliers",
                "columns": explicit_cols,
                "params": {"method": method, "strategy": strategy},
                "summary": summary,
                "description": summary,
                "category": tr('Aykırı Değer'),
                "action_name": tr('{} ({})', strategy_labels[strategy], method_label),
            }

        modified_cells = 0
        touched_cols = []

        for col in numeric_cols:
            numeric_s = pd.to_numeric(new_df[col], errors="coerce")
            lower, upper = compute_outlier_bounds(numeric_s, method=method)
            if lower is None or upper is None:
                continue

            mask = ((numeric_s < lower) | (numeric_s > upper)).fillna(False)
            outlier_count = int(mask.sum())
            if outlier_count == 0:
                continue

            float_s = numeric_s.astype("float64")
            if strategy == "clip":
                new_df[col] = float_s.clip(lower=lower, upper=upper)
            elif strategy == "median":
                med = float(float_s.dropna().median())
                updated = float_s.copy()
                updated.loc[mask] = med
                new_df[col] = updated

            modified_cells += outlier_count
            touched_cols.append(col)

        col_preview = ", ".join(touched_cols[:4])
        if len(touched_cols) > 4:
            col_preview += f" (+{len(touched_cols) - 4})"

        summary = (
            tr('{} ile {} sütunda ({}) {} aykırı değer işlendi.', method_label, len(touched_cols), col_preview, f'{modified_cells:,}')
            if modified_cells > 0
            else tr('{} yöntemine göre aykırı değer bulunamadı.', method_label)
        )
        return new_df, {
            "changed": modified_cells > 0,
            "affected_count": modified_cells,
            "touched_columns": touched_cols,
            "action": "handle_outliers",
            "columns": explicit_cols,
            "params": {"method": method, "strategy": strategy},
            "summary": summary,
            "description": summary,
            "category": tr('Aykırı Değer'),
            "action_name": tr('{} ({})', strategy_labels[strategy], method_label),
        }


class PipelineManager:
    """Manages raw/current DataFrames and an undoable, serializable cleaning pipeline."""

    def __init__(self) -> None:
        self._raw_df: Optional[pd.DataFrame] = None
        self._current_df: Optional[pd.DataFrame] = None
        self._history: list[PipelineStep] = []

    @property
    def has_data(self) -> bool:
        return self._current_df is not None

    @property
    def raw_df(self) -> Optional[pd.DataFrame]:
        return self._raw_df

    @property
    def current_df(self) -> Optional[pd.DataFrame]:
        return self._current_df

    @property
    def steps(self) -> list[PipelineStep]:
        return list(self._history)

    @property
    def step_count(self) -> int:
        return len(self._history)

    @property
    def can_undo(self) -> bool:
        return len(self._history) > 0

    def load_dataset(self, df: pd.DataFrame) -> None:
        """Initialize pipeline with a newly loaded dataset."""
        self._raw_df = df.copy(deep=True)
        self._current_df = df.copy(deep=True)
        self._history.clear()

    def export_step_dicts(self) -> list[dict[str, Any]]:
        """Return deterministic JSON-ready step dictionaries."""
        return [step.to_dict() for step in self._history]

    def commit_step(self, new_df: pd.DataFrame, meta: dict[str, Any]) -> Optional[PipelineStep]:
        """Record a cleaning result as a deterministic, undoable step."""
        if self._current_df is None:
            raise RuntimeError(tr('Aktif bir veri seti yüklü değil.'))

        if not meta.get("changed", True):
            return None

        rows_before, cols_before = self._current_df.shape
        rows_after, cols_after = new_df.shape

        action = str(meta.get("action", "custom"))
        columns = [str(c) for c in (meta.get("columns") or [])]
        params = dict(meta.get("params") or {})
        summary = _metadata_text(meta.get("summary", meta.get("description", "")))

        # DataCleaner never mutates frames in place, so snapshots can be shared (halves memory)
        step = PipelineStep(
            step_id=len(self._history) + 1,
            action=action,
            columns=columns,
            params=params,
            summary=summary,
            timestamp=datetime.now().strftime("%H:%M:%S"),
            category=_metadata_text(meta.get("category", "")),
            action_name=_metadata_text(meta.get("action_name", "")),
            rows_before=rows_before,
            cols_before=cols_before,
            rows_after=rows_after,
            cols_after=cols_after,
            previous_df=self._current_df,
        )
        self._current_df = new_df
        self._history.append(step)
        return step

    def apply_and_commit(
        self, step_spec: Union[PipelineStep, dict[str, Any]]
    ) -> tuple[Optional[PipelineStep], dict[str, Any]]:
        """Execute a deterministic step specification on current_df and commit if changed."""
        if self._current_df is None:
            raise RuntimeError("Aktif veri seti yok.")
        new_df, meta = DataCleaner.apply_step(self._current_df, step_spec)
        committed = self.commit_step(new_df, meta)
        return committed, meta

    def undo(self) -> Optional[PipelineStep]:
        """Revert the last cleaning step and return the reverted step."""
        if not self._history:
            return None
        last_step = self._history.pop()
        if last_step.previous_df is not None:
            self._current_df = last_step.previous_df
        return last_step

    def reset(self) -> bool:
        """Reset dataset back to raw original data and clear pipeline history."""
        if self._raw_df is None:
            return False
        had_changes = len(self._history) > 0
        self._current_df = self._raw_df.copy(deep=True)
        self._history.clear()
        return had_changes

    def clear(self) -> None:
        """Unload dataset completely and clear all pipeline history."""
        self._raw_df = None
        self._current_df = None
        self._history.clear()

    # Convenience synchronous execution methods (all routed through apply_step!)
    def run_drop_duplicates(
        self, subset: Optional[list[str]] = None
    ) -> tuple[Optional[PipelineStep], dict[str, Any]]:
        return self.apply_and_commit(
            {"action": "drop_duplicates", "columns": subset or [], "params": {}}
        )

    def run_trim_whitespace(
        self, columns: Optional[list[str]] = None
    ) -> tuple[Optional[PipelineStep], dict[str, Any]]:
        return self.apply_and_commit(
            {"action": "strip_whitespace", "columns": columns or [], "params": {}}
        )

    def run_drop_empty_or_constant(
        self, drop_empty: bool = True, drop_constant: bool = True
    ) -> tuple[Optional[PipelineStep], dict[str, Any]]:
        return self.apply_and_commit(
            {
                "action": "drop_empty_or_constant",
                "columns": [],
                "params": {"drop_empty": drop_empty, "drop_constant": drop_constant},
            }
        )

    def run_impute_missing(
        self,
        method: str,
        columns: Optional[list[str]] = None,
        constant_value: Optional[str] = None,
        knn_neighbors: int = 5,
        scale: bool = True,
        feature_columns: Optional[list[str]] = None,
    ) -> tuple[Optional[PipelineStep], dict[str, Any]]:
        method_norm = method.lower().strip()
        if method_norm == "dropna":
            spec = {"action": "drop_missing", "columns": columns or [], "params": {}}
        elif method_norm == "knn":
            params = {"n_neighbors": int(knn_neighbors), "scale": bool(scale)}
            if feature_columns is not None:
                params["feature_columns"] = feature_columns
            spec = {
                "action": "impute_knn",
                "columns": columns or [],
                "params": params,
            }
        else:
            params: dict[str, Any] = {"strategy": method_norm}
            if method_norm == "constant":
                params["fill_value"] = constant_value
            spec = {"action": "impute_stat", "columns": columns or [], "params": params}
        return self.apply_and_commit(spec)

    def run_handle_outliers(
        self,
        method: str = "iqr",
        action: str = "clip",
        columns: Optional[list[str]] = None,
    ) -> tuple[Optional[PipelineStep], dict[str, Any]]:
        return self.apply_and_commit(
            {
                "action": "handle_outliers",
                "columns": columns or [],
                "params": {"method": method, "strategy": action},
            }
        )
