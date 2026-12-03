#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GUI acceptance tests for the main-window rework (phase 6)."""

import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))
sys.path.insert(0, _HERE)

try:
    from PySide6.QtCore import QMimeData, QPointF, QSettings, Qt, QUrl
    from PySide6.QtWidgets import QApplication, QMessageBox
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class _DropEvent:
    def __init__(self, mime, point=None):
        self.mime = mime
        self.point = point
        self.accepted = False

    def mimeData(self):
        return self.mime

    def position(self):
        return QPointF(self.point)

    def acceptProposedAction(self):
        self.accepted = True


def _mime(path):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path)])
    return mime


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestMainWindowRework(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _window(self):
        from w3xmpq.gui.archive_view import ArchiveView
        from w3xmpq.gui.main_window import MainWindow

        original = ArchiveView.start_scan
        ArchiveView.start_scan = lambda self: None
        self.addCleanup(setattr, ArchiveView, "start_scan", original)

        path = os.path.join(self.tmp.name, "settings.ini")
        settings = QSettings(path, QSettings.IniFormat)
        win = MainWindow(settings)

        def cleanup():
            win.close()
            win.deleteLater()
            QApplication.processEvents()

        self.addCleanup(cleanup)
        return win

    def test_open_failure_uses_inline_page(self):
        win = self._window()
        view = win.open_archive(os.path.join(self.tmp.name, "missing.w3x"))

        with mock.patch.object(QMessageBox, "critical") as critical:
            view.open_failed.emit("bad archive")
        critical.assert_not_called()

        page = win._error_pages.get(view)
        self.assertIsNotNone(page)
        self.assertFalse(page.isHidden())
        self.assertEqual(page.detail.text(), "bad archive")

        with mock.patch.object(view, "start_scan") as retry:
            page.retry_btn.click()
        retry.assert_called_once_with()
        self.assertNotIn(view, win._error_pages)

    def test_inline_page_close_tab_button(self):
        win = self._window()
        view = win.open_archive(os.path.join(self.tmp.name, "missing.w3x"))
        view.open_failed.emit("nope")
        page = win._error_pages[view]

        page.close_btn.click()
        self.assertEqual(win.tabs.indexOf(view), -1)
        self.assertNotIn(view, win._error_pages)

    def test_drop_on_welcome_and_drop_on_tab_compare(self):
        win = self._window()
        win.resize(900, 600)
        win.show()
        QApplication.processEvents()

        first = os.path.join(self.tmp.name, "a.w3x")
        second = os.path.join(self.tmp.name, "b.w3x")
        win.stack.setCurrentIndex(0)
        win.stack.dropEvent(_DropEvent(_mime(first)))
        self.assertEqual(win.tabs.count(), 1)

        bar = win.tabs.tabBar()
        tab_point = bar.rect().center()
        tab_point.setX(20)                      # first tab, not empty space
        point = bar.mapTo(win.tabs, tab_point)
        calls = []
        win.open_diff = lambda a, b: calls.append((a, b))
        event = _DropEvent(_mime(second), point)
        win.tabs.dropEvent(event)
        self.assertTrue(event.accepted)
        self.assertEqual(calls, [(first, second)])

    def test_quick_open_fuzzy_search_and_selection(self):
        win = self._window()
        view = win.open_archive(os.path.join(self.tmp.name, "map.w3x"))
        view.current_entries = [
            dict(name="Scripts\\war3map.j", status="ok", size=1,
                 name_source="listfile", key_method="plain", data=b"x"),
            dict(name="war3mapMap.blp", status="ok", size=1,
                 name_source="listfile", key_method="plain", data=b"x")]
        self.assertEqual(win.quick_open_act.shortcut().toString(), "Ctrl+P")

        win._quick_open()
        palette = win.quick_palette
        self.assertIsNotNone(palette)
        self.assertTrue(palette.isVisible())
        palette.edit.setText("wmj")
        self.assertEqual(palette.list.count(), 1)

        picked = []
        view.jump_to = picked.append
        palette._choose_item(palette.list.item(0))
        self.assertEqual(picked, ["Scripts\\war3map.j"])

    def test_no_duplicate_window_drop_handlers(self):
        source = pathlib.Path(_HERE, '..', 'src', 'w3xmpq', 'gui',
                              'main_window.py').read_text(encoding='utf-8')
        self.assertEqual(source.count("def dragEnterEvent"), 2)
        self.assertEqual(source.count("def dropEvent"), 2)
        self.assertIn("class DropTabs(QTabWidget)", source)
        self.assertIn("self.tabs.files_dropped.connect(self._on_dropped)",
                      source)


if __name__ == '__main__':
    unittest.main()
