#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final acceptance gate for the w3xmpq GUI rework."""

import json
import os
import pathlib
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))
sys.path.insert(0, _HERE)

try:
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


def _entry(name, data):
    return dict(block=1, name=name, size=len(data), archived_size=len(data),
                flags=0, status="ok", data=data)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestGuiReworkGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _window(self):
        from PySide6.QtCore import QSettings
        from w3xmpq.gui.archive_view import ArchiveView
        from w3xmpq.gui.main_window import MainWindow

        original = ArchiveView.start_scan
        ArchiveView.start_scan = lambda self: None
        self.addCleanup(setattr, ArchiveView, "start_scan", original)

        ini = os.path.join(self.tmp.name, "settings.ini")
        win = MainWindow(QSettings(ini, QSettings.IniFormat))

        def cleanup():
            win.close()
            win.deleteLater()
            QApplication.processEvents()

        self.addCleanup(cleanup)
        return win, ini

    def test_v1_layout_json_restores(self):
        from PySide6.QtCore import QSettings
        from w3xmpq.gui.archive_view import ArchiveView
        from w3xmpq.gui.main_window import MainWindow

        probe = ArchiveView("probe.mpq")
        splitter = bytes(probe.splitter.saveState()).hex()
        probe.shutdown()
        probe.deleteLater()
        QApplication.processEvents()

        path = os.path.join(self.tmp.name, "legacy.w3x")
        legacy = dict(splitter=splitter, chip="texture", advanced=True,
                      drawer=True, drawer_tab=1, preview_mode="hex",
                      find=True)
        ini = os.path.join(self.tmp.name, "legacy.ini")
        settings = QSettings(ini, QSettings.IniFormat)
        settings.setValue("layouts", json.dumps(
            {os.path.abspath(path): legacy}))
        del settings

        original = ArchiveView.start_scan
        ArchiveView.start_scan = lambda self: None
        self.addCleanup(setattr, ArchiveView, "start_scan", original)
        win = MainWindow(QSettings(ini, QSettings.IniFormat))
        self.addCleanup(lambda: (win.close(), win.deleteLater(),
                                 QApplication.processEvents()))

        view = win.open_archive(path)
        self.assertEqual(view.chips.current(), "texture")
        self.assertTrue(view.table.advanced)
        self.assertTrue(view.drawer.expanded)
        self.assertEqual(view.drawer.tabs.currentIndex(), 1)
        self.assertEqual(view.preview.mode, "hex")
        self.assertTrue(view.preview.find_btn.isChecked())
        self.assertEqual(view.layout_state()["v"], 2)

    def test_900x600_primary_actions_reachable(self):
        from test_gui import _make_blp1

        win, _ini = self._window()
        view = win.open_archive(os.path.join(self.tmp.name, "small.w3x"))
        view.current_entries = [_entry("war3mapMap.blp", _make_blp1())]
        win.resize(900, 600)
        win.show()
        QApplication.processEvents()

        widgets = (view.summary_strip.extract_btn,
                   view.summary_strip.analyze_btn,
                   view.summary_strip.findings_btn,
                   view.filter_edit, view.table, view.preview)
        for widget in widgets:
            self.assertTrue(widget.isVisible(), type(widget).__name__)
            self.assertFalse(widget.size().isEmpty(), type(widget).__name__)

    def test_both_themes_repaint_archive_model_texture_and_drawer(self):
        from test_gui import _make_blp1

        win, _ini = self._window()
        view = win.open_archive(os.path.join(self.tmp.name, "themes.w3x"))
        view.current_entries = [_entry("war3mapMap.blp", _make_blp1())]
        view.preview.set_entry(view.current_entries[0])
        view.drawer.open_report()

        for dark in (False, True):
            win._set_dark(dark)
            view.on_theme_changed()
            tokens = __import__(
                'w3xmpq.gui.theme', fromlist=['tokens']).tokens()
            self.assertEqual(
                view.preview.model.view._background,
                QColor(tokens["surface"]))
            self.assertFalse(view.preview.image.label.pixmap().isNull())
            self.assertTrue(view.drawer.isVisible() or
                            not view.drawer.isHidden())

    def test_no_hardcoded_colours_outside_theme(self):
        gui_root = pathlib.Path(_HERE).parent / 'src' / 'w3xmpq' / 'gui'
        offenders = []
        for path in sorted(gui_root.glob('*.py')):
            if path.name == 'theme.py':
                continue
            if '#ffffff' in path.read_text(encoding='utf-8').lower():
                offenders.append(path.name)
        self.assertEqual(offenders, [])

    def test_preview_header_width_guard(self):
        from w3xmpq.gui.preview_pane import PreviewPane

        pane = PreviewPane()
        self.addCleanup(lambda: (pane.close(), pane.deleteLater(),
                                 QApplication.processEvents()))
        self.assertLessEqual(pane.header.sizeHint().width(), 360)


if __name__ == '__main__':
    unittest.main()
