# -*- coding: utf-8 -*-
"""The preview pane: one file, with a header that says what it is.

The old preview was a bare ``QPlainTextEdit`` with find-in-file hidden
behind Ctrl+Shift+F (and that search jumped *backwards* while typing).
This one has a persistent header — file name, detected type, a manual
Text/Hex switch, Copy, Save as, and a visible Find button that reveals an
inline search row.  Textures still render as images; the Text/Hex switch
lets you inspect their raw bytes without leaving the pane.
"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QImage, QKeySequence, QPixmap, QShortcut,
                           QTextCursor, QTextDocument)
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QSlider,
                               QStackedWidget, QVBoxLayout, QWidget)

import hashlib
import re
from collections import OrderedDict

from ..core import filetypes
from ..core.blp import open_blp
from ..core.mdx_animation import (MdxAnimationError, list_sequences,
                                  sample_animation)
from . import theme
from .jass_highlight import JassHighlighter, is_jass
from .model_preview_data import (Mdx2FbxError, build_animation_mesh,
                                 build_preview_mesh, empty_preview_mesh,
                                 filter_unresolved_textures,
                                 load_preview_texture, preview_archive_paths)
from .model_view import ModelView

TEXT_EXT = (".j", ".txt", ".ai", ".md", ".csv", ".json", ".xml", ".ini",
            ".wct", ".wtg", ".slk", ".wts")
HEX_PREVIEW_LIMIT = 8 * 1024
TEXT_PREVIEW_LIMIT = 200 * 1024
PREVIEW_CACHE_MAX = 8
ANIMATION_STEP = 100
ANIMATION_MAX_FRAMES = 48
ANIMATION_MAX_NODES = 96
ANIMATION_MAX_VERTICES = 20000
ANIMATION_MAX_INDICES = 60000
ANIMATION_MAX_GEOSETS = 64


class FindEdit(QLineEdit):
    """Line edit that reports the Escape key (closes the find bar)."""
    escape_pressed = Signal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.escape_pressed.emit()
            return
        super().keyPressEvent(event)


def _hexdump(data, limit=HEX_PREVIEW_LIMIT, width=16):
    rows = []
    for off in range(0, min(len(data), limit), width):
        chunk = data[off:off + width]
        hx = " ".join("%02x" % b for b in chunk)
        hx = hx.ljust(width * 3 - 1)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        rows.append("%08x  %s  %s" % (off, hx, asc))
    if len(data) > limit:
        rows.append("... (%d more bytes)" % (len(data) - limit))
    return "\n".join(rows)


def _is_text(name, data):
    if name and name.lower().endswith(TEXT_EXT):
        return True
    if not data:
        return False
    sample = data[:512]
    printable = sum(1 for b in sample
                    if 32 <= b < 127 or b in (9, 10, 13))
    return printable / len(sample) > 0.85


def preview_text(name, data):
    """Text shown for a file in a preview pane (text or hex dump)."""
    if _is_text(name, data):
        text = data[:TEXT_PREVIEW_LIMIT].decode("utf-8", "replace")
        if len(data) > TEXT_PREVIEW_LIMIT:
            text += "\n\u2026 (truncated)"
        return text
    return ("%d bytes \u2014 hex dump of first %d:\n\n%s"
            % (len(data), min(len(data), HEX_PREVIEW_LIMIT), _hexdump(data)))


def hex_text(data):
    return ("%d bytes \u2014 hex dump of first %d:\n\n%s"
            % (len(data), min(len(data), HEX_PREVIEW_LIMIT), _hexdump(data)))


class PreviewPane(QWidget):
    """Preview for the currently selected entry."""

    save_requested = Signal(object)
    model_export_requested = Signal(object)
    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.entry = None
        self._text = None
        self._hex = None
        self._mode = "text"
        self._preview_message = ""
        self._load_token = 0
        self._image_cache = OrderedDict()
        self._mesh_cache = OrderedDict()
        self._texture_cache = OrderedDict()
        self._archive_path = None
        self._model_mesh = empty_preview_mesh()
        self._model_source_mesh = empty_preview_mesh()
        self._model_textures = {}
        self._model_name = ""
        self._model_data = b""
        self._model_blob = b""
        self._animation_cache = OrderedDict()
        self._animation_plan = None
        self._animation_blob = b""
        self._animation_index = 0
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(100)
        self._anim_timer.timeout.connect(self._advance_animation)
        self._highlighter = None
        self._match_total = 0
        self._match_index = 0
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        header = QFrame()
        theme.set_role(header, "strip")
        hbox = QHBoxLayout(header)
        hbox.setContentsMargins(8, 5, 8, 5)
        hbox.setSpacing(6)
        self.name_label = QLabel("No file selected")
        theme.set_role(self.name_label, "headline")
        self.name_label.setMinimumWidth(80)
        self.type_label = QLabel("")
        theme.set_role(self.type_label, "dim")
        hbox.addWidget(self.name_label, 1)
        hbox.addWidget(self.type_label)

        self.find_btn = QPushButton("Find")
        theme.set_role(self.find_btn, "ghost")
        self.find_btn.setCheckable(True)
        self.find_btn.setToolTip("Find in this file (Ctrl+Shift+F)")
        self.find_btn.clicked.connect(self.set_find_visible)
        hbox.addWidget(self.find_btn)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.model_btn = QPushButton("Model")
        self.text_btn = QPushButton("Text")
        self.hex_btn = QPushButton("Hex")
        for btn in (self.model_btn, self.text_btn, self.hex_btn):
            btn.setCheckable(True)
            theme.set_role(btn, "ghost")
            btn.setMaximumWidth(58)
            self.mode_group.addButton(btn)
            hbox.addWidget(btn)
        self.model_btn.setToolTip("Show the 3D model preview")
        self.text_btn.setChecked(True)
        self.model_btn.clicked.connect(lambda: self.set_mode("model"))
        self.text_btn.clicked.connect(lambda: self.set_mode("text"))
        self.hex_btn.clicked.connect(lambda: self.set_mode("hex"))
        self.mode_group.buttonClicked.connect(self._mode_button)

        self.prev_model_btn = QPushButton("\u25c0 Model")
        self.prev_model_btn.setToolTip("Previous model in this concatenated pack")
        theme.set_role(self.prev_model_btn, "ghost")
        self.prev_model_btn.setMaximumWidth(66)
        self.prev_model_btn.clicked.connect(lambda: self._step_model(-1))
        hbox.addWidget(self.prev_model_btn)
        self.next_model_btn = QPushButton("Model \u25b6")
        self.next_model_btn.setToolTip("Next model in this concatenated pack")
        theme.set_role(self.next_model_btn, "ghost")
        self.next_model_btn.setMaximumWidth(66)
        self.next_model_btn.clicked.connect(lambda: self._step_model(1))
        hbox.addWidget(self.next_model_btn)
        self.pack_label = QLabel("")
        theme.set_role(self.pack_label, "dim")
        self.pack_label.setToolTip("Concatenated MDX members in this file")
        hbox.addWidget(self.pack_label)

        self.hide_fx_btn = QPushButton("Hide FX")
        self.hide_fx_btn.setCheckable(True)
        self.hide_fx_btn.setChecked(True)
        self.hide_fx_btn.setMaximumWidth(66)
        self.hide_fx_btn.setToolTip(
            "Hide geosets with unresolved textures (effect quads)")
        theme.set_role(self.hide_fx_btn, "ghost")
        self.hide_fx_btn.toggled.connect(
            lambda _on: self._apply_texture_filter())
        hbox.addWidget(self.hide_fx_btn)

        self.wire_btn = QPushButton("Wire")
        self.wire_btn.setCheckable(True)
        self.wire_btn.setToolTip("Toggle wireframe rendering")
        theme.set_role(self.wire_btn, "ghost")
        self.wire_btn.setMaximumWidth(52)
        self.wire_btn.toggled.connect(
            lambda on: self.model_view.set_mode("wire" if on else "solid"))
        hbox.addWidget(self.wire_btn)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setToolTip("Reset the model camera")
        theme.set_role(self.reset_btn, "ghost")
        self.reset_btn.setMaximumWidth(58)
        self.reset_btn.clicked.connect(lambda: self.model_view.reset_view())
        hbox.addWidget(self.reset_btn)
        self.export_model_btn = QPushButton("Export FBX")
        self.export_model_btn.setToolTip("Export this model as static FBX")
        theme.set_role(self.export_model_btn, "ghost")
        self.export_model_btn.clicked.connect(
            lambda: self.model_export_requested.emit(self._export_entry()))
        hbox.addWidget(self.export_model_btn)
        self._model_controls = (self.prev_model_btn, self.next_model_btn,
                                self.pack_label, self.hide_fx_btn,
                                self.wire_btn, self.reset_btn,
                                self.export_model_btn)
        self._show_model_controls(False)

        self.copy_btn = QPushButton("Copy")
        theme.set_role(self.copy_btn, "ghost")
        self.copy_btn.setToolTip("Copy the visible text to the clipboard")
        self.copy_btn.clicked.connect(self.copy)
        hbox.addWidget(self.copy_btn)

        self.save_btn = QPushButton("Save as\u2026")
        theme.set_role(self.save_btn, "ghost")
        self.save_btn.setToolTip("Write this file's bytes to disk")
        self.save_btn.clicked.connect(
            lambda: self.save_requested.emit(self.entry))
        hbox.addWidget(self.save_btn)
        header.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        layout.addWidget(header)

        # Inline find row, visible when the Find button is on.
        self._find_row_widget = QFrame()
        fbox = QHBoxLayout(self._find_row_widget)
        fbox.setContentsMargins(6, 2, 6, 2)
        fbox.setSpacing(4)
        self.find_prev = QPushButton("\u25c0")
        self.find_prev.setMaximumWidth(30)
        self.find_next = QPushButton("\u25b6")
        self.find_next.setMaximumWidth(30)
        self.find_edit = FindEdit()
        self.find_edit.setPlaceholderText("find in file\u2026")
        self.find_count = QLabel("")
        theme.set_role(self.find_count, "dim")
        fbox.addWidget(self.find_prev)
        fbox.addWidget(self.find_edit, 1)
        fbox.addWidget(self.find_next)
        fbox.addWidget(self.find_count)
        self._find_row_widget.setVisible(False)
        self._find_row_widget.setSizePolicy(QSizePolicy.Preferred,
                                            QSizePolicy.Fixed)
        layout.addWidget(self._find_row_widget)
        self.find_prev.clicked.connect(lambda: self._find_next(True))
        self.find_next.clicked.connect(lambda: self._find_next(False))
        self.find_edit.returnPressed.connect(lambda: self._find_next(False))
        self.find_edit.escape_pressed.connect(self._hide_find)
        self.find_edit.textChanged.connect(self._find_changed)
        self._find_shortcut = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        self._find_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._find_shortcut.activated.connect(self._toggle_find)

        self.preview_stack = QStackedWidget()
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(theme.fixed_font())
        self.preview.setPlaceholderText(
            "Select a file to preview it here. Textures render as images; "
            "use Text / Hex to inspect their bytes.")
        self.preview_stack.addWidget(self.preview)

        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_scroll.setAlignment(Qt.AlignCenter)
        self.image_label = QLabel("No image")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_scroll.setWidget(self.image_label)
        self.preview_stack.addWidget(self.image_scroll)

        self.model_view = ModelView()
        self.preview_stack.addWidget(self.model_view)

        self.loading_page = QWidget()
        loading_layout = QVBoxLayout(self.loading_page)
        self.loading_label = QLabel("Loading model\u2026")
        theme.set_role(self.loading_label, "headline")
        self.loading_label.setAlignment(Qt.AlignCenter)
        loading_layout.addWidget(self.loading_label)
        self.preview_stack.addWidget(self.loading_page)

        layout.addWidget(self.preview_stack, 1)

        # Animation controls live below the viewport, not in the crowded file
        # header. The whole strip is hidden until a model with sequences opens.
        self.anim_bar = QFrame()
        theme.set_role(self.anim_bar, "strip")
        abar = QHBoxLayout(self.anim_bar)
        abar.setContentsMargins(8, 4, 8, 4)
        abar.setSpacing(6)
        self.anim_title = QLabel("Animation")
        theme.set_role(self.anim_title, "dim")
        abar.addWidget(self.anim_title)
        self.seq_combo = QComboBox()
        self.seq_combo.setMinimumWidth(120)
        self.seq_combo.setMaximumWidth(220)
        self.seq_combo.setToolTip("Animation sequence to preview")
        self.seq_combo.currentIndexChanged.connect(self._select_sequence)
        abar.addWidget(self.seq_combo)
        self.play_btn = QPushButton("Play")
        self.play_btn.setCheckable(True)
        self.play_btn.setMaximumWidth(58)
        self.play_btn.setToolTip("Play or pause the sampled sequence")
        theme.set_role(self.play_btn, "ghost")
        self.play_btn.toggled.connect(self._toggle_playback)
        abar.addWidget(self.play_btn)
        self.anim_slider = QSlider(Qt.Horizontal)
        self.anim_slider.setRange(0, 0)
        self.anim_slider.setMinimumWidth(120)
        self.anim_slider.setToolTip("Scrub sampled animation frames")
        self.anim_slider.valueChanged.connect(self._set_animation_frame)
        abar.addWidget(self.anim_slider, 1)
        self.frame_label = QLabel("0/0")
        theme.set_role(self.frame_label, "dim")
        self.frame_label.setMinimumWidth(48)
        abar.addWidget(self.frame_label)
        self.bone_btn = QPushButton("Bones")
        self.bone_btn.setCheckable(True)
        self.bone_btn.setMaximumWidth(62)
        self.bone_btn.setToolTip("Overlay node pivots and bone links")
        theme.set_role(self.bone_btn, "ghost")
        self.bone_btn.toggled.connect(
            lambda on: self.model_view.set_bones_visible(on))
        abar.addWidget(self.bone_btn)
        self._animation_controls = (self.anim_bar, self.seq_combo,
                                    self.play_btn, self.anim_slider,
                                    self.frame_label, self.bone_btn)
        self.anim_bar.setVisible(False)
        self.anim_bar.setSizePolicy(QSizePolicy.Preferred,
                                    QSizePolicy.Fixed)
        layout.addWidget(self.anim_bar)

    # ------------------------------------------------------------ entry
    def clear(self):
        self._load_token += 1
        self.entry = None
        self._archive_path = None
        self._text = self._hex = None
        self._preview_message = ""
        self._model_mesh = empty_preview_mesh()
        self._model_source_mesh = empty_preview_mesh()
        self._model_textures = {}
        self._model_name = ""
        self._model_data = b""
        self._model_blob = b""
        self._anim_timer.stop()
        self._animation_plan = None
        self._animation_blob = b""
        self._animation_index = 0
        self.seq_combo.clear()
        self.anim_slider.setRange(0, 0)
        self.frame_label.setText("0/0")
        self.play_btn.setChecked(False)
        self.bone_btn.setChecked(False)
        self.name_label.setText("No file selected")
        self.type_label.setText("")
        self.preview.setPlainText("")
        self.image_label.clear()
        self.model_view.clear()
        self._show_model_controls(False)
        self.model_btn.setChecked(False)
        self.text_btn.setChecked(True)
        self._show_text_page()
        self._detach_highlighter()

    def set_entry(self, entry, archive_path=None):
        """Preview one scanned entry (or clear on None / FAILED)."""
        if entry is None or filetypes.is_failed(entry) or \
                entry.get("data") is None:
            self.clear()
            return
        self._load_token += 1
        self.entry = entry
        self._archive_path = archive_path
        name = entry.get("name")
        data = entry["data"] or b""
        kind = filetypes.detect_cached(entry)
        self.name_label.setText(filetypes.display_name_cached(entry))
        self.name_label.setToolTip(name or filetypes.entry_name(entry))
        self.type_label.setText("%s %s" % (kind.label, kind.ext))
        # Text/Hex buffers are built only if the user opens those pages.
        self._text = None
        self._hex = None
        self._preview_message = ""
        # Single-click routing: models open on the 3D page (after a visible
        # loading state), textures on the image page, everything else on text.
        if kind.key == "model" and data[:4] == b"MDLX":
            self._queue_model(name, data)
            return
        self._model_mesh = empty_preview_mesh()
        self._model_source_mesh = empty_preview_mesh()
        self._model_textures = {}
        self.model_view.clear()
        self._show_model_controls(False)
        if kind.key == "texture":
            if self._show_image(name, data):
                self._detach_highlighter()
                return
            self._show_text_page()
            if self._preview_message:
                # Keep the decode failure visible.  Rendering the normal
                # Text/Hex page here would overwrite it with a hex dump.
                self.preview.setPlainText(self._preview_message)
                self._detach_highlighter()
            else:
                self._render_mode()
            return
        self._show_text_page()
        self._render_mode()

    def set_mode(self, mode):
        """Manual Model/Text/Hex switch."""
        if mode == "model" and self._model_mesh.get("included_geosets"):
            self._mode = "model"
            self.model_btn.setChecked(True)
            self.preview_stack.setCurrentIndex(2)
            self._show_model_controls(True)
            self._detach_highlighter()
            return
        self._mode = "hex" if mode == "hex" else "text"
        (self.hex_btn if self._mode == "hex" else self.text_btn) \
            .setChecked(True)
        self._show_model_controls(False)
        self._show_text_page()
        self._render_mode()

    def _mode_button(self, button):
        if button is self.model_btn:
            self.set_mode("model")
        else:
            self.set_mode("hex" if button is self.hex_btn else "text")

    @property
    def mode(self):
        return self._mode

    def _ensure_text_buffers(self):
        if self.entry is None:
            self._text = self._hex = ""
            return
        if self._text is None or self._hex is None:
            name = self.entry.get("name")
            data = self.entry.get("data") or b""
            self._text = preview_text(name, data)
            self._hex = hex_text(data)

    def _render_mode(self):
        self._ensure_text_buffers()
        text = self._hex if self._mode == "hex" else self._text
        self.preview.setPlainText(text)
        self._apply_highlighter(self._mode == "text" and
                                is_jass((self.entry or {}).get("name") or ""))
        if self._find_row_widget.isVisible():
            self._find_changed(self.find_edit.text())

    # --------------------------------------------------------- pages
    def _show_text_page(self):
        self.preview_stack.setCurrentIndex(0)

    def _show_model_controls(self, visible):
        for button in self._model_controls:
            button.setVisible(bool(visible))
        if not visible:
            self._show_animation_controls(False)

    def _show_animation_controls(self, visible):
        show = bool(visible) and self._animation_plan is not None
        for widget in getattr(self, "_animation_controls", ()):
            widget.setVisible(show)
        if not show:
            self._anim_timer.stop()
            for button in ("play_btn", "bone_btn"):
                widget = getattr(self, button, None)
                if widget is not None:
                    widget.setChecked(False)
            view = getattr(self, "model_view", None)
            if view is not None:
                view.set_bones_visible(False)

    def _hidden_indicator(self, hidden):
        text = re.sub(r" · HIDDEN \d+", "", self.type_label.text())
        if hidden:
            text += " · HIDDEN %d" % len(hidden)
        self.type_label.setText(text)

    def _apply_texture_filter(self):
        """Rebuild the visible mesh when Hide FX is toggled."""
        source = self._model_source_mesh
        if not source or not source.get("included_geosets"):
            return
        visible = filter_unresolved_textures(
            source, self._model_textures, hide=self.hide_fx_btn.isChecked())
        self._model_mesh = visible
        self.model_view.update_pose(visible)
        if self._animation_plan:
            self._apply_animation_frame()
        hidden = visible.get("hidden_geosets", ())
        self._hidden_indicator(hidden)
        source_hidden = [
            item for item in source.get("geoset_ranges", ())
            if ((str(item.get("texture") or "").strip()
                 and str(item.get("texture")) not in self._model_textures)
                or item.get("effect_like"))
        ]
        entry = self.entry or {}
        label = filetypes.display_name_cached(entry) or "Model"
        if source_hidden:
            action = "hiding" if self.hide_fx_btn.isChecked() else "showing"
            self.status.emit("%s — %s %d effect/unresolved-texture geoset(s)"
                             % (label, action, len(source_hidden)))
        else:
            self.status.emit("%s — no effect/unresolved-texture geosets"
                             % label)

    def _queue_model(self, name, data, index=0):
        """Show a loading page, then build the mesh on the next event tick."""
        self._load_token += 1
        token = self._load_token
        self._model_name = name
        self._model_data = data
        self._show_model_controls(False)
        self.loading_label.setText("Loading %s\u2026"
                                   % (name or "model"))
        self.preview_stack.setCurrentIndex(3)
        # Paint the loading page now; the mesh build runs on the next event
        # tick so a slow model cannot freeze the click that selected it.
        self.loading_page.repaint()
        QTimer.singleShot(0, lambda: self._finish_model_load(
            token, name, data, index))

    def _finish_model_load(self, token, name, data, index):
        if token != self._load_token:
            return
        try:
            self._show_model(name, data, index)
        finally:
            if token == self._load_token:
                self.loading_label.setText("Loading model\u2026")

    def _step_model(self, delta):
        """Move within a concatenated MDX pack, keeping the same entry."""
        if not self._model_data:
            return
        count = int(self._model_mesh.get("pack_count", 1))
        index = int(self._model_mesh.get("pack_index", 0)) + delta
        if count <= 1 or not 0 <= index < count:
            return
        self._queue_model(self._model_name, self._model_data, index)

    # ------------------------------------------------------- animations
    def _animation_key(self, blob, sequence):
        return (hashlib.sha256(blob).hexdigest(), int(sequence),
                ANIMATION_STEP, ANIMATION_MAX_FRAMES,
                ANIMATION_MAX_NODES, ANIMATION_MAX_VERTICES,
                ANIMATION_MAX_INDICES, ANIMATION_MAX_GEOSETS)

    def _load_animation(self, blob, mesh, textures):
        """Populate the sequence list and sample the first playable frame."""
        self._animation_blob = blob
        self._animation_plan = None
        self._animation_index = 0
        self._anim_timer.stop()
        self.play_btn.setChecked(False)
        self.bone_btn.setChecked(False)
        self.model_view.set_bones_visible(False)
        try:
            sequences = list_sequences(blob)
        except (MdxAnimationError, Mdx2FbxError, ValueError, OSError):
            sequences = []
        self.seq_combo.blockSignals(True)
        self.seq_combo.clear()
        for index, item in enumerate(sequences):
            title = str(item.get("name") or "").strip() \
                or "Sequence %d" % (index + 1)
            self.seq_combo.addItem("%d: %s" % (index + 1, title))
        self.seq_combo.setCurrentIndex(0 if sequences else -1)
        self.seq_combo.blockSignals(False)
        if not sequences:
            self._show_animation_controls(False)
            self.model_view.set_mesh(mesh, textures)
            return
        self._show_animation_controls(True)
        self._select_sequence(0)

    def _select_sequence(self, index):
        if index < 0 or not self._animation_blob:
            return
        key = self._animation_key(self._animation_blob, index)
        plan = self._animation_cache.get(key)
        if plan is None:
            try:
                plan = sample_animation(
                    self._animation_blob, sequence=index,
                    step=ANIMATION_STEP, max_frames=ANIMATION_MAX_FRAMES,
                    max_nodes=ANIMATION_MAX_NODES,
                    max_vertices=ANIMATION_MAX_VERTICES,
                    max_indices=ANIMATION_MAX_INDICES,
                    max_geosets=ANIMATION_MAX_GEOSETS)
            except (MdxAnimationError, Mdx2FbxError, ValueError,
                    OSError) as exc:
                self.status.emit("Could not sample animation: %s" % exc)
                self._show_animation_controls(False)
                self.model_view.set_mesh(
                    self._model_mesh, self._mesh_textures(self._model_mesh))
                return
            self._animation_cache[key] = plan
            if len(self._animation_cache) > PREVIEW_CACHE_MAX:
                self._animation_cache.popitem(last=False)
        self._animation_plan = plan
        self._animation_index = 0
        self._anim_timer.stop()
        self.play_btn.setChecked(False)
        self.anim_slider.blockSignals(True)
        self.anim_slider.setRange(0, max(0, plan["frame_count"] - 1))
        self.anim_slider.setValue(0)
        self.anim_slider.blockSignals(False)
        self._show_animation_controls(True)
        self._apply_animation_frame()

    def _apply_animation_frame(self):
        plan = self._animation_plan
        if not plan or not plan.get("frames"):
            return
        frames = plan["frames"]
        self._animation_index = max(0, min(int(self._animation_index),
                                           len(frames) - 1))
        posed = build_animation_mesh(self._model_mesh, plan,
                                     self._animation_index)
        self.model_view.update_pose(posed)
        frame = frames[self._animation_index]
        self.frame_label.setText("%d/%d" % (self._animation_index + 1,
                                            len(frames)))
        self.frame_label.setToolTip(
            "%d ms sample, %d ms stride" % (frame["frame"], plan["step"]))

    def _set_animation_frame(self, value):
        if not self._animation_plan:
            return
        self._animation_index = int(value)
        self._apply_animation_frame()

    def _advance_animation(self):
        plan = self._animation_plan
        if not plan or plan.get("frame_count", 0) < 2:
            return
        following = (self._animation_index + 1) % plan["frame_count"]
        self.anim_slider.blockSignals(True)
        self.anim_slider.setValue(following)
        self.anim_slider.blockSignals(False)
        self._animation_index = following
        self._apply_animation_frame()

    def _toggle_playback(self, on):
        plan = self._animation_plan
        if on and plan and plan.get("frame_count", 0) > 1:
            self._anim_timer.start()
        else:
            self._anim_timer.stop()

    def _export_entry(self):
        """The selected pack member, or the raw entry for a single model."""
        if not self._model_blob or not self.entry:
            return self.entry
        export = dict(self.entry)
        export["data"] = self._model_blob
        export["model_name"] = self._model_mesh.get("model_name") or ""
        export["pack_index"] = int(self._model_mesh.get("pack_index", 0))
        export["pack_count"] = int(self._model_mesh.get("pack_count", 1))
        return export

    def _mesh_textures(self, mesh):
        """Decode unique BLP references for one preview mesh."""
        archives = preview_archive_paths(self._archive_path)
        wanted = []
        for item in mesh.get("geoset_ranges", ()):
            path = str(item.get("texture") or "").strip()
            if path and path not in wanted:
                wanted.append(path)
        textures = {}
        for path in wanted:
            key = (tuple(archives), path)
            if key in self._texture_cache:
                value = self._texture_cache[key]
                self._texture_cache.move_to_end(key)
            else:
                value = load_preview_texture(path, archives)
                self._texture_cache[key] = value
                if len(self._texture_cache) > PREVIEW_CACHE_MAX * 4:
                    self._texture_cache.popitem(last=False)
            if value:
                textures[path] = value
        return textures

    def _show_model(self, name, data, index=0):
        """Build and show one bounded static preview from MDX bytes."""
        key = (hashlib.sha256(data).hexdigest(), int(index))
        try:
            mesh = self._mesh_cache.get(key)
            if mesh is None:
                mesh = build_preview_mesh(data, model_index=index)
                self._mesh_cache[key] = mesh
                if len(self._mesh_cache) > PREVIEW_CACHE_MAX:
                    self._mesh_cache.popitem(last=False)
            else:
                self._mesh_cache.move_to_end(key)
            pack_count = int(mesh.get("pack_count", 1))
            if pack_count > 1:
                start = int(mesh.get("pack_offset", 0))
                size = int(mesh.get("pack_bytes", 0))
                blob = data[start:start + size]
            else:
                blob = data
        except (Mdx2FbxError, ValueError, OSError) as exc:
            self._model_mesh = empty_preview_mesh()
            self._model_source_mesh = empty_preview_mesh()
            self._model_textures = {}
            self._model_blob = b""
            self._preview_message = "Could not render %s:\n%s" % (
                name or "model", exc)
            self.model_view.clear()
            self._show_model_controls(False)
            self._show_text_page()
            self.preview.setPlainText(self._preview_message)
            self.status.emit("Could not render model: %s" % exc)
            return False
        source_mesh = mesh
        self._model_source_mesh = source_mesh
        self._model_blob = blob
        textures = self._mesh_textures(source_mesh)
        self._model_textures = textures
        visible_mesh = filter_unresolved_textures(
            source_mesh, textures, hide=self.hide_fx_btn.isChecked())
        self._model_mesh = visible_mesh
        self.model_view.set_mesh(visible_mesh, textures)
        self.model_view.set_mode("wire" if self.wire_btn.isChecked()
                                 else "solid")
        self._load_animation(blob, visible_mesh, textures)
        self._mode = "model"
        self.model_btn.setChecked(True)
        self._show_model_controls(True)
        pack_count = int(mesh.get("pack_count", 1))
        pack_index = int(mesh.get("pack_index", 0))
        for widget in (self.prev_model_btn, self.next_model_btn,
                       self.pack_label):
            widget.setVisible(pack_count > 1)
        if pack_count > 1:
            self.pack_label.setText("%d/%d" % (pack_index + 1, pack_count))
        self.preview_stack.setCurrentIndex(2)
        self._detach_highlighter()
        entry = self.entry or {"name": name, "data": data}
        kind = filetypes.detect_cached(entry)
        detail = "%s %s · %d geoset(s), %d tris" % (
            kind.label, kind.ext, source_mesh["included_geosets"],
            source_mesh["triangle_count"])
        if pack_count > 1:
            detail += " · member %d/%d" % (pack_index + 1, pack_count)
        texture_total = len({
            str(item.get("texture") or "").strip()
            for item in mesh.get("geoset_ranges", ())
            if str(item.get("texture") or "").strip()
        })
        if texture_total:
            detail += " · TEX %d/%d" % (len(textures), texture_total)
        if self._animation_plan:
            detail += " · ANIM %d/%d" % (
                self._animation_plan["sequence"]["index"] + 1,
                self._animation_plan["frame_count"])
        hidden = visible_mesh.get("hidden_geosets", ())
        if hidden:
            detail += " · HIDDEN %d" % len(hidden)
        self.type_label.setText(detail)
        note = ("sampled animation with node/bone overlay"
                if self._animation_plan
                else "rest pose; no animation sequences")
        if hidden:
            note += "; %d effect/unresolved-texture geoset(s) hidden" \
                % len(hidden)
        if source_mesh["truncated"]:
            note += "; export truncated by limits"
        if pack_count > 1:
            note += "; exporting this pack member only"
        self.status.emit("%s — %s" % (filetypes.display_name_cached(entry),
                                      note))
        return True

    def _show_image(self, name, data):
        key = hashlib.sha256(data).hexdigest()
        cached = self._image_cache.get(key)
        if cached is not None:
            pixmap, note = cached
            self._image_cache.move_to_end(key)
            self.image_label.setPixmap(pixmap)
            self.preview_stack.setCurrentIndex(1)
            entry = self.entry or {"name": name, "data": data}
            self.status.emit("%s \u2014 %s"
                             % (filetypes.display_name_cached(entry), note))
            return True
        blp = None
        try:
            if data[:4] in (b"BLP1", b"BLP2"):
                blp = open_blp(data)
                width, height, rgba = blp.rgba(0)
                image = QImage(rgba, width, height,
                               QImage.Format_RGBA8888).copy()
                if image.isNull():
                    raise ValueError("unsupported BLP encoding")
                note = "%dx%d %s, %d mipmap level(s)" % (
                    width, height, blp.kind.upper(), len(blp.mipmaps))
            else:
                # PNG/JPG/GIF/BMP textures are plain image files.
                image = QImage.fromData(data)
                if image.isNull():
                    raise ValueError("unsupported image encoding")
                note = "%dx%d image" % (image.width(), image.height())
        except Exception as exc:                          # noqa: BLE001
            self._preview_message = "Could not render %s:\n%s" % (
                name or "texture", exc)
            self._show_text_page()
            self.preview.setPlainText(self._preview_message)
            self.status.emit("Could not render texture: %s" % exc)
            return False
        image = image.convertToFormat(QImage.Format_ARGB32)
        pixmap = QPixmap.fromImage(image)
        self.image_label.setPixmap(pixmap)
        self.preview_stack.setCurrentIndex(1)
        self._image_cache[key] = (pixmap, note)
        if len(self._image_cache) > PREVIEW_CACHE_MAX:
            self._image_cache.popitem(last=False)
        entry = self.entry or {"name": name, "data": data}
        self.status.emit("%s \u2014 %s"
                         % (filetypes.display_name_cached(entry), note))
        return True

    # ---------------------------------------------------- highlighting
    def _detach_highlighter(self):
        if self._highlighter is not None:
            self._highlighter.setDocument(None)
            self._highlighter = None

    def _apply_highlighter(self, enabled):
        self._detach_highlighter()
        if enabled:
            self._highlighter = JassHighlighter(self.preview.document())

    # ------------------------------------------------------------ find
    def set_find_visible(self, on):
        self.find_btn.setChecked(bool(on))
        self._find_row_widget.setVisible(bool(on))
        if on:
            self.find_edit.setFocus()
            self.find_edit.selectAll()
            self._find_changed(self.find_edit.text())
        else:
            self.find_count.setText("")

    def _toggle_find(self):
        self.set_find_visible(not self._find_row_widget.isVisible())

    def _hide_find(self):
        self.set_find_visible(False)

    def _find_changed(self, text):
        """Restart at the top and search *forward* while typing."""
        needle = text or ""
        if not needle:
            self.find_count.setText("")
            self._match_total = self._match_index = 0
            return
        self._match_total = self.preview.toPlainText().lower().count(
            needle.lower())
        if not self._match_total:
            self.find_count.setText("no matches")
            return
        self._match_index = 1
        cursor = self.preview.textCursor()
        cursor.movePosition(QTextCursor.Start)
        self.preview.setTextCursor(cursor)
        self.preview.find(needle)
        self.find_count.setText("%d / %d" % (self._match_index,
                                             self._match_total))

    def _find_next(self, backwards=False):
        needle = self.find_edit.text()
        if not needle or not self._match_total:
            return
        flags = QTextDocument.FindBackward if backwards else None
        found = (self.preview.find(needle, flags) if flags is not None
                 else self.preview.find(needle))
        if not found:                      # wrap around
            cursor = self.preview.textCursor()
            cursor.movePosition(QTextCursor.End if backwards
                                else QTextCursor.Start)
            self.preview.setTextCursor(cursor)
            found = (self.preview.find(needle, flags) if flags is not None
                     else self.preview.find(needle))
        if found:
            self._match_index = self._match_index + (-1 if backwards else 1)
            self._match_index = (self._match_index - 1) % self._match_total + 1
            self.find_count.setText("%d / %d" % (self._match_index,
                                                 self._match_total))
        else:
            self.find_count.setText("no matches")

    # ----------------------------------------------------------- actions
    def copy(self):
        from PySide6.QtGui import QGuiApplication
        text = self.preview.toPlainText()
        if text:
            QGuiApplication.clipboard().setText(text)
            self.status.emit("Copied %d characters" % len(text))

    def apply_theme(self):
        for w in (self.name_label, self.type_label, self.find_btn,
                  self.text_btn, self.hex_btn, self.copy_btn, self.save_btn,
                  self.find_count, self.play_btn, self.frame_label,
                  self.bone_btn, self.hide_fx_btn):
            theme.repolish(w)
        if getattr(self, "model_view", None) is not None:
            self.model_view.set_background(
                QColor(theme.tokens()["surface"]))
        if self.entry is not None:
            self._apply_highlighter(self._mode == "text" and
                                    is_jass((self.entry or {}).get("name")
                                            or ""))
