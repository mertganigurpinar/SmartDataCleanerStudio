"""Calm, minimalist dark studio design system (palette, QSS, and crisp vector icons)."""

from __future__ import annotations

import os
import sys

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


COLORS = {
    "bg_main": "#121212",
    "bg_canvas": "#121212",
    "bg_rail": "#121212",
    "bg_surface": "#1A1A1A",
    "bg_card": "#1A1A1A",
    "bg_elevated": "#242424",
    "bg_input": "#121212",
    "bg_hover": "#242424",
    "border": "#2A2A2A",
    "border_card": "#2A2A2A",
    "border_subtle": "#2A2A2A",
    "text_primary": "#EDEDED",
    "text_secondary": "#8E8E93",
    "text_muted": "#8E8E93",
    "accent": "#EDEDED",
    "accent_light": "#EDEDED",
    "accent_hover": "#FFFFFF",
    "accent_pressed": "#EDEDED",
    "cyan": "#8E8E93",
    "violet": "#EDEDED",
    "success": "#EDEDED",
    "success_hover": "#FFFFFF",
    "warning": "#EDEDED",
    "warning_bg": "#242424",
    "danger": "#EF4444",
    "danger_hover": "#EF4444",
    "danger_bg": "#242424",
    "missing_cell_bg": "#242424",
    "missing_cell_fg": "#8E8E93",
}


