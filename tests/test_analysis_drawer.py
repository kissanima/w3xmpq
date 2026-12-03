#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Offscreen tests for the findings drawer rework."""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))

try:
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication, QPushButton
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestAnalysisDrawer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _drawer(self):
        from w3xmpq.gui.analysis_drawer import AnalysisDrawer
        from w3xmpq.gui.tasks import TaskManager

        manager = TaskManager()
        drawer = AnalysisDrawer(manager, owner="test.mpq")
        return manager, drawer

    def test_rich_text_escapes_exactly_once(self):
        from w3xmpq.gui.analysis_drawer import _rich

        raw = 'A & B <tag> "quoted"'
        markup = _rich(raw)
        self.assertIn("A &amp; B &lt;tag&gt; &quot;quoted&quot;", markup)
        self.assertNotIn("&amp;amp;", markup)
        self.assertNotIn("&amp;lt;", markup)

    def test_sections_keep_raw_text_instead_of_preescaping(self):
        _, drawer = self._drawer()
        raw = 'verdict & <script> "quoted"'
        report = dict(verdict=raw, files_ok=2, files_failed=0,
                      findings=[dict(severity="high", area="script",
                                     title="Moved", detail=raw)],
                      unknown=[])
        sections = drawer._report_sections(report, show_all=True)
        texts = [row["text"] for _title, rows in sections for row in rows]
        self.assertIn(raw, texts)
        self.assertIn(raw, sections[1][1][0]["detail"])
        self.assertNotIn("&amp;", " ".join(texts))

    def test_findings_render_as_cards_with_collapsible_detail(self):
        from w3xmpq.gui.analysis_drawer import _FindingCard

        _, drawer = self._drawer()
        drawer.set_report(dict(
            verdict="ok", files_ok=1, files_failed=0,
            findings=[dict(severity="high", area="script",
                           title="Script moved", detail="Uses & <Preload>.")],
            unknown=[]))
        cards = drawer.report_page.findChildren(_FindingCard)
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertTrue(card.detail.isHidden())
        card.toggle.click()
        self.assertFalse(card.detail.isHidden())
        self.assertEqual(card.plain_lines(),
                         ["Script moved", "high\u00b7 script",
                          "Uses & <Preload>."])

    def test_unnamed_blocks_show_twenty_then_all(self):
        _, drawer = self._drawer()
        report = dict(
            verdict="ok", files_ok=1, files_failed=0, findings=[],
            unknown=[dict(block=i, name="block_%d" % i, size=100 - i,
                          entropy=1.0, sniffed="unknown")
                     for i in range(25)])
        drawer.set_report(report)
        buttons = [w for w in drawer.report_page.findChildren(QPushButton)
                   if w.text() == "Show all (25)"]
        self.assertEqual(len(buttons), 1)
        visible = [line for line in drawer.report_page.plain_lines
                   if line.startswith("block_")]
        self.assertEqual(len(visible), 20)
        buttons[0].click()
        visible = [line for line in drawer.report_page.plain_lines
                   if line.startswith("block_")]
        self.assertEqual(len(visible), 25)

    def test_copy_as_text_uses_plain_rows(self):
        _, drawer = self._drawer()
        raw = 'war3map.j & <anti-tamper>'
        drawer.set_report(dict(verdict=raw, files_ok=1, files_failed=0,
                               findings=[], unknown=[]))
        QGuiApplication.clipboard().clear()
        drawer.report_page.copy_btn.click()
        copied = QGuiApplication.clipboard().text()
        self.assertIn(raw, copied)
        self.assertNotIn("&amp;", copied)

    def test_tasks_tab_is_removed_and_open_tasks_is_a_noop(self):
        _, drawer = self._drawer()
        self.assertEqual(drawer.tabs.count(), 2)
        self.assertEqual([drawer.tabs.tabText(i)
                          for i in range(drawer.tabs.count())],
                         ["Report", "Safety"])
        self.assertIsNone(drawer.open_tasks())

    def test_task_bar_details_popover_lists_and_cancels_jobs(self):
        from w3xmpq.gui.tasks import RUNNING, Job, TaskBar, TaskManager

        manager = TaskManager()
        bar = TaskBar(manager)
        job = Job("Scan archive", None)
        job.state = RUNNING
        job.message = "working"
        job.total = 10
        job.done = 4
        manager.jobs.append(job)
        bar._refresh_details()
        labels = [action.text() for action in bar.details_menu.actions()]
        self.assertTrue(any("Scan archive \u2014 running" in text
                            for text in labels))
        self.assertIn("Cancel Scan archive", labels)


if __name__ == '__main__':
    unittest.main()
