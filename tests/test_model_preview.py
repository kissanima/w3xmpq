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
                                           empty_preview_mesh)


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

    def test_gl_upload_uses_current_context(self):
        # A real selection runs outside paintGL; uploading without an active
        # context segfaulted on the desktop driver, so pin the bind order.
        path = os.path.abspath(os.path.join(
            _HERE, '..', 'src', 'w3xmpq', 'gui', 'model_view.py'))
        with open(path, encoding='utf-8') as handle:
            source = handle.read()
        body = source.split('    def set_mesh(self, mesh, textures=None):', 1)[1].split(
            '    def clear(self):', 1)[0]
        self.assertIn('self.makeCurrent()', body)
        self.assertIn('self._upload()', body)
        self.assertIn('self.doneCurrent()', body)
        self.assertLess(body.index('self.makeCurrent()'),
                        body.index('self._upload()'))
        self.assertLess(body.index('self._upload()'),
                        body.index('self.doneCurrent()'))


if __name__ == '__main__':
    unittest.main()
