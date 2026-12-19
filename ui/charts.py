"""Calm, minimalist dark-themed Matplotlib charts with unified stat summary strip."""

from __future__ import annotations

from textwrap import fill

import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.colors import ListedColormap
from matplotlib.figure import Figure
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from scipy import stats

from core.analyzer import ColumnProfile, format_analysis_number, interpret_correlation, shorten_analysis_label
from styles import COLORS, make_icon
from localization import retranslate, tr
from ui.text_bindings import TextBindings


CHART_BG = COLORS["bg_surface"]
AXES_BG = COLORS["bg_input"]
GRID_COLOR = COLORS["border"]
TEXT_COLOR = COLORS["text_primary"]
MUTED_COLOR = COLORS["text_muted"]
KDE_COLOR = COLORS["text_secondary"]
SUCCESS_COLOR = COLORS["success"]
WARNING_COLOR = COLORS["warning"]
DANGER_COLOR = COLORS["danger"]

CORRELATION_COLORS = ListedColormap([
    COLORS["bg_main"], COLORS["bg_surface"], COLORS["bg_hover"], COLORS["border"],
    COLORS["text_secondary"], COLORS["text_primary"], COLORS["accent_hover"],
])


def _style_axes(ax, hide_top_right: bool = False) -> None:
    """Apply calm editorial dark styling to a Matplotlib Axes."""
    ax.set_facecolor(AXES_BG)
    for name, spine in ax.spines.items():
        if hide_top_right and name in ("top", "right"):
            spine.set_visible(False)
        else:
            spine.set_color(GRID_COLOR)
            spine.set_linewidth(0.9)
    ax.tick_params(color=MUTED_COLOR, labelcolor=TEXT_COLOR, labelsize=9, length=3)
    ax.xaxis.label.set_color(TEXT_COLOR)
    ax.yaxis.label.set_color(TEXT_COLOR)
    ax.title.set_color("#EDEDED")
    ax.grid(True, color=GRID_COLOR, linestyle="--", linewidth=0.6, alpha=1)
    ax.set_axisbelow(True)


def _axis_labels(names: list[str], *limits: int) -> list[list[str]]:
    labels = [[shorten_analysis_label(name, limit) for name in names] for limit in limits]
    if all(len(set(group)) == len(names) for group in labels):
        return labels
    return [
        [f"{index}·{shorten_analysis_label(name, limit - len(str(index)) - 1)}"
         for index, name in enumerate(names, 1)]
        for limit in limits
    ]


def _hovered_label(event, label_artists) -> str:
    if event.x is None or event.y is None:
        return ""
    renderer = event.canvas.get_renderer()
    return next((name for label, name in label_artists
                 if label.get_window_extent(renderer).contains(event.x, event.y)), "")


def _spaced_ticks(positions, labels, renderer, *, vertical: bool = False) -> list[int]:
    candidates = list(zip(positions, labels))
    if vertical:
        candidates.reverse()  # imshow lists its rows from the top down.
    edge = -np.inf
    kept = []
    gap = 2 if vertical else 5
    for position, label in candidates:
        box = label.get_window_extent(renderer)
        start, end = (box.y0, box.y1) if vertical else (box.x0, box.x1)
        if start >= edge + gap:
            kept.append(position)
            edge = end
    return kept[::-1] if vertical else kept


def _label_y_axis(ax, title: str, *, on_right: bool = False, color: str = TEXT_COLOR) -> None:
    """Keep axis captions horizontal, just above their scale."""
    ax.set_ylabel(title, rotation=0, ha="right" if on_right else "left", va="bottom", color=color, fontsize=8.8)
    ax.yaxis.set_label_coords(1.0 if on_right else 0.0, 1.025)
    offset = ax.yaxis.get_offset_text()
    offset.set_x(1.02 if on_right else -.02)
    offset.set_ha("left" if on_right else "right")


