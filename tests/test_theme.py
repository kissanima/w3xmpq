#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Theme foundation tests for the w3xmpq GUI rework."""

import os
import pathlib
import re
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))

try:
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "PySide6 not installed")
class TestThemeFoundation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_both_themes_define_every_token(self):
        from w3xmpq.gui import theme

        names = set(theme.TOKEN_NAMES)
        self.assertEqual(names, set(theme._TOKENS[theme.LIGHT]))
        self.assertEqual(names, set(theme._TOKENS[theme.DARK]))
        for token in ("accent_hover", "info_soft", "warn_soft",
                      "danger_soft"):
            self.assertIn(token, names)

    def test_spacing_constants(self):
        from w3xmpq.gui import theme

        self.assertEqual((theme.SP_1, theme.SP_2, theme.SP_3,
                          theme.RADIUS), (4, 8, 12, 6))

    def test_qss_styles_widgets_and_focus_with_tokens(self):
        from w3xmpq.gui import theme

        needles = (
            'QLineEdit[w3role="field"]',
            'QComboBox[w3role="combo"]',
            'QScrollBar:vertical',
            'QSlider[w3role="slider"]',
            'QCheckBox[w3role="check"]',
            'QPushButton[w3role="chip"]:hover:!checked',
            'QPushButton[w3role="accent"]:pressed',
            ':focus',
        )
        for dark in (False, True):
            theme.apply_theme(self.app, dark)
            sheet = theme.qss(self.app)
            for needle in needles:
                self.assertIn(needle, sheet)
            self.assertNotIn("%(", sheet)
            for token in ("accent_hover", "info_soft", "warn_soft",
                          "danger_soft"):
                self.assertIn(theme.tokens(self.app)[token], sheet)
        theme.apply_theme(self.app, False)

    def test_fixed_font_is_system_monospace(self):
        from w3xmpq.gui import theme

        expected = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font = theme.fixed_font(11)
        self.assertEqual(font.family(), expected.family())
        self.assertEqual(font.pointSize(), 11)

        old = QFont(self.app.font())
        probe = QFont(old)
        probe.setPointSize(10)
        self.app.setFont(probe)
        try:
            self.assertEqual(theme.fixed_font().pointSize(), 10)
        finally:
            self.app.setFont(old)

    def test_widgets_have_no_hardcoded_colours_or_fonts(self):
        gui_root = pathlib.Path(_HERE).parent / 'src' / 'w3xmpq' / 'gui'
        hex_re = re.compile(r'#[0-9a-fA-F]{6}\b')
        offenders = []
        for path in sorted(gui_root.glob('*.py')):
            if path.name == 'theme.py':
                continue
            text = path.read_text(encoding='utf-8')
            if hex_re.search(text):
                offenders.append('%s: hex colour' % path.name)
            if 'QFont("Consolas")' in text:
                offenders.append('%s: Consolas' % path.name)
        self.assertEqual(offenders, [])

    def test_model_view_background_uses_theme_tokens(self):
        path = (pathlib.Path(_HERE).parent / 'src' / 'w3xmpq' / 'gui'
                / 'model_view.py')
        source = path.read_text(encoding='utf-8')
        self.assertIn('def set_background(self, color):', source)
        self.assertIn('theme.tokens()["surface"]', source)
        self.assertIn('def _apply_background(self):', source)
        self.assertIn('self._apply_background()\n        self._gl.glClear(',
                      source)
        self.assertNotIn('glClearColor(0.07', source)


if __name__ == '__main__':
    unittest.main()
