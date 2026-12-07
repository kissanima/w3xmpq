#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for ordered layered resolution in w3xmpq."""

import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_HERE, '..', 'src')))

from w3xmpq.cli import main as cli_main  # noqa: E402
from w3xmpq.core.layered import (PROFILE_SCHEMA, SCHEMA,  # noqa: E402
                                 load_profile, normalise_member,
                                 resolve_member)
from w3xmpq.core.mpq_write import build_mpq  # noqa: E402


class TestLayeredResolver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.join(self.tmp.name, 'base.mpq')
        self.override = os.path.join(self.tmp.name, 'override.mpq')
        self.folder = os.path.join(self.tmp.name, 'folder')
        os.makedirs(os.path.join(self.folder, 'Scripts'))
        with open(self.base, 'wb') as handle:
            handle.write(build_mpq([('Scripts\\common.j', b'BASE')]))
        with open(self.override, 'wb') as handle:
            handle.write(build_mpq([('Scripts\\common.j', b'MAP')]))
        with open(os.path.join(self.folder, 'Scripts', 'common.j'), 'wb') as handle:
            handle.write(b'FOLDER')

    def test_normalise_member(self):
        self.assertEqual(normalise_member('Scripts/common.j'),
                         'Scripts\\common.j')
        self.assertEqual(normalise_member('  Scripts\\\\common.j  '),
                         'Scripts\\common.j')
        with self.assertRaises(ValueError):
            normalise_member('   ')

    def test_first_hit_wins_with_provenance(self):
        report = resolve_member('Scripts/common.j',
                                [self.base, self.override])
        self.assertEqual(report['schema'], SCHEMA)
        self.assertTrue(report['found'])
        hit = report['resolved']
        self.assertEqual(hit['source_index'], 0)
        self.assertEqual(hit['source'], self.base)
        self.assertEqual(hit['kind'], 'archive')
        self.assertEqual(hit['size'], 4)
        self.assertEqual(hit['sha256'],
                         hashlib.sha256(b'BASE').hexdigest())
        self.assertEqual(len(report['hits']), 1)

    def test_stack_order_is_honoured(self):
        report = resolve_member('Scripts/common.j',
                                [self.override, self.base])
        self.assertEqual(report['resolved']['source'], self.override)
        self.assertEqual(report['resolved']['sha256'],
                         hashlib.sha256(b'MAP').hexdigest())

    def test_all_hits_keep_source_order(self):
        report = resolve_member('Scripts/common.j',
                                [self.override, self.base, self.folder],
                                all_hits=True)
        self.assertEqual([h['source_index'] for h in report['hits']], [0, 1, 2])
        self.assertEqual([h['kind'] for h in report['hits']],
                         ['archive', 'archive', 'folder'])
        self.assertEqual(report['resolved']['source_index'], 0)

    def test_folder_only_source_is_read(self):
        report = resolve_member('Scripts/common.j', [self.folder])
        self.assertTrue(report['found'])
        self.assertEqual(report['resolved']['kind'], 'folder')
        self.assertEqual(report['resolved']['size'], 6)

    def test_missing_member_reports_cleanly(self):
        report = resolve_member('Missing\\file.txt', [self.base, self.folder])
        self.assertFalse(report['found'])
        self.assertIsNone(report['resolved'])
        self.assertEqual(report['hits'], [])

    def test_profile_resolves_relative_sources(self):
        profile = os.path.join(self.tmp.name, 'sources.json')
        with open(profile, 'w', encoding='utf-8') as handle:
            json.dump({'schema': PROFILE_SCHEMA,
                       'sources': ['override.mpq', 'base.mpq']}, handle)
        loaded = load_profile(profile)
        self.assertEqual(loaded['schema'], PROFILE_SCHEMA)
        self.assertEqual(loaded['sources'], [self.override, self.base])

        report = resolve_member('Scripts/common.j', loaded['sources'])
        self.assertEqual(report['resolved']['source'], self.override)
        self.assertEqual(report['resolved']['sha256'],
                         hashlib.sha256(b'MAP').hexdigest())

    def test_profile_accepts_plain_list(self):
        profile = os.path.join(self.tmp.name, 'plain.json')
        with open(profile, 'w', encoding='utf-8') as handle:
            json.dump(['base.mpq'], handle)
        self.assertEqual(load_profile(profile)['sources'], [self.base])

    def test_profile_rejects_unknown_schema(self):
        profile = os.path.join(self.tmp.name, 'bad.json')
        with open(profile, 'w', encoding='utf-8') as handle:
            json.dump({'schema': 'other', 'sources': ['base.mpq']}, handle)
        with self.assertRaises(ValueError):
            load_profile(profile)

    def test_cli_resolves_writes_output_and_emits_json(self):
        out = os.path.join(self.tmp.name, 'out', 'common.j')
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = cli_main([
                'resolve', 'Scripts/common.j',
                '--source', self.override,
                '--source', self.base,
                '--all', '-o', out, '--json'])
        self.assertEqual(code, 0)
        with open(out, 'rb') as handle:
            self.assertEqual(handle.read(), b'MAP')
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload['found'])
        self.assertEqual(payload['resolved']['sha256'],
                         hashlib.sha256(b'MAP').hexdigest())
        self.assertEqual(len(payload['hits']), 2)
        self.assertTrue(all('data' not in hit for hit in payload['hits']))

    def test_cli_missing_returns_partial(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = cli_main([
                'resolve', 'Missing.txt', '--source', self.base, '--json'])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(stdout.getvalue())['found'])

    def test_cli_profile_and_extra_sources(self):
        profile = os.path.join(self.tmp.name, 'sources.json')
        with open(profile, 'w', encoding='utf-8') as handle:
            json.dump(['override.mpq'], handle)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = cli_main([
                'resolve', 'Scripts/common.j', '--profile', profile,
                '--source', self.base, '--json'])
        self.assertEqual(code, 0)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload['source_count'], 2)
        self.assertEqual(payload['resolved']['source'], self.override)

    def test_cli_requires_a_source(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as caught:
                cli_main(['resolve', 'Scripts/common.j', '--json'])
        self.assertEqual(caught.exception.code, 2)
        self.assertIn('at least one --source', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
