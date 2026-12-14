"""Tests for ZFS command error handling: python3 -m unittest -v test_run_json_errors.py."""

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


class RunJsonErrorTests(unittest.TestCase):
    def test_command_failure_raises_fail_with_stderr(self):
        result = SimpleNamespace(returncode=1, stderr='cannot open dataset', stdout='')
        with patch.object(psnaps.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(psnaps.Fail, 'zfs: cannot open dataset'):
                psnaps.run_json(['zfs', 'list', 'pool/missing'])

    def test_command_failure_without_stderr_includes_exit_status(self):
        result = SimpleNamespace(returncode=2, stderr='', stdout='')
        with patch.object(psnaps.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(psnaps.Fail, 'exited with status 2'):
                psnaps.run_json(['zfs', 'list', 'pool/data'])

    def test_invalid_json_raises_fail(self):
        result = SimpleNamespace(returncode=0, stderr='', stdout='not json')
        with patch.object(psnaps.subprocess, 'run', return_value=result):
            with self.assertRaisesRegex(psnaps.Fail, 'returned invalid JSON'):
                psnaps.run_json(['zfs', 'list', 'pool/data'])


if __name__ == '__main__':
    unittest.main()
