"""Automated statistical profiling (Auto-EDA), outlier detection, and HTML report generation."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

import numpy as np
import pandas as pd
from scipy import stats

from core.data_loader import parse_date_series
from localization import active_language, retranslate, tr


SKEWNESS_THRESHOLD = 1.0
SKEW_RECOMMENDATION = "Çarpık dağılım — Medyan veya IQR önerilir"
DATE_HINT_PATTERN = re.compile(r"[-/.:]")


def shorten_analysis_label(value: str, limit: int = 48) -> str:
    text = " ".join(value.split()) or tr('(boş metin)')
    if len(text) <= limit:
        return text
    tail = min(10, limit // 3)
    return text[:limit - tail - 1] + "…" + text[-tail:] if tail else text[:limit - 1] + "…"


def format_analysis_number(value: float | None, precision: int = 10) -> str:
    """Format a statistic using significant digits and Turkish separators."""
    if value is None or not np.isfinite(value):
        return "—"
    if value == 0:
        return "0"
    number = format(value, f".{precision}g")
    if "e" in number and (abs(value) < 1e-4 or abs(value) >= 1e9):
        return number.replace(".", ",")
    fixed = format(Decimal(number), ",f")
    if "." in fixed:
        fixed = fixed.rstrip("0").rstrip(".")
    return fixed.translate(str.maketrans(",.", ".,"))


def _format_quartiles(values: tuple[float, float, float]) -> tuple[str, ...]:
    distinct_count = len(set(values))
    for precision in range(10, 18):
        formatted = tuple(format_analysis_number(value, precision) for value in values)
        if len(set(formatted)) == distinct_count:
            break
    return formatted


@dataclass
class DatasetSummary:
    """High-level summary metrics for KPI cards."""

    total_rows: int
    total_columns: int
    duplicate_rows: int
    total_missing_cells: int
    missing_ratio_pct: float
    memory_usage_mb: float
    numeric_cols: int = 0
    categorical_cols: int = 0
    datetime_cols: int = 0
    skewed_cols: int = 0


@dataclass
class ColumnProfile:
    """Per-column statistical profile."""

    name: str
    raw_dtype: str
    inferred_type: str  # "Sayısal", "Kategorik", "Tarih"
    missing_count: int
    missing_pct: float
    unique_count: int
    mean: Optional[float] = None
    std: Optional[float] = None
    median: Optional[float] = None
    q1: Optional[float] = None
    q3: Optional[float] = None
    iqr: Optional[float] = None
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    skewness: Optional[float] = None
    kurtosis: Optional[float] = None
    normality_p: Optional[float] = None
    normality_test: Optional[str] = None
    outliers_iqr: int = 0
    outliers_zscore: int = 0
    is_skewed: bool = False
    recommendation: str = ""
    top_value: Optional[str] = None
    top_freq: int = 0
    top_counts: list[tuple[str, int]] = field(default_factory=list)
    invalid_dates: int = 0

    def interpret(self, total_rows: int) -> str:
        """Explain the selected column using its existing profile."""
        if total_rows == 0:
            return tr('Tabloda yorumlanacak satır yok.')
        if self.unique_count == 0:
            return tr('Tarihe çevrilebilen değer yok.') if self.invalid_dates else tr('Bu sütunun tüm hücreleri boş.')

        notes = []
        valid_count = total_rows - self.missing_count
        if self.unique_count == 1:
            notes.append(tr('Tarihe çevrilebilen hücreler aynı değeri taşıyor.') if self.invalid_dates
                         else tr('Dolu hücrelerin tümü aynı değeri taşıyor.'))
        elif self.inferred_type == "Sayısal" and self.median is not None and np.isfinite(self.median):
            if self.is_skewed and self.skewness is not None:
                direction = tr('sağa') if self.skewness > 0 else tr('sola')
                median = format_analysis_number(self.median)
                notes.append(tr('Dağılım {} çarpık. Ortadaki değer (medyan) {}.', direction, median))
            elif self.q1 is not None and self.q3 is not None and np.isfinite([self.q1, self.q3]).all():
                lower, median, upper = _format_quartiles((self.q1, self.median, self.q3))
                notes.append(tr('Medyan {}.', median))
                if self.q1 == self.q3:
                    notes.append(tr('Alt ve üst çeyrek {} değerinde birleşiyor.', lower))
                else:
                    notes.append(tr('Dolu değerlerin ortadaki yarısı {} ile {} arasında.', lower, upper))
            if self.outliers_iqr:
                notes.append(tr('IQR kuralı {} değeri aykırı olarak işaretledi.', f'{self.outliers_iqr:,}'))
        elif self.inferred_type == "Tarih":
            notes.append(tr('Sütunda {} farklı tarih değeri var.', f'{self.unique_count:,}'))
        elif self.top_value is not None and valid_count > 0 and self.top_freq > 1:
            value = shorten_analysis_label(self.top_value)
            rate = f"{100 * self.top_freq / valid_count:.1f}".replace(".", ",")
            notes.append(tr('En sık görülen değerlerden “{}”, dolu satırların %{}’inde yer alıyor.', value, rate))
        else:
            notes.append(tr('Sütunda {} farklı değer var.', f'{self.unique_count:,}'))

        if self.missing_count:
            notes.append(tr('{} hücre eksik.', f'{self.missing_count:,}'))
        if self.invalid_dates:
            notes.append(tr('{} dolu değer tarihe çevrilemedi.', f'{self.invalid_dates:,}'))
        return " ".join(notes)


@dataclass
class AnalysisReport:
    """Complete Auto-EDA analysis output."""

    summary: DatasetSummary
    columns: list[ColumnProfile]
    pearson_corr: pd.DataFrame = field(default_factory=pd.DataFrame)
    spearman_corr: pd.DataFrame = field(default_factory=pd.DataFrame)

    def get_column_profile(self, col_name: str) -> Optional[ColumnProfile]:
        for profile in self.columns:
            if profile.name == col_name:
                return profile
        return None

    def get_skewed_columns(self) -> list[ColumnProfile]:
        return [c for c in self.columns if c.is_skewed]

    def interpret(self) -> str:
        """Summarize the most useful dataset-level findings."""
        summary = self.summary
        if summary.total_rows == 0:
            return tr('Tabloda yorumlanacak satır yok.')
        if summary.total_columns == 0:
            return tr('Tabloda yorumlanacak sütun yok.')

        notes = []
        if summary.total_missing_cells:
            column = max(self.columns, key=lambda profile: profile.missing_count)
            name = shorten_analysis_label(column.name)
            rate = f"{column.missing_pct:.1f}".replace(".", ",")
            notes.append(tr('En çok eksik değer “{}” sütununda (%{}).', name, rate))
        if summary.duplicate_rows:
            notes.append(tr('{} satır önceki bir kaydın birebir kopyası.', f'{summary.duplicate_rows:,}'))
        if summary.skewed_cols:
            notes.append(tr('{} sayısal sütunda belirgin çarpıklık var.', f'{summary.skewed_cols:,}'))
        return " ".join(notes) or tr('Tüm hücreler dolu ve satırlar benzersiz.')


def interpret_correlation(correlation: pd.DataFrame) -> str:
    """Describe the largest absolute coefficient between two distinct columns."""
    if len(correlation) < 2:
        return tr('İki sayısal sütun arasında katsayı hesaplamak için daha fazla geçerli veri gerekli.')

    matrix = correlation.to_numpy(dtype=float)
    best_pair = None
    best_magnitude = -1.0
    for row, values in enumerate(matrix[:-1]):
        tail = values[row + 1:]
        magnitude = np.where(np.isfinite(tail), np.abs(tail), -1.0)
        index = int(magnitude.argmax())
        if magnitude[index] > best_magnitude:
            best_pair = row, row + 1 + index
            best_magnitude = float(magnitude[index])

    if best_pair is None:
        return tr('Hesaplanabilen bir katsayı yok. Sütunların ortak dolu satırlarını ve sabit değerlerini kontrol edin.')
    if best_magnitude == 0:
        return tr('Hesaplanabilen tüm çiftlerde katsayı sıfır.')

    row, col = best_pair
    left = shorten_analysis_label(str(correlation.index[row]), 80)
    right = shorten_analysis_label(str(correlation.columns[col]), 80)
    if left == right:
        left, right = f"{row + 1} · {left}", f"{col + 1} · {right}"
    coefficient = f"{matrix[row, col]:+.2f}".replace(".", ",")
    return tr('Mutlak değeri en yüksek katsayı “{}” ile “{}” arasında ({}).', left, right, coefficient)


def is_true_numeric_series(series: pd.Series) -> bool:
    """Return True if series is numeric and NOT boolean."""
    return bool(
        pd.api.types.is_numeric_dtype(series)
        and not pd.api.types.is_bool_dtype(series)
    )


def is_identifier_like(series: pd.Series) -> bool:
    """True for integer columns whose values are all present and all unique (row IDs).

    Such columns carry no statistical signal and would distort distance-based imputation.
    The generated Python script mirrors this exact rule.
    """
    return bool(
        pd.api.types.is_integer_dtype(series)
        and not pd.api.types.is_bool_dtype(series)
        and len(series) > 1
        and series.notna().all()
        and series.nunique() == len(series)
    )


def infer_column_type(series: pd.Series) -> str:
    """Classify a pandas Series into 'Sayısal', 'Tarih', or 'Kategorik'."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return "Tarih"
    if pd.api.types.is_bool_dtype(series):
        return "Kategorik"
    if pd.api.types.is_numeric_dtype(series):
        return "Sayısal"

    # Check string/object columns for date-like values safely
    non_null = series.dropna()
    if len(non_null) == 0:
        return "Kategorik"

    sample = non_null.astype(str).str.strip().head(200)
    # Require majority of samples to contain date separators and not be pure numbers
    looks_date_like = sample.map(
        lambda v: bool(DATE_HINT_PATTERN.search(v)) and 6 <= len(v) <= 32
    )
    if looks_date_like.mean() >= 0.85:
        try:
            parsed = parse_date_series(sample, errors="coerce")
            if parsed.notna().mean() >= 0.85:
                return "Tarih"
        except Exception:
            pass

    return "Kategorik"


