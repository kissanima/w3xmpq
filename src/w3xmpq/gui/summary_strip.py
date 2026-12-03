# -*- coding: utf-8 -*-
"""Compact one-row archive summary and primary actions."""

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu,
                               QProgressBar, QPushButton, QSizePolicy,
                               QToolButton)

from ..core import filetypes
from ..core.w3x_header import is_w3x, parse_header
from . import theme


class SummaryStrip(QFrame):
    """Title/verdict chip + Extract, Analyze and Findings actions."""

    rebuild_clicked = Signal()
    extract_all_clicked = Signal()
    extract_selected_clicked = Signal()
    export_clicked = Signal()
    open_folder_clicked = Signal()
    safety_clicked = Signal()
    report_clicked = Signal()
    findings_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        theme.set_role(self, "strip")
        self._entries = None
        self._selection_available = False
        self._build_ui()

    def _build_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(theme.SP_2, theme.SP_1 // 2,
                                  theme.SP_2, theme.SP_1 // 2)
        layout.setSpacing(theme.SP_1)

        self.meta = QLabel("")
        self.meta.setVisible(False)          # kept for older callers
        self.headline = QLabel("Opening archive\u2026")
        theme.set_role(self.headline, "headline")
        self.headline.setMaximumWidth(220)
        self.detail = QLabel("")
        theme.set_role(self.detail, "dim")
        self.detail.setMaximumWidth(120)
        self.progress = QProgressBar()
        self.progress.setProperty("w3role", "recovery")
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(80)
        self.progress.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        layout.addWidget(self.headline)
        layout.addWidget(self.detail)
        layout.addWidget(self.progress)

        self.extract_btn = QToolButton()
        self.extract_btn.setText("Extract \u25be")
        self.extract_btn.setPopupMode(QToolButton.MenuButtonPopup)
        theme.set_role(self.extract_btn, "ghost")
        menu = QMenu(self.extract_btn)
        menu.addAction("Extract all\u2026", self.extract_all_clicked.emit)
        menu.addAction("Extract selected\u2026",
                       self.extract_selected_clicked.emit)
        self.extract_btn.setMenu(menu)
        self.extract_btn.clicked.connect(self._extract_default)
        layout.addWidget(self.extract_btn)

        self.analyze_btn = QToolButton()
        self.analyze_btn.setText("Analyze \u25be")
        self.analyze_btn.setPopupMode(QToolButton.MenuButtonPopup)
        theme.set_role(self.analyze_btn, "ghost")
        analyze = QMenu(self.analyze_btn)
        analyze.addAction("Rebuild for WorldEdit\u2026",
                          self.rebuild_clicked.emit)
        analyze.addAction("Export file table\u2026",
                          self.export_clicked.emit)
        analyze.addAction("Open containing folder",
                          self.open_folder_clicked.emit)
        self.analyze_btn.setMenu(analyze)
        layout.addWidget(self.analyze_btn)

        self.findings_btn = QPushButton("Findings (0)")
        theme.set_role(self.findings_btn, "badge")
        self.findings_btn.setToolTip("Open the findings drawer")
        self.findings_btn.clicked.connect(self.findings_clicked.emit)
        layout.addWidget(self.findings_btn)
        layout.addStretch(1)

        # Hidden compatibility widgets: old callers/tests keep working but
        # the visible row stays compact.
        self.rebuild_btn = QPushButton("Rebuild")
        self.rebuild_btn.clicked.connect(self.rebuild_clicked.emit)
        self.safety_btn = QPushButton("Safety: pending")
        self.safety_btn.clicked.connect(self.safety_clicked.emit)
        self.report_btn = QPushButton("Report")
        self.report_btn.clicked.connect(self.report_clicked.emit)
        for widget in (self.meta, self.rebuild_btn,
                       self.safety_btn, self.report_btn):
            widget.setVisible(False)
            layout.addWidget(widget)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def _extract_default(self):
        if self._selection_available:
            self.extract_selected_clicked.emit()
        else:
            self.extract_all_clicked.emit()

    def set_selection_available(self, available):
        self._selection_available = bool(available)
        self.extract_btn.setText(
            "Extract selected \u25be" if self._selection_available
            else "Extract \u25be")

    # ------------------------------------------------------------ data
    def set_scanning(self, path):
        self.meta.setText(os.path.basename(path or ""))
        self.headline.setText("Scanning archive\u2026")
        self.detail.setText("")
        self.progress.setRange(0, 0)
        self.safety_btn.setText("Safety: pending")
        self._entries = None

    def set_metadata(self, path):
        name = os.path.basename(path or "")
        if path and is_w3x(path):
            try:
                h = parse_header(path)
                bits = [h.get("name") or name]
                if h.get("author"):
                    bits.append("by %s" % h["author"])
                bits.append(h.get("tileset_name", "?"))
                self.meta.setText("\u00b7".join(str(part) for part in bits))
                return
            except Exception:                            # noqa: BLE001
                pass
        self.meta.setText(name)

    def set_entries(self, entries):
        self._entries = entries or []
        total = len(self._entries)
        ok = sum(1 for e in self._entries if not filetypes.is_failed(e))
        failed = total - ok
        unnamed = sum(1 for e in self._entries if not filetypes.is_named(e))
        pct = (100 * ok // total) if total else 0
        self.headline.setText("%d / %d blocks recovered" % (ok, total))
        parts = ["%d%%" % pct]
        if failed:
            parts.append("%d failed" % failed)
        if unnamed:
            parts.append("%d unnamed" % unnamed)
        self.detail.setText("\u00b7".join(parts))
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(ok)
        state = "ok" if not failed else ("warn" if ok else "bad")
        self.progress.setProperty("w3state", state)
        theme.repolish(self.progress)
        self.progress.setToolTip("%d of %d blocks decrypted" % (ok, total))

    def set_safety(self, result=None, running=False):
        if running:
            self.safety_btn.setText("Safety: scanning\u2026")
            return
        if result is None:
            self.safety_btn.setText("Safety: not run")
            return
        findings = result.get("findings") or []
        warnings = sum(1 for f in findings
                       if f.get("severity") in ("warning", "high"))
        self.safety_btn.setText(
            "Safety: %d warning%s" % (warnings, "" if warnings == 1 else "s")
            if warnings else "Safety: clean")

    def set_report_available(self, available=True):
        self.report_btn.setEnabled(bool(available))

    def set_findings(self, count, high=False):
        dot = " \u25cf" if high else ""
        self.findings_btn.setText("Findings (%d)%s" % (int(count), dot))
        self.findings_btn.setToolTip(
            "Open the findings drawer%s"
            % (" \u2014 high-severity finding present" if high else ""))

    def apply_theme(self):
        for widget in (self, self.meta, self.headline, self.detail,
                       self.rebuild_btn, self.extract_btn, self.analyze_btn,
                       self.safety_btn, self.report_btn, self.findings_btn,
                       self.progress):
            theme.repolish(widget)
