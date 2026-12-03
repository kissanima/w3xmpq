# -*- coding: utf-8 -*-
"""Batch extraction as its own tab, with live per-map results.

The old flow was: modal folder picker → wait → modal monospace text
dump that disappeared on Close.  Here the results stay in a tab you can
return to, sort, double-click and copy, while the run is a cancellable
background job through the shared TaskManager.
"""

import csv
import io
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QProgressBar, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from . import theme
from .dialogs import open_folder
from .workers import BatchWorker

COLUMNS = ("#", "Map", "Status", "Recovered", "Failed", "Output", "Detail")
RESULT_ROLE = Qt.UserRole + 1
NUMERIC_COLS = (0, 3, 4)


class NumericItem(QTableWidgetItem):
    """Sort on an integer stored in UserRole, not on display text."""

    def __lt__(self, other):
        mine = self.data(Qt.UserRole)
        theirs = other.data(Qt.UserRole)
        if isinstance(mine, (int, float)) and isinstance(theirs, (int, float)):
            return mine < theirs
        return super().__lt__(other)


class FolderEdit(QLineEdit):
    """A path field that accepts a folder dropped from Explorer/Finder."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        theme.set_role(self, "field")

    @staticmethod
    def _folders(mime):
        out = []
        if mime.hasUrls():
            for url in mime.urls():
                if not url.isLocalFile():
                    continue
                path = os.path.normpath(url.toLocalFile())
                if os.path.isdir(path):
                    out.append(path)
                elif os.path.isfile(path):
                    out.append(os.path.dirname(path))
        if mime.hasText():
            text = mime.text().strip()
            if os.path.isdir(text):
                out.append(text)
        return out

    def dragEnterEvent(self, event):
        if self._folders(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        paths = self._folders(event.mimeData())
        if paths:
            self.setText(paths[0])
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class BatchView(QWidget):
    """One batch run and its results, in a tab."""

    status = Signal(str)
    busy = Signal(bool)
    title_changed = Signal()

    def __init__(self, tasks, settings=None, parent=None):
        super().__init__(parent)
        self.tasks = tasks
        self.settings = settings
        self._job = None
        self._worker = None
        self.results = []
        self._build_ui()

    @property
    def title(self):
        return "Batch extract"

    def summary(self):
        return "Batch extraction \u2014 %d map(s) processed" % len(self.results)

    @property
    def worker(self):
        job = self._job
        return job.worker if job is not None and job.active else None

    # ------------------------------------------------------------- UI
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SP_3, theme.SP_3,
                                  theme.SP_3, theme.SP_3)
        layout.setSpacing(theme.SP_2)

        self.headline = QLabel("Batch extract")
        theme.set_role(self.headline, "headline")
        layout.addWidget(self.headline)
        hint = QLabel("Extract every .w3x / .w3m / .mpq under a folder, "
                      "one output folder per map, with an index.csv. "
                      "Drop a folder onto the source field.")
        theme.set_role(hint, "dim")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.src_edit = FolderEdit()
        self.src_edit.setPlaceholderText("Folder containing maps")
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("Output folder")
        theme.set_role(self.out_edit, "field")
        for attr, edit in (("src", self.src_edit), ("out", self.out_edit)):
            row = QHBoxLayout()
            row.setSpacing(theme.SP_2)
            row.addWidget(QLabel("Source" if attr == "src" else "Output"))
            row.addWidget(edit, 1)
            btn = QPushButton("Browse\u2026")
            theme.set_role(btn, "ghost")
            btn.clicked.connect(lambda _=False, e=edit: self._browse(e))
            row.addWidget(btn)
            layout.addLayout(row)

        actions = QHBoxLayout()
        actions.setSpacing(theme.SP_2)
        self.run_btn = QPushButton("Run batch")
        theme.set_role(self.run_btn, "accent")
        self.run_btn.clicked.connect(self.run)
        actions.addWidget(self.run_btn)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        actions.addWidget(self.cancel_btn)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("%v / %m map(s)")
        self.progress_bar.setFixedWidth(150)
        actions.addWidget(self.progress_bar)
        self.count_label = QLabel("")
        theme.set_role(self.count_label, "dim")
        actions.addWidget(self.count_label, 1)
        layout.addLayout(actions)

        result_actions = QHBoxLayout()
        result_actions.setSpacing(theme.SP_2)
        self.open_out_btn = QPushButton("Open output folder")
        theme.set_role(self.open_out_btn, "ghost")
        self.open_out_btn.clicked.connect(self.open_output_folder)
        result_actions.addWidget(self.open_out_btn)
        self.copy_btn = QPushButton("Copy results as CSV")
        theme.set_role(self.copy_btn, "ghost")
        self.copy_btn.clicked.connect(self.copy_results)
        result_actions.addWidget(self.copy_btn)
        result_actions.addStretch(1)
        layout.addLayout(result_actions)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.doubleClicked.connect(self._open_row_folder)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        head.setSectionResizeMode(5, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

    def _browse(self, edit):
        path = QFileDialog.getExistingDirectory(self, "Choose folder",
                                                edit.text())
        if path:
            edit.setText(path)

    # --------------------------------------------------------- running
    def run(self):
        src, out = self.src_edit.text().strip(), self.out_edit.text().strip()
        if not src or not out:
            self.status.emit("Choose both a source and an output folder.")
            return
        if self.settings:
            self.settings.setValue("batch_dir", src)
            self.settings.setValue("batch_out", out)
        self._disconnect_worker()
        self.results = []
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        self.table.setSortingEnabled(True)
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(0)
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.count_label.setText("Starting\u2026")
        self.busy.emit(True)
        self._job = self.tasks.submit(
            "Batch \u2192 %s" % os.path.basename(out),
            BatchWorker(src, out), on_done=self._on_done,
            on_failed=self._on_failed, owner="batch")
        worker = self._job.worker
        self._worker = worker
        worker.map_started.connect(self._on_map_started)
        worker.progress.connect(self._on_progress)

    def cancel(self):
        if self._job is not None:
            self.tasks.cancel(self._job)

    def _disconnect_worker(self):
        worker = self._worker
        if worker is None:
            return
        for signal, slot in ((worker.map_started, self._on_map_started),
                             (worker.progress, self._on_progress)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._worker = None

    # ------------------------------------------------------------ rows
    @staticmethod
    def _cell(text, value=None, colour=None, record=None):
        item = NumericItem(str(text)) if value is not None else \
            QTableWidgetItem(str(text))
        if value is not None:
            item.setData(Qt.UserRole, int(value))
        if colour:
            item.setForeground(QColor(colour))
        if record is not None:
            item.setData(RESULT_ROLE, record)
        return item

    def _row_values(self, record, status=None):
        return [str(record.get("n", 0)),
                os.path.basename(record.get("source", "")),
                status or record.get("status", "?"),
                str(record.get("ok", "")), str(record.get("failed", "")),
                record.get("outdir", ""), record.get("error") or ""]

    def _write_row(self, row, record, status=None):
        values = self._row_values(record, status)
        tokens = theme.tokens()
        colour = {"ok": tokens["success"], "partial": tokens["warn"],
                  "error": tokens["danger"],
                  "running": tokens["info"]}.get(
                      values[2], tokens["muted"])
        for col, text in enumerate(values):
            value = None
            if col in NUMERIC_COLS:
                try:
                    value = int(text)
                except ValueError:
                    value = 0
            item = self._cell(text, value=value,
                              colour=colour if col == 2 else None,
                              record=record if col == 0 else None)
            self.table.setItem(row, col, item)

    def _record_at(self, n):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            record = item.data(RESULT_ROLE) if item is not None else None
            if record is not None and int(record.get("n", 0)) == int(n):
                return row, record
        return None, None

    def _on_map_started(self, record):
        source = record.get("source")
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            existing = item.data(RESULT_ROLE) if item is not None else None
            if existing is not None and existing.get("source") == source:
                return
        self.table.setSortingEnabled(False)
        row = self.table.rowCount()
        self.table.insertRow(row)
        self._write_row(row, record, status="running")
        self.table.setSortingEnabled(True)
        self.count_label.setText("Extracting %s\u2026"
                                 % os.path.basename(source or ""))

    def _on_progress(self, done, total):
        total = max(int(total), 1)
        self.progress_bar.setRange(0, total)
        self.progress_bar.setValue(min(int(done), total))
        self.count_label.setText("%d / %d map(s)" % (min(int(done), total),
                                                      total))
        row, record = self._record_at(done)
        if row is not None and record.get("status") == "running":
            self.table.setSortingEnabled(False)
            self._write_row(row, record, status="finished")
            self.table.setSortingEnabled(True)

    def _on_done(self, results):
        self.results = results
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(results))
        for i, record in enumerate(results):
            self._write_row(i, record)
        self.table.setSortingEnabled(True)
        ok = sum(1 for r in results if r.get("status") == "ok")
        self.progress_bar.setRange(0, max(len(results), 1))
        self.progress_bar.setValue(len(results))
        self.count_label.setText("%d map(s), %d clean" % (len(results), ok))
        self.status.emit("Batch finished: %d map(s)" % len(results))
        self._finish()

    def _on_failed(self, err):
        self.count_label.setText("Failed: %s" % err)
        self.status.emit("Batch failed: %s" % err)
        self._finish()

    def _finish(self):
        self.run_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.busy.emit(False)
        self.title_changed.emit()

    # --------------------------------------------------------- actions
    def results_csv(self):
        """Plain CSV of the rows in their current visual order."""
        fields = ("n", "source", "outdir", "status", "ok", "failed", "error")
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            record = item.data(RESULT_ROLE) if item is not None else None
            if record is not None:
                writer.writerow({key: record.get(key, "") for key in fields})
        return out.getvalue()

    def copy_results(self):
        text = self.results_csv()
        QGuiApplication.clipboard().setText(text)
        self.status.emit("Copied %d row(s) as CSV" % self.table.rowCount())

    def open_output_folder(self, path=None):
        target = path or self.out_edit.text().strip()
        if not target:
            self.status.emit("Choose an output folder first.")
            return
        try:
            open_folder(target)
        except Exception as exc:                        # noqa: BLE001
            self.status.emit("Could not open folder: %s" % exc)

    def _open_row_folder(self, index):
        item = self.table.item(index.row(), 0)
        record = item.data(RESULT_ROLE) if item is not None else None
        outdir = (record or {}).get("outdir") or self.out_edit.text()
        self.open_output_folder(outdir)

    def set_default_folders(self, src=None, out=None):
        if src:
            self.src_edit.setText(src)
        if out:
            self.out_edit.setText(out)

    def on_theme_changed(self):
        for widget in (self.headline, self.src_edit, self.out_edit,
                       self.run_btn, self.cancel_btn, self.progress_bar,
                       self.count_label, self.open_out_btn, self.copy_btn):
            theme.repolish(widget)

    def shutdown(self):
        self._disconnect_worker()
        if self.tasks is not None:
            for job in self.tasks.jobs_for("batch"):
                # A finishing worker must not call into a deleted tab.
                job.on_done = None
                job.on_failed = None
            self.tasks.cancel_owner("batch")
