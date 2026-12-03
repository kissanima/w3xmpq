# -*- coding: utf-8 -*-
"""MDX model panel: viewport, floating controls and animation strip.

All MDX state lives here.  The shell preview routes one entry to the panel
and stays ignorant of meshes, textures, packs and sampled sequences.  Heavy
mesh/texture/animation sampling runs through the shared TaskManager with
stale-token guards, so selecting another file cannot apply an old result.
"""

import hashlib
from collections import OrderedDict

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSlider, QVBoxLayout, QWidget)

from ..core import filetypes
from ..core.mdx_animation import (MdxAnimationError, list_sequences,
                                  sample_animation)
from . import theme
from .model_preview_data import (Mdx2FbxError, build_animation_mesh,
                                 build_preview_mesh, empty_preview_mesh,
                                 filter_unresolved_textures,
                                 load_preview_texture, preview_archive_paths)
from .model_view import ModelView
from .workers import FnWorker

ANIMATION_STEP = 100
ANIMATION_MAX_FRAMES = 48
ANIMATION_MAX_NODES = 96
ANIMATION_MAX_VERTICES = 20000
ANIMATION_MAX_INDICES = 60000
ANIMATION_MAX_GEOSETS = 64
PREVIEW_CACHE_MAX = 8


def _decode_textures(mesh, archive_path, cache):
    """Decode BLP references from one mesh (called on a worker thread)."""
    archives = preview_archive_paths(archive_path)
    wanted = []
    for item in mesh.get("geoset_ranges", ()):
        path = str(item.get("texture") or "").strip()
        if path and path not in wanted:
            wanted.append(path)
    textures, new_cache = {}, {}
    for path in wanted:
        key = (tuple(archives), path)
        value = cache.get(key)
        if value is None:
            value = load_preview_texture(path, archives)
            new_cache[key] = value
        if value:
            textures[path] = value
    return textures, new_cache


def _build_model_job(payload):
    """Worker entry: build one bounded mesh, member blob and textures."""
    data = payload["data"]
    index = int(payload.get("index") or 0)
    mesh = build_preview_mesh(data, model_index=index)
    pack_count = int(mesh.get("pack_count", 1))
    if pack_count > 1:
        start = int(mesh.get("pack_offset", 0))
        size = int(mesh.get("pack_bytes", 0))
        blob = data[start:start + size]
    else:
        blob = data
    textures, new_cache = _decode_textures(
        mesh, payload.get("archive_path"),
        payload.get("texture_cache") or {})
    return dict(mesh=mesh, blob=blob, textures=textures,
                new_cache=new_cache,
                key=(hashlib.sha256(data).hexdigest(), index))


def _animation_job(payload):
    """Worker entry: sample one bounded animation sequence."""
    return dict(token=payload["token"],
                plan=sample_animation(
                    payload["blob"], sequence=payload["sequence"],
                    step=ANIMATION_STEP, max_frames=ANIMATION_MAX_FRAMES,
                    max_nodes=ANIMATION_MAX_NODES,
                    max_vertices=ANIMATION_MAX_VERTICES,
                    max_indices=ANIMATION_MAX_INDICES,
                    max_geosets=ANIMATION_MAX_GEOSETS))


