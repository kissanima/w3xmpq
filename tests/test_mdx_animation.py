#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests: bounded MDX animation sampling for the w3xmpq preview."""

import os
import struct
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))
sys.path.insert(0, _HERE)

from w3xmpq.core.mdx_animation import (MdxAnimationError, list_sequences,  # noqa: E402
                                       sample_animation)
from w3xmpq.gui.model_preview_data import (build_animation_mesh,  # noqa: E402
                                           build_preview_mesh)


def _chunk(tag, payload):
    return tag.encode('ascii') + struct.pack('<I', len(payload)) + payload


def _node(name, object_id, parent_id, flags, tracks=b'', trailer=b''):
    head = (name.encode('latin-1').ljust(80, b'\0')
            + struct.pack('<iiI', object_id, parent_id, flags))
    incl = 96 + len(tracks)
    return struct.pack('<I', incl) + head + tracks + trailer


def _track(tag, values):
    """Linear vec3 track with one key per value."""
    keys = b''.join(struct.pack('<I3f', frame, *value)
                    for frame, value in values)
    return (tag.encode('ascii') + struct.pack('<IIi', len(values), 1, -1)
            + keys)


def build_animated_mdx():
    """Four vertices bound half to the root and half to a translating node."""
    vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    normals = [(0.0, 0.0, 1.0)] * 4
    indices = [0, 1, 2, 0, 2, 3]
    uvs = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (0.5, 0.5)]

    blocks = b''.join([
        b'VRTX' + struct.pack('<I', 4)
        + struct.pack('<12f', *[v for xyz in vertices for v in xyz]),
        b'NRMS' + struct.pack('<I', 4)
        + struct.pack('<12f', *[v for xyz in normals for v in xyz]),
        b'GNDX' + struct.pack('<I', 4) + bytes([0, 0, 0, 0]),
        b'MTGC' + struct.pack('<II', 1, 2),
        b'MATS' + struct.pack('<I', 2) + struct.pack('<II', 0, 1),
        b'PTYP' + struct.pack('<II', 1, 4),
        b'PCNT' + struct.pack('<II', 1, len(indices)),
        b'PVTX' + struct.pack('<I', len(indices))
        + struct.pack('<%dH' % len(indices), *indices),
    ])
    meta = struct.pack('<II', 0, 0)
    uvas = b'UVAS' + struct.pack('<I', 1)
    uvbs = b'UVBS' + struct.pack('<I', 4) \
        + struct.pack('<8f', *[v for uv in uvs for v in uv])
    incl = 4 + len(blocks) + len(meta) + len(uvas) + len(uvbs)
    geos = struct.pack('<I', incl) + blocks + meta + uvas + uvbs

    modl = (b'Animated' + b'\0' * 72 + b'\0' * 260
            + struct.pack('<f', 1.0)
            + struct.pack('<3f', 0.0, 0.0, 0.0)
            + struct.pack('<3f', 1.0, 1.0, 1.0)
            + struct.pack('<I', 0))
    seq = (b'Walk'.ljust(80, b'\0') + struct.pack('<IIfI', 0, 200,
                                                  100.0, 0)
           + struct.pack('<fI', 0.0, 0) + struct.pack('<f', 20.0)
           + struct.pack('<3f', 0.0, 0.0, 0.0)
           + struct.pack('<3f', 10.0, 10.0, 10.0))
    texs = (struct.pack('<I', 0)
            + b'Textures\\test.blp'.ljust(260, b'\0')
            + struct.pack('<I', 0))
    layer = struct.pack('<IIIIIIf', 28, 0, 0, 0, 0xFFFFFFFF, 0, 1.0)
    mat = struct.pack('<III', 48, 0, 0) + b'LAYS' \
        + struct.pack('<I', 1) + layer
    pivots = struct.pack('<6f', 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    root = _node('Root', 0, -1, 0x100,
                 trailer=struct.pack('<ii', 0, -1))
    bone = _node('Mover', 1, 0, 0,
                 tracks=_track('KGTR', [
                     (0, (0.0, 0.0, 0.0)),
                     (100, (10.0, 0.0, 0.0)),
                     (200, (0.0, 0.0, 0.0)),
                 ]))

    return b'MDLX' + b''.join([
        _chunk('VERS', struct.pack('<I', 800)),
        _chunk('MODL', modl),
        _chunk('SEQS', seq),
        _chunk('TEXS', texs),
        _chunk('PIVT', pivots),
        _chunk('MTLS', mat),
        _chunk('GEOS', geos),
        _chunk('BONE', root),
        _chunk('HELP', bone),
    ])


class TestMdxAnimation(unittest.TestCase):
    def setUp(self):
        self.blob = build_animated_mdx()

    def test_sequences_are_listed_without_sampling(self):
        sequences = list_sequences(self.blob)
        self.assertEqual(len(sequences), 1)
        self.assertEqual(sequences[0]['name'], 'Walk')
        self.assertEqual(sequences[0]['start'], 0)
        self.assertEqual(sequences[0]['end'], 200)
        self.assertTrue(sequences[0]['looping'])

    def test_samples_bounded_frames_and_poses_vertices(self):
        plan = sample_animation(self.blob, step=100, max_frames=8)
        self.assertEqual(plan['schema'], 'w3xmpq-mdx-animation-v1')
        self.assertEqual(plan['frame_count'], 3)
        self.assertEqual([f['frame'] for f in plan['frames']],
                         [0, 100, 200])
        self.assertEqual(plan['included_nodes'], 2)
        self.assertEqual(plan['included_geosets'], 1)
        first = plan['frames'][0]['geosets'][0]['vertices']
        middle = plan['frames'][1]['geosets'][0]['vertices']
        last = plan['frames'][2]['geosets'][0]['vertices']
        self.assertEqual(first, last)
        self.assertNotEqual(first, middle)
        # Equal root/mover weights: a 10-unit mover translation gives +5.
        self.assertEqual(middle[0] - first[0], 5 * plan['position_scale'])
        self.assertEqual(middle[3] - first[3], 5 * plan['position_scale'])

    def test_joint_heads_follow_the_node_translation(self):
        plan = sample_animation(self.blob, step=100, max_frames=8)
        scale = plan['position_scale']
        heads = [frame['heads'] for frame in plan['frames']]
        self.assertEqual(heads[0][3:6], [0, 0, 0])
        self.assertEqual(heads[1][3:6], [10 * scale, 0, 0])
        self.assertEqual(heads[2][3:6], [0, 0, 0])

    def test_output_is_deterministic(self):
        first = sample_animation(self.blob, step=100, max_frames=8)
        second = sample_animation(self.blob, step=100, max_frames=8)
        self.assertEqual(first, second)

    def test_frame_cap_increases_the_stride(self):
        plan = sample_animation(self.blob, step=1, max_frames=2)
        self.assertEqual(plan['frame_count'], 2)
        self.assertGreater(plan['step'], 1)
        self.assertEqual([f['frame'] for f in plan['frames']], [0, 101])

    def test_caps_and_invalid_requests_are_bounded(self):
        limited = sample_animation(self.blob, step=100, max_vertices=2)
        self.assertTrue(limited['truncated'])
        self.assertEqual(limited['included_geosets'], 0)
        self.assertEqual(limited['frames'][0]['geosets'], [])
        with self.assertRaises(MdxAnimationError):
            sample_animation(self.blob, sequence=1)
        with self.assertRaises(MdxAnimationError):
            sample_animation(b'not a model')
        with self.assertRaises(MdxAnimationError):
            sample_animation(self.blob, step=0)

    def test_preview_mesh_swaps_in_posed_buffers_without_mutating_rest(self):
        mesh = build_preview_mesh(self.blob)
        plan = sample_animation(self.blob, step=100, max_frames=8)
        rest = list(mesh['positions'])
        posed = build_animation_mesh(mesh, plan, 1)
        self.assertEqual(mesh['positions'], rest)
        self.assertNotEqual(posed['positions'], rest)
        self.assertAlmostEqual(posed['positions'][3], 6.0, places=5)
        self.assertTrue(posed['bone_positions'])
        self.assertEqual(len(posed['bone_positions']),
                         len(posed['bone_colors']) // 4 * 3)
        self.assertEqual(posed['animation_frame'], 100)
        self.assertEqual(build_animation_mesh(mesh, plan, 99)
                         ['animation_frame'], 200)

    def test_concatenated_pack_selects_one_member(self):
        pack = self.blob + self.blob
        self.assertEqual(list_sequences(pack, model_index=1)[0]['name'],
                         'Walk')
        plan = sample_animation(pack, step=100, model_index=1)
        self.assertEqual(plan['model_index'], 1)
        self.assertEqual(plan['source_size'], len(self.blob))


if __name__ == '__main__':
    unittest.main()
