#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A small static 3D viewport for w3xmpq's model preview.

The widget consumes the Qt-free buffers from ``model_preview_data``. It is a
preview only: no animation, skinning, texture pixels or gameplay state. Mouse
left-drag orbits, wheel zooms, and right-drag pans.
"""

import array
import math

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMatrix4x4, QVector3D
from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLShader,
                              QOpenGLShaderProgram)
from PySide6.QtOpenGLWidgets import QOpenGLWidget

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
uniform mat4 uMvp;
varying vec3 vNormal;
varying vec4 vColor;
void main()
{
    vNormal = normalize(aNormal);
    vColor = aColor;
    gl_Position = uMvp * vec4(aPosition, 1.0);
}
"""

FRAGMENT_SHADER = """
#ifdef GL_ES
precision mediump float;
#endif
varying vec3 vNormal;
varying vec4 vColor;
void main()
{
    vec3 light = normalize(vec3(0.35, -0.55, 0.75));
    float diffuse = max(dot(normalize(vNormal), light), 0.0);
    vec3 lit = vColor.rgb * (0.42 + 0.58 * diffuse);
    gl_FragColor = vec4(lit, vColor.a);
}
"""


class ModelView(QOpenGLWidget):
    """Render one bounded, static preview mesh."""

    status = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mesh = empty_preview_mesh()
        self.mode = "solid"
        self._program = None
        self._gl = None
        self._position = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._normal = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._colour = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_position = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_normal = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._wire_colour = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
        self._locations = {}
        self._index_count = 0
        self._wire_count = 0
        self._last = None
        self._yaw = math.radians(35.0)
        self._pitch = math.radians(20.0)
        self._distance = 5.0
        self._target = QVector3D(0.0, 0.0, 0.0)
        self.setMinimumSize(220, 180)
        self.setFocusPolicy(Qt.StrongFocus)

    def sizeHint(self):
        return QSize(360, 260)

    # ------------------------------------------------------------- mesh
    def set_mesh(self, mesh):
        """Replace the displayed mesh and reset the camera around it."""
        self.mesh = mesh or empty_preview_mesh()
        self._reset_camera()
        if self._gl is not None:
            # This slot runs on the selection signal, not inside paintGL, so
            # Qt has not made our context current. Buffer create/allocate with
            # no current context is undefined behaviour and can segfault on a
            # real driver; bind it explicitly for the upload.
            self.makeCurrent()
            try:
                self._upload()
            finally:
                self.doneCurrent()
        self.update()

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
        self._gl.glClearColor(0.07, 0.07, 0.08, 1.0)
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
            "mvp": program.uniformLocation("uMvp"),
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

    def _upload(self):
        if self._program is None:
            return
        positions = self.mesh.get("positions", [])
        normals = self.mesh.get("normals", [])
        colours = self.mesh.get("colors", [])
        indices = self.mesh.get("indices", [])
        wire_indices = self.mesh.get("wire_indices", [])

        solid_positions = self._expand(positions, indices, 3)
        solid_normals = self._expand(normals, indices, 3)
        solid_colours = self._expand(colours, indices, 4)
        wire_positions = self._expand(positions, wire_indices, 3)
        wire_normals = self._expand(normals, wire_indices, 3)
        wire_colours = self._expand(colours, wire_indices, 4)

        self._upload_buffer(self._position, solid_positions, "f")
        self._upload_buffer(self._normal, solid_normals, "f")
        self._upload_buffer(self._colour, solid_colours, "f")
        self._upload_buffer(self._wire_position, wire_positions, "f")
        self._upload_buffer(self._wire_normal, wire_normals, "f")
        self._upload_buffer(self._wire_colour, wire_colours, "f")
        self._index_count = len(solid_positions) // 3
        self._wire_count = len(wire_positions) // 3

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
        if self.mode == "wire" and self._wire_count:
            position, normal, colour = (self._wire_position,
                                        self._wire_normal,
                                        self._wire_colour)
            primitive, count = GL_LINES, self._wire_count
        else:
            position, normal, colour = (self._position, self._normal,
                                        self._colour)
            primitive, count = GL_TRIANGLES, self._index_count
        if count:
            self._bind_attribute("position", position, 3)
            self._bind_attribute("normal", normal, 3)
            self._bind_attribute("colour", colour, 4)
            self._gl.glDrawArrays(primitive, 0, count)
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
