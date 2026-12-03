#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A small 3D viewport for w3xmpq's model preview.

The widget consumes the Qt-free buffers from ``model_preview_data``. It can
swap in pre-sampled posed frames and draw a node/bone overlay, but it is still
a preview only: no gameplay state and no screenshot parity claim. BLP pixels
are sampled when a decoded texture is supplied; otherwise a hashed colour is
used. Mouse left-drag orbits, wheel zooms, and right-drag pans.
"""

import array
import math

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMatrix4x4, QVector3D
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLShader,
                              QOpenGLShaderProgram, QOpenGLTexture)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from . import theme
from .model_preview_data import empty_preview_mesh

# PySide6's QOpenGLFunctions wrapper exposes the gl* methods but not the GL_
# enum constants. Keep the standard OpenGL values here so initializeGL() and
# paintGL() do not abort on a missing Python attribute.
GL_DEPTH_TEST = 0x0B71
GL_CULL_FACE = 0x0B44
GL_COLOR_BUFFER_BIT = 0x00004000
GL_DEPTH_BUFFER_BIT = 0x00000100
GL_TRIANGLES = 0x0004
GL_LINES = 0x0001
GL_FLOAT = 0x1406

VERTEX_SHADER = """
attribute vec3 aPosition;
attribute vec3 aNormal;
attribute vec4 aColor;
attribute vec2 aUV;
uniform mat4 uMvp;
varying vec3 vNormal;
varying vec4 vColor;
varying vec2 vUV;
void main()
{
    vNormal = normalize(aNormal);
    vColor = aColor;
    vUV = aUV;
    gl_Position = uMvp * vec4(aPosition, 1.0);
}
"""

FRAGMENT_SHADER = """
#ifdef GL_ES
precision mediump float;
#endif
varying vec3 vNormal;
varying vec4 vColor;
varying vec2 vUV;
uniform sampler2D uTexture;
uniform int uTextured;
void main()
{
    vec3 light = normalize(vec3(0.35, -0.55, 0.75));
    float diffuse = max(dot(normalize(vNormal), light), 0.0);
    float shade = 0.42 + 0.58 * diffuse;
    if (uTextured == 1) {
        vec4 texel = texture2D(uTexture, vUV);
        if (texel.a < 0.05) discard;
        gl_FragColor = vec4(texel.rgb * shade, texel.a * vColor.a);
    } else {
        gl_FragColor = vec4(vColor.rgb * shade, vColor.a);
    }
}
"""


class ModelView(QOpenGLWidget):
    """Render one bounded preview mesh, optionally at a sampled pose."""

    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mesh = empty_preview_mesh()
        self._background = QColor(theme.tokens()["surface"])
        self.mode = "solid"
        self._program = None
        self._gl = None
        self._position = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._normal = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._colour = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._uv = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_position = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_normal = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_colour = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_uv = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._bone_position = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._bone_normal = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._bone_colour = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._bone_uv = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._show_bones = False
        self._segments = []
        self._textures = {}
        self._texture_bytes = {}
        self._pending_textures = {}
        self._locations = {}
        self._index_count = 0
        self._wire_count = 0
        self._bone_count = 0
        self._last = None
        self._yaw = math.radians(35.0)
        self._pitch = math.radians(20.0)
        self._distance = 5.0
        self._target = QVector3D(0.0, 0.0, 0.0)
        self.setMinimumSize(220, 180)
        self.setFocusPolicy(Qt.StrongFocus)

    def sizeHint(self):
        return QSize(360, 260)

    def set_background(self, color):
        """Use a themed clear colour and repaint so paintGL re-applies it."""
        self._background = QColor(color)
        self.update()

    def _apply_background(self):
        if self._gl is None:
            return
        red, green, blue, alpha = self._background.getRgbF()
        self._gl.glClearColor(red, green, blue, alpha)

    # ------------------------------------------------------------- mesh
    def set_mesh(self, mesh, textures=None, reset_camera=True):
        """Replace the displayed mesh and its optional decoded BLP textures."""
        self.mesh = mesh or empty_preview_mesh()
        self._pending_textures = textures or {}
        if reset_camera:
            self._reset_camera()
        self._with_current_context(lambda: self._upload(True))
        self.update()

    def update_pose(self, mesh):
        """Swap in another sampled frame without reloading textures/camera."""
        self.mesh = mesh or empty_preview_mesh()
        self._with_current_context(lambda: self._upload(False))
        self.update()

    def set_bones_visible(self, visible):
        """Draw the node/bone overlay on top of the posed mesh."""
        self._show_bones = bool(visible)
        self.update()

    def _with_current_context(self, action):
        if self._gl is None:
            return
        # Selection and timer callbacks run outside paintGL; QOpenGLBuffer
        # create/allocate with no current context can segfault on a real
        # driver, so bind this widget's context explicitly for the upload.
        self.makeCurrent()
        try:
            action()
        finally:
            self.doneCurrent()

    def clear(self):
        self.set_mesh(empty_preview_mesh())

    def set_mode(self, mode):
        """Switch between ``solid`` and ``wire`` drawing."""
        self.mode = "wire" if mode == "wire" else "solid"
        self.update()

    def reset_view(self):
        self._reset_camera()
        self.update()

    def _reset_camera(self):
        center = self.mesh.get("center") or [0.0, 0.0, 0.0]
        self._target = QVector3D(float(center[0]), float(center[1]),
                                 float(center[2]))
        radius = float(self.mesh.get("radius") or 1.0)
        self._distance = max(radius * 2.6, 0.1)
        self._yaw = math.radians(35.0)
        self._pitch = math.radians(20.0)

    # --------------------------------------------------------------- GL
    def initializeGL(self):
        self._gl = self.context().functions()
        self._apply_background()
        self._gl.glEnable(GL_DEPTH_TEST)
        self._gl.glDisable(GL_CULL_FACE)

        program = QOpenGLShaderProgram(self)
        if not program.addShaderFromSourceCode(QOpenGLShader.Vertex,
                                               VERTEX_SHADER):
            self.status.emit("3D preview: vertex shader failed to compile")
            return
        if not program.addShaderFromSourceCode(QOpenGLShader.Fragment,
                                               FRAGMENT_SHADER):
            self.status.emit("3D preview: fragment shader failed to compile")
            return
        if not program.link():
            self.status.emit("3D preview: shader link failed")
            return
        self._program = program
        self._locations = {
            "position": program.attributeLocation("aPosition"),
            "normal": program.attributeLocation("aNormal"),
            "colour": program.attributeLocation("aColor"),
            "uv": program.attributeLocation("aUV"),
            "mvp": program.uniformLocation("uMvp"),
            "texture": program.uniformLocation("uTexture"),
            "textured": program.uniformLocation("uTextured"),
        }
        self._upload()

    def _upload_buffer(self, buffer_obj, values, typecode):
        if buffer_obj.isCreated():
            buffer_obj.destroy()
        buffer_obj.create()
        if not values:
            return
        data = array.array(typecode, values)
        buffer_obj.bind()
        buffer_obj.allocate(data.tobytes(), len(data) * data.itemsize)
        buffer_obj.release()

    @staticmethod
    def _expand(values, indices, stride):
        """Expand indexed attributes into draw-array vertices.

        PySide6's QOpenGLFunctions wrapper does not accept a portable pointer
        argument for glDrawElements, so the bounded preview expands its index
        list into vertex arrays and uses glDrawArrays instead.
        """
        out = []
        vertex_count = len(values) // stride
        for value in indices:
            index = int(value)
            if 0 <= index < vertex_count:
                start = index * stride
                out.extend(values[start:start + stride])
        return out

    def _upload_textures(self):
        for texture in self._textures.values():
            try:
                texture.destroy()
            except Exception:
                pass
        self._textures = {}
        self._texture_bytes = {}
        for name, item in (self._pending_textures or {}).items():
            if not item:
                continue
            width = int(item.get("width") or 0)
            height = int(item.get("height") or 0)
            raw = bytes(item.get("rgba") or b"")
            if width <= 0 or height <= 0 or len(raw) < width * height * 4:
                continue
            image = QImage(raw, width, height, QImage.Format_RGBA8888).copy()
            if image.isNull():
                continue
            # PySide6 does not reliably auto-allocate storage from setData(QImage).
            # Declare RGBA8 explicitly before uploading the bytes.
            texture = QOpenGLTexture(QOpenGLTexture.Target2D)
            texture.setFormat(QOpenGLTexture.TextureFormat.RGBA8_UNorm)
            texture.setSize(width, height)
            texture.allocateStorage()
            texture.setMinificationFilter(QOpenGLTexture.Linear)
            texture.setMagnificationFilter(QOpenGLTexture.Linear)
            texture.setWrapMode(QOpenGLTexture.DirectionS,
                                QOpenGLTexture.Repeat)
            texture.setWrapMode(QOpenGLTexture.DirectionT,
                                QOpenGLTexture.Repeat)
            texture.setData(QOpenGLTexture.PixelFormat.RGBA,
                            QOpenGLTexture.PixelType.UInt8,
                            image.constBits())
            self._textures[name] = texture
            self._texture_bytes[name] = raw

    def _upload(self, include_textures=True):
        if self._program is None:
            return
        positions = self.mesh.get("positions", [])
        normals = self.mesh.get("normals", [])
        colours = self.mesh.get("colors", [])
        uvs = self.mesh.get("uvs", [])
        indices = self.mesh.get("indices", [])
        wire_indices = self.mesh.get("wire_indices", [])

        solid_positions = self._expand(positions, indices, 3)
        solid_normals = self._expand(normals, indices, 3)
        solid_colours = self._expand(colours, indices, 4)
        solid_uvs = self._expand(uvs, indices, 2)
        if len(solid_uvs) != len(indices) * 2:
            solid_uvs = [0.0, 0.0] * len(indices)
        wire_positions = self._expand(positions, wire_indices, 3)
        wire_normals = self._expand(normals, wire_indices, 3)
        wire_colours = self._expand(colours, wire_indices, 4)
        wire_uvs = self._expand(uvs, wire_indices, 2)
        if len(wire_uvs) != len(wire_indices) * 2:
            wire_uvs = [0.0, 0.0] * len(wire_indices)

        self._upload_buffer(self._position, solid_positions, "f")
        self._upload_buffer(self._normal, solid_normals, "f")
        self._upload_buffer(self._colour, solid_colours, "f")
        self._upload_buffer(self._uv, solid_uvs, "f")
        self._upload_buffer(self._wire_position, wire_positions, "f")
        self._upload_buffer(self._wire_normal, wire_normals, "f")
        self._upload_buffer(self._wire_colour, wire_colours, "f")
        self._upload_buffer(self._wire_uv, wire_uvs, "f")
        self._index_count = len(solid_positions) // 3
        self._wire_count = len(wire_positions) // 3

        bone_positions = list(self.mesh.get("bone_positions", ()))
        bone_colours = list(self.mesh.get("bone_colors", ()))
        bone_count = len(bone_positions) // 3
        if len(bone_colours) != bone_count * 8:
            bone_colours = [1.0, 0.82, 0.24, 1.0] * bone_count * 2
        self._upload_buffer(self._bone_position, bone_positions, "f")
        self._upload_buffer(self._bone_normal,
                            [0.0, 0.0, 1.0] * bone_count, "f")
        self._upload_buffer(self._bone_colour, bone_colours, "f")
        self._upload_buffer(self._bone_uv, [0.0, 0.0] * bone_count, "f")
        self._bone_count = bone_count

        segments = []
        offset = 0
        for item in self.mesh.get("geoset_ranges", ()):
            count = int(item.get("index_count") or 0)
            if count <= 0:
                continue
            segments.append({"start": offset, "count": count,
                             "texture": item.get("texture") or ""})
            offset += count
        if not segments and self._index_count:
            segments = [{"start": 0, "count": self._index_count,
                         "texture": ""}]
        self._segments = segments
        if include_textures:
            self._upload_textures()

    def _bind_attribute(self, name, buffer_obj, tuple_size):
        location = self._locations.get(name, -1)
        if location < 0 or not buffer_obj.isCreated():
            return
        buffer_obj.bind()
        self._program.enableAttributeArray(location)
        self._program.setAttributeBuffer(location, GL_FLOAT, 0,
                                         tuple_size, 0)
        buffer_obj.release()

    def resizeGL(self, width, height):
        if self._gl is not None:
            self._gl.glViewport(0, 0, max(1, width), max(1, height))

    def paintGL(self):
        if self._gl is None or self._program is None:
            return
        self._apply_background()
        self._gl.glClear(GL_COLOR_BUFFER_BIT |
                         GL_DEPTH_BUFFER_BIT)

        width = max(1, self.width())
        height = max(1, self.height())
        cp = math.cos(self._pitch)
        camera = self._target + QVector3D(
            self._distance * cp * math.sin(self._yaw),
            self._distance * cp * math.cos(self._yaw),
            self._distance * math.sin(self._pitch))
        view = QMatrix4x4()
        view.lookAt(camera, self._target, QVector3D(0.0, 0.0, 1.0))
        radius = max(float(self.mesh.get("radius") or 1.0), 0.1)
        projection = QMatrix4x4()
        projection.perspective(45.0, width / float(height),
                               max(radius / 1000.0, 0.01),
                               max(radius * 100.0, self._distance * 4.0))

        self._program.bind()
        self._program.setUniformValue("uMvp", projection * view)
        texture_unit = self._locations.get("texture", -1)
        if texture_unit >= 0:
            self._gl.glUniform1i(texture_unit, 0)
        if self.mode == "wire" and self._wire_count:
            textured = self._locations.get("textured", -1)
            if textured >= 0:
                self._gl.glUniform1i(textured, 0)
            self._bind_attribute("position", self._wire_position, 3)
            self._bind_attribute("normal", self._wire_normal, 3)
            self._bind_attribute("colour", self._wire_colour, 4)
            self._bind_attribute("uv", self._wire_uv, 2)
            self._gl.glDrawArrays(GL_LINES, 0, self._wire_count)
        else:
            self._bind_attribute("position", self._position, 3)
            self._bind_attribute("normal", self._normal, 3)
            self._bind_attribute("colour", self._colour, 4)
            self._bind_attribute("uv", self._uv, 2)
            for segment in self._segments:
                texture = self._textures.get(segment["texture"])
                textured = self._locations.get("textured", -1)
                if texture is not None:
                    texture.bind()
                    if textured >= 0:
                        self._gl.glUniform1i(textured, 1)
                else:
                    if textured >= 0:
                        self._gl.glUniform1i(textured, 0)
                self._gl.glDrawArrays(GL_TRIANGLES, segment["start"],
                                      segment["count"])
                if texture is not None:
                    texture.release()
        if self._show_bones and self._bone_count:
            textured = self._locations.get("textured", -1)
            if textured >= 0:
                self._gl.glUniform1i(textured, 0)
            self._gl.glDisable(GL_DEPTH_TEST)
            self._bind_attribute("position", self._bone_position, 3)
            self._bind_attribute("normal", self._bone_normal, 3)
            self._bind_attribute("colour", self._bone_colour, 4)
            self._bind_attribute("uv", self._bone_uv, 2)
            self._gl.glDrawArrays(GL_LINES, 0, self._bone_count)
            self._gl.glEnable(GL_DEPTH_TEST)
        self._program.release()

    # ------------------------------------------------------------ input
    def mousePressEvent(self, event):
        self._last = event.position()
        event.accept()

    def mouseReleaseEvent(self, event):
        self._last = None
        event.accept()

    def mouseMoveEvent(self, event):
        if self._last is None:
            return
        point = event.position()
        dx = point.x() - self._last.x()
        dy = point.y() - self._last.y()
        self._last = point
        if event.buttons() & Qt.LeftButton:
            self._yaw -= math.radians(dx * 0.5)
            self._pitch = max(-math.pi / 2.1,
                              min(math.pi / 2.1,
                                  self._pitch + math.radians(dy * 0.5)))
        elif event.buttons() & Qt.RightButton:
            scale = self._distance * 0.0025
            right = QVector3D(math.cos(self._yaw),
                              -math.sin(self._yaw), 0.0)
            up = QVector3D(-math.sin(self._yaw) * math.sin(self._pitch),
                           -math.cos(self._yaw) * math.sin(self._pitch),
                           math.cos(self._pitch))
            self._target -= right * dx * scale
            self._target += up * dy * scale
        self.update()
        event.accept()

    def wheelEvent(self, event):
        radius = max(float(self.mesh.get("radius") or 1.0), 0.1)
        factor = 1.15 if event.angleDelta().y() < 0 else 0.87
        self._distance = max(radius * 0.4,
                             min(radius * 20.0, self._distance * factor))
        self.update()
        event.accept()
