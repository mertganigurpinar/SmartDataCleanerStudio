"""Dark-themed Python code preview dialog with lightweight QSyntaxHighlighter."""

from __future__ import annotations

import keyword
import re
from typing import Optional

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QSyntaxHighlighter, QTextCharFormat
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from styles import COLORS, make_icon
from localization import tr


class PythonHighlighter(QSyntaxHighlighter):
    """Lightweight Python syntax highlighter for dark code previews."""

    STATE_NORMAL = 0
    STATE_TRIPLE_DOUBLE = 1
    STATE_TRIPLE_SINGLE = 2

    def __init__(self, document) -> None:
        super().__init__(document)

        self.fmt_keyword = self._make_format("#EDEDED", bold=True)
        self.fmt_string = self._make_format("#EDEDED")
        self.fmt_comment = self._make_format("#8E8E93", italic=True)
        self.fmt_number = self._make_format("#EDEDED")
        self.fmt_builtin = self._make_format("#EDEDED")

        kw_pattern = "|".join(re.escape(k) for k in sorted(keyword.kwlist, key=len, reverse=True))
        builtins_list = (
            "print",
            "len",
            "min",
            "max",
            "int",
            "float",
            "str",
            "list",
            "dict",
            "bool",
            "isinstance",
            "range",
            "enumerate",
        )
        builtin_pattern = "|".join(builtins_list)

        # Single-pass ordered regex ensures strings and comments never collide
        self._token_re = re.compile(
            r'(?P<triple_d>[rRfFbBuU]{0,2}""")'
            r"|(?P<triple_s>[rRfFbBuU]{0,2}''')"
            r'|(?P<string>[rRfFbBuU]{0,2}(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'))'
            r"|(?P<comment>#[^\n]*)"
            r"|(?P<number>\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)"
            rf"|(?P<keyword>\b(?:{kw_pattern})\b)"
            rf"|(?P<builtin>\b(?:{builtin_pattern})\b)"
        )

    @staticmethod
    def _make_format(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        if bold:
            fmt.setFontWeight(QFont.Weight.Bold)
        if italic:
            fmt.setFontItalic(True)
        return fmt

    def highlightBlock(self, text: str) -> None:  # noqa: N802 (Qt override)
        self.setCurrentBlockState(self.STATE_NORMAL)
        pos = 0
        length = len(text)

        prev_state = self.previousBlockState()
        if prev_state in (self.STATE_TRIPLE_DOUBLE, self.STATE_TRIPLE_SINGLE):
            delim = '"""' if prev_state == self.STATE_TRIPLE_DOUBLE else "'''"
            end_idx = text.find(delim, pos)
            if end_idx == -1:
                self.setFormat(0, length, self.fmt_string)
                self.setCurrentBlockState(prev_state)
                return
            span = end_idx + 3
            self.setFormat(0, span, self.fmt_string)
            pos = span

        while pos < length:
            match = self._token_re.search(text, pos)
            if match is None:
                break

            kind = match.lastgroup
            start, end = match.span()

            if kind in ("triple_d", "triple_s"):
                delim = '"""' if kind == "triple_d" else "'''"
                close_idx = text.find(delim, end)
                if close_idx == -1:
                    self.setFormat(start, length - start, self.fmt_string)
                    self.setCurrentBlockState(
                        self.STATE_TRIPLE_DOUBLE
                        if kind == "triple_d"
                        else self.STATE_TRIPLE_SINGLE
                    )
                    return
                span_end = close_idx + 3
                self.setFormat(start, span_end - start, self.fmt_string)
                pos = span_end
                continue

            if kind == "string":
                self.setFormat(start, end - start, self.fmt_string)
            elif kind == "comment":
                self.setFormat(start, end - start, self.fmt_comment)
            elif kind == "number":
                self.setFormat(start, end - start, self.fmt_number)
            elif kind == "keyword":
                self.setFormat(start, end - start, self.fmt_keyword)
            elif kind == "builtin":
                self.setFormat(start, end - start, self.fmt_builtin)

            pos = end


class CodePreviewDialog(QDialog):
    """Dark-themed modal window for inspecting, copying, and saving generated Python code."""

    def __init__(
        self,
        code: str,
        default_filename: str = "veri_temizleme_pipeline.py",
        step_count: int = 0,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._code = code
        self._default_filename = default_filename
        self._step_count = step_count
        self._copy_reset_timer: Optional[QTimer] = None

        self.setWindowTitle(tr('Python Temizleme Kodu Önizleme (.py)'))
        self.resize(900, 660)
        self.setMinimumSize(680, 480)
        self._build_ui()

    def _select_mono_font(self) -> QFont:
        available = set(QFontDatabase.families())
        for preferred in ("Cascadia Code", "Consolas", "Courier New"):
            if preferred in available:
                font = QFont(preferred, 10)
                font.setStyleHint(QFont.StyleHint.Monospace)
                return font
        font = QFont("Consolas", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        return font

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        # Header
        header = QHBoxLayout()
        header.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_lbl = QLabel(tr('Çalıştırılabilir Python Betiği (.py)'))
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 600; color: #EDEDED;")
        pill = QLabel(tr('{} adım', self._step_count))
        pill.setObjectName("StepCountPill")
        pill.setFixedHeight(20)
        title_row.addWidget(title_lbl)
        title_row.addWidget(pill, alignment=Qt.AlignmentFlag.AlignVCenter)
        title_col.addLayout(title_row)

        sub = QLabel(
            tr('Bu betik uygulamadan bağımsız olarak doğrudan Python ortamınızda çalıştırılabilir (PEP-8 uyumlu).')
        )
        sub.setStyleSheet("font-size: 11.5px; color: #8E8E93;")
        title_col.addWidget(sub)
        header.addLayout(title_col)
        header.addStretch(1)
        layout.addLayout(header)

        # Read-only code editor
        self.code_edit = QPlainTextEdit()
        self.code_edit.setReadOnly(True)
        self.code_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.code_edit.setFont(self._select_mono_font())
        self.code_edit.setPlainText(self._code)
        self.code_edit.setStyleSheet(
            f"QPlainTextEdit {{"
            f"  background-color: {COLORS['bg_main']};"
            f"  color: {COLORS['text_primary']};"
            f"  border: 1px solid {COLORS['border_card']};"
            f"  border-radius: 6px;"
            f"  padding: 14px;"
            f"  selection-background-color: #242424;"
            f"}}"
        )
        self._highlighter = PythonHighlighter(self.code_edit.document())
        layout.addWidget(self.code_edit, stretch=1)

        # Bottom action bar
        footer = QHBoxLayout()
        footer.setSpacing(10)

        line_cnt = len(self._code.splitlines())
        info_lbl = QLabel(tr('{} satır  •  UTF-8', line_cnt))
        info_lbl.setStyleSheet("font-size: 11.5px; color: #8E8E93;")
        footer.addWidget(info_lbl)
        footer.addStretch(1)

        self.copy_btn = QPushButton(tr('Panoya Kopyala'))
        self.copy_btn.setIcon(make_icon("copy", "#EDEDED", 15))
        self.copy_btn.setMinimumWidth(145)
        self.copy_btn.clicked.connect(self._on_copy_to_clipboard)
        footer.addWidget(self.copy_btn)

        self.save_btn = QPushButton(tr('.py Olarak Kaydet'))
        self.save_btn.setProperty("variant", "primary")
        self.save_btn.setIcon(make_icon("save", "#121212", 15))
        self.save_btn.clicked.connect(self._on_save_python_file)
        footer.addWidget(self.save_btn)

        close_btn = QPushButton(tr('Kapat'))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)

        layout.addLayout(footer)

    def _on_copy_to_clipboard(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._code)

        self.copy_btn.setText(tr('Kopyalandı ✓'))
        self.copy_btn.setStyleSheet(
            f"background-color: #242424; color: #EDEDED; border: 1px solid {COLORS['border']}; font-weight: 600;"
        )

        if self._copy_reset_timer is not None:
            self._copy_reset_timer.stop()

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._reset_copy_button)
        self._copy_reset_timer.start(2000)

    def _reset_copy_button(self) -> None:
        self.copy_btn.setText(tr('Panoya Kopyala'))
        self.copy_btn.setStyleSheet("")

    def _on_save_python_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr('Python Betiğini Kaydet'),
            self._default_filename,
            tr('Python Betiği (*.py)'),
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self._code)
            QMessageBox.information(
                self,
                tr('Betik Kaydedildi'),
                tr('Python temizleme betiği başarıyla kaydedildi:\n{}', path),
            )
        except Exception as exc:
            QMessageBox.critical(self, tr('Kayıt Hatası'), tr('Dosya kaydedilemedi:\n{}', exc))
