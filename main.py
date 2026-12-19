"""Application entry point for Smart Data Cleaner & Auto-EDA Studio."""

from __future__ import annotations

import os
import sys
import tempfile
import traceback
from datetime import datetime

from PyQt6.QtGui import QColor, QIcon, QPalette
from PyQt6.QtWidgets import QApplication, QMessageBox

from styles import COLORS, build_dark_stylesheet, resource_path
from ui.main_window import MainWindow
from localization import preferred_language, set_language, tr


def _log_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    folder = os.path.join(base, "SmartDataCleanerStudio")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "error.log")


def _install_exception_hook() -> None:
    """A windowed exe has no console: show unhandled errors instead of crashing silently."""

    def hook(exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log_detail = tr('Hata günlüğü yazılamadı.')
        try:
            path = _log_path()
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}]\n{text}")
            log_detail = tr('Ayrıntılar şu dosyaya kaydedildi:\n{}', path)
        except OSError:
            pass
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None,
                tr('Beklenmeyen Hata'),
                f"{exc_type.__name__}: {exc}\n\n{log_detail}",
            )
        else:
            sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = hook


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Smart Data Cleaner Studio")
    set_language(preferred_language())
    app.setStyle("Fusion")
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: "bg_main",
        QPalette.ColorRole.WindowText: "text_primary",
        QPalette.ColorRole.Base: "bg_surface",
        QPalette.ColorRole.AlternateBase: "bg_hover",
        QPalette.ColorRole.Text: "text_primary",
        QPalette.ColorRole.Button: "bg_surface",
        QPalette.ColorRole.ButtonText: "text_primary",
        QPalette.ColorRole.Highlight: "bg_hover",
        QPalette.ColorRole.HighlightedText: "text_primary",
        QPalette.ColorRole.ToolTipBase: "bg_surface",
        QPalette.ColorRole.ToolTipText: "text_primary",
        QPalette.ColorRole.PlaceholderText: "text_secondary",
        QPalette.ColorRole.Link: "text_primary",
        QPalette.ColorRole.LinkVisited: "text_primary",
        QPalette.ColorRole.Light: "bg_hover",
        QPalette.ColorRole.Midlight: "border",
        QPalette.ColorRole.Mid: "border",
        QPalette.ColorRole.Dark: "bg_main",
        QPalette.ColorRole.Shadow: "bg_main",
        QPalette.ColorRole.BrightText: "text_primary",
        QPalette.ColorRole.Accent: "text_primary",
    }
    for role, token in roles.items():
        palette.setColor(role, QColor(COLORS[token]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(COLORS["text_secondary"]))
    app.setPalette(palette)
    app.setStyleSheet(build_dark_stylesheet())
    _install_exception_hook()

    icon_path = resource_path(os.path.join("assets", "app_icon.ico"))
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    initial_file = sys.argv[1] if len(sys.argv) > 1 else None
    window = MainWindow(initial_file=initial_file)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
