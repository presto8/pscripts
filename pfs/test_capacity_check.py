import contextlib
import importlib.machinery
import importlib.util
import io
from pathlib import Path
import sys
from collections import namedtuple
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch


SCRIPT = Path(__file__).with_name("pfs")
LOADER = importlib.machinery.SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[LOADER.name] = pfs
LOADER.exec_module(pfs)


TIB = 1024 ** 4
DiskUsage = namedtuple("DiskUsage", "total used free")


class CapacityCheckTests(unittest.TestCase):
    def make_filesystem(self, pool_mounted=True):
        pool = SimpleNamespace(
            name="pool1",
            mountpoint="/pool1",
            mounted=pool_mounted,
            bytes=SimpleNamespace(total=10 * TIB, unavail=0),
        )
        return pfs.Mergerfs(
            name="test",
            pools=[pool],
            mountpoint="/merge",
            warn_low_gb=None,
            zfs_slop=5,
        )

    def disk_usage_samples(self, merged, pools):
        merged = iter(merged)
        pools = iter(pools)
        paths = []

        def disk_usage(path):
            paths.append(path)
            total = next(merged) if path == "/merge" else next(pools)
            return DiskUsage(total, 0, 0)

        return disk_usage, paths

    def run_ok(self, *args, **kwargs):
        if args[0] == "df":
            return SimpleNamespace(returncode=0, stdout="pool1\n", stderr="")
        if args[0] == "mountpoint":
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if args[0] == "sudo":
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        raise AssertionError(f"unexpected command: {args}")

    def test_matching_capacity_does_not_retry(self):
        fs = self.make_filesystem()
        disk_usage, paths = self.disk_usage_samples([10 * TIB], [10 * TIB])

        with patch.object(pfs.shutil, "disk_usage", side_effect=disk_usage), \
             patch.object(pfs.time, "sleep") as sleep:
            result = fs._capacity_check()

        self.assertEqual(result, (10 * TIB, 10 * TIB, False))
        self.assertEqual(paths, ["/merge", "/pool1"])
        sleep.assert_not_called()

    def test_transient_mismatch_clears_after_retry(self):
        fs = self.make_filesystem()
        disk_usage, paths = self.disk_usage_samples(
            [10 * TIB, 11 * TIB], [11 * TIB, 11 * TIB]
        )

        with patch.object(pfs.shutil, "disk_usage", side_effect=disk_usage), \
             patch.object(pfs.time, "sleep") as sleep:
            result = fs._capacity_check()

        self.assertEqual(result, (11 * TIB, 11 * TIB, False))
        self.assertEqual(paths, ["/merge", "/pool1", "/merge", "/pool1"])
        sleep.assert_called_once_with(1)

    def test_persistent_mismatch_reports_exact_totals(self):
        fs = self.make_filesystem()
        disk_usage, _ = self.disk_usage_samples(
            [10 * TIB] * 3, [11 * TIB] * 3
        )

        with patch.object(pfs.shutil, "disk_usage", side_effect=disk_usage), \
             patch.object(pfs, "run", side_effect=self.run_ok), \
             patch.object(pfs, "get_zfs_slop", return_value=5), \
             patch.object(pfs.time, "sleep") as sleep:
            errors = fs.degraded

        self.assertEqual(
            errors,
            [f"EXPECTED_11.0_TB actual_bytes={10 * TIB} expected_bytes={11 * TIB}"],
        )
        self.assertEqual(sleep.call_args_list, [call(1), call(1)])

    def test_repr_uses_final_capacity_sample(self):
        fs = self.make_filesystem()
        disk_usage, _ = self.disk_usage_samples(
            [10 * TIB, 10 * TIB, 11 * TIB], [11 * TIB, 11 * TIB]
        )

        with patch.object(pfs.shutil, "disk_usage", side_effect=disk_usage), \
             patch.object(pfs, "run", side_effect=self.run_ok), \
             patch.object(pfs, "get_zfs_slop", return_value=5), \
             patch.object(pfs.time, "sleep"):
            status = repr(fs)

        self.assertIn("total=11.0TB", status)
        self.assertNotIn("DEGRADED", status)

    def test_incomplete_mount_skips_capacity_retry(self):
        with self.subTest("pool is unmounted"):
            fs = self.make_filesystem(pool_mounted=False)

            with patch.object(pfs.Mergerfs, "_capacity_check") as capacity_check:
                errors = fs.degraded

            self.assertEqual(errors, ["1_POOLS_UNMOUNTED"])
            capacity_check.assert_not_called()

        with self.subTest("mergerfs mount is incomplete"):
            fs = self.make_filesystem()
            run_result = SimpleNamespace(returncode=0, stdout="wrong\n", stderr="")

            with patch.object(pfs, "run", return_value=run_result), \
                 patch.object(pfs.Mergerfs, "_capacity_check") as capacity_check:
                errors = fs.degraded

            self.assertEqual(errors, ["INCOMPLETE_MERGERFS_MOUNT"])
            capacity_check.assert_not_called()

    def test_process_fs_reuses_one_status_for_output_and_exit_status(self):
        fs = self.make_filesystem()
        paths = []

        def fixed_disk_usage(path):
            paths.append(path)
            return DiskUsage(10 * TIB, 0, 0)

        output = io.StringIO()
        with patch.object(pfs, "ARGS", SimpleNamespace(
                command=None, free_gb=False, verbose=False), create=True), \
             patch.object(pfs.shutil, "disk_usage", side_effect=fixed_disk_usage), \
             patch.object(pfs, "run", side_effect=self.run_ok), \
             patch.object(pfs, "get_zfs_slop", return_value=5), \
             patch.object(fs, "_status", wraps=fs._status) as status_check, \
             contextlib.redirect_stdout(output):
            result = pfs.process_fs(fs)

        self.assertEqual(result, 0)
        self.assertIn("online", output.getvalue())
        status_check.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