def resource_path(relative_path: str) -> str:
    """Resolve resource path cleanly for both source execution and frozen PyInstaller builds."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, relative_path)


def _qss_url(relative_path: str) -> str:
    path = resource_path(relative_path)
    if os.path.exists(path):
        return f'url("{path.replace(os.sep, "/")}")'
    return "none"


def make_icon(kind: str, color: str = COLORS["text_secondary"], size: int = 18) -> QIcon:
    """Draw crisp antialiased minimalist line icons into high-DPI QPixmaps."""
    scale = 2
    px = size * scale
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(scale)

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    pen = QPen(QColor(color))
    pen.setWidthF(1.6)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    s = float(size)

    if kind == "upload":
        p.drawLine(QPointF(s * 0.5, s * 0.68), QPointF(s * 0.5, s * 0.22))
        p.drawLine(QPointF(s * 0.31, s * 0.40), QPointF(s * 0.5, s * 0.21))
        p.drawLine(QPointF(s * 0.69, s * 0.40), QPointF(s * 0.5, s * 0.21))
        path = QPainterPath()
        path.moveTo(s * 0.20, s * 0.65)
        path.lineTo(s * 0.20, s * 0.80)
        path.lineTo(s * 0.80, s * 0.80)
        path.lineTo(s * 0.80, s * 0.65)
        p.drawPath(path)

    elif kind == "export":
        p.drawLine(QPointF(s * 0.5, s * 0.20), QPointF(s * 0.5, s * 0.65))
        p.drawLine(QPointF(s * 0.31, s * 0.47), QPointF(s * 0.5, s * 0.67))
        p.drawLine(QPointF(s * 0.69, s * 0.47), QPointF(s * 0.5, s * 0.67))
        path = QPainterPath()
        path.moveTo(s * 0.20, s * 0.65)
        path.lineTo(s * 0.20, s * 0.81)
        path.lineTo(s * 0.80, s * 0.81)
        path.lineTo(s * 0.80, s * 0.65)
        p.drawPath(path)

    elif kind == "report":
        p.drawRoundedRect(QRectF(s * 0.22, s * 0.14, s * 0.56, s * 0.72), 2.5, 2.5)
        p.drawLine(QPointF(s * 0.34, s * 0.36), QPointF(s * 0.66, s * 0.36))
        p.drawLine(QPointF(s * 0.34, s * 0.52), QPointF(s * 0.66, s * 0.52))
        p.drawLine(QPointF(s * 0.34, s * 0.68), QPointF(s * 0.54, s * 0.68))

    elif kind == "close":
        p.drawLine(QPointF(s * 0.28, s * 0.28), QPointF(s * 0.72, s * 0.72))
        p.drawLine(QPointF(s * 0.72, s * 0.28), QPointF(s * 0.28, s * 0.72))

    elif kind == "undo":
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.40)
        path.lineTo(s * 0.62, s * 0.40)
        path.cubicTo(s * 0.84, s * 0.40, s * 0.84, s * 0.74, s * 0.60, s * 0.74)
        path.lineTo(s * 0.34, s * 0.74)
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.43, s * 0.25), QPointF(s * 0.26, s * 0.40))
        p.drawLine(QPointF(s * 0.43, s * 0.55), QPointF(s * 0.26, s * 0.40))

    elif kind == "reset":
        p.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60), 130 * 16, -295 * 16)
        p.drawLine(QPointF(s * 0.24, s * 0.20), QPointF(s * 0.24, s * 0.40))
        p.drawLine(QPointF(s * 0.24, s * 0.40), QPointF(s * 0.44, s * 0.38))

    elif kind == "sheets":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.20, s * 0.52, s * 0.48), 2.0, 2.0)
        path = QPainterPath()
        path.moveTo(s * 0.34, s * 0.76)
        path.lineTo(s * 0.80, s * 0.76)
        path.lineTo(s * 0.80, s * 0.34)
        p.drawPath(path)

    elif kind == "table":
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.18, s * 0.68, s * 0.64), 2.5, 2.5)
        p.drawLine(QPointF(s * 0.16, s * 0.38), QPointF(s * 0.84, s * 0.38))
        p.drawLine(QPointF(s * 0.42, s * 0.38), QPointF(s * 0.42, s * 0.82))
        p.drawLine(QPointF(s * 0.16, s * 0.60), QPointF(s * 0.84, s * 0.60))

    elif kind == "stats":
        p.drawLine(QPointF(s * 0.16, s * 0.80), QPointF(s * 0.84, s * 0.80))
        p.drawRoundedRect(QRectF(s * 0.22, s * 0.48, s * 0.14, s * 0.32), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.43, s * 0.26, s * 0.14, s * 0.54), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.64, s * 0.38, s * 0.14, s * 0.42), 1.5, 1.5)

    elif kind == "chart":
        path = QPainterPath()
        path.moveTo(s * 0.18, s * 0.74)
        path.cubicTo(s * 0.32, s * 0.74, s * 0.38, s * 0.22, s * 0.50, s * 0.22)
        path.cubicTo(s * 0.62, s * 0.22, s * 0.68, s * 0.74, s * 0.82, s * 0.74)
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.16, s * 0.80), QPointF(s * 0.84, s * 0.80))

    elif kind == "heatmap":
        for row in range(3):
            for col in range(3):
                rx = s * (0.18 + col * 0.22)
                ry = s * (0.18 + row * 0.22)
                p.drawRoundedRect(QRectF(rx, ry, s * 0.17, s * 0.17), 1.5, 1.5)

    elif kind == "sliders":
        for y, knob_x in ((0.28, 0.36), (0.50, 0.66), (0.72, 0.44)):
            p.drawLine(QPointF(s * 0.16, s * y), QPointF(s * 0.84, s * y))
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(s * knob_x, s * y), s * 0.08, s * 0.08)
            p.setBrush(Qt.BrushStyle.NoBrush)

    elif kind == "rows":
        for y in (0.28, 0.50, 0.72):
            p.drawLine(QPointF(s * 0.20, s * y), QPointF(s * 0.80, s * y))

    elif kind == "cols":
        for x in (0.28, 0.50, 0.72):
            p.drawLine(QPointF(s * x, s * 0.20), QPointF(s * x, s * 0.80))

    elif kind == "dups":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.18, s * 0.44, s * 0.44), 2.5, 2.5)
        p.drawRoundedRect(QRectF(s * 0.38, s * 0.38, s * 0.44, s * 0.44), 2.5, 2.5)

    elif kind == "missing":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.16)
        path.lineTo(s * 0.84, s * 0.80)
        path.lineTo(s * 0.16, s * 0.80)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(s * 0.50, s * 0.40), QPointF(s * 0.50, s * 0.58))
        p.drawPoint(QPointF(s * 0.50, s * 0.70))

    elif kind == "memory":
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.26, s * 0.48, s * 0.48), 2.5, 2.5)
        for v in (0.38, 0.62):
            p.drawLine(QPointF(s * v, s * 0.14), QPointF(s * v, s * 0.25))
            p.drawLine(QPointF(s * v, s * 0.75), QPointF(s * v, s * 0.86))
            p.drawLine(QPointF(s * 0.14, s * v), QPointF(s * 0.25, s * v))
            p.drawLine(QPointF(s * 0.75, s * v), QPointF(s * 0.86, s * v))

    elif kind == "sparkle":
        path = QPainterPath()
        path.moveTo(s * 0.50, s * 0.14)
        path.quadTo(s * 0.52, s * 0.48, s * 0.86, s * 0.50)
        path.quadTo(s * 0.52, s * 0.52, s * 0.50, s * 0.86)
        path.quadTo(s * 0.48, s * 0.52, s * 0.14, s * 0.50)
        path.quadTo(s * 0.48, s * 0.48, s * 0.50, s * 0.14)
        p.drawPath(path)

    elif kind == "code":
        p.drawLine(QPointF(s * 0.34, s * 0.28), QPointF(s * 0.14, s * 0.50))
        p.drawLine(QPointF(s * 0.14, s * 0.50), QPointF(s * 0.34, s * 0.72))
        p.drawLine(QPointF(s * 0.66, s * 0.28), QPointF(s * 0.86, s * 0.50))
        p.drawLine(QPointF(s * 0.86, s * 0.50), QPointF(s * 0.66, s * 0.72))
        p.drawLine(QPointF(s * 0.56, s * 0.22), QPointF(s * 0.44, s * 0.78))

    elif kind == "save":
        p.drawRoundedRect(QRectF(s * 0.18, s * 0.16, s * 0.64, s * 0.68), 2.5, 2.5)
        p.drawRect(QRectF(s * 0.30, s * 0.16, s * 0.36, s * 0.24))
        p.drawRoundedRect(QRectF(s * 0.28, s * 0.54, s * 0.44, s * 0.30), 1.5, 1.5)

    elif kind == "play":
        path = QPainterPath()
        path.moveTo(s * 0.28, s * 0.20)
        path.lineTo(s * 0.80, s * 0.50)
        path.lineTo(s * 0.28, s * 0.80)
        path.closeSubpath()
        p.drawPath(path)

    elif kind == "copy":
        p.drawRoundedRect(QRectF(s * 0.34, s * 0.16, s * 0.48, s * 0.54), 2.0, 2.0)
        path = QPainterPath()
        path.moveTo(s * 0.34, s * 0.30)
        path.lineTo(s * 0.20, s * 0.30)
        path.lineTo(s * 0.20, s * 0.84)
        path.lineTo(s * 0.66, s * 0.84)
        path.lineTo(s * 0.66, s * 0.70)
        p.drawPath(path)

    p.end()
    return QIcon(pm)


def build_dark_stylesheet() -> str:
    """Build the refined, minimalist dark studio QSS with resolved asset URLs."""
    check_url = _qss_url(os.path.join("assets", "check.png"))
    chevron_url = _qss_url(os.path.join("assets", "chevron_down.png"))

    return f"""