class AnalysisNote(QFrame):
    def __init__(self, heading: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("AnalysisNote")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 7, 11, 7)
        layout.setSpacing(11)
        self.heading = QLabel(tr(heading))
        self.heading.setObjectName("AnalysisNoteTitle")
        self._heading_text = heading
        layout.addWidget(self.heading, alignment=Qt.AlignmentFlag.AlignTop)
        self.comment = QLabel()
        self.comment.setTextFormat(Qt.TextFormat.PlainText)
        self.comment.setWordWrap(True)
        self.comment.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.comment, 1)
        self.hide()

    def set_comment(self, text: str) -> None:
        self.comment.setText(text)
        self.setVisible(bool(text))

    def refresh_heading(self) -> None:
        self.heading.setText(tr(self._heading_text))


class _ChartTitle(QLabel):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_title(title)

    def set_title(self, title: str) -> None:
        self._title = title
        self.setToolTip(title)
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        self.setText(self.fontMetrics().elidedText(
            self._title, Qt.TextElideMode.ElideMiddle, self.contentsRect().width()
        ))


class _StatCell(QWidget):
    """Borderless metric cell inside the unified variable stat strip."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("transparentSurface", True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(2)

        self.label_lbl = QLabel("—")
        self.label_lbl.setStyleSheet("font-size: 10.5px; font-weight: 500; color: #8E8E93;")
        self.val_lbl = QLabel("—")
        self.val_lbl.setStyleSheet("font-size: 13.5px; font-weight: 600; color: #EDEDED;")
        lay.addWidget(self.label_lbl)
        lay.addWidget(self.val_lbl)

    def set_chip(self, label: str, value: str, color: str = "#EDEDED") -> None:
        self.label_lbl.setText(label)
        self.val_lbl.setText(value)
        self.val_lbl.setStyleSheet(f"font-size: 13.5px; font-weight: 600; color: {color};")


class VariableChartWidget(QWidget):
    """Displays unified variable stat bar + Histogram/KDE & Boxplot or Top-15 Bar Chart."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("transparentSurface", True)
        self._current_col: str = ""
        self._pending_plot: tuple[pd.Series, ColumnProfile] | None = None
        self._text = TextBindings()
        self._placeholder = ""
        self._label_artists = []
        self._build_ui()
        self.show_placeholder(tr('Grafik görüntülemek için soldaki listeden bir değişken seçin.'))

    def _ensure_valid_figure_size(self) -> None:
        w, h = self.figure.get_size_inches()
        if not np.isfinite(w) or not np.isfinite(h) or w < 2.0 or h < 1.5:
            self.figure.set_size_inches(8.6, 4.9, forward=False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._pending_plot is not None:
            series, profile = self._pending_plot
            self._pending_plot = None
            self.plot_variable(series, profile)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        # Calm header bar
        header = QHBoxLayout()
        header.setSpacing(10)

        self.title_label = _ChartTitle(tr('Değişken Dağılımı'))
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600; color: #EDEDED;")
        header.addWidget(self.title_label, 1)

        self.save_btn = QPushButton()
        self._text.bind(self.save_btn.setText, 'PNG Kaydet')
        self.save_btn.setProperty("variant", "ghost")
        self.save_btn.setIcon(make_icon("export", "#8E8E93", 15))
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_figure)
        header.addWidget(self.save_btn)

        layout.addLayout(header)
        self.note = AnalysisNote('Grafik yorumu')
        layout.addWidget(self.note)

        # Unified sleek 4-metric stat strip (no box-in-box clutter)
        self.chips_container = QFrame()
        self.chips_container.setObjectName("StatStrip")
        chips_lay = QHBoxLayout(self.chips_container)
        chips_lay.setContentsMargins(2, 2, 2, 2)
        chips_lay.setSpacing(0)
        self._chips: list[_StatCell] = []
        for idx in range(4):
            cell = _StatCell()
            chips_lay.addWidget(cell, stretch=1)
            self._chips.append(cell)
            if idx < 3:
                div = QFrame()
                div.setObjectName("VDivider")
                chips_lay.addWidget(div)
        self.chips_container.setVisible(False)
        layout.addWidget(self.chips_container)

        # Matplotlib canvas cleanly blended into workspace surface
        self.figure = Figure(figsize=(8.6, 4.9), dpi=100, facecolor=CHART_BG, layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(300, 140)
        self.canvas.setStyleSheet(f"background-color: {CHART_BG}; border: none;")
        self.canvas.mpl_connect("motion_notify_event", self._show_label_tooltip)
        self.chart_scroll = QScrollArea()
        self.chart_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chart_scroll.setWidgetResizable(True)
        self.chart_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chart_scroll.setWidget(self.canvas)
        layout.addWidget(self.chart_scroll, stretch=1)

    def show_placeholder(self, message: str) -> None:
        self._placeholder = message
        self._current_col = ""
        self._pending_plot = None
        self._label_artists = []
        self.canvas.setToolTip("")
        self.title_label.set_title(tr('Değişken Dağılımı'))
        self.note.set_comment("")
        self.chips_container.setVisible(False)
        self.save_btn.setEnabled(False)
        self.canvas.setMinimumHeight(140)

        self._ensure_valid_figure_size()
        self.figure.clear()
        self.figure.set_facecolor(CHART_BG)
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(CHART_BG)
        ax.axis("off")
        ax.text(
            0.5,
            0.5,
            retranslate(message),
            ha="center",
            va="center",
            color=MUTED_COLOR,
            fontsize=11,
            transform=ax.transAxes,
        )
        self.canvas.draw()

    def refresh_language(self) -> None:
        self._text.refresh()
        self.note.refresh_heading()
        if self._placeholder:
            self.show_placeholder(self._placeholder)

    def _update_chips(self, profile: ColumnProfile) -> None:
        self.chips_container.setVisible(True)
        if profile.inferred_type == "Sayısal":
            mean_s = format_analysis_number(profile.mean, 5)
            med_s = format_analysis_number(profile.median, 5)
            std_s = format_analysis_number(profile.std, 5)
            skew_s = f"{profile.skewness:.2f}" if profile.skewness is not None else "—"
            self._chips[0].set_chip(tr('Ortalama / Medyan'), f"{mean_s} / {med_s}")
            self._chips[1].set_chip(tr('Std. Sapma / IQR'), f"{std_s} / {format_analysis_number(profile.iqr, 5)}")
            self._chips[2].set_chip(
                tr('Çarpıklık (Skew)'),
                skew_s,
                WARNING_COLOR if profile.is_skewed else SUCCESS_COLOR,
            )
            self._chips[3].set_chip(
                tr('Aykırı (IQR / Z>3)'),
                f"{profile.outliers_iqr:,}  /  {profile.outliers_zscore:,}",
                DANGER_COLOR if profile.outliers_iqr > 0 else SUCCESS_COLOR,
            )
        else:
            top_v = shorten_analysis_label(profile.top_value or "—", 20)
            self._chips[0].set_chip(tr('Benzersiz Değer'), f"{profile.unique_count:,}")
            self._chips[1].set_chip(
                tr('Eksik Değer'),
                f"{profile.missing_count:,} (%{profile.missing_pct:.1f})",
                WARNING_COLOR if profile.missing_count > 0 else SUCCESS_COLOR,
            )
            self._chips[2].set_chip(tr('En Sık Kategori'), top_v)
            self._chips[3].set_chip(tr('En Sık Frekans'), f"{profile.top_freq:,}")

    def plot_variable(self, series: pd.Series, profile: ColumnProfile) -> None:
        self._placeholder = ""
        self._current_col = profile.name
        self.title_label.set_title(f"{profile.name}  ·  {tr(profile.inferred_type)}")
        self.save_btn.setEnabled(True)
        self._update_chips(profile)

        if not self.isVisible():
            self._pending_plot = (series, profile)
            return

        self._pending_plot = None
        self._label_artists = []
        self.canvas.setToolTip("")
        self.canvas.setMinimumHeight(140)
        self.chart_scroll.verticalScrollBar().setValue(0)
        self._ensure_valid_figure_size()
        self.figure.clear()
        self.figure.set_facecolor(CHART_BG)

        if profile.inferred_type == "Sayısal":
            self._plot_numeric(series, profile)
        else:
            self._plot_categorical(series, profile)

        self.note.set_comment(profile.interpret(len(series)))
        self.canvas.draw()

    def _plot_numeric(self, series: pd.Series, profile: ColumnProfile) -> None:
        vals = pd.to_numeric(series, errors="coerce").dropna().to_numpy(dtype=np.float64)
        vals = vals[np.isfinite(vals)]

        if vals.size == 0:
            self.show_placeholder(tr("'{}' sütununda çizilecek geçerli sayısal veri yok.", profile.name))
            return

        gs = self.figure.add_gridspec(1, 2, width_ratios=[1.65, 1.0], wspace=0.18)
        ax_hist = self.figure.add_subplot(gs[0, 0])
        ax_box = self.figure.add_subplot(gs[0, 1])

        _style_axes(ax_hist, hide_top_right=False)
        ax_hist.spines["top"].set_visible(False)
        _style_axes(ax_box, hide_top_right=True)

        # ---- Left: Histogram + KDE ----
        x_min, x_max = float(vals.min()), float(vals.max())
        varying = x_min != x_max
        n_bins = min(38, max(8, int(np.sqrt(vals.size)))) if varying else 1
        counts, _, _ = ax_hist.hist(
            vals,
            bins=n_bins,
            color=COLORS["bg_hover"],
            edgecolor=MUTED_COLOR,
            linewidth=0.65,
            label=tr('Frekans'),
        )
        max_count = float(np.max(counts)) if len(counts) > 0 else 1.0
        ax_hist.set_ylim(0, max_count * 1.18)

        ax_hist.set_title(
            tr('Histogram ve yoğunluk'),
            fontsize=10.5,
            fontweight="semibold",
            pad=21,
        )
        ax_hist.set_xlabel(shorten_analysis_label(profile.name, 22), fontsize=9.0, labelpad=7)
        _label_y_axis(ax_hist, tr('Frekans'))

        ax_kde = None
        if varying and vals.size >= 3:
            try:
                # Keep the full histogram and estimate the density from a bounded sample.
                sample = vals
                if vals.size > 5000:
                    sample = np.random.default_rng(0).choice(vals, size=5000, replace=False)
                kde = stats.gaussian_kde(sample)
                pad = (x_max - x_min) * 0.04
                xs = np.linspace(x_min - pad, x_max + pad, 240)
                ys = kde(xs)
                ax_kde = ax_hist.twinx()
                ax_kde.plot(xs, ys, color=KDE_COLOR, linewidth=2.0, linestyle=":", label="KDE")
                max_kde = float(np.max(ys)) if len(ys) > 0 else 1.0
                ax_kde.set_ylim(0, max_kde * 1.18)
                _label_y_axis(ax_kde, tr('Yoğunluk (KDE)'), on_right=True)
                ax_kde.tick_params(axis="y", color=MUTED_COLOR, labelcolor=TEXT_COLOR, labelsize=9, length=3)
                ax_kde.yaxis.offsetText.set_color(TEXT_COLOR)
                ax_kde.yaxis.offsetText.set_fontsize(9)
                ax_kde.spines["top"].set_visible(False)
                ax_kde.spines["left"].set_visible(False)
                ax_kde.spines["bottom"].set_visible(False)
                ax_kde.spines["right"].set_color(GRID_COLOR)
                ax_kde.grid(False)
            except Exception:
                ax_kde = None

        if profile.mean is not None:
            ax_hist.axvline(
                profile.mean,
                color=WARNING_COLOR,
                linestyle="--",
                linewidth=1.45,
                label=tr('Ort. ({})', format_analysis_number(profile.mean, 6)),
            )
        if profile.median is not None:
            ax_hist.axvline(
                profile.median,
                color=SUCCESS_COLOR,
                linestyle="-",
                linewidth=1.65,
                label=tr('Med. ({})', format_analysis_number(profile.median, 6)),
            )

        handles, labels = ax_hist.get_legend_handles_labels()
        if ax_kde is not None:
            h2, l2 = ax_kde.get_legend_handles_labels()
            handles += h2
            labels += l2

        self.figure.legend(
            handles,
            labels,
            loc="outside lower center",
            ncol=len(labels),
            frameon=True,
            framealpha=1,
            facecolor=CHART_BG,
            edgecolor=GRID_COLOR,
            fontsize=8.5,
            columnspacing=1.4,
            handlelength=1.6,
            labelcolor=TEXT_COLOR,
        )

        # ---- Right: Boxplot ----
        ax_box.boxplot(
            vals,
            orientation="vertical",
            widths=0.42,
            patch_artist=True,
            showfliers=True,
            boxprops=dict(facecolor=COLORS["bg_hover"], edgecolor=MUTED_COLOR, linewidth=1.4),
            medianprops=dict(color=SUCCESS_COLOR, linewidth=2.2),
            whiskerprops=dict(color="#8E8E93", linewidth=1.2),
            capprops=dict(color="#8E8E93", linewidth=1.2),
            flierprops=dict(
                marker="o",
                markerfacecolor=DANGER_COLOR,
                markeredgecolor="#EF4444",
                markersize=5.5,
            ),
        )
        ax_box.set_title(
            tr('Kutu grafiği'),
            fontsize=10.5,
            fontweight="semibold",
            pad=21,
        )
        ax_box.set_xticks([1])
        ax_box.set_xticklabels([shorten_analysis_label(profile.name, 18)])
        _label_y_axis(ax_box, tr('Değer'))

    def _plot_categorical(self, series: pd.Series, profile: ColumnProfile) -> None:
        if not profile.top_counts:
            self.show_placeholder(tr("'{}' sütununda çizilecek değer yok.", profile.name))
            return

        names, counts = zip(*reversed(profile.top_counts))
        labels = [fill(label, width=28, break_on_hyphens=False) for label in _axis_labels(list(names), 82)[0]]
        row_heights = np.array([1 + .75 * label.count("\n") for label in labels])
        self.canvas.setMinimumHeight(max(140, round(58 + 19 * row_heights.sum())))
        total_valid = len(series) - profile.missing_count - profile.invalid_dates

        ax = self.figure.add_subplot(111)
        _style_axes(ax, hide_top_right=True)

        y_pos = np.cumsum(row_heights) - row_heights / 2

        bars = ax.barh(
            y_pos,
            counts,
            color=COLORS["text_secondary"],
            edgecolor=GRID_COLOR,
            linewidth=0.55,
            height=0.64,
        )

        ax.set_yticks(y_pos)
        ticks = ax.set_yticklabels(labels, fontsize=9, color=TEXT_COLOR)
        self._label_artists = list(zip(ticks, names))
        ax.set_ylim(0, row_heights.sum())
        ax.set_xlabel(tr('Gözlem Sayısı (Frekans)'), fontsize=9.0, labelpad=7)
        ax.set_title(
            tr('{} — En Sık Görülen İlk {} Kategori', shorten_analysis_label(profile.name, 34), len(labels)),
            fontsize=10.5,
            fontweight="semibold",
            pad=12,
        )
        ax.grid(True, axis="x", color=GRID_COLOR, linestyle="--", linewidth=0.6, alpha=1)
        ax.grid(False, axis="y")

        max_count = max(counts)
        ax.set_xlim(0, max_count * 1.24)

        for bar, cnt in zip(bars, counts):
            pct = (cnt / total_valid * 100.0) if total_valid > 0 else 0.0
            ax.text(
                bar.get_width() + max_count * 0.015,
                bar.get_y() + bar.get_height() / 2.0,
                f"{int(cnt):,} (%{pct:.1f})",
                va="center",
                ha="left",
                color=TEXT_COLOR,
                fontsize=8.5,
            )

    def _show_label_tooltip(self, event) -> None:
        name = _hovered_label(event, self._label_artists)
        if self.canvas.toolTip() != name:
            self.canvas.setToolTip(name)

    def _save_figure(self) -> None:
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in self._current_col)
        default_name = f"grafik_{safe_name or 'degisken'}.png"
        path, _ = QFileDialog.getSaveFileName(
            self, tr('Grafiği Kaydet'), default_name, tr('PNG Görseli (*.png)')
        )
        if not path:
            return
        try:
            self.figure.savefig(path, dpi=150, facecolor=CHART_BG, bbox_inches="tight")
        except Exception as exc:
            QMessageBox.critical(self, tr('Kayıt Hatası'), tr('Grafik kaydedilemedi:\n{}', exc))


