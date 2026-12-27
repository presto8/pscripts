"""Tests for deterministic snapshot removal selection: python3 -m unittest -v test_remove_target.py."""

import contextlib
import importlib.machinery
import importlib.util
import io
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name('psnaps')
loader = importlib.machinery.SourceFileLoader('psnaps', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
psnaps = importlib.util.module_from_spec(spec)
loader.exec_module(psnaps)


class RemoveTargetTests(unittest.TestCase):
    def test_snapshots_are_sorted_by_name(self):
        snapshots = {
            'pool/data@z-last': {'name': 'pool/data@z-last'},
            'pool/data@a-first': {'name': 'pool/data@a-first'},
        }
        with patch.object(psnaps, 'run_json', return_value={'datasets': snapshots}):
            names = [snapshot['name'] for snapshot in psnaps.get_snapshots('pool/data')]

        self.assertEqual(names, ['pool/data@a-first', 'pool/data@z-last'])

    def test_rm_prints_target_before_destroying_it(self):
        psnaps.ARGS = SimpleNamespace(verbose=False, rm=True)
        snapshot = {
            'name': 'pool/data@a-first',
            'properties': {'used': {'value': '12'}},
        }
        output = io.StringIO()
        with patch.object(psnaps, 'get_usedbysnapshots', side_effect=[100, 90]), \
             patch.object(psnaps, 'get_snapshots', return_value=[snapshot]), \
             patch.object(psnaps, 'remove_snapshot') as remove, \
             contextlib.redirect_stdout(output):
            psnaps.process_dataset('pool/data')

        remove.assert_called_once_with('pool/data@a-first')
        self.assertIn('Removing snapshot: pool/data@a-first', output.getvalue())


if __name__ == '__main__':
    unittest.main()