/* ==================== Global Base ==================== */
QWidget {{
    background-color: {COLORS["bg_main"]};
    color: {COLORS["text_primary"]};
    font-family: "Inter", "Segoe UI", "SF Pro Text", sans-serif;
    font-size: 13px;
}}

QMainWindow {{
    background-color: {COLORS["bg_main"]};
}}

QDialog {{
    background-color: {COLORS["bg_surface"]};
}}

QWidget[transparentSurface="true"] {{
    background-color: transparent;
}}

QLabel {{
    background-color: transparent;
    color: {COLORS["text_primary"]};
}}

QLabel[muted="true"] {{
    color: {COLORS["text_secondary"]};
}}

QLabel#SectionHeader {{
    font-size: 13px;
    font-weight: 600;
    color: {COLORS["text_primary"]};
    padding: 1px 0px;
}}

QLabel#PageTitle {{
    font-size: 22px;
    font-weight: 600;
    color: #EDEDED;
}}

/* ==================== Hairline Dividers ==================== */
QFrame#HDivider {{
    background-color: {COLORS["border_subtle"]};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}

QFrame#VDivider {{
    background-color: {COLORS["border_subtle"]};
    max-width: 1px;
    min-width: 1px;
    border: none;
}}

/* ==================== Navigation and active dataset ==================== */
QFrame#AppBar {{
    background: {COLORS["bg_rail"]};
    border-bottom: 1px solid {COLORS["border_subtle"]};
}}

QLabel#AppBrand {{
    font-size: 14px;
    font-weight: 600;
    color: #EDEDED;
}}

QFrame#AppBar QPushButton, QFrame#TableToolbar QPushButton, QPushButton#PanelCloseBtn {{
    padding-top: 4px;
    padding-bottom: 4px;
}}

