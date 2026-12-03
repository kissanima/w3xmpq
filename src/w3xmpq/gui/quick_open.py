# -*- coding: utf-8 -*-
"""Small non-modal Quick open palette for the current archive."""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (QFrame, QLineEdit, QListWidget,
                               QListWidgetItem, QVBoxLayout)

from . import theme


def fuzzy_score(text, query):
    """Subsequence score for `query` in `text`, or None when it is absent."""
    text = (text or "").lower()
    query = (query or "").lower().strip()
    if not query:
        return 0
    last = -1
    adjacency = 0
    for char in query:
        pos = text.find(char, last + 1)
        if pos < 0:
            return None
        if pos == last + 1:
            adjacency += 1
        last = pos
    return adjacency * 100 - last


class QuickOpenPalette(QFrame):
    """Popup list that fuzzy-searches archive file names."""

    picked = Signal(str)

    def __init__(self, parent=None):
        super().__init__(None)
        theme.set_role(self, "strip")
        self.setWindowFlags(Qt.Popup)
        self.setMinimumWidth(360)
        self.setMaximumHeight(420)

        self._entries = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_2, theme.SP_2,
                                  theme.SP_2, theme.SP_2)
        layout.setSpacing(theme.SP_1)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Quick open\u2026 (file name)")
        theme.set_role(self.edit, "field")
        self.list = QListWidget()
        layout.addWidget(self.edit)
        layout.addWidget(self.list, 1)

        self.edit.textChanged.connect(self.refresh)
        self.edit.returnPressed.connect(self._choose)
        self.list.itemActivated.connect(self._choose_item)
        self.edit.installEventFilter(self)
        self.list.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress \
                and event.key() == Qt.Key_Escape:
            self.hide()
            return True
        return super().eventFilter(obj, event)

    def set_entries(self, entries):
        self._entries = list(entries or [])
        self.edit.clear()
        self.refresh()

    def refresh(self):
        query = self.edit.text().strip()
        scored = []
        for path, label in self._entries:
            score = fuzzy_score(label, query)
            if score is None:
                score = fuzzy_score(path, query)
            if score is None:
                continue
            scored.append((score, label, path))
        scored.sort(key=lambda item: (-item[0], item[1].lower()))
        self.list.clear()
        for _score, label, path in scored[:60]:
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, path)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def show_at(self, point):
        self.move(point)
        self.show()
        self.edit.setFocus()

    def _choose_item(self, item=None):
        item = item or self.list.currentItem()
        if item is None:
            return
        path = item.data(Qt.UserRole)
        self.picked.emit(path)
        self.hide()

    def _choose(self):
        self._choose_item()
