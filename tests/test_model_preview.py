#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests: Qt-free preview buffers for static MDX models."""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))
sys.path.insert(0, _HERE)

from test_mdx2fbx import build_mdx  # noqa: E402
from w3xmpq.core.mdx2fbx import Mdx2FbxError  # noqa: E402
from w3xmpq.core.names import guess_name  # noqa: E402
from w3xmpq.gui.model_preview_data import (SCHEMA, build_preview_mesh,  # noqa: E402
                                           empty_preview_mesh,
                                           filter_unresolved_textures)


class TestModelPreviewData(unittest.TestCase):
    def setUp(self):
        self.blob = build_mdx()

    def test_builds_flat_buffers(self):
        mesh = build_preview_mesh(self.blob)
        self.assertEqual(mesh['schema'], SCHEMA)
        self.assertEqual(mesh['model_name'], 'Test')
        self.assertEqual(mesh['included_geosets'], 1)
        self.assertEqual(mesh['vertex_count'], 4)
        self.assertEqual(mesh['triangle_count'], 2)
        self.assertEqual(len(mesh['positions']), 12)
        self.assertEqual(len(mesh['normals']), 12)
        self.assertEqual(len(mesh['colors']), 16)
        self.assertEqual(len(mesh['indices']), 6)
        self.assertEqual(len(mesh['wire_indices']), 12)
        self.assertEqual(len(mesh['uvs']), 8)
        self.assertEqual(mesh['geoset_ranges'][0]['texture'],
                         'Textures\\test.blp')
        self.assertEqual(mesh['indices'], [0, 1, 2, 0, 2, 3])
        self.assertGreater(mesh['radius'], 0.0)
        self.assertEqual(mesh['geoset_ranges'][0]['index_count'], 6)
        self.assertFalse(mesh['truncated'])

    def test_concatenated_pack_preview_selects_a_member(self):
        pack = self.blob + self.blob
        mesh = build_preview_mesh(pack, model_index=1)
        self.assertEqual(mesh['pack_count'], 2)
        self.assertEqual(mesh['pack_index'], 1)
        self.assertEqual(mesh['pack_offset'], len(self.blob))
        self.assertEqual(mesh['triangle_count'], 2)
        self.assertIn('model pack: showing member 2 of 2',
                      mesh['unresolved'])

    def test_colours_are_deterministic(self):
        first = build_preview_mesh(self.blob)['colors']
        second = build_preview_mesh(self.blob)['colors']
        self.assertEqual(first, second)
        self.assertTrue(all(0.0 <= value <= 1.0 for value in first))

    def test_limits_report_truncation(self):
        mesh = build_preview_mesh(self.blob, max_vertices=1)
        self.assertTrue(mesh['truncated'])
        self.assertEqual(mesh['vertex_count'], 0)
        self.assertEqual(mesh['indices'], [])

    def test_unnamed_mdx_gets_a_model_name(self):
        self.assertEqual(guess_name(self.blob[:4] + b'...', 3),
                         'model_003.mdx')

    def test_invalid_model_raises(self):
        with self.assertRaises(Mdx2FbxError):
            build_preview_mesh(b'not a model')
        empty = empty_preview_mesh('bad model')
        self.assertEqual(empty['triangle_count'], 0)
        self.assertEqual(empty['unresolved'], ['bad model'])

    def test_gl_backend_uses_pyside6_compatible_calls(self):
        path = os.path.abspath(os.path.join(
            _HERE, '..', 'src', 'w3xmpq', 'gui', 'model_view.py'))
        with open(path, encoding='utf-8') as handle:
            source = handle.read()
        # PySide6's QOpenGLFunctions wrapper has gl* methods but no GL_ constants
        # and rejects portable pointer arguments for glDrawElements.
        self.assertIn('#ifdef GL_ES', source)
        self.assertIn('precision mediump float;', source)
        self.assertNotIn('self._gl.GL_', source)
        self.assertIn('def _expand(', source)
        self.assertIn('glDrawArrays', source)
        self.assertNotIn('self._gl.glDrawElements(', source)
        self.assertIn('uniform sampler2D uTexture;', source)
        self.assertIn('QOpenGLTexture', source)
        self.assertIn('def _upload_textures(', source)
        # PySide6 needs explicit RGBA8 storage and location-based integer
        # uniforms; name-based setUniformValue left uTextured at 0.
        self.assertIn('allocateStorage()', source)
        self.assertIn('glUniform1i', source)
        self.assertNotIn('setUniformValue("uTextured"', source)
        self.assertNotIn('setUniformValue("uTexture"', source)
        # Posed frames and the bone overlay must use the same GL-safe path.
        self.assertIn('def update_pose(self, mesh):', source)
        self.assertIn('def set_bones_visible(self, visible):', source)
        self.assertIn('self._bone_position', source)
        self.assertIn('glDrawArrays(GL_LINES, 0, self._bone_count)', source)

    def test_gl_upload_uses_current_context(self):
        # A real selection runs outside paintGL; uploading without an active
        # context segfaulted on the desktop driver, so pin the bind order.
        path = os.path.abspath(os.path.join(
            _HERE, '..', 'src', 'w3xmpq', 'gui', 'model_view.py'))
        with open(path, encoding='utf-8') as handle:
            source = handle.read()
        body = source.split('    def _with_current_context(self, action):', 1)[1].split(
            '    def clear(self):', 1)[0]
        self.assertIn('self.makeCurrent()', body)
        self.assertIn('action()', body)
        self.assertIn('self.doneCurrent()', body)
        self.assertLess(body.index('self.makeCurrent()'),
                        body.index('action()'))
        self.assertLess(body.index('action()'),
                        body.index('self.doneCurrent()'))
        self.assertIn('self._with_current_context(', source)
        self.assertIn('def update_pose(self, mesh):', source)

    def test_animation_controls_are_below_the_viewport(self):
        shell_path = os.path.abspath(os.path.join(
            _HERE, '..', 'src', 'w3xmpq', 'gui', 'preview_pane.py'))
        panel_path = os.path.abspath(os.path.join(
            _HERE, '..', 'src', 'w3xmpq', 'gui', 'model_panel.py'))
        with open(shell_path, encoding='utf-8') as handle:
            shell = handle.read()
        with open(panel_path, encoding='utf-8') as handle:
            source = handle.read()
        header = shell.split('header = QFrame()', 1)[1].split(
            'header.setSizePolicy', 1)[0]
        for name in ('self.seq_combo', 'self.play_btn', 'self.anim_slider'):
            self.assertNotIn(name, header)
        bar = source.split('self.anim_bar = QFrame()', 1)[1].split(
            'layout.addWidget(self.anim_bar)', 1)[0]
        for name in ('self.seq_combo', 'self.play_btn',
                     'self.anim_slider', 'self.frame_label'):
            self.assertIn(name, bar)
        self.assertIn('self._animation_controls = (self.anim_bar,', source)

    def test_unresolved_texture_geosets_are_filtered(self):
        mesh = {
            'positions': [0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
                          2.0, 0.0, 0.0, 3.0, 0.0, 0.0],
            'normals': [0.0, 0.0, 1.0] * 4,
            'colors': [1.0, 1.0, 1.0, 1.0] * 4,
            'uvs': [0.0, 0.0] * 4,
            'indices': [0, 1, 0, 2, 3, 2],
            'wire_indices': [0, 1, 1, 0, 2, 3, 3, 2],
            'geoset_ranges': [
                {'geoset': 0, 'vertex_start': 0, 'vertex_count': 2,
                 'index_start': 0, 'index_count': 3,
                 'wire_start': 0, 'wire_count': 4, 'texture': 'ok.blp'},
                {'geoset': 1, 'vertex_start': 2, 'vertex_count': 2,
                 'index_start': 3, 'index_count': 3,
                 'wire_start': 4, 'wire_count': 4, 'texture': 'missing.blp'},
            ],
            'bounds': {'min': [0.0, 0.0, 0.0], 'max': [3.0, 0.0, 0.0]},
            'center': [1.5, 0.0, 0.0], 'radius': 1.5,
            'included_geosets': 2, 'vertex_count': 4, 'triangle_count': 2,
        }
        filtered = filter_unresolved_textures(mesh, {'ok.blp': {}})
        self.assertEqual(filtered['included_geosets'], 1)
        self.assertEqual(filtered['triangle_count'], 1)
        self.assertEqual(filtered['positions'], mesh['positions'][:6])
        self.assertEqual(filtered['indices'], [0, 1, 0])
        self.assertEqual([item['geoset']
                          for item in filtered['geoset_ranges']], [0])
        self.assertEqual(filtered['hidden_geosets'],
                         [{'geoset': 1, 'texture': 'missing.blp',
                           'reason': 'unresolved_texture'}])
        self.assertTrue(filtered['texture_filtered'])
        self.assertEqual(mesh['included_geosets'], 2)
        effect_mesh = dict(mesh)
        effect_mesh['geoset_ranges'] = [dict(item)
                                        for item in mesh['geoset_ranges']]
        effect_mesh['geoset_ranges'][1]['effect_like'] = True
        effect = filter_unresolved_textures(
            effect_mesh, {'ok.blp': {}, 'missing.blp': {}})
        self.assertEqual(effect['hidden_geosets'][0]['reason'],
                         'effect_quad')
        self.assertEqual(effect['triangle_count'], 1)
        self.assertEqual(filter_unresolved_textures(
            mesh, {'ok.blp': {}}, hide=False), mesh)

    def test_hide_fx_is_default_in_the_floating_toolbar(self):
        path = os.path.abspath(os.path.join(
            _HERE, '..', 'src', 'w3xmpq', 'gui', 'model_panel.py'))
        with open(path, encoding='utf-8') as handle:
            source = handle.read()
        toolbar = source.split('self.toolbar = QFrame(self)', 1)[1].split(
            'self.toolbar.raise_()', 1)[0]
        self.assertIn('self.hide_fx_btn = QPushButton("Hide FX")', toolbar)
        self.assertIn('self.hide_fx_btn.setChecked(True)', toolbar)
        self.assertIn('self.hide_fx_btn.toggled.connect', toolbar)
        self.assertIn('self.hide_fx_btn,', toolbar)


if __name__ == '__main__':
    unittest.main()