QComboBox#AppDatasetPicker, QFrame#TableToolbar QLineEdit {{
    padding-top: 3px;
    padding-bottom: 3px;
}}

QFrame#TableToolbar {{
    background-color: {COLORS["bg_rail"]};
    border-bottom: 1px solid {COLORS["border_subtle"]};
}}

QPushButton#PageNavBtn {{
    background: transparent;
    color: {COLORS["text_secondary"]};
    border: 1px solid transparent;
    padding: 7px 13px;
}}

QPushButton#PageNavBtn:hover {{
    background: {COLORS["bg_hover"]};
    color: {COLORS["text_primary"]};
}}

QPushButton#PageNavBtn:checked {{
    background: #242424;
    color: #EDEDED;
    border-color: #2A2A2A;
    font-weight: 600;
}}

QLabel#StepCountPill {{
    background-color: #1A1A1A;
    color: {COLORS["accent_light"]};
    border: 1px solid #2A2A2A;
    border-radius: 6px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}

/* ==================== Unified KPI Ribbon ==================== */
QFrame#KpiRibbon {{
    background-color: {COLORS["bg_surface"]};
    border: 1px solid {COLORS["border_card"]};
    border-radius: 8px;
}}

QLabel#KpiLabel {{
    font-size: 11.5px;
    font-weight: 500;
    color: {COLORS["text_secondary"]};
}}

QLabel#KpiValue {{
    font-size: 20px;
    font-weight: 600;
    color: #EDEDED;
}}

/* ==================== Page surfaces ==================== */
QTabBar#WorkspaceTabs {{
    background: transparent;
}}

QTabBar#WorkspaceTabs::tab {{
    color: {COLORS["text_secondary"]};
    background: transparent;
    min-height: 25px;
    padding: 4px 10px;
    margin-right: 3px;
    border: 1px solid transparent;
    border-radius: 6px;
}}

QTabBar#WorkspaceTabs::tab:selected {{
    background-color: {COLORS["bg_hover"]};
    color: {COLORS["text_primary"]};
    border-color: {COLORS["border"]};
}}

QPlainTextEdit#SqlEditor, QTreeWidget#SqlSchema {{
    background: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border"]};
    border-radius: 6px;
    selection-background-color: {COLORS["bg_elevated"]};
    selection-color: {COLORS["text_primary"]};
}}

QPlainTextEdit#SqlEditor {{
    font-family: "Consolas", monospace;
    padding: 9px;
}}

QTreeWidget#SqlSchema {{
    alternate-background-color: {COLORS["bg_surface"]};
}}

QFrame#WorkspaceCard {{
    background-color: {COLORS["bg_surface"]};
    border: 1px solid {COLORS["border_card"]};
    border-radius: 8px;
}}

QFrame#AnalysisNote {{
    background: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border_subtle"]};
    border-radius: 8px;
}}

QLabel#AnalysisNoteTitle {{
    color: {COLORS["accent_light"]};
    font-weight: 600;
}}

QStackedWidget#DataPanel {{
    background: {COLORS["bg_surface"]};
    border: none;
}}

QSplitter#DataSplitter::handle:horizontal {{
    border-left: 1px solid {COLORS["border_subtle"]};
    width: 7px;
}}

QFrame#SegmentTrack {{
    background-color: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border_subtle"]};
    border-radius: 8px;
}}

QPushButton#SegmentBtn {{
    background-color: transparent;
    color: {COLORS["text_secondary"]};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 6px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton#SegmentBtn:hover {{
    color: {COLORS["text_primary"]};
}}

QPushButton#SegmentBtn:checked {{
    background-color: #242424;
    color: #EDEDED;
    border: 1px solid #2A2A2A;
    font-weight: 600;
}}

QPushButton#PageNavBtn:focus, QPushButton#SegmentBtn:focus {{
    border-color: {COLORS["accent"]};
}}

QFrame#StatStrip {{
    background-color: #1A1A1A;
    border: 1px solid {COLORS["border_subtle"]};
    border-radius: 8px;
}}

/* ==================== Welcome Screen ==================== */
QLabel#UploadGlyph {{
    border: 1px solid #2A2A2A;
    border-radius: 8px;
    background-color: #1A1A1A;
}}

QFrame#ImportSettings {{
    background-color: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border_card"]};
    border-radius: 8px;
}}

