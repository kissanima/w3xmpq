# -*- coding: utf-8 -*-
"""Text/Hex preview page, including the inline find row.

This module owns text buffers, JASS highlighting and forward-search-on-type.
The shell preview keeps only routing and a thin compatibility surface.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QVBoxLayout,
                               QWidget)

from . import theme
from .jass_highlight import JassHighlighter

TEXT_EXT = (".j", ".txt", ".ai", ".md", ".csv", ".json", ".xml", ".ini",
            ".wct", ".wtg", ".slk", ".wts")
HEX_PREVIEW_LIMIT = 8 * 1024
TEXT_PREVIEW_LIMIT = 200 * 1024


class FindEdit(QLineEdit):
    """Line edit that reports the Escape key (closes the find bar)."""

    escape_pressed = Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.escape_pressed.emit()
            return
        super().keyPressEvent(event)


def _hexdump(data, limit=HEX_PREVIEW_LIMIT, width=16):
    rows = []
    for off in range(0, min(len(data), limit), width):
        chunk = data[off:off + width]
        hx = " ".join("%02x" % b for b in chunk)
        hx = hx.ljust(width * 3 - 1)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        rows.append("%08x  %s  %s" % (off, hx, asc))
    if len(data) > limit:
        rows.append("... (%d more bytes)" % (len(data) - limit))
    return "\n".join(rows)


def _is_text(name, data):
    if name and name.lower().endswith(TEXT_EXT):
        return True
    if not data:
        return False
    sample = data[:512]
    printable = sum(1 for b in sample
                    if 32 <= b < 127 or b in (9, 10, 13))
    return printable / len(sample) > 0.85


def preview_text(name, data):
    """Text shown for a file in a preview pane (text or hex dump)."""
    if _is_text(name, data):
        text = data[:TEXT_PREVIEW_LIMIT].decode("utf-8", "replace")
        if len(data) > TEXT_PREVIEW_LIMIT:
            text += "\n\u2026 (truncated)"
        return text
    return ("%d bytes \u2014 hex dump of first %d:\n\n%s"
            % (len(data), min(len(data), HEX_PREVIEW_LIMIT), _hexdump(data)))


def hex_text(data):
    return ("%d bytes \u2014 hex dump of first %d:\n\n%s"
            % (len(data), min(len(data), HEX_PREVIEW_LIMIT), _hexdump(data)))


class TextPreview(QWidget):
    """Read-only text/hex editor with an inline find bar."""

    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._highlighter = None
        self._match_total = 0
        self._match_index = 0
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SP_1)

        self.find_row = QFrame()
        fbox = QHBoxLayout(self.find_row)
        fbox.setContentsMargins(theme.SP_1, theme.SP_1 // 2,
                                theme.SP_1, theme.SP_1 // 2)
        fbox.setSpacing(theme.SP_1)
        self.find_prev = QPushButton("\u25c0")
        self.find_prev.setMaximumWidth(30)
        self.find_next = QPushButton("\u25b6")
        self.find_next.setMaximumWidth(30)
        self.find_edit = FindEdit()
        self.find_edit.setPlaceholderText("find in file\u2026")
        theme.set_role(self.find_edit, "field")
        self.find_count = QLabel("")
        theme.set_role(self.find_count, "dim")
        fbox.addWidget(self.find_prev)
        fbox.addWidget(self.find_edit, 1)
        fbox.addWidget(self.find_next)
        fbox.addWidget(self.find_count)
        self.find_row.setVisible(False)
        layout.addWidget(self.find_row)

        self.edit = QPlainTextEdit()
        self.edit.setReadOnly(True)
        self.edit.setFont(theme.fixed_font())
        self.edit.setPlaceholderText(
            "Select a file to preview it here. Textures render as images; "
            "use Text / Hex to inspect their bytes.")
        layout.addWidget(self.edit)

        self.find_prev.clicked.connect(lambda: self.find_next(True))
        self.find_next.clicked.connect(lambda: self.find_next(False))
        self.find_edit.returnPressed.connect(lambda: self.find_next(False))
        self.find_edit.escape_pressed.connect(lambda: self.set_find_visible(False))
        self.find_edit.textChanged.connect(self.find_changed)
        self.shortcut = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        self.shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self.shortcut.activated.connect(
            lambda: self.set_find_visible(not self.find_row.isVisible()))

    # -------------------------------------------------------------- text
    def set_text(self, text, jass=False):
        self.edit.setPlainText(text)
        self.apply_highlighter(jass)

    def clear(self):
        self.set_text("")
        self.set_find_visible(False)

    @property
    def text(self):
        return self.edit.toPlainText()

    def set_find_visible(self, on):
        self.find_row.setVisible(bool(on))
        if on:
            self.find_edit.setFocus()
            self.find_edit.selectAll()
            self.find_changed(self.find_edit.text())
        else:
            self.find_count.setText("")
            self._match_total = self._match_index = 0

    def find_changed(self, text):
        """Restart at the top and search *forward* while typing."""
        needle = text or ""
        if not needle:
            self.find_count.setText("")
            self._match_total = self._match_index = 0
            return
        self._match_total = self.text.lower().count(needle.lower())
        if not self._match_total:
            self.find_count.setText("no matches")
            return
        self._match_index = 1
        cursor = self.edit.textCursor()
        cursor.movePosition(QTextCursor.Start)
        self.edit.setTextCursor(cursor)
        self.edit.find(needle)
        self.find_count.setText("%d / %d" % (self._match_index,
                                             self._match_total))

    def find_next(self, backwards=False):
        needle = self.find_edit.text()
        if not needle or not self._match_total:
            return
        flags = QTextDocument.FindBackward if backwards else None
        found = (self.edit.find(needle, flags) if flags is not None
                 else self.edit.find(needle))
        if not found:
            cursor = self.edit.textCursor()
            cursor.movePosition(QTextCursor.End if backwards
                                else QTextCursor.Start)
            self.edit.setTextCursor(cursor)
            found = (self.edit.find(needle, flags) if flags is not None
                     else self.edit.find(needle))
        if found:
            self._match_index = self._match_index + (-1 if backwards else 1)
            self._match_index = (self._match_index - 1) % self._match_total + 1
            self.find_count.setText("%d / %d" % (self._match_index,
                                                 self._match_total))
        else:
            self.find_count.setText("no matches")

    def refresh_find(self):
        if self.find_row.isVisible():
            self.find_changed(self.find_edit.text())

    # ------------------------------------------------------ highlighting
    def apply_highlighter(self, enabled):
        if self._highlighter is not None:
            self._highlighter.setDocument(None)
            self._highlighter = None
        if enabled:
            self._highlighter = JassHighlighter(self.edit.document())

    def apply_theme(self):
        theme.repolish(self.find_edit)
        theme.repolish(self.find_count)
        self.edit.setFont(theme.fixed_font())
