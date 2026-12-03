# -*- coding: utf-8 -*-
"""Left pane: the archive's folder hierarchy, 7-zip style."""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from . import theme


class FolderTree(QTreeWidget):
    """Each item carries its full folder path; the root clears the filter.

    ``has_structure`` is false for flat maps (zero or one folder level), so
    ArchiveView can hide the whole pane instead of spending 180 px on it.
    """

    folder_selected = Signal(object)      # str or None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setMaximumWidth(260)
        self.has_structure = False
        self.itemSelectionChanged.connect(self._emit_selection)
        self.apply_theme()

    def _emit_selection(self):
        items = self.selectedItems()
        if items:
            self.folder_selected.emit(items[0].data(0, Qt.UserRole))

    def _items(self, item=None):
        item = item or self.invisibleRootItem()
        for i in range(item.childCount()):
            child = item.child(i)
            yield child
            for nested in self._items(child):
                yield nested

    def find_folder(self, folder):
        """Item carrying `folder` in its UserRole, if the tree has it."""
        if folder is None:
            return self.topLevelItem(0)
        for item in self._items():
            if item.data(0, Qt.UserRole) == folder:
                return item
        return None

    def apply_theme(self):
        tokens = theme.tokens()
        normal = QColor(tokens["text"])
        dim = QColor(tokens["text_dim"])
        self.setAlternatingRowColors(False)
        for item in self._items():
            is_root = item.parent() is None
            item.setForeground(0, normal if is_root else dim)

    def load_entries(self, entries):
        self.blockSignals(True)
        self.clear()
        root_item = QTreeWidgetItem(["(all files)"])
        root_item.setData(0, Qt.UserRole, None)
        self.addTopLevelItem(root_item)
        nodes = {None: root_item}
        folders = set()
        counts = {}
        file_count = 0
        for entry in entries or []:
            name = entry.get("name")
            if not name:
                continue
            file_count += 1
            parts = re.split(r"[\\/]", name)
            for i in range(1, len(parts)):
                folder = "\\".join(parts[:i])
                folders.add(folder)
                counts[folder] = counts.get(folder, 0) + 1
        root_item.setText(0, "(all files) (%d)" % file_count)
        self.has_structure = any("\\" in folder for folder in folders)
        for folder in sorted(folders):
            parent_path, _, leaf = folder.rpartition("\\")
            parent = nodes.get(parent_path, root_item)
            item = QTreeWidgetItem(["%s/ (%d)"
                                    % (leaf, counts.get(folder, 0))])
            item.setData(0, Qt.UserRole, folder)
            parent.addChild(item)
            nodes[folder] = item
        self.expandAll()
        self.setCurrentItem(root_item)
        self.blockSignals(False)
        self.apply_theme()
