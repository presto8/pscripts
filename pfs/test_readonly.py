"""Read-only mount guard tests: python3 -m unittest -v test_readonly.py."""

import importlib.machinery
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch


SCRIPT = Path(__file__).with_name('pfs')
loader = importlib.machinery.SourceFileLoader('pfs', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
pfs = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = pfs
loader.exec_module(pfs)


class PoolReadonlyTests(unittest.TestCase):
    def pool(self, branchmode=None):
        with patch.object(pfs, 'run', return_value=self.result(stdout='no\n')):
            return pfs.Pool(pool='tank', dataset='data', branchmode=branchmode)

    def check_readonly(self, pool, zfs_properties=None, fix=False):
        checker = getattr(pool, 'check_readonly', None)
        self.assertTrue(callable(checker), 'Pool.check_readonly is not implemented')
        return checker(zfs_properties, fix=fix)

    @staticmethod
    def result(returncode=0, stdout='', stderr=''):
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    @staticmethod
    def get_readonly_call():
        return call('zfs', 'get', '-H', '-p', '-o', 'value', 'readonly', 'tank/data')

    def test_unexpected_readonly_refuses_without_fix(self):
        pool = self.pool()
        with patch.object(pfs, 'run', return_value=self.result(stdout='on\n')) as run:
            with self.assertRaisesRegex(pfs.Fail, r'tank/data.*readonly=on.*pfs mount --fix'):
                self.check_readonly(pool, {})

        self.assertEqual(run.call_args_list, [self.get_readonly_call()])

    def test_fix_clears_and_verifies_readonly(self):
        pool = self.pool()
        with patch.object(pfs, 'run', side_effect=[
            self.result(stdout='on\n'),
            self.result(),
            self.result(stdout='off\n'),
        ]) as run:
            self.check_readonly(pool, {}, fix=True)

        self.assertEqual(run.call_args_list, [
            self.get_readonly_call(),
            call('sudo', 'zfs', 'set', 'readonly=off', 'tank/data'),
            self.get_readonly_call(),
        ])

    def test_intentional_branchmode_readonly_is_preserved(self):
        for branchmode in ('RO', 'NC'):
            with self.subTest(branchmode=branchmode):
                pool = self.pool(branchmode)
                with patch.object(pfs, 'run', return_value=self.result(stdout='on\n')) as run:
                    self.check_readonly(pool, {})

                self.assertEqual(run.call_args_list, [self.get_readonly_call()])

    def test_explicit_readonly_on_is_preserved(self):
        pool = self.pool()
        with patch.object(pfs, 'run', return_value=self.result(stdout='on\n')) as run:
            self.check_readonly(pool, {'readonly': 'on'})

        self.assertEqual(run.call_args_list, [self.get_readonly_call()])

    def test_explicit_readonly_off_overrides_branchmode(self):
        pool = self.pool('RO')
        with patch.object(pfs, 'run', return_value=self.result(stdout='on\n')) as run:
            with self.assertRaises(pfs.Fail):
                self.check_readonly(pool, {'readonly': 'off'})

        self.assertEqual(run.call_args_list, [self.get_readonly_call()])

    def test_readonly_query_failure_or_invalid_value_fails_closed(self):
        for result in (self.result(returncode=1, stderr='cannot open dataset'),
                       self.result(stdout='unknown\n')):
            with self.subTest(result=result):
                pool = self.pool()
                with patch.object(pfs, 'run', return_value=result):
                    with self.assertRaises(pfs.Fail):
                        self.check_readonly(pool, {})

    def test_fix_failure_or_readback_on_aborts(self):
        cases = (
            [self.result(stdout='on\n'), self.result(returncode=1, stderr='permission denied')],
            [self.result(stdout='on\n'), self.result(), self.result(stdout='on\n')],
        )
        for responses in cases:
            with self.subTest(responses=responses):
                pool = self.pool()
                with patch.object(pfs, 'run', side_effect=responses):
                    with self.assertRaises(pfs.Fail):
                        self.check_readonly(pool, {}, fix=True)


if __name__ == '__main__':
    unittest.main()
