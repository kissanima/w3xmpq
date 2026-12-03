# -*- coding: utf-8 -*-
"""Thin preview shell: route one file to the correct content page.

The header stays a single compact row.  Text/Hex find logic lives in
``text_preview``, texture display in ``image_preview``, and all MDX state in
``model_panel``.  Compatibility properties keep older callers and tests
working while the internals move out of this module.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel,
                               QMenu, QPushButton, QSizePolicy,
                               QStackedWidget, QToolButton, QVBoxLayout,
                               QWidget)

from ..core import filetypes
from ..core.blp import open_blp
from . import theme
from .image_preview import ImagePreview
from .jass_highlight import is_jass
from .model_panel import ModelPanel
from .text_preview import (FindEdit, HEX_PREVIEW_LIMIT, TEXT_EXT,
                           TEXT_PREVIEW_LIMIT, TextPreview, _hexdump,
                           _is_text, hex_text, preview_text)

# Re-exported for older callers/tests.
__all__ = ["PreviewPane", "FindEdit", "preview_text", "hex_text",
           "TEXT_EXT", "HEX_PREVIEW_LIMIT", "TEXT_PREVIEW_LIMIT"]


def _human_size(value):
    size = float(value or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return "%d %s" % (int(size), unit)
        size /= 1024
    return "%d B" % int(value or 0)


class PreviewPane(QWidget):
    """Header + stacked content pages for one selected archive entry."""

    save_requested = Signal(object)
    model_export_requested = Signal(object)
    multi_export_requested = Signal(object)
    status = Signal(str)

    def __init__(self, parent=None, tasks=None, owner=None):
        super().__init__(parent)
        self.tasks = tasks
        self.owner = owner
        self.entry = None
        self._archive_path = None
        self._text = None
        self._hex = None
        self._mode = "text"
        self._preview_message = ""
        self._image_cache = {}
        self._kind = None
        self._multi_entries = []
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SP_1)

        header = QFrame()
        self.header = header
        theme.set_role(header, "strip")
        hbox = QHBoxLayout(header)
        hbox.setContentsMargins(theme.SP_2, theme.SP_1 // 2,
                                theme.SP_2, theme.SP_1 // 2)
        hbox.setSpacing(theme.SP_1)

        self.name_label = QLabel("No file selected")
        theme.set_role(self.name_label, "headline")
        self.name_label.setMinimumWidth(56)
        self.name_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.type_chip = QLabel("")
        theme.set_role(self.type_chip, "badge")
        hbox.addWidget(self.name_label, 1)
        hbox.addWidget(self.type_chip)

        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.image_btn = QPushButton("Image")
        self.model_btn = QPushButton("Model")
        self.text_btn = QPushButton("Text")
        self.hex_btn = QPushButton("Hex")
        for button in (self.image_btn, self.model_btn,
                       self.text_btn, self.hex_btn):
            button.setCheckable(True)
            button.setMaximumWidth(48)
            theme.set_role(button, "chip")
            self.mode_group.addButton(button)
            hbox.addWidget(button)
        self.text_btn.setChecked(True)
        self.image_btn.clicked.connect(lambda: self.set_mode("image"))
        self.model_btn.clicked.connect(lambda: self.set_mode("model"))
        self.text_btn.clicked.connect(lambda: self.set_mode("text"))
        self.hex_btn.clicked.connect(lambda: self.set_mode("hex"))

        self.save_btn = QPushButton("Save\u2026")
        theme.set_role(self.save_btn, "ghost")
        self.save_btn.setMaximumWidth(54)
        self.save_btn.clicked.connect(
            lambda: self.save_requested.emit(self.entry))
        hbox.addWidget(self.save_btn)

        self.more_btn = QToolButton()
        self.more_btn.setText("\u2026")
        self.more_btn.setToolTip("More preview actions")
        theme.set_role(self.more_btn, "ghost")
        self.more_menu = QMenu(self)
        self.find_act = self.more_menu.addAction("Find")
        self.find_act.setShortcut("Ctrl+Shift+F")
        self.find_act.triggered.connect(
            lambda: self.set_find_visible(not self.text.find_row.isVisible()))
        self.copy_act = self.more_menu.addAction("Copy")
        self.copy_act.triggered.connect(self.copy)
        self.export_act = self.more_menu.addAction("Export FBX")
        self.export_act.triggered.connect(self._export_model)
        self.more_btn.setMenu(self.more_menu)
        self.more_btn.setPopupMode(QToolButton.InstantPopup)
        hbox.addWidget(self.more_btn)
        header.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        layout.addWidget(header)

        # Compatibility buttons: still functional for callers, but the slim
        # header keeps actions in the overflow menu instead.
        self.find_btn = QPushButton("Find")
        self.find_btn.setCheckable(True)
        self.find_btn.setToolTip("Find in this file (Ctrl+Shift+F)")
        self.find_btn.clicked.connect(self.set_find_visible)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self.copy)
        self.export_model_btn = QPushButton("Export FBX")
        self.export_model_btn.clicked.connect(self._export_model)
        for button in (self.find_btn, self.copy_btn, self.export_model_btn):
            button.setVisible(False)
            layout.addWidget(button)

        self.preview_stack = QStackedWidget()
        self.text = TextPreview()
        self.text.status.connect(self.status.emit)
        self.preview_stack.addWidget(self.text)
        self.image = ImagePreview()
        self.image.status.connect(self.status.emit)
        self.preview_stack.addWidget(self.image)
        self.model = ModelPanel(tasks=self.tasks, owner=self.owner)
        self.model.status.connect(self.status.emit)
        self.model.export_requested.connect(self.model_export_requested.emit)
        self.model.loading_changed.connect(self._on_loading_changed)
        self.model.ready.connect(self._on_model_ready)
        self.model.failed.connect(self._on_model_failed)
        self.preview_stack.addWidget(self.model)

        self.loading_page = QWidget()
        loading_layout = QVBoxLayout(self.loading_page)
        self.loading_label = QLabel("Loading model\u2026")
        theme.set_role(self.loading_label, "headline")
        self.loading_label.setAlignment(Qt.AlignCenter)
        loading_layout.addWidget(self.loading_label)
        self.preview_stack.addWidget(self.loading_page)

        self.multi_page = QWidget()
        multi_layout = QVBoxLayout(self.multi_page)
        self.multi_label = QLabel("")
        theme.set_role(self.multi_label, "headline")
        self.multi_label.setAlignment(Qt.AlignCenter)
        self.multi_btn = QPushButton("Extract files")
        theme.set_role(self.multi_btn, "accent")
        self.multi_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.multi_btn.clicked.connect(
            lambda: self.multi_export_requested.emit(self._multi_entries))
        multi_layout.addStretch(1)
        multi_layout.addWidget(self.multi_label)
        multi_layout.addWidget(self.multi_btn, 0, Qt.AlignCenter)
        multi_layout.addStretch(1)
        self.preview_stack.addWidget(self.multi_page)
        layout.addWidget(self.preview_stack, 1)

        self.caption_label = QLabel("")
        theme.set_role(self.caption_label, "dim")
        self.caption_label.setWordWrap(False)
        layout.addWidget(self.caption_label)
        self.model.caption_changed.connect(self.caption_label.setText)
        self._update_mode_buttons(None)
        self.clear()

    # ------------------------------------------------------------ routing
    def _update_mode_buttons(self, kind):
        key = getattr(kind, "key", None)
        if key == "model":
            valid = ("model", "text", "hex")
        elif key == "texture":
            valid = ("image", "text", "hex")
        else:
            valid = ("text", "hex")
        for name in ("image", "model", "text", "hex"):
            getattr(self, name + "_btn").setVisible(name in valid)
        if self._mode not in valid:
            self._mode = "text"
        current = getattr(self, self._mode + "_btn", None)
        if current is not None and current.isVisible():
            current.setChecked(True)
        else:
            self.text_btn.setChecked(True)

    def set_multi_selection(self, entries, total_size=0):
        """Show a compact summary instead of previewing one of many rows."""
        self.clear()
        self._multi_entries = list(entries or [])
        count = len(self._multi_entries)
        self.multi_label.setText(
            "%d files selected\u00b7 %s total"
            % (count, _human_size(total_size)))
        self.multi_btn.setText("Extract %d files" % count)
        self.name_label.setText("%d files selected" % count)
        self.type_chip.setText("Selection")
        self.save_btn.setEnabled(False)
        self.more_btn.setEnabled(False)
        self.preview_stack.setCurrentIndex(4)
        self.status.emit("%d files selected" % count)

    def clear(self):
        self.entry = None
        self._multi_entries = []
        self._archive_path = None
        self._text = self._hex = None
        self._preview_message = ""
        self._kind = None
        self.model.clear()
        self.image.clear()
        self.text.clear()
        self.save_btn.setEnabled(True)
        self.more_btn.setEnabled(True)
        self.name_label.setText("No file selected")
        self.name_label.setToolTip("")
        self.type_chip.setText("")
        self.caption_label.setText("")
        self._update_mode_buttons(None)
        self._show_text_page()

    def set_entry(self, entry, archive_path=None):
        if entry is None or filetypes.is_failed(entry) or \
                entry.get("data") is None:
            self.clear()
            return
        self.entry = entry
        self._archive_path = archive_path
        name = entry.get("name")
        data = entry["data"] or b""
        kind = filetypes.detect_cached(entry)
        self._kind = kind
        self._text = self._hex = None
        self._preview_message = ""
        self.name_label.setText(filetypes.display_name_cached(entry))
        self.name_label.setToolTip(name or filetypes.entry_name(entry))
        self.type_chip.setText("%s %s" % (kind.label, kind.ext))
        self.caption_label.setText("")
        self._update_mode_buttons(kind)

        if kind.key == "model" and data[:4] == b"MDLX":
            self.loading_label.setText("Loading %s\u2026"
                                       % (name or "model"))
            self.preview_stack.setCurrentIndex(3)
            self.model.show(name, data, archive_path, entry)
            return
        self.model.clear()
        if kind.key == "texture":
            if self._show_image(name, data):
                return
            self._show_text_page()
            if self._preview_message:
                self.text.set_text(self._preview_message)
            else:
                self._render_mode()
            return
        self._show_text_page()
        self._render_mode()

    def set_mode(self, mode):
        if mode == "model" and self.model._model_mesh.get("included_geosets"):
            self._mode = "model"
            self.model_btn.setChecked(True)
            self.preview_stack.setCurrentIndex(2)
            return
        if mode == "image" and not self.image.pixmap().isNull():
            self._mode = "image"
            self.image_btn.setChecked(True)
            self.preview_stack.setCurrentIndex(1)
            return
        self._mode = "hex" if mode == "hex" else "text"
        (self.hex_btn if self._mode == "hex" else self.text_btn)\
            .setChecked(True)
        self._show_text_page()
        self._render_mode()

    @property
    def mode(self):
        return self._mode

    def _show_text_page(self):
        self.preview_stack.setCurrentIndex(0)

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
        jass = self._mode == "text" and is_jass(
            (self.entry or {}).get("name") or "")
        self.text.set_text(text, jass=jass)
        self.text.refresh_find()

    def _show_image(self, name, data):
        import hashlib
        key = hashlib.sha256(data).hexdigest()
        cached = self._image_cache.get(key)
        if cached is None:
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
                    image = QImage.fromData(data)
                    if image.isNull():
                        raise ValueError("unsupported image encoding")
                    note = "%dx%d image" % (image.width(), image.height())
            except Exception as exc:                      # noqa: BLE001
                self._preview_message = "Could not render %s:\n%s" % (
                    name or "texture", exc)
                self.status.emit("Could not render texture: %s" % exc)
                return False
            pixmap = QPixmap.fromImage(image.convertToFormat(
                QImage.Format_ARGB32))
            cached = (pixmap, note)
            self._image_cache[key] = cached
            if len(self._image_cache) > 8:
                self._image_cache.pop(next(iter(self._image_cache)))
        pixmap, note = cached
        self.image.show_pixmap(pixmap, note)
        self.preview_stack.setCurrentIndex(1)
        self._mode = "image"
        self.image_btn.setChecked(True)
        self.caption_label.setText(note)
        self.status.emit("%s \u2014 %s"
                         % (filetypes.display_name_cached(self.entry or
                                                          {"name": name}),
                            note))
        return True

    # ------------------------------------------------------- model events
    def _on_loading_changed(self, on):
        if on:
            self.preview_stack.setCurrentIndex(3)

    def _on_model_ready(self):
        self._mode = "model"
        self.model_btn.setChecked(True)
        self.preview_stack.setCurrentIndex(2)

    def _on_model_failed(self, message):
        self._preview_message = message
        self._show_text_page()
        self.text.set_text(message)

    def _export_model(self):
        self.model_export_requested.emit(self.model.export_entry())

    # ------------------------------------------------------------ actions
    def set_find_visible(self, on):
        self.find_btn.setChecked(bool(on))
        self.text.set_find_visible(on)

    def copy(self):
        from PySide6.QtGui import QGuiApplication
        text = self.text.text
        if text:
            QGuiApplication.clipboard().setText(text)
            self.status.emit("Copied %d characters" % len(text))

    def apply_theme(self):
        for widget in (self.name_label, self.type_chip, self.caption_label,
                       self.save_btn, self.find_btn, self.copy_btn,
                       self.export_model_btn, self.more_btn,
                       self.multi_label, self.multi_btn):
            theme.repolish(widget)
        for button in (self.image_btn, self.model_btn,
                       self.text_btn, self.hex_btn):
            theme.repolish(button)
        self.text.apply_theme()
        self.image.apply_theme()
        self.model.apply_theme()
        if self.entry is not None:
            self.text.apply_highlighter(
                self._mode == "text" and is_jass(
                    (self.entry or {}).get("name") or ""))

    # -------------------------------------------- compatibility surface
    @property
    def preview(self):
        return self.text.edit

    @property
    def image_label(self):
        return self.image.label

    @property
    def image_scroll(self):
        return self.image.scroll

    @property
    def model_view(self):
        return self.model.view

    @property
    def type_label(self):
        return self.type_chip

    @property
    def find_edit(self):
        return self.text.find_edit

    @property
    def find_count(self):
        return self.text.find_count

    @property
    def _find_row_widget(self):
        return self.text.find_row

    @property
    def _highlighter(self):
        return self.text._highlighter

    @_highlighter.setter
    def _highlighter(self, value):
        self.text._highlighter = value

    @property
    def hide_fx_btn(self):
        return self.model.hide_fx_btn

    @property
    def wire_btn(self):
        return self.model.wire_btn

    @property
    def reset_btn(self):
        return self.model.reset_btn

    @property
    def prev_model_btn(self):
        return self.model.prev_model_btn

    @property
    def next_model_btn(self):
        return self.model.next_model_btn

    @property
    def pack_label(self):
        return self.model.pack_label

    @property
    def bone_btn(self):
        return self.model.bone_btn

    @property
    def seq_combo(self):
        return self.model.seq_combo

    @property
    def play_btn(self):
        return self.model.play_btn

    @property
    def anim_slider(self):
        return self.model.anim_slider

    @property
    def frame_label(self):
        return self.model.frame_label

    @property
    def anim_bar(self):
        return self.model.anim_bar

    @property
    def _animation_controls(self):
        return self.model._animation_controls

    @property
    def _mesh_cache(self):
        return self.model._mesh_cache

    @property
    def _texture_cache(self):
        return self.model._texture_cache

    @property
    def _animation_cache(self):
        return self.model._animation_cache

    @property
    def _model_source_mesh(self):
        return self.model._model_source_mesh

    @property
    def _model_mesh(self):
        return self.model._model_mesh

    @property
    def _model_textures(self):
        return self.model._model_textures

    @property
    def _model_name(self):
        return self.model._model_name

    @property
    def _model_data(self):
        return self.model._model_data

    @property
    def _model_blob(self):
        return self.model._model_blob

    @property
    def _animation_plan(self):
        return self.model._animation_plan

    @property
    def _load_token(self):
        return self.model._load_token

    def _apply_texture_filter(self):
        self.model._apply_texture_filter()

    def _step_model(self, delta):
        self.model.step(delta)

    def _export_entry(self):
        return self.model.export_entry()
