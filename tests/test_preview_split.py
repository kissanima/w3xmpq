#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Acceptance tests for the split preview shell and background model load."""

import os
import pathlib
import struct
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))
sys.path.insert(0, _HERE)

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


def _make_blp1(width=4, height=4):
    header = bytearray(0x9C)
    header[0:4] = b'BLP1'
    struct.pack_into('<I', header, 0x04, 0)
    struct.pack_into('<I', header, 0x08, 1)
    struct.pack_into('<I', header, 0x0C, width)
    struct.pack_into('<I', header, 0x10, height)
    pixels = b''.join(bytes([30, 60, 90, 255]) * width
                      for _ in range(height))
    struct.pack_into('<I', header, 0x1C, 0x9C)
    struct.pack_into('<I', header, 0x5C, len(pixels))
    return bytes(header) + pixels


def _entry(name, data):
    return dict(block=1, name=name, size=len(data),
                archived_size=len(data), flags=0, status="ok",
                sha256=None, data=data)


def _wait(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestPreviewSplit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _pane(self):
        from w3xmpq.gui.preview_pane import PreviewPane
        from w3xmpq.gui.tasks import TaskManager

        tasks = TaskManager()
        return tasks, PreviewPane(tasks=tasks, owner="test.mpq")

    def test_header_size_hint_fits_360px(self):
        _tasks, pane = self._pane()
        self.assertLessEqual(pane.header.sizeHint().width(), 360)
        self.assertNotIn("self.anim_bar",
                         pathlib.Path(_HERE, '..', 'src', 'w3xmpq', 'gui',
                                      'preview_pane.py').read_text(
                                          encoding='utf-8')
                         .split('header.setSizePolicy', 1)[0])

    def test_routing_for_jass_binary_texture_and_model(self):
        from test_mdx2fbx import build_mdx

        tasks, pane = self._pane()
        pane.set_entry(_entry("war3map.j", b"function main takes nothing\n"))
        self.assertEqual(pane.mode, "text")
        self.assertIn("function main", pane.preview.toPlainText())

        pane.set_entry(_entry("blob.bin", b"\x00\x01\x02raw"))
        self.assertEqual(pane.mode, "text")
        self.assertIn("00000000", pane.preview.toPlainText())

        pane.set_entry(_entry("war3mapMap.blp", _make_blp1()))
        self.assertEqual(pane.mode, "image")
        self.assertFalse(pane.image_label.pixmap().isNull())

        pane.set_entry(_entry("Units\\Test.mdx", build_mdx()))
        self.assertTrue(_wait(lambda: pane.preview_stack.currentIndex() == 2))
        self.assertEqual(pane.mode, "model")
        self.assertTrue(_wait(lambda: not tasks.active_jobs()))

    def test_stale_model_result_is_ignored_after_selection_change(self):
        from test_mdx2fbx import build_mdx

        tasks, pane = self._pane()
        pane.set_entry(_entry("Units\\Test.mdx", build_mdx()))
        self.assertEqual(pane.preview_stack.currentIndex(), 3)
        pane.set_entry(_entry("war3map.j", b"function main takes nothing\n"))
        self.assertTrue(_wait(lambda: not tasks.active_jobs()))
        self.assertEqual(pane.preview_stack.currentIndex(), 0)
        self.assertEqual(pane.mode, "text")
        self.assertEqual(pane._model_source_mesh["included_geosets"], 0)

    def test_model_heavy_work_goes_through_task_manager(self):
        source = pathlib.Path(_HERE, '..', 'src', 'w3xmpq', 'gui',
                              'model_panel.py').read_text(encoding='utf-8')
        self.assertIn('from .workers import FnWorker', source)
        self.assertIn('self.tasks.submit(', source)
        self.assertIn('def _build_model_job(payload):', source)
        self.assertIn('def _animation_job(payload):', source)
        self.assertIn('if token != self._load_token:', source)
        self.assertIn('if token != self._animation_token:', source)


if __name__ == '__main__':
    unittest.main()
