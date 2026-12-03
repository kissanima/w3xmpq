# -*- coding: utf-8 -*-
"""The collapsible findings drawer: Report and Safety.

The two most valuable analyses used to be modal, monospace text dumps that
vanished the moment you closed them.  Here they are structured finding cards
in a bottom drawer, and their file references are clickable — clicking one
selects that file in the table.

Rows are structured data: callers pass raw text and an optional QSS ``role``,
never pre-escaped HTML.  :func:`_rich` is the single escaping layer, which
prevents ``&amp;``/``&lt;`` leaking into the verdict or script name.
"""

import html
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QTabWidget,
                               QVBoxLayout, QWidget)

from . import theme

SEVERITY_ROLE = {"high": "severity-high", "warning": "severity-warning",
                 "info": "severity-info", "error": "severity-high"}
SEVERITY_ICON = {"high": "\u26d4", "warning": "\u26a0", "info": "\u2139",
                 "error": "\u26d4"}
_FILE_TOKEN = re.compile(
    r"(?<![\w<])(war3map[_A-Za-z0-9]*\.(?:j|w3[abdeqtu]|wtg|wct|wts|imp|doo|blp)"
    r"|Scripts\\war3map\.j|block_\d+|\([A-Za-z]+\))")
_UNKNOWN_LIMIT = 20


def _rich(text):
    """Escape raw text once and turn file/block tokens into clickable links.

    This is the *only* HTML-escaping layer in the drawer.  Rows must carry
    raw text, never ``html.escape()`` output.
    """
    out, pos = [], 0
    for match in _FILE_TOKEN.finditer(text or ""):
        out.append(html.escape(text[pos:match.start()]))
        token = match.group(0)
        href = token
        if token.startswith("block_") and token[6:].isdigit():
            href = "block:" + token[6:]
        out.append('<a href="%s" style="text-decoration:underline">%s</a>'
                   % (html.escape(href, quote=True), html.escape(token)))
        pos = match.end()
    out.append(html.escape((text or "")[pos:]))
    return "".join(out)


def _markup(text, is_html=False):
    """Render a structured row's text.  ``is_html`` is for trusted callers."""
    return text if is_html else _rich(text)


def _row(text, icon="", role=None, severity=None, summary="", detail="",
         card=False, is_html=False, button=False, callback=None):
    """One structured finding row.

    ``role`` is a QSS role (the old tuple field was misleadingly named
    ``detail``); ``severity`` selects a severity chip; ``card`` opts into the
    expandable finding-card layout.  ``button`` rows carry a callable.
    """
    return dict(text=text, icon=icon, role=role, severity=severity,
                summary=summary, detail=detail, card=card,
                is_html=is_html, button=button, callback=callback)


