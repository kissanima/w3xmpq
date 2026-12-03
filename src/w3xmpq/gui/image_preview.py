# -*- coding: utf-8 -*-
"""Texture/image preview page.

The checkerboard is painted from theme tokens so transparency is honest in
both palettes.  The page owns Fit and 100% controls; the shell only routes
entries to it.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from . import theme


class _CheckerLabel(QLabel):
    """QLabel with a token-coloured checkerboard behind its pixmap."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.checker_enabled = True

    def paintEvent(self, event):
        if self.checker_enabled:
            tokens = theme.tokens()
            first = QColor(tokens["surface"])
            second = QColor(tokens["panel"])
            size = theme.SP_2
            painter = QPainter(self)
            for y in range(0, self.height(), size):
                for x in range(0, self.width(), size):
                    painter.fillRect(x, y, size, size,
                                     first if ((x // size) + (y // size)) % 2
                                     == 0 else second)
            painter.end()
        super().paintEvent(event)


class ImagePreview(QWidget):
    """BLP / PNG texture page with fit-to-window and 100% views."""

    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pixmap = QPixmap()
        self._note = ""
        self._fit = True
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SP_1)

        bar = QHBoxLayout()
        bar.setContentsMargins(theme.SP_1, theme.SP_1 // 2,
                               theme.SP_1, theme.SP_1 // 2)
        self.fit_btn = QPushButton("Fit")
        self.fit_btn.setCheckable(True)
        self.fit_btn.setChecked(True)
        theme.set_role(self.fit_btn, "ghost")
        self.fit_btn.clicked.connect(lambda: self.set_fit(True))
        self.full_btn = QPushButton("100%")
        self.full_btn.setCheckable(True)
        theme.set_role(self.full_btn, "ghost")
        self.full_btn.clicked.connect(lambda: self.set_fit(False))
        bar.addStretch(1)
        bar.addWidget(self.fit_btn)
        bar.addWidget(self.full_btn)
        layout.addLayout(bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setAlignment(Qt.AlignCenter)
        self.label = _CheckerLabel()
        self.label.setAlignment(Qt.AlignCenter)
        self.scroll.setWidget(self.label)
        layout.addWidget(self.scroll, 1)

    def set_fit(self, fit):
        self._fit = bool(fit)
        self.fit_btn.setChecked(self._fit)
        self.full_btn.setChecked(not self._fit)
        self.scroll.setWidgetResizable(self._fit)
        if self._pixmap.isNull():
            return
        self.label.setScaledContents(self._fit)
        if self._fit:
            self.label.setPixmap(self._pixmap)
        else:
            self.label.setPixmap(self._pixmap)
            self.label.resize(self._pixmap.size())

    def show_pixmap(self, pixmap, note=""):
        self._pixmap = pixmap
        self._note = note
        self.set_fit(self._fit)

    def clear(self):
        self._pixmap = QPixmap()
        self._note = ""
        self.label.clear()
        self.label.setText("No image")
        self.label.setAlignment(Qt.AlignCenter)
        self.set_fit(True)

    def pixmap(self):
        return self.label.pixmap()

    def apply_theme(self):
        theme.repolish(self.fit_btn)
        theme.repolish(self.full_btn)
        self.label.update()

    # Compatibility names used by older callers/tests.
    @property
    def image_label(self):
        return self.label

    @property
    def image_scroll(self):
        return self.scroll
