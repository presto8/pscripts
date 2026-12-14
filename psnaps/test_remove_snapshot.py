"""Tests for snapshot deletion result handling: python3 -m unittest -v test_remove_snapshot.py."""

import importlib.machinery
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).with_name('psnaps')
loader = importlib.machinery.SourceFileLoader('psnaps', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
psnaps = importlib.util.module_from_spec(spec)
loader.exec_module(psnaps)


class RemoveSnapshotTests(unittest.TestCase):
    def test_destroy_success(self):
        with patch.object(psnaps.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            psnaps.remove_snapshot('pool/data@old')

        run.assert_called_once_with(['sudo', 'zfs', 'destroy', 'pool/data@old'])

    def test_destroy_failure_raises(self):
        with patch.object(psnaps.subprocess, 'run', return_value=SimpleNamespace(returncode=1)):
            with self.assertRaisesRegex(psnaps.Fail, 'pool/data@old: zfs destroy failed'):
                psnaps.remove_snapshot('pool/data@old')


if __name__ == '__main__':
    unittest.main()