class _Section(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        theme.set_role(self, "strip")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(theme.SP_2, theme.SP_1,
                                    theme.SP_2, theme.SP_1)
        self.box.setSpacing(theme.SP_1)
        self.title = QLabel(title)
        self.title.setStyleSheet("font-weight: 600;")
        self.box.addWidget(self.title)
        self._content = QVBoxLayout()
        self._content.setSpacing(theme.SP_1)
        self.box.addLayout(self._content)

    def add(self, widget):
        self._content.addWidget(widget)
        return widget

    def clear_content(self):
        while self._content.count():
            item = self._content.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()


class _FindingCard(QFrame):
    """Severity chip + title + one-line summary + collapsible detail."""

    file_requested = Signal(str)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.row = row
        theme.set_role(self, "strip")
        box = QVBoxLayout(self)
        box.setContentsMargins(theme.SP_2, theme.SP_1,
                               theme.SP_2, theme.SP_1)
        box.setSpacing(theme.SP_1)

        header = QHBoxLayout()
        header.setSpacing(theme.SP_1)
        severity = row.get("severity")
        if severity:
            chip = QLabel("%s %s" % (SEVERITY_ICON.get(severity, "\u2022"),
                                     severity.upper()))
            theme.set_role(chip, SEVERITY_ROLE.get(severity,
                                                   "severity-info"))
            header.addWidget(chip)
        elif row.get("icon"):
            header.addWidget(QLabel(row["icon"]))
        self.title = QLabel(_markup(row["text"], row.get("is_html")))
        self.title.setTextFormat(Qt.RichText)
        self.title.setWordWrap(True)
        self.title.linkActivated.connect(self.file_requested.emit)
        header.addWidget(self.title, 1)
        box.addLayout(header)

        if row.get("summary"):
            self.summary = QLabel(_markup(row["summary"],
                                          row.get("is_html")))
            self.summary.setTextFormat(Qt.RichText)
            self.summary.setWordWrap(True)
            self.summary.linkActivated.connect(self.file_requested.emit)
            theme.set_role(self.summary, "dim")
            box.addWidget(self.summary)
        else:
            self.summary = None

        self.detail = None
        self.toggle = None
        if row.get("detail"):
            self.detail = QLabel(_markup(row["detail"],
                                         row.get("is_html")))
            self.detail.setTextFormat(Qt.RichText)
            self.detail.setWordWrap(True)
            self.detail.linkActivated.connect(self.file_requested.emit)
            self.detail.setVisible(False)
            box.addWidget(self.detail)
            self.toggle = QPushButton("Details \u25b8")
            self.toggle.setCheckable(True)
            self.toggle.setFlat(True)
            self.toggle.clicked.connect(self._toggle_detail)
            box.addWidget(self.toggle)

    def _toggle_detail(self, on):
        if self.detail is not None:
            self.detail.setVisible(bool(on))
        if self.toggle is not None:
            self.toggle.setText("Details \u25be" if on else "Details \u25b8")

    def plain_lines(self):
        lines = [self.row["text"]]
        if self.row.get("summary"):
            lines.append(self.row["summary"])
        if self.row.get("detail"):
            lines.append(self.row["detail"])
        return lines


class AnalysisDrawer(QFrame):
    """Collapsible bottom drawer with Report and Safety findings."""

    file_requested = Signal(str)
    visibility_changed = Signal(bool)

    def __init__(self, manager, owner=None, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.owner = owner
        self._report = None
        self._safety = None
        self._show_all_unknown = False
        self._build_ui()
        self._job_changed = lambda _job: self._sync_tasks()
        manager.job_added.connect(self._job_changed)
        manager.job_changed.connect(self._job_changed)
        self.collapse()

    def shutdown(self):
        """Disconnect from the shared manager before the tab is destroyed."""
        try:
            self.manager.job_added.disconnect(self._job_changed)
        except (TypeError, RuntimeError):
            pass
        try:
            self.manager.job_changed.disconnect(self._job_changed)
        except (TypeError, RuntimeError):
            pass

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        theme.set_role(self, "drawer")

        bar = QHBoxLayout()
        bar.setContentsMargins(theme.SP_2, theme.SP_1,
                               theme.SP_2, theme.SP_1)
        bar.setSpacing(theme.SP_1)
        self.toggle = QPushButton("\u25b8 Findings")
        self.toggle.setCheckable(True)
        self.toggle.setFlat(True)
        self.toggle.clicked.connect(self.set_expanded)
        bar.addWidget(self.toggle)
        self.hint = QLabel("")
        theme.set_role(self.hint, "dim")
        bar.addWidget(self.hint, 1)
        outer.addLayout(bar)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.report_page = self._scroll_page()
        self.safety_page = self._scroll_page()
        self.tabs.addTab(self.report_page, "Report")
        self.tabs.addTab(self.safety_page, "Safety")
        outer.addWidget(self.tabs)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self._sync_tasks()

    def _scroll_page(self):
        # The QScrollArea *is* the tab page.  An intermediate unparented
        # QWidget would be collected as soon as this function returns and
        # would delete the scroll area with it ("C++ object already
        # deleted" on addTab).
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        scroll.setWidget(inner)
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(theme.SP_2, theme.SP_1,
                                        theme.SP_2, theme.SP_1)
        inner_layout.setSpacing(theme.SP_1)
        header = QHBoxLayout()
        header.addStretch(1)
        copy_btn = QPushButton("Copy as text")
        copy_btn.setFlat(True)
        copy_btn.clicked.connect(lambda: self._copy_page(scroll))
        header.addWidget(copy_btn)
        inner_layout.addLayout(header)
        inner_layout.addStretch(1)
        scroll.inner_layout = inner_layout
        scroll.copy_btn = copy_btn
        scroll.plain_lines = []
        return scroll

    # --------------------------------------------------------- expand
    def set_expanded(self, on):
        self.toggle.setChecked(bool(on))
        self.tabs.setVisible(bool(on))
        self.toggle.setText("\u25be Findings" if on else "\u25b8 Findings")
        self.visibility_changed.emit(bool(on))

    def collapse(self):
        self.set_expanded(False)

    def open_tab(self, index):
        self.set_expanded(True)
        self.tabs.setCurrentIndex(index)

    def open_report(self):
        self.open_tab(0)

    def open_safety(self):
        self.open_tab(1)

    def open_tasks(self):
        """Kept for old callers; the status-bar TaskBar owns task detail."""
        return None

    @property
    def expanded(self):
        return self.toggle.isChecked()

    # ---------------------------------------------------------- render
    @staticmethod
    def _clear(page):
        layout = page.inner_layout
        while layout.count():
            item = layout.takeAt(0)
            child = item.layout()
            if child is not None:
                while child.count():
                    sub = child.takeAt(0)
                    widget = sub.widget()
                    if widget is not None:
                        widget.deleteLater()
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _fill(self, page, sections):
        self._clear(page)
        layout = page.inner_layout
        header = QHBoxLayout()
        header.addStretch(1)
        copy_btn = QPushButton("Copy as text")
        copy_btn.setFlat(True)
        copy_btn.clicked.connect(lambda: self._copy_page(page))
        header.addWidget(copy_btn)
        layout.addLayout(header)
        page.copy_btn = copy_btn

        plain = []
        for title, rows in sections:
            section = _Section(title)
            for row in rows:
                if row.get("button"):
                    button = QPushButton(row["text"])
                    button.setFlat(True)
                    if row.get("callback") is not None:
                        button.clicked.connect(row["callback"])
                    section.add(button)
                    plain.append(row["text"])
                elif row.get("card"):
                    card = _FindingCard(row)
                    card.file_requested.connect(self.file_requested.emit)
                    section.add(card)
                    plain.extend(card.plain_lines())
                else:
                    label = QLabel(_markup(row["text"], row.get("is_html")))
                    label.setTextFormat(Qt.RichText)
                    label.setWordWrap(True)
                    label.linkActivated.connect(self.file_requested.emit)
                    if row.get("role"):
                        theme.set_role(label, row["role"])
                    section.add(label)
                    plain.append(row["text"])
                    if row.get("summary"):
                        plain.append(row["summary"])
                    if row.get("detail"):
                        plain.append(row["detail"])
            layout.addWidget(section)
        layout.addStretch(1)
        page.plain_lines = plain

    def _copy_page(self, page):
        text = "\n".join(getattr(page, "plain_lines", ()))
        QGuiApplication.clipboard().setText(text)
        self.hint.setText("Copied as text")

    # ---------------------------------------------------------- report
    def set_report(self, rep):
        self._report = rep
        self._show_all_unknown = False
        self._fill(self.report_page, self._report_sections(rep))

    def _toggle_unknown(self):
        self._show_all_unknown = not self._show_all_unknown
        self._fill(self.report_page,
                   self._report_sections(self._report))

    def _report_sections(self, rep, show_all=None):
        if show_all is None:
            show_all = self._show_all_unknown
        if rep is None:
            return [("Deprotection report",
                     [_row("Report not generated yet.")])]
        rows = [
            _row(rep.get("verdict", ""), role="severity-info"),
            _row("%d files recovered, %d failed"
                 % (rep.get("files_ok", 0), rep.get("files_failed", 0))),
        ]
        sections = [("Verdict", rows)]

        findings = []
        for finding in rep.get("findings") or []:
            severity = finding.get("severity", "info")
            findings.append(_row(
                finding.get("title", ""), severity=severity, card=True,
                summary="%s\u00b7 %s" % (severity,
                                         finding.get("area") or "report"),
                detail=finding.get("detail", "")))
        sections.append(("Findings (%d)" % len(rep.get("findings") or []),
                         findings or [_row("No protection patterns found.",
                                           role="severity-info")]))

        unknown_all = sorted(rep.get("unknown") or [],
                             key=lambda item: -item["size"])
        unknown_rows = unknown_all if show_all else unknown_all[:_UNKNOWN_LIMIT]
        unknown = []
        for item in unknown_rows:
            unknown.append(_row(
                "%s \u00b7 %d bytes \u00b7 entropy %.2f \u00b7 looks like %s"
                % (item["name"], item["size"], item["entropy"],
                   item.get("sniffed") or "unknown")))
        if len(unknown_all) > _UNKNOWN_LIMIT:
            label = ("Show first %d" % _UNKNOWN_LIMIT if show_all
                     else "Show all (%d)" % len(unknown_all))
            unknown.append(_row(label, button=True,
                                callback=self._toggle_unknown))
        if unknown:
            sections.append(("Unnamed blocks", unknown))
        return sections

    # ---------------------------------------------------------- safety
    def set_safety(self, res, running=False):
        self._safety = res
        if running:
            self._fill(self.safety_page,
                       [("Map safety scan",
                         [_row("Scanning the recovered script\u2026")])])
            return
        if res is None:
            self._fill(self.safety_page,
                       [("Map safety scan",
                         [_row("Safety scan not run yet.")])])
            return
        if res.get("note"):
            self._fill(self.safety_page,
                       [("Map safety scan", [_row(res["note"])])])
            return

        rows = [
            _row("Script: %s (%d bytes)"
                 % (res.get("script") or "?", res.get("size", 0))),
            _row("Findings are for review; they are not a verdict.",
                 role="severity-info"),
        ]
        sections = [("Map safety scan", rows)]

        findings = []
        for finding in res.get("findings") or []:
            severity = finding.get("severity", "info")
            findings.append(_row(
                finding.get("label", ""), severity=severity, card=True,
                summary="%s \u00b7 %d hit(s)"
                        % (severity, finding.get("count", 0)),
                detail=finding.get("explanation", "")))
        sections.append(("Findings", findings or
                         [_row("No suspicious patterns found.",
                               role="severity-info")]))

        stats = [(key, value) for key, value in
                 sorted((res.get("stats") or {}).items(),
                        key=lambda pair: -pair[1]) if value]
        sections.append(("Script statistics",
                         [_row("%s: %d" % (key, value))
                          for key, value in stats] or
                         [_row("No tracked natives found.")]))
        self._fill(self.safety_page, sections)

    # ----------------------------------------------------------- tasks
    def _sync_tasks(self):
        active = self.manager.active_jobs()
        self.hint.setText("%d running" % len(active) if active else "")

    def apply_theme(self):
        theme.repolish(self)
        theme.repolish(self.toggle)
        theme.repolish(self.hint)
        for page in (self.report_page, self.safety_page):
            theme.repolish(page.copy_btn)
        self._sync_tasks()
        self._fill(self.report_page, self._report_sections(self._report))
        self.set_safety(self._safety)
