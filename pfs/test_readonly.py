"""Read-only mount guard tests: python3 -m unittest -v test_readonly.py."""

import contextlib
import inspect
import importlib.machinery
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import PropertyMock, call, patch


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
        ]) as run, contextlib.redirect_stdout(io.StringIO()):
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
                with patch.object(pfs, 'run', side_effect=responses), \
                     contextlib.redirect_stdout(io.StringIO()):
                    with self.assertRaises(pfs.Fail):
                        self.check_readonly(pool, {}, fix=True)

    def test_mount_refuses_before_zfs_mount(self):
        pool = self.pool()
        with patch.object(pfs.Pool, 'mounted', new_callable=PropertyMock, side_effect=[False, True]), \
             patch.object(pool, 'import_', return_value=True), \
             patch.object(pool, 'load_key') as load_key, \
             patch.object(pool, 'check_properties') as check_properties, \
             patch.object(pfs, 'run', return_value=self.result(stdout='on\n')) as run:
            with self.assertRaises(pfs.Fail):
                pool.mount('passphrase', {})

        self.assertEqual(run.call_args_list, [self.get_readonly_call()])
        load_key.assert_not_called()
        check_properties.assert_not_called()

    def test_mount_fix_clears_readonly_before_zfs_mount(self):
        pool = self.pool()
        self.assertIn('fix_readonly', inspect.signature(pool.mount).parameters)
        with patch.object(pfs.Pool, 'mounted', new_callable=PropertyMock, side_effect=[False, True]), \
             patch.object(pool, 'import_', return_value=True), \
             patch.object(pool, 'load_key') as load_key, \
             patch.object(pool, 'check_properties') as check_properties, \
             patch.object(pfs, 'run', side_effect=[
                 self.result(stdout='on\n'),
                 self.result(),
                 self.result(stdout='off\n'),
                 self.result(),
             ]) as run, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(pool.mount('passphrase', {}, fix_readonly=True))

        self.assertEqual(run.call_args_list, [
            self.get_readonly_call(),
            call('sudo', 'zfs', 'set', 'readonly=off', 'tank/data'),
            self.get_readonly_call(),
            call('sudo', 'zfs', 'mount', 'tank/data'),
        ])
        load_key.assert_called_once_with('passphrase')
        check_properties.assert_called_once_with({})

    def test_already_mounted_pool_is_checked(self):
        readonly_check = unittest.mock.Mock(side_effect=pfs.Fail('blocked'))
        pool = SimpleNamespace(mounted=True, check_readonly=readonly_check)
        mergerfs = pfs.Mergerfs(name='test', pools=[pool], mountpoint='/test', zfs_properties={})
        with patch.object(pfs.Mergerfs, 'mounted', new_callable=PropertyMock, return_value=False), \
             patch.object(mergerfs, '_mount_mergerfs') as mount_mergerfs, \
             patch.object(mergerfs, 'do_action'), \
             patch.object(mergerfs, 'enable_linger'):
            with self.assertRaises(pfs.Fail):
                mergerfs.mount()

        readonly_check.assert_called_once_with({}, fix=False)
        mount_mergerfs.assert_not_called()

    def test_work_mount_routes_fix_to_pool(self):
        self.assertIn('fix_readonly', inspect.signature(pfs.Work).parameters)

        class PoolStub:
            def __init__(self):
                self.mounted = False
                self.fix_readonly = None

            def mount(self, passphrase, zfs_properties, fix_readonly=False):
                self.fix_readonly = fix_readonly
                self.mounted = True
                return True

            def check_readonly(self, zfs_properties, fix=False):
                pass

            def __repr__(self):
                return 'PoolStub'

        pool = PoolStub()
        mergerfs = pfs.Mergerfs(name='test', pools=[pool], mountpoint='/test',
                                zfs_properties={}, actions={})
        with patch.object(pfs, 'PASSMGR', SimpleNamespace(passphrases=['passphrase']), create=True), \
             patch.object(pfs.Mergerfs, 'mounted', new_callable=PropertyMock,
                          side_effect=[False, False, True, True]), \
             patch.object(pfs.Mergerfs, '__repr__', return_value='test'), \
             patch.object(mergerfs, '_mount_mergerfs'), \
             patch.object(mergerfs, 'set_zfs_slop'), \
             patch.object(mergerfs, 'enable_linger'), \
             patch.object(pfs.time, 'sleep'), \
             contextlib.redirect_stdout(io.StringIO()):
            pfs.Work(mergerfs, fix_readonly=True).mount()

        self.assertTrue(pool.mounted)
        self.assertIs(pool.fix_readonly, True)

    def test_process_fs_passes_mount_fix(self):
        class FsStub:
            mounted = False
            online = False

            def __init__(self):
                self.fix_readonly = None

            def mount(self, fix_readonly=False):
                self.fix_readonly = fix_readonly
                return False

            def report(self):
                return "test", self.online

        fs = FsStub()
        args = SimpleNamespace(command='mount', fix=True, free_gb=False, verbose=False)
        with patch.object(pfs, 'ARGS', args, create=True), \
             contextlib.redirect_stdout(io.StringIO()):
            result = pfs.process_fs(fs)

        self.assertEqual(result, 1)
        self.assertIs(fs.fix_readonly, True)

    def test_mount_help_documents_fix(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), 'mount', '--help'],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--fix', result.stdout)
        self.assertIn('readonly=on', result.stdout)


if __name__ == '__main__':
    unittest.main()
