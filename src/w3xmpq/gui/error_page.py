# -*- coding: utf-8 -*-
"""Inline replacement for the modal "could not open" message box."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

from . import theme


class OpenErrorPage(QFrame):
    """A themed error panel shown inside the failed archive tab."""

    retry_requested = Signal()
    close_requested = Signal()

    def __init__(self, message, parent=None):
        super().__init__(parent)
        theme.set_role(self, "strip")
        self.setAutoFillBackground(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_3, theme.SP_3,
                                  theme.SP_3, theme.SP_3)
        layout.setSpacing(theme.SP_2)

        self.icon = QLabel("\u26a0")
        theme.set_role(self.icon, "severity-high")
        self.icon.setAlignment(Qt.AlignCenter)

        self.headline = QLabel("Could not open this archive")
        theme.set_role(self.headline, "headline")
        self.headline.setAlignment(Qt.AlignCenter)

        self.detail = QLabel(message or "")
        theme.set_role(self.detail, "dim")
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)

        actions = QHBoxLayout()
        actions.setSpacing(theme.SP_2)
        self.retry_btn = QPushButton("Retry")
        theme.set_role(self.retry_btn, "accent")
        self.retry_btn.clicked.connect(self.retry_requested.emit)
        self.close_btn = QPushButton("Close tab")
        theme.set_role(self.close_btn, "ghost")
        self.close_btn.clicked.connect(self.close_requested.emit)
        actions.addStretch(1)
        actions.addWidget(self.retry_btn)
        actions.addWidget(self.close_btn)
        actions.addStretch(1)

        layout.addStretch(1)
        layout.addWidget(self.icon)
        layout.addWidget(self.headline)
        layout.addWidget(self.detail)
        layout.addLayout(actions)
        layout.addStretch(1)

    def set_message(self, message):
        self.detail.setText(message or "")