class CorrelationHeatmapWidget(QWidget):
    """Calm dark-themed interactive correlation heatmap supporting Pearson and Spearman."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setProperty("transparentSurface", True)
        self._pearson: pd.DataFrame = pd.DataFrame()
        self._spearman: pd.DataFrame = pd.DataFrame()
        self._needs_redraw: bool = False
        self._matrix_ax = None
        self._label_artists = []
        self._export_key = []
        self._names: list[str] = []
        self._text = TextBindings()
        self._resize_timer = QTimer(self, singleShot=True, interval=75)
        self._resize_timer.timeout.connect(self.redraw)
        self._build_ui()
        self._draw_empty(tr('Korelasyon ısı haritası için bir veri seti yükleyin.'))

    def _ensure_valid_figure_size(self) -> None:
        w, h = self.figure.get_size_inches()
        if not np.isfinite(w) or not np.isfinite(h) or w < 2.0 or h < 1.5:
            self.figure.set_size_inches(8.0, 5.4, forward=False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._needs_redraw:
            self._needs_redraw = False
            self.redraw()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(10)

        title = QLabel()
        self._text.bind(title.setText, 'Korelasyon Isı Haritası')
        title.setStyleSheet("font-size: 15px; font-weight: 600; color: #EDEDED;")
        header.addWidget(title)

        header.addStretch(1)

        method_lbl = QLabel()
        self._text.bind(method_lbl.setText, 'Yöntem:')
        method_lbl.setProperty("muted", True)
        header.addWidget(method_lbl)

        self.method_combo = QComboBox()
        self._text.add_choice(self.method_combo, 'Pearson (Doğrusal)', "pearson")
        self._text.add_choice(self.method_combo, 'Spearman (Sıra / Monotonik)', "spearman")
        self.method_combo.currentIndexChanged.connect(self.redraw)
        header.addWidget(self.method_combo)

        self.save_btn = QPushButton()
        self._text.bind(self.save_btn.setText, 'PNG Kaydet')
        self.save_btn.setProperty("variant", "ghost")
        self.save_btn.setIcon(make_icon("export", "#8E8E93", 15))
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_figure)
        header.addWidget(self.save_btn)

        layout.addLayout(header)
        self.note = AnalysisNote('Korelasyon yorumu')
        layout.addWidget(self.note)

        self.figure = Figure(figsize=(8.0, 5.4), dpi=100, facecolor=CHART_BG, layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(360, 250)
        self.canvas.setStyleSheet(f"background-color: {CHART_BG}; border: none;")
        self.canvas.mpl_connect("resize_event", self._schedule_redraw)
        self.canvas.mpl_connect("motion_notify_event", self._show_label_tooltip)
        layout.addWidget(self.canvas, stretch=1)

    def set_correlations(self, pearson: pd.DataFrame, spearman: pd.DataFrame) -> None:
        self._pearson = pearson
        self._spearman = spearman
        self.redraw()

    def refresh_language(self) -> None:
        self._text.refresh()
        self.note.refresh_heading()
        self.redraw()

    def _draw_empty(self, message: str) -> None:
        self.save_btn.setEnabled(False)
        self._ensure_valid_figure_size()
        self.figure.clear()
        self.figure.set_facecolor(CHART_BG)
        ax = self.figure.add_subplot(111)
        ax.set_facecolor(CHART_BG)
        ax.axis("off")
        ax.text(
            0.5,
            0.5,
            message,
            ha="center",
            va="center",
            color=MUTED_COLOR,
            fontsize=11,
            transform=ax.transAxes,
        )
        self.canvas.draw()

    def _schedule_redraw(self, _event) -> None:
        if self.isVisible():
            self._resize_timer.start()
        else:
            self._needs_redraw = True

    def redraw(self) -> None:
        self._resize_timer.stop()
        if not self.isVisible():
            self._needs_redraw = True
            return

        self._needs_redraw = False
        self._matrix_ax = None
        self._label_artists = []
        self._export_key = []
        self.canvas.setToolTip("")
        method = self.method_combo.currentData()
        corr = self._pearson if method == "pearson" else self._spearman
        self.note.set_comment(interpret_correlation(corr))

        if corr is None or corr.empty or corr.shape[0] < 2:
            self._draw_empty(tr('Korelasyon ısı haritası için en az 2 sayısal değişken gereklidir.'))
            return

        self.save_btn.setEnabled(True)
        self._ensure_valid_figure_size()
        self.figure.clear()
        self.figure.set_facecolor(CHART_BG)

        ax = self.figure.add_subplot(111)
        ax.set_facecolor(AXES_BG)
        self._matrix_ax = ax

        data = corr.to_numpy(dtype=np.float64)
        n = corr.shape[0]
        y_limit = max(5, min(20, (self.canvas.height() - 55) // 15))
        ticks = np.arange(n) if n <= y_limit else np.linspace(0, n - 1, y_limit, dtype=int)
        tick_limit = max(3, self.canvas.width() // 98)
        x_ticks = ticks if len(ticks) <= tick_limit else np.linspace(0, n - 1, tick_limit, dtype=int)
        self._names = [str(column) for column in corr.columns]
        row_labels, column_labels = _axis_labels(self._names, 22, 11)

        im = ax.imshow(data, cmap=CORRELATION_COLORS, vmin=-1.0, vmax=1.0, aspect="auto")

        tick_size = max(7.5, min(10.0, 12.0 - n * 0.25))
        x_size = min(tick_size, 8.5)
        ax.set_xticks(x_ticks, [column_labels[i] for i in x_ticks], color=TEXT_COLOR, fontsize=x_size)
        ax.set_yticks(ticks, [row_labels[i] for i in ticks], color=TEXT_COLOR, fontsize=tick_size)

        for spine in ax.spines.values():
            spine.set_color(GRID_COLOR)
        ax.tick_params(color=MUTED_COLOR, labelcolor=TEXT_COLOR, length=3)

        if n <= 30:
            ax.set_xticks(np.arange(n + 1) - 0.5, minor=True)
            ax.set_yticks(np.arange(n + 1) - 0.5, minor=True)
            ax.grid(which="minor", color=CHART_BG, linestyle="-", linewidth=1.4)
            ax.tick_params(which="minor", bottom=False, left=False)

        annot_size = max(7.0, min(10.0, 12.0 - n * 0.35))
        if n <= min(18, max(6, (self.canvas.height() - 62) // 13)):
            for i in range(n):
                for j in range(n):
                    val = data[i, j]
                    if np.isnan(val):
                        txt = "—"
                        txt_color = MUTED_COLOR
                    else:
                        txt = f"{val:.2f}"
                        txt_color = AXES_BG if val >= 1 / 7 else TEXT_COLOR
                    ax.text(
                        j,
                        i,
                        txt,
                        ha="center",
                        va="center",
                        color=txt_color,
                        fontsize=annot_size,
                        fontweight="semibold",
                    )

        method_title = "Pearson" if method == "pearson" else "Spearman"
        ax.set_title(
            tr('{} Korelasyon Matrisi ({} Sayısal Değişken)', method_title, n),
            color="#EDEDED",
            fontsize=11,
            fontweight="semibold",
            pad=14,
        )

        cbar = self.figure.colorbar(im, ax=ax, fraction=0.042, pad=0.03)
        cbar.ax.tick_params(color=MUTED_COLOR, labelcolor=TEXT_COLOR, labelsize=9)
        cbar.outline.set_edgecolor(GRID_COLOR)
        cbar.ax.set_title(tr('Katsayı'), color=TEXT_COLOR, fontsize=9, pad=7)

        self.canvas.draw()
        renderer = self.canvas.get_renderer()
        fitted_x = _spaced_ticks(x_ticks, ax.get_xticklabels(), renderer)
        fitted_y = _spaced_ticks(ticks, ax.get_yticklabels(), renderer, vertical=True)
        if len(fitted_x) < len(x_ticks) or len(fitted_y) < len(ticks):
            ax.set_xticks(fitted_x, [column_labels[i] for i in fitted_x], color=TEXT_COLOR, fontsize=x_size)
            ax.set_yticks(fitted_y, [row_labels[i] for i in fitted_y], color=TEXT_COLOR, fontsize=tick_size)
            self.canvas.draw()
        self._label_artists = [
            *zip(ax.get_xticklabels(), (self._names[i] for i in fitted_x)),
            *zip(ax.get_yticklabels(), (self._names[i] for i in fitted_y)),
        ]
        key_positions = range(n) if n <= 20 else sorted(set(fitted_y) | set(fitted_x))
        self._export_key = [
            f"{row_labels[i]} = {' '.join(self._names[i].split())}"
            for i in key_positions if row_labels[i] != self._names[i]
        ]

    def _show_label_tooltip(self, event) -> None:
        name = _hovered_label(event, self._label_artists)
        if event.inaxes is self._matrix_ax and event.xdata is not None and event.ydata is not None:
            row, column = round(event.ydata), round(event.xdata)
            if 0 <= row < len(self._names) and 0 <= column < len(self._names):
                correlation = self._spearman if self.method_combo.currentData() == "spearman" else self._pearson
                number = format_analysis_number(correlation.iat[row, column], 5)
                name = tr('{} / {}\nKatsayı {}', self._names[row], self._names[column], number)
        if self.canvas.toolTip() != name:
            self.canvas.setToolTip(name)

    def _save_figure(self) -> None:
        method = self.method_combo.currentData() or "pearson"
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr('Korelasyon Haritasını Kaydet'),
            f"korelasyon_{method}.png",
            tr('PNG Görseli (*.png)'),
        )
        if not path:
            return
        if self._resize_timer.isActive():
            self.redraw()
        key = None
        try:
            if self._export_key:
                text = "\n".join(fill(line, 88, subsequent_indent="    ") for line in self._export_key)
                key = self.figure.text(.025, -.02, text, color=TEXT_COLOR, fontsize=8, va="top")
                key.set_in_layout(False)
            self.figure.savefig(path, dpi=150, facecolor=CHART_BG, bbox_inches="tight",
                                bbox_extra_artists=[key] if key is not None else None)
        except Exception as exc:
            QMessageBox.critical(self, tr('Kayıt Hatası'), tr('Grafik kaydedilemedi:\n{}', exc))
        finally:
            if key is not None:
                key.remove()
