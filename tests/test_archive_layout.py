#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Acceptance tests for the reworked ArchiveView layout (phase 4)."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))
sys.path.insert(0, _HERE)

try:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtWidgets import QApplication, QStyleOptionViewItem
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


def _entry(name, status="ok", size=10):
    data = b"x" * size
    return dict(block=1, name=name, size=size, archived_size=size,
                flags=0, status=status, data=data)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestArchiveLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _view(self):
        from w3xmpq.gui.archive_view import ArchiveView

        view = ArchiveView("test.mpq")
        self.addCleanup(view.shutdown)
        return view

    def _foldered_entries(self):
        return [_entry("Scripts\\war3map.j", size=50),
                _entry("textures\\ui\\panel.blp", size=20),
                _entry("root.txt", size=4)]

    def test_folder_toggle_and_find_folder(self):
        view = self._view()
        entries = self._foldered_entries()
        view.table.load_entries(entries)
        view.folders.load_entries(entries)

        self.assertTrue(view.folders.has_structure)
        self.assertTrue(view.folders.isHidden())
        self.assertIsNotNone(view.folders.find_folder("textures\\ui"))

        view._set_folders_visible(True)
        self.assertFalse(view.folders.isHidden())
        view._set_folders_visible(False)
        self.assertTrue(view.folders.isHidden())

    def test_multi_selection_panel(self):
        from w3xmpq.gui.preview_pane import PreviewPane

        pane = PreviewPane()
        emitted = []
        pane.multi_export_requested.connect(lambda rows: emitted.append(rows))
        entries = self._foldered_entries()

        pane.set_multi_selection(entries, total_size=2048)
        self.assertEqual(pane.preview_stack.currentIndex(), 4)
        self.assertIn("3 files selected", pane.multi_label.text())
        self.assertIn("KB total", pane.multi_label.text())
        self.assertEqual(pane.name_label.text(), "3 files selected")
        self.assertEqual(pane.type_chip.text(), "Selection")
        self.assertFalse(pane.save_btn.isEnabled())
        self.assertFalse(pane.more_btn.isEnabled())

        pane.multi_btn.click()
        self.assertEqual(emitted, [entries])

        pane.clear()
        self.assertEqual(pane.preview_stack.currentIndex(), 0)
        self.assertTrue(pane.save_btn.isEnabled())
        self.assertTrue(pane.more_btn.isEnabled())

    def test_layout_state_v2_accepts_v1(self):
        view = self._view()
        entries = self._foldered_entries()
        view.table.load_entries(entries)
        view.folders.load_entries(entries)

        legacy = dict(
            splitter=bytes(view.splitter.saveState()).hex(),
            chip="all", advanced=True, drawer=False, drawer_tab=0,
            drawer_height=120, preview_mode="text", find=False)
        view.restore_layout_state(legacy)

        state = view.layout_state()
        self.assertEqual(state["v"], 2)
        self.assertIn("vertical", state)
        self.assertIsInstance(state["splitter"], str)
        self.assertTrue(state["advanced"])
        self.assertFalse(state["folders_visible"])

        state["folders_visible"] = True
        view.restore_layout_state(state)
        self.assertFalse(view.folders.isHidden())
        self.assertTrue(view.folders_btn.isChecked())

    def test_table_icons_and_status_column(self):
        from w3xmpq.gui.file_model import (COL_NAME, COL_STATUS, FileTable,
                                           FileTableModel, TypeIconDelegate)

        good = _entry("Scripts\\war3map.j")
        bad = _entry("broken.bin", status="FAILED")
        model = FileTableModel([good, bad])
        self.assertEqual(model.data(model.index(0, COL_STATUS),
                                    Qt.DisplayRole), "")
        self.assertEqual(model.data(model.index(1, COL_STATUS),
                                    Qt.DisplayRole), "FAILED")

        table = FileTable()
        table.load_entries([good, bad])
        self.assertIsInstance(table.itemDelegateForColumn(COL_NAME),
                              TypeIconDelegate)

        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 200, 24)
        image = QImage(220, 48, QImage.Format_ARGB32)
        image.fill(QColor(Qt.white))
        painter = QPainter(image)
        for row in range(2):
            index = table.proxy.index(row, COL_NAME)
            table.type_delegate.paint(painter, option, index)
        painter.end()
        self.assertFalse(image.isNull())

        # QStyledItemDelegate.paint() re-runs initStyleOption and would put the
        # model text back, so the Name column must draw the style background
        # directly instead of calling super() there.
        source_path = os.path.join(_HERE, '..', 'src', 'w3xmpq', 'gui',
                                   'file_model.py')
        with open(source_path, encoding='utf-8') as handle:
            source = handle.read()
        name_paint = source.split('if index.column() != COL_NAME:', 1)[1]
        name_paint = name_paint.split('def sizeHint(', 1)[0]
        self.assertIn('style.drawControl(QStyle.CE_ItemViewItem, opt, '
                      'painter, opt.widget)', source)
        self.assertNotIn('super().paint(painter, opt, index)', name_paint)


if __name__ == '__main__':
    unittest.main()