def compute_outlier_bounds(
    series: pd.Series, method: str = "iqr"
) -> tuple[Optional[float], Optional[float]]:
    """Compute lower and upper outlier thresholds consistently for analysis and cleaning.

    Methods:
        - 'iqr': [Q1 - 1.5 * IQR, Q3 + 1.5 * IQR]
        - 'zscore': [mean - 3 * std, mean + 3 * std] (sample std ddof=1)
    """
    vals = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=np.float64)
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        return None, None

    if method == "iqr":
        q1 = float(np.percentile(vals, 25))
        q3 = float(np.percentile(vals, 75))
        iqr = q3 - q1
        return q1 - 1.5 * iqr, q3 + 1.5 * iqr

    if method == "zscore":
        if vals.size < 2:
            return None, None
        mean = float(np.mean(vals))
        std = float(np.std(vals, ddof=1))
        if std == 0.0 or not np.isfinite(std):
            return None, None
        return mean - 3.0 * std, mean + 3.0 * std

    raise ValueError(f"Geçersiz aykırı değer yöntemi: {method}")


def compute_outlier_mask(series: pd.Series, method: str = "iqr") -> pd.Series:
    """Return boolean Series marking outlier entries (NaNs are False)."""
    numeric = pd.to_numeric(series, errors="coerce")
    lower, upper = compute_outlier_bounds(numeric, method=method)
    if lower is None or upper is None:
        return pd.Series(False, index=series.index)
    mask = (numeric < lower) | (numeric > upper)
    return mask.fillna(False)


