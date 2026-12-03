#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GUI acceptance tests for the reworked batch tab (phase 5)."""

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
    from PySide6.QtCore import QMimeData, Qt, QUrl
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


class _DropEvent:
    def __init__(self, mime):
        self.mime = mime
        self.accepted = False

    def mimeData(self):
        return self.mime

    def acceptProposedAction(self):
        self.accepted = True


def _record(n, source=None, status="ok", ok=0, failed=0, outdir=""):
    return dict(n=n, source=source or "map%d.w3x" % n, status=status,
                ok=ok, failed=failed, error=None, outdir=outdir)


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestBatchView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _view(self):
        from w3xmpq.gui.batch_view import BatchView
        from w3xmpq.gui.tasks import TaskManager

        view = BatchView(TaskManager())

        def cleanup():
            view.shutdown()
            view.table.setRowCount(0)
            view.close()
            view.deleteLater()
            QApplication.processEvents()

        self.addCleanup(cleanup)
        return view

    def test_folder_drop_and_headline(self):
        from w3xmpq.gui.batch_view import FolderEdit

        source = pathlib.Path(_HERE, '..', 'src', 'w3xmpq', 'gui',
                              'batch_view.py').read_text(encoding='utf-8')
        self.assertNotIn('<h2>', source)
        self.assertIn('theme.set_role(self.headline, "headline")', source)

        with tempfile.TemporaryDirectory() as tmp:
            edit = FolderEdit()
            self.addCleanup(lambda: (edit.deleteLater(),
                                     QApplication.processEvents()))
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(tmp)])
            event = _DropEvent(mime)
            edit.dropEvent(event)
            self.assertTrue(event.accepted)
            self.assertEqual(edit.text(), tmp)

    def test_numeric_sorting(self):
        view = self._view()
        view._on_done([_record(10, ok=10), _record(2, ok=2),
                       _record(1, ok=1)])

        view.table.sortItems(0, Qt.AscendingOrder)
        self.assertEqual([view.table.item(r, 0).text()
                          for r in range(view.table.rowCount())],
                         ["1", "2", "10"])
        view.table.sortItems(3, Qt.AscendingOrder)
        self.assertEqual([view.table.item(r, 3).text()
                          for r in range(view.table.rowCount())],
                         ["1", "2", "10"])

    def test_live_rows_and_progress(self):
        view = self._view()
        first = _record(1, source="a.w3x", status="running")
        second = _record(2, source="b.w3x", status="running")

        def status_for(source):
            for row in range(view.table.rowCount()):
                if view.table.item(row, 1).text() == source:
                    return view.table.item(row, 2).text()
            return None

        view._on_map_started(first)
        self.assertEqual(view.table.rowCount(), 1)
        self.assertEqual(status_for("a.w3x"), "running")

        view._on_progress(1, 2)
        self.assertEqual(view.progress_bar.maximum(), 2)
        self.assertEqual(view.progress_bar.value(), 1)
        self.assertEqual(status_for("a.w3x"), "finished")

        view._on_map_started(second)
        self.assertEqual(view.table.rowCount(), 2)
        self.assertEqual(status_for("b.w3x"), "running")

    def test_csv_results_and_open_folder(self):
        import w3xmpq.gui.batch_view as batch_mod

        view = self._view()
        with tempfile.TemporaryDirectory() as tmp:
            view.out_edit.setText(tmp)
            view._on_done([_record(1, source="a.w3x", ok=3, outdir=tmp)])
            csv_text = view.results_csv()
            self.assertIn("n,source,outdir,status,ok,failed,error", csv_text)
            self.assertIn("a.w3x", csv_text)

            calls = []
            old = batch_mod.open_folder
            batch_mod.open_folder = calls.append
            try:
                view.open_output_folder()
                index = view.table.model().index(0, 0)
                view._open_row_folder(index)
            finally:
                batch_mod.open_folder = old
            self.assertEqual(calls, [tmp, tmp])

    def test_worker_emits_live_map_rows(self):
        source = pathlib.Path(_HERE, '..', 'src', 'w3xmpq', 'gui',
                              'workers.py').read_text(encoding='utf-8')
        self.assertIn('map_started = Signal(object)', source)
        self.assertIn('self.paths = find_archives(self.search_dir)', source)
        self.assertIn('self.map_started.emit(', source)


if __name__ == '__main__':
    unittest.main()