class ModelPanel(QWidget):
    """Owns the 3D preview, pack stepper, Hide FX and animation controls."""

    status = Signal(str)
    export_requested = Signal(object)
    loading_changed = Signal(bool)
    ready = Signal()
    failed = Signal(str)
    caption_changed = Signal(str)

    def __init__(self, tasks=None, owner=None, parent=None):
        super().__init__(parent)
        self.tasks = tasks
        self.owner = owner
        self.entry = None
        self.archive_path = None
        self._jobs = []
        self._load_token = 0
        self._animation_token = 0
        self._mesh_cache = OrderedDict()
        self._texture_cache = OrderedDict()
        self._animation_cache = OrderedDict()
        self._model_mesh = empty_preview_mesh()
        self._model_source_mesh = empty_preview_mesh()
        self._model_textures = {}
        self._model_name = ""
        self._model_data = b""
        self._model_blob = b""
        self._animation_blob = b""
        self._animation_plan = None
        self._animation_index = 0
        self._caption = ""
        self._preview_message = ""
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(100)
        self._anim_timer.timeout.connect(self._advance_animation)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(theme.SP_1)

        self.view = ModelView()
        layout.addWidget(self.view, 1)

        # Animation strip stays below the viewport; per-model controls float
        # over the viewport so the file header remains a single compact row.
        self.anim_bar = QFrame()
        theme.set_role(self.anim_bar, "strip")
        abar = QHBoxLayout(self.anim_bar)
        abar.setContentsMargins(theme.SP_2, theme.SP_1,
                                theme.SP_2, theme.SP_1)
        abar.setSpacing(theme.SP_1)
        self.anim_title = QLabel("Animation")
        theme.set_role(self.anim_title, "dim")
        abar.addWidget(self.anim_title)
        self.seq_combo = QComboBox()
        self.seq_combo.setMinimumWidth(120)
        self.seq_combo.setMaximumWidth(220)
        self.seq_combo.setToolTip("Animation sequence to preview")
        theme.set_role(self.seq_combo, "combo")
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
        theme.set_role(self.anim_slider, "slider")
        self.anim_slider.valueChanged.connect(self._set_animation_frame)
        abar.addWidget(self.anim_slider, 1)
        self.frame_label = QLabel("0/0")
        theme.set_role(self.frame_label, "dim")
        self.frame_label.setMinimumWidth(48)
        abar.addWidget(self.frame_label)
        self._animation_controls = (self.anim_bar, self.seq_combo,
                                    self.play_btn, self.anim_slider,
                                    self.frame_label)
        self.anim_bar.setVisible(False)
        layout.addWidget(self.anim_bar)

        self.toolbar = QFrame(self)
        theme.set_role(self.toolbar, "strip")
        tbox = QHBoxLayout(self.toolbar)
        tbox.setContentsMargins(theme.SP_1, theme.SP_1 // 2,
                                theme.SP_1, theme.SP_1 // 2)
        tbox.setSpacing(theme.SP_1)
        self.prev_model_btn = QPushButton("\u25c0")
        self.prev_model_btn.setToolTip("Previous model in this pack")
        self.next_model_btn = QPushButton("\u25b6")
        self.next_model_btn.setToolTip("Next model in this pack")
        self.pack_label = QLabel("")
        theme.set_role(self.pack_label, "dim")
        self.hide_fx_btn = QPushButton("Hide FX")
        self.hide_fx_btn.setCheckable(True)
        self.hide_fx_btn.setChecked(True)
        self.hide_fx_btn.setToolTip(
            "Hide unresolved-texture and small effect geosets")
        self.hide_fx_btn.toggled.connect(
            lambda _on: self._apply_texture_filter())
        self.wire_btn = QPushButton("Wire")
        self.wire_btn.setCheckable(True)
        self.wire_btn.toggled.connect(
            lambda on: self.view.set_mode("wire" if on else "solid"))
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.clicked.connect(self.view.reset_view)
        self.bone_btn = QPushButton("Bones")
        self.bone_btn.setCheckable(True)
        self.bone_btn.toggled.connect(self.view.set_bones_visible)
        for button in (self.prev_model_btn, self.next_model_btn,
                       self.hide_fx_btn, self.wire_btn,
                       self.reset_btn, self.bone_btn):
            theme.set_role(button, "ghost")
            tbox.addWidget(button)
        tbox.addWidget(self.pack_label)
        self.prev_model_btn.clicked.connect(lambda: self.step(-1))
        self.next_model_btn.clicked.connect(lambda: self.step(1))
        self.toolbar.raise_()
        self._show_toolbar(False)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        size = self.toolbar.sizeHint()
        self.toolbar.move(max(theme.SP_1, self.width() - size.width()
                              - theme.SP_1), theme.SP_1)

    # -------------------------------------------------------------- jobs
    def _submit(self, fn, payload, label, on_done):
        if self.tasks is None:
            result = fn(payload)
            QTimer.singleShot(0, lambda: on_done(result))
            return
        worker = FnWorker(fn, payload)
        job = self.tasks.submit(label, worker, owner=self.owner,
                                on_done=on_done)
        self._jobs.append(job)

    def _cancel_pending(self):
        for job in self._jobs:
            if job.active and self.tasks is not None:
                self.tasks.cancel(job)
        self._jobs = []

    # -------------------------------------------------------------- entry
    def show(self, name, data, archive_path=None, entry=None, index=0):
        self._cancel_pending()
        self._load_token += 1
        token = self._load_token
        self._model_name = name
        self._model_data = data
        self.archive_path = archive_path
        self.entry = entry
        self._show_toolbar(False)
        self._show_animation_controls(False)
        self.loading_changed.emit(True)
        payload = dict(token=token, data=data, index=index,
                       archive_path=archive_path,
                       texture_cache=dict(self._texture_cache))
        self._submit(_build_model_job, payload, "Preview model",
                     lambda result: self._finish_model(token, result))

    def _finish_model(self, token, result):
        if token != self._load_token:
            return
        try:
            self._show_model(result)
        except (Mdx2FbxError, ValueError, OSError) as exc:
            self._preview_message = "Could not render %s:\n%s" % (
                self._model_name or "model", exc)
            self._model_mesh = empty_preview_mesh()
            self._model_source_mesh = empty_preview_mesh()
            self._model_textures = {}
            self._model_blob = b""
            self.view.clear()
            self._show_toolbar(False)
            self.loading_changed.emit(False)
            self.status.emit("Could not render model: %s" % exc)
            self.failed.emit(self._preview_message)
            return
        self.loading_changed.emit(False)
        self.ready.emit()

    def _show_model(self, result):
        mesh = result["mesh"]
        key = result["key"]
        self._mesh_cache[key] = mesh
        self._mesh_cache.move_to_end(key)
        if len(self._mesh_cache) > PREVIEW_CACHE_MAX:
            self._mesh_cache.popitem(last=False)
        for cache_key, value in (result.get("new_cache") or {}).items():
            self._texture_cache[cache_key] = value
            self._texture_cache.move_to_end(cache_key)
        if len(self._texture_cache) > PREVIEW_CACHE_MAX * 4:
            self._texture_cache.popitem(last=False)

        self._model_source_mesh = mesh
        self._model_blob = result["blob"]
        self._model_textures = result["textures"]
        visible = filter_unresolved_textures(
            mesh, self._model_textures, hide=self.hide_fx_btn.isChecked())
        self._model_mesh = visible
        self.view.set_mesh(visible, self._model_textures)
        self.view.set_mode("wire" if self.wire_btn.isChecked()
                           else "solid")
        self._load_animation(self._model_blob, visible,
                             self._model_textures)
        self._show_toolbar(True)
        pack_count = int(mesh.get("pack_count", 1))
        pack_index = int(mesh.get("pack_index", 0))
        for widget in (self.prev_model_btn, self.next_model_btn,
                       self.pack_label):
            widget.setVisible(pack_count > 1)
        if pack_count > 1:
            self.pack_label.setText("%d/%d" % (pack_index + 1, pack_count))

        entry = self.entry or {"name": self._model_name,
                               "data": self._model_data}
        kind = filetypes.detect_cached(entry)
        detail = "%s %s \u00b7 %d geoset(s), %d tris" % (
            kind.label, kind.ext, mesh["included_geosets"],
            mesh["triangle_count"])
        if pack_count > 1:
            detail += " \u00b7 member %d/%d" % (pack_index + 1, pack_count)
        textures_total = len({
            str(item.get("texture") or "").strip()
            for item in mesh.get("geoset_ranges", ())
            if str(item.get("texture") or "").strip()})
        if textures_total:
            detail += " \u00b7 TEX %d/%d" % (
                len(self._model_textures), textures_total)
        if self._animation_plan:
            detail += " \u00b7 ANIM %d/%d" % (
                self._animation_plan["sequence"]["index"] + 1,
                self._animation_plan["frame_count"])
        hidden = visible.get("hidden_geosets", ())
        if hidden:
            detail += " \u00b7 HIDDEN %d" % len(hidden)
        self._set_caption(detail)
        note = ("sampled animation with node/bone overlay"
                if self._animation_plan else "rest pose; no animation")
        if hidden:
            note += "; %d effect/unresolved-texture geoset(s) hidden" \
                % len(hidden)
        if mesh["truncated"]:
            note += "; export truncated by limits"
        if pack_count > 1:
            note += "; exporting this pack member only"
        self.status.emit("%s \u2014 %s"
                         % (filetypes.display_name_cached(entry), note))

    def clear(self):
        self._cancel_pending()
        self._load_token += 1
        self._animation_token += 1
        self.entry = None
        self.archive_path = None
        self._model_mesh = empty_preview_mesh()
        self._model_source_mesh = empty_preview_mesh()
        self._model_textures = {}
        self._model_name = ""
        self._model_data = b""
        self._model_blob = b""
        self._animation_blob = b""
        self._animation_plan = None
        self._animation_index = 0
        self._caption = ""
        self._anim_timer.stop()
        self.seq_combo.blockSignals(True)
        self.seq_combo.clear()
        self.seq_combo.blockSignals(False)
        self.anim_slider.setRange(0, 0)
        self.frame_label.setText("0/0")
        self.play_btn.setChecked(False)
        self.bone_btn.setChecked(False)
        self.view.clear()
        self.view.set_bones_visible(False)
        self._show_toolbar(False)
        self._show_animation_controls(False)
        self.loading_changed.emit(False)

    def step(self, delta):
        if not self._model_data:
            return
        count = int(self._model_mesh.get("pack_count", 1))
        index = int(self._model_mesh.get("pack_index", 0)) + delta
        if count <= 1 or not 0 <= index < count:
            return
        self.show(self._model_name, self._model_data, self.archive_path,
                  self.entry, index)

    def export_entry(self):
        if not self._model_blob or not self.entry:
            return self.entry
        export = dict(self.entry)
        export["data"] = self._model_blob
        export["model_name"] = self._model_mesh.get("model_name") or ""
        export["pack_index"] = int(self._model_mesh.get("pack_index", 0))
        export["pack_count"] = int(self._model_mesh.get("pack_count", 1))
        return export

    # ---------------------------------------------------------- controls
    def _show_toolbar(self, visible):
        for widget in (self.toolbar,):
            widget.setVisible(bool(visible))

    def _show_animation_controls(self, visible):
        show = bool(visible) and self._animation_plan is not None
        for widget in self._animation_controls:
            widget.setVisible(show)
        if not show:
            self._anim_timer.stop()
            self.play_btn.setChecked(False)
            self.view.set_bones_visible(False)

    def _set_caption(self, caption):
        self._caption = caption
        self.caption_changed.emit(caption)

    def _apply_texture_filter(self):
        source = self._model_source_mesh
        if not source or not source.get("included_geosets"):
            return
        visible = filter_unresolved_textures(
            source, self._model_textures, hide=self.hide_fx_btn.isChecked())
        self._model_mesh = visible
        self.view.update_pose(visible)
        if self._animation_plan:
            self._apply_animation_frame()
        hidden = visible.get("hidden_geosets", ())
        source_hidden = [
            item for item in source.get("geoset_ranges", ())
            if ((str(item.get("texture") or "").strip()
                 and str(item.get("texture")) not in self._model_textures)
                or item.get("effect_like"))]
        caption = self._caption
        if caption:
            import re
            caption = re.sub(r" \u00b7 HIDDEN \d+", "", caption)
            if hidden:
                caption += " \u00b7 HIDDEN %d" % len(hidden)
            self._set_caption(caption)
        label = filetypes.display_name_cached(self.entry or {}) or "Model"
        if source_hidden:
            action = "hiding" if self.hide_fx_btn.isChecked() else "showing"
            self.status.emit("%s \u2014 %s %d effect/unresolved geoset(s)"
                             % (label, action, len(source_hidden)))
        else:
            self.status.emit("%s \u2014 no effect/unresolved geosets" % label)

    # ------------------------------------------------------- animations
    def _animation_key(self, blob, sequence):
        return (hashlib.sha256(blob).hexdigest(), int(sequence),
                ANIMATION_STEP, ANIMATION_MAX_FRAMES,
                ANIMATION_MAX_NODES, ANIMATION_MAX_VERTICES,
                ANIMATION_MAX_INDICES, ANIMATION_MAX_GEOSETS)

    def _load_animation(self, blob, mesh, textures):
        self._animation_token += 1
        self._animation_blob = blob
        self._animation_plan = None
        self._animation_index = 0
        self._anim_timer.stop()
        self.play_btn.setChecked(False)
        self.bone_btn.setChecked(False)
        self.view.set_bones_visible(False)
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
            self.view.set_mesh(mesh, textures)
            return
        self._show_animation_controls(True)
        self._select_sequence(0)

    def _select_sequence(self, index):
        if index < 0 or not self._animation_blob:
            return
        self._animation_token += 1
        token = self._animation_token
        key = self._animation_key(self._animation_blob, index)
        plan = self._animation_cache.get(key)
        if plan is not None:
            self._apply_plan(token, plan)
            return
        payload = dict(token=token, blob=self._animation_blob,
                       sequence=index)
        self._submit(_animation_job, payload, "Sample animation",
                     lambda result: self._apply_sample(token, result))

    def _apply_sample(self, token, result):
        if token != self._animation_token:
            return
        try:
            plan = result["plan"]
        except (MdxAnimationError, Mdx2FbxError, ValueError, OSError) as exc:
            self.status.emit("Could not sample animation: %s" % exc)
            self._show_animation_controls(False)
            self.view.set_mesh(self._model_mesh, self._model_textures)
            return
        key = self._animation_key(self._animation_blob,
                                  plan["sequence"]["index"])
        self._animation_cache[key] = plan
        if len(self._animation_cache) > PREVIEW_CACHE_MAX:
            self._animation_cache.popitem(last=False)
        self._apply_plan(token, plan)

    def _apply_plan(self, token, plan):
        if token != self._animation_token:
            return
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
        self.view.update_pose(posed)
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

    def apply_theme(self):
        self.view.set_background(QColor(theme.tokens()["surface"]))
        for widget in (self.anim_title, self.pack_label, self.frame_label,
                       self.hide_fx_btn, self.wire_btn, self.reset_btn,
                       self.bone_btn, self.play_btn, self.prev_model_btn,
                       self.next_model_btn, self.anim_bar, self.toolbar):
            theme.repolish(widget)
        theme.repolish(self.seq_combo)
        theme.repolish(self.anim_slider)