class DataAnalyzer:
    """Statistical profiling engine for DataFrames."""

    @classmethod
    def analyze(cls, df: pd.DataFrame, *, checkpoint=None, progress=None) -> AnalysisReport:
        check = checkpoint or (lambda: None)
        check()
        total_rows, total_cols = df.shape
        total_cells = total_rows * total_cols
        total_missing = int(df.isna().sum().sum()) if total_cells > 0 else 0
        missing_ratio_pct = (total_missing / total_cells * 100.0) if total_cells > 0 else 0.0
        duplicate_rows = int(df.duplicated().sum()) if total_rows > 0 else 0
        memory_mb = float(df.memory_usage(deep=True).sum()) / (1024.0 * 1024.0)

        profiles: list[ColumnProfile] = []
        numeric_cols_list: list[str] = []
        numeric_count = 0
        categorical_count = 0
        datetime_count = 0
        skewed_count = 0

        for index, col in enumerate(df.columns):
            check()
            if progress and index % 10 == 0:
                progress(tr('Sütunlar inceleniyor · {} / {}', f'{index + 1:,}', f'{total_cols:,}'))
            series = df[col]
            inferred_type = infer_column_type(series)
            missing_count = int(series.isna().sum())
            missing_pct = (missing_count / total_rows * 100.0) if total_rows > 0 else 0.0
            values = series
            if inferred_type == "Tarih" and not pd.api.types.is_datetime64_any_dtype(series):
                values = parse_date_series(series, errors="coerce")

            profile = ColumnProfile(
                name=str(col),
                raw_dtype=str(series.dtype),
                inferred_type=inferred_type,
                missing_count=missing_count,
                missing_pct=missing_pct,
                unique_count=int(values.nunique(dropna=True)),
                invalid_dates=int(values.isna().sum()) - missing_count if values is not series else 0,
            )

            if inferred_type == "Sayısal":
                numeric_count += 1
                numeric_cols_list.append(str(col))
                cls._populate_numeric_stats(profile, series)
                if profile.is_skewed:
                    skewed_count += 1
            elif inferred_type == "Tarih":
                datetime_count += 1
                cls._populate_categorical_stats(profile, values)
            else:
                categorical_count += 1
                cls._populate_categorical_stats(profile, series)

            profiles.append(profile)

        if progress:
            progress(tr('Pearson korelasyonu hesaplanıyor…'))
        pearson_corr = cls.compute_correlation(df, numeric_cols_list, method="pearson", checkpoint=checkpoint)
        if progress:
            progress(tr('Spearman korelasyonu hesaplanıyor…'))
        spearman_corr = cls.compute_correlation(df, numeric_cols_list, method="spearman", checkpoint=checkpoint)
        check()

        summary = DatasetSummary(
            total_rows=total_rows,
            total_columns=total_cols,
            duplicate_rows=duplicate_rows,
            total_missing_cells=total_missing,
            missing_ratio_pct=missing_ratio_pct,
            memory_usage_mb=memory_mb,
            numeric_cols=numeric_count,
            categorical_cols=categorical_count,
            datetime_cols=datetime_count,
            skewed_cols=skewed_count,
        )

        return AnalysisReport(
            summary=summary,
            columns=profiles,
            pearson_corr=pearson_corr,
            spearman_corr=spearman_corr,
        )

    @staticmethod
    def _populate_numeric_stats(profile: ColumnProfile, series: pd.Series) -> None:
        vals = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=np.float64)
        vals = vals[np.isfinite(vals)]
        n = vals.size

        if n == 0:
            profile.recommendation = tr('Tamamen boş sütun — Kaldırılabilir')
            return

        mean_val = float(np.mean(vals))
        std_val = float(np.std(vals, ddof=1)) if n >= 2 else 0.0
        q1 = float(np.percentile(vals, 25))
        median_val = float(np.percentile(vals, 50))
        q3 = float(np.percentile(vals, 75))
        iqr_val = q3 - q1

        profile.mean = mean_val
        profile.std = std_val
        profile.median = median_val
        profile.q1 = q1
        profile.q3 = q3
        profile.iqr = iqr_val
        profile.min_val = float(np.min(vals))
        profile.max_val = float(np.max(vals))

        # Skewness and Kurtosis using scipy.stats
        if std_val > 0.0 and n >= 3:
            skew_val = float(stats.skew(vals, bias=False))
            profile.skewness = skew_val if np.isfinite(skew_val) else 0.0
        else:
            profile.skewness = 0.0

        if std_val > 0.0 and n >= 4:
            kurt_val = float(stats.kurtosis(vals, bias=False))
            profile.kurtosis = kurt_val if np.isfinite(kurt_val) else 0.0
        else:
            profile.kurtosis = 0.0

        # Normality test (Shapiro-Wilk for <= 5000, D'Agostino-Pearson for > 5000)
        if std_val > 0.0 and n >= 3:
            try:
                if n <= 5000:
                    _, p_val = stats.shapiro(vals)
                    profile.normality_test = "Shapiro"
                else:
                    _, p_val = stats.normaltest(vals)
                    profile.normality_test = "D'Agostino"
                if np.isfinite(p_val):
                    profile.normality_p = float(p_val)
            except Exception:
                profile.normality_p = None

        # Outliers (IQR 1.5x and Z-Score |z| > 3)
        iqr_low = q1 - 1.5 * iqr_val
        iqr_high = q3 + 1.5 * iqr_val
        profile.outliers_iqr = int(np.sum((vals < iqr_low) | (vals > iqr_high)))

        if std_val > 0.0:
            z_scores = np.abs((vals - mean_val) / std_val)
            profile.outliers_zscore = int(np.sum(z_scores > 3.0))
        else:
            profile.outliers_zscore = 0

        # Distribution recommendation
        if profile.skewness is not None and abs(profile.skewness) > SKEWNESS_THRESHOLD:
            profile.is_skewed = True
            profile.recommendation = SKEW_RECOMMENDATION
        elif profile.unique_count == 1 and profile.missing_count == 0:
            profile.recommendation = tr('Sabit sütun — Kaldırılabilir')
        elif profile.outliers_iqr > 0:
            profile.recommendation = tr('Aykırı değer var — Winsorize/IQR incelenebilir')
        elif profile.missing_pct >= 40.0:
            profile.recommendation = tr('Yüksek eksik veri oranı (%40+)')
        else:
            profile.recommendation = tr('Belirgin çarpıklık saptanmadı')

    @staticmethod
    def _populate_categorical_stats(profile: ColumnProfile, series: pd.Series) -> None:
        non_null = series.dropna()
        if len(non_null) == 0:
            profile.recommendation = tr('Tamamen boş sütun — Kaldırılabilir')
            return

        vc = non_null.astype(str).value_counts()
        if not vc.empty:
            profile.top_value = str(vc.index[0])
            profile.top_freq = int(vc.iloc[0])
            profile.top_counts = [(str(value), int(count)) for value, count in vc.head(15).items()]

        if profile.unique_count == 1 and profile.missing_count == profile.invalid_dates == 0:
            profile.recommendation = tr('Sabit sütun — Kaldırılabilir')
        elif profile.missing_pct >= 40.0:
            profile.recommendation = tr('Yüksek eksik veri oranı (%40+)')
        else:
            profile.recommendation = "-"

    @staticmethod
    def compute_correlation(
        df: pd.DataFrame, numeric_cols: Optional[list[str]] = None, method: str = "pearson",
        *, checkpoint=None,
    ) -> pd.DataFrame:
        if numeric_cols is None:
            numeric_cols = [c for c in df.columns if is_true_numeric_series(df[c])]
        if len(numeric_cols) < 2:
            return pd.DataFrame()
        check = checkpoint or (lambda: None)
        check()
        sub = df[numeric_cols]
        if not all(pd.api.types.is_numeric_dtype(dtype) for dtype in sub.dtypes):
            sub = sub.apply(pd.to_numeric, errors="coerce")
        # Keep columns with at least 2 valid values
        valid_cols = [c for c in sub.columns if sub[c].notna().sum() >= 2]
        if len(valid_cols) < 2:
            return pd.DataFrame()
        if checkpoint is None or len(valid_cols) <= 24:
            result = sub[valid_cols].corr(method=method)
            check()
            return result

        blocks = [valid_cols[i:i + 16] for i in range(0, len(valid_cols), 16)]
        result = pd.DataFrame(np.nan, index=valid_cols, columns=valid_cols)
        for i, left in enumerate(blocks):
            for j in range(i, len(blocks)):
                check()
                right = blocks[j]
                block = sub[left if i == j else left + right].corr(method=method)
                values = block.loc[left, right].to_numpy()
                result.loc[left, right] = values
                if i != j:
                    result.loc[right, left] = values.T
        return result

    @staticmethod
    def generate_html_report(
        report: AnalysisReport,
        dataset_name: str,
        pipeline_steps: Optional[list[Any]] = None,
    ) -> str:
        """Build a standalone minimalist dark-theme HTML Auto-EDA report."""
        s = report.summary
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        col_rows_html: list[str] = []
        for col in report.columns:
            badge_cls = "badge-warn" if col.is_skewed else (
                "badge-danger" if col.missing_pct >= 40 else "badge-neutral"
            )
            norm_txt = "—"
            if col.normality_p is not None:
                norm_status = "Normal" if col.normality_p >= 0.05 else tr('Normal Değil')
                norm_txt = f"{norm_status} (p={col.normality_p:.4f})"

            col_rows_html.append(
                f"""
                <tr>
                    <td><strong>{html.escape(col.name)}</strong></td>
                    <td><span class="type-pill">{html.escape(tr(col.inferred_type))}</span></td>
                    <td>{col.missing_count:,} ({col.missing_pct:.1f}%)</td>
                    <td>{col.unique_count:,}</td>
                    <td>{format_analysis_number(col.mean)}</td>
                    <td>{format_analysis_number(col.std)}</td>
                    <td>{format_analysis_number(col.median)}</td>
                    <td>{format_analysis_number(col.iqr)}</td>
                    <td>{format_analysis_number(col.min_val)}</td>
                    <td>{format_analysis_number(col.max_val)}</td>
                    <td>{format_analysis_number(col.skewness, 4)}</td>
                    <td>{format_analysis_number(col.kurtosis, 4)}</td>
                    <td>{norm_txt}</td>
                    <td>{col.outliers_iqr:,}</td>
                    <td>{col.outliers_zscore:,}</td>
                    <td><span class="{badge_cls}">{html.escape(tr(col.recommendation))}</span></td>
                    <td class="analysis-comment">{html.escape(col.interpret(s.total_rows))}</td>
                </tr>
                """
            )

        # Correlation HTML table
        corr_message = tr("Korelasyon matrisi için en az 2 sayısal değişken gereklidir.")
        corr_html = f"<p class='muted'>{corr_message}</p>"
        if not report.pearson_corr.empty:
            corr_df = report.pearson_corr
            headers = "".join(f"<th>{html.escape(str(c))}</th>" for c in corr_df.columns)
            body_rows = []
            for idx_name, row in corr_df.iterrows():
                cells = []
                for val in row:
                    if pd.isna(val):
                        cells.append("<td>—</td>")
                    else:
                        cells.append(
                            f"<td class='corr-{min(6, int((float(val) + 1) * 3.5))}'>{val:.2f}</td>"
                        )
                body_rows.append(
                    f"<tr><th>{html.escape(str(idx_name))}</th>{''.join(cells)}</tr>"
                )
            corr_html = f"""
            <div class="table-wrap">
                <table>
                    <thead><tr><th>{tr('Değişken')}</th>{headers}</tr></thead>
                    <tbody>{''.join(body_rows)}</tbody>
                </table>
            </div>
            """

        # Pipeline log HTML
        if pipeline_steps:
            step_items = "".join(
                f"<li><strong>#{st.step_id} [{html.escape(retranslate(st.category))}] "
                f"{html.escape(retranslate(st.action_name))}:</strong> "
                f"{html.escape(retranslate(st.description))} <span class='muted'>({html.escape(st.timestamp)})</span></li>"
                for st in pipeline_steps
            )
            pipeline_html = f"<ul class='pipeline-list'>{step_items}</ul>"
        else:
            pipeline_html = f"<p class='muted'>{tr('Henüz temizleme adımı uygulanmadı (Ham veri).')}</p>"

        return f"""<!DOCTYPE html>
<html lang="{active_language()}">
<head>
<meta charset="UTF-8">
<title>{tr('Auto-EDA Raporu')} — {html.escape(dataset_name)}</title>
<style>
  body {{
    background: #121212; color: #EDEDED; font-family: "Inter", "Segoe UI", "SF Pro Text", system-ui, sans-serif;
    margin: 0; padding: 32px; line-height: 1.55;
  }}
  h1, h2 {{ margin: 0 0 12px 0; font-weight: 600; color: #EDEDED; }}
  .header {{
    display: flex; justify-content: space-between; align-items: baseline;
    border-bottom: 1px solid #2A2A2A; padding-bottom: 16px; margin-bottom: 24px;
  }}
  .muted {{ color: #8E8E93; font-size: 13px; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 1px; background: #2A2A2A; border: 1px solid #2A2A2A;
    border-radius: 8px; overflow: hidden; margin-bottom: 26px;
  }}
  .card {{
    background: #1A1A1A; padding: 16px 18px;
  }}
  .card-label {{ font-size: 11px; color: #8E8E93; font-weight: 500; }}
  .card-val {{ font-size: 23px; font-weight: 600; margin-top: 4px; color: #EDEDED; }}
  .section {{
    background: #1A1A1A; border: 1px solid #2A2A2A; border-radius: 8px;
    padding: 20px 22px; margin-bottom: 22px;
  }}
  .table-wrap {{ overflow-x: auto; }}
  .analysis-comment {{ min-width: 250px; white-space: normal; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{
    border-bottom: 1px solid #2A2A2A; padding: 9px 11px; text-align: left; white-space: nowrap;
  }}
  th {{ background: #121212; color: #8E8E93; font-weight: 600; border-bottom: 1px solid #2A2A2A; }}
  tr:nth-child(even) {{ background: #242424; }}
  .type-pill {{
    background: #242424; color: #EDEDED; border: 1px solid #2A2A2A;
    border-radius: 6px; padding: 2px 8px; font-size: 11px;
  }}
  .badge-warn {{
    background: #242424; color: #EDEDED; border: 1px solid #2A2A2A;
    border-radius: 6px; padding: 2px 8px; font-size: 11px; font-weight: 500;
  }}
  .badge-danger {{
    background: #242424; color: #EF4444; border: 1px solid #2A2A2A;
    border-radius: 6px; padding: 2px 8px; font-size: 11px;
  }}
  .badge-neutral {{ color: #8E8E93; font-size: 11.5px; }}
  .corr-0 {{ background: #121212; color: #EDEDED; }}
  .corr-1 {{ background: #1A1A1A; color: #EDEDED; }}
  .corr-2 {{ background: #242424; color: #EDEDED; }}
  .corr-3 {{ background: #2A2A2A; color: #EDEDED; }}
  .corr-4 {{ background: #8E8E93; color: #121212; }}
  .corr-5 {{ background: #EDEDED; color: #121212; }}
  .corr-6 {{ background: #FFFFFF; color: #121212; }}
  .pipeline-list {{ margin: 8px 0 0 18px; padding: 0; }}
  .pipeline-list li {{ margin-bottom: 6px; }}
</style>
</head>
<body>
  <div class="header">
    <div>
      <h1>Smart Data Cleaner &amp; {tr('Auto-EDA Raporu')}</h1>
      <div class="muted">{tr('Veri Seti')}: <strong>{html.escape(dataset_name)}</strong></div>
    </div>
    <div class="muted">{tr('Oluşturulma')}: {now_str}</div>
  </div>

  <div class="kpi-grid">
    <div class="card"><div class="card-label">{tr('Toplam Satır')}</div><div class="card-val">{s.total_rows:,}</div></div>
    <div class="card"><div class="card-label">{tr('Toplam Sütun')}</div><div class="card-val">{s.total_columns:,}</div></div>
    <div class="card"><div class="card-label">{tr('Tekrar Eden Satır')}</div><div class="card-val">{s.duplicate_rows:,}</div></div>
    <div class="card"><div class="card-label">{tr('Eksik Hücre Oranı')}</div><div class="card-val">%{s.missing_ratio_pct:.2f}</div><div class="muted">{tr('{} hücre', f'{s.total_missing_cells:,}')}</div></div>
    <div class="card"><div class="card-label">{tr('Bellek Kullanımı')}</div><div class="card-val">{s.memory_usage_mb:.2f} MB</div></div>
  </div>

  <div class="section">
    <h2>{tr('Sütun Bazlı İstatistiksel Profil')}</h2>
    <p>{html.escape(report.interpret())}</p>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{tr('Değişken')}</th><th>{tr('Tip')}</th><th>{tr('Eksik')}</th><th>{tr('Benzersiz')}</th>
            <th>{tr('Ortalama')}</th><th>{tr('Std. Sapma')}</th><th>{tr('Medyan')}</th><th>IQR</th>
            <th>Min</th><th>{tr('Maks')}</th><th>{tr('Çarpıklık')}</th><th>{tr('Basıklık')}</th>
            <th>{tr('Normallik')}</th><th>{tr('Aykırı (IQR)')}</th><th>{html.escape(tr('Aykırı (Z>3)'))}</th><th>{tr('Öneri / Not')}</th><th>{tr('Sütun yorumu')}</th>
          </tr>
        </thead>
        <tbody>
          {''.join(col_rows_html)}
        </tbody>
      </table>
    </div>
  </div>

  <div class="section">
    <h2>{tr('Pearson Korelasyon Matrisi')}</h2>
    <p>{html.escape(interpret_correlation(report.pearson_corr))}</p>
    {corr_html}
  </div>

  <div class="section">
    <h2>{tr('Uygulanan Temizleme İşlem Geçmişi (Pipeline)')}</h2>
    {pipeline_html}
  </div>
</body>
</html>
"""