QFrame#DropZone {{
    background-color: {COLORS["bg_surface"]};
    border: 1px solid #2A2A2A;
    border-radius: 8px;
}}

QFrame#DropZone[dragActive="true"] {{
    border-color: {COLORS["accent"]};
    background-color: #242424;
}}

/* ==================== Buttons (Calm, Restrained Hierarchy) ==================== */
QPushButton {{
    background-color: #1A1A1A;
    color: {COLORS["text_primary"]};
    border: 1px solid #2A2A2A;
    border-radius: 6px;
    padding: 7px 13px;
    font-weight: 500;
}}

QPushButton:focus, QPlainTextEdit#SqlEditor:focus {{
    border-color: {COLORS["text_secondary"]};
}}

QPushButton:hover {{
    background-color: #242424;
    border-color: #2A2A2A;
}}

QPushButton:pressed {{
    background-color: #1A1A1A;
}}

QPushButton:disabled {{
    background-color: #121212;
    color: #8E8E93;
    border-color: #2A2A2A;
}}

QPushButton[variant="ghost"] {{
    background-color: transparent;
    color: {COLORS["text_secondary"]};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 6px 11px;
}}

QPushButton[variant="ghost"]:hover {{
    background-color: #242424;
    color: {COLORS["text_primary"]};
    border-color: #2A2A2A;
}}

QPushButton[variant="ghost"]:disabled {{
    background-color: transparent;
    color: #8E8E93;
    border-color: transparent;
}}

QPushButton::menu-indicator {{
    image: {chevron_url};
    subcontrol-origin: padding;
    subcontrol-position: right center;
    width: 13px;
    height: 13px;
    right: 9px;
}}

QPushButton#ExportBtn, QPushButton#DatasetMenuBtn {{
    padding-right: 28px;
}}

QPushButton[variant="primary"] {{
    background-color: {COLORS["accent"]};
    color: #121212;
    border: 1px solid #EDEDED;
    font-weight: 600;
}}

QPushButton[variant="primary"]:hover {{
    background-color: {COLORS["accent_hover"]};
    border-color: #FFFFFF;
}}

QPushButton[variant="primary"]:pressed {{
    background-color: {COLORS["accent_pressed"]};
}}

QPushButton[variant="primary"]:disabled {{
    background-color: #121212;
    border-color: #2A2A2A;
    color: #8E8E93;
}}

QPushButton[variant="subtle_accent"] {{
    background-color: #242424;
    color: {COLORS["accent_light"]};
    border: 1px solid #2A2A2A;
    font-weight: 600;
}}

QPushButton[variant="subtle_accent"]:hover {{
    background-color: #242424;
    color: #EDEDED;
    border-color: {COLORS["accent"]};
}}

QPushButton[variant="subtle_accent"]:disabled {{
    background-color: #121212;
    color: #8E8E93;
    border-color: #2A2A2A;
}}

QPushButton[variant="danger"] {{
    background-color: transparent;
    color: {COLORS["text_secondary"]};
    border: 1px solid #2A2A2A;
    font-weight: 500;
}}

QPushButton[variant="danger"]:hover {{
    background-color: #242424;
    color: #EF4444;
    border-color: #2A2A2A;
}}

QPushButton[variant="danger"]:disabled {{
    background-color: transparent;
    color: #8E8E93;
    border-color: #2A2A2A;
}}

/* ==================== Badges / Hints ==================== */
QLabel#WarningBadge {{
    background-color: {COLORS["warning_bg"]};
    color: #8E8E93;
    border: 1px solid #2A2A2A;
    border-radius: 6px;
    padding: 7px 12px;
    font-size: 12px;
    font-weight: 500;
}}

/* ==================== Inputs & Controls ==================== */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {COLORS["bg_input"]};
    color: {COLORS["text_primary"]};
    border: 1px solid #2A2A2A;
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 20px;
}}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: #2A2A2A;
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {COLORS["accent"]};
}}

QComboBox::drop-down {{
    border: none;
    width: 26px;
}}

QComboBox::down-arrow {{
    image: {chevron_url};
    width: 13px;
    height: 13px;
    margin-right: 6px;
}}

QComboBox QAbstractItemView {{
    background-color: #1A1A1A;
    color: {COLORS["text_primary"]};
    border: 1px solid #2A2A2A;
    selection-background-color: #242424;
    selection-color: #EDEDED;
    padding: 4px;
    outline: none;
}}

QCheckBox, QRadioButton {{
    background-color: transparent;
    color: {COLORS["text_primary"]};
    spacing: 8px;
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    background-color: {COLORS["bg_input"]};
    border: 1px solid #2A2A2A;
    border-radius: 6px;
}}

QCheckBox::indicator:hover {{
    border-color: {COLORS["accent_light"]};
}}

QCheckBox::indicator:checked {{
    background-color: {COLORS["bg_hover"]};
    border-color: {COLORS["text_secondary"]};
    image: {check_url};
}}

/* ==================== Clean Modern Tables & Lists ==================== */
QTableView, QTableWidget {{
    background-color: {COLORS["bg_surface"]};
    alternate-background-color: #242424;
    color: {COLORS["text_primary"]};
    gridline-color: transparent;
    border: none;
    selection-background-color: #242424;
    selection-color: #EDEDED;
    outline: none;
}}

QTableView::item, QTableWidget::item {{
    padding: 5px 10px;
    border-bottom: 1px solid #2A2A2A;
}}

QHeaderView::section {{
    background-color: #1A1A1A;
    color: {COLORS["text_primary"]};
    border: none;
    border-bottom: 1px solid #2A2A2A;
    padding: 9px 10px;
    font-weight: 600;
    font-size: 12px;
}}

QTableCornerButton::section {{
    background-color: #1A1A1A;
    border: none;
    border-bottom: 1px solid #2A2A2A;
}}

QTableView#DataTable QHeaderView::section:vertical {{
    padding-left: 3px;
    padding-right: 5px;
}}

QListWidget {{
    background-color: {COLORS["bg_input"]};
    color: {COLORS["text_primary"]};
    border: 1px solid {COLORS["border_subtle"]};
    border-radius: 8px;
    padding: 5px;
    outline: none;
}}

QListWidget::item {{
    padding: 7px 10px;
    border-radius: 6px;
    margin: 1px 0px;
}}

QListWidget::item:hover {{
    background-color: #242424;
}}

QListWidget::item:selected {{
    background-color: #242424;
    color: #EDEDED;
}}

/* ==================== Minimal Scrollbars & Splitters ==================== */
QScrollArea {{
    background-color: transparent;
    border: none;
}}

QScrollArea > QWidget > QWidget {{
    background-color: transparent;
}}

QScrollBar:vertical {{
    background-color: transparent;
    width: 7px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background-color: #2A2A2A;
    min-height: 28px;
    border-radius: 3px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: #8E8E93;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0px;
}}

QScrollBar:horizontal {{
    background-color: transparent;
    height: 7px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background-color: #2A2A2A;
    min-width: 28px;
    border-radius: 3px;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: #8E8E93;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0px;
}}

QSplitter::handle {{
    background-color: transparent;
    width: 4px;
    height: 4px;
}}

QSplitter::handle:hover {{
    background-color: #242424;
}}

/* ==================== Progress, Status, Menu, ToolTip ==================== */
QProgressBar {{
    background-color: {COLORS["bg_input"]};
    border: 1px solid {COLORS["border_subtle"]};
    border-radius: 3px;
    text-align: center;
    color: {COLORS["text_primary"]};
    font-size: 11px;
    max-height: 10px;
}}

QProgressBar::chunk {{
    background-color: {COLORS["accent"]};
    border-radius: 3px;
}}

QFrame#StudioStatus {{
    background-color: {COLORS["bg_rail"]};
    color: {COLORS["text_muted"]};
    border-top: 1px solid {COLORS["border_subtle"]};
    font-size: 11.5px;
}}

QFrame#StudioStatus QPushButton {{
    padding: 1px 8px;
}}

QMenu {{
    background-color: #1A1A1A;
    color: {COLORS["text_primary"]};
    border: 1px solid #2A2A2A;
    border-radius: 8px;
    padding: 5px;
}}

QMenu::item {{
    padding: 7px 16px;
    border-radius: 6px;
}}

QMenu::item:selected {{
    background-color: #242424;
    color: #EDEDED;
}}

QToolTip {{
    background-color: #1A1A1A;
    color: {COLORS["text_primary"]};
    border: 1px solid #2A2A2A;
    padding: 6px 9px;
    border-radius: 8px;
}}

QMessageBox {{
    background-color: {COLORS["bg_surface"]};
}}
"""


DARK_STYLESHEET = build_dark_stylesheet()
