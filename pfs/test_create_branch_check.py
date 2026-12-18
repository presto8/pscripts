import importlib.machinery
import importlib.util
import os
import sys
import unittest
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


def load_pfs():
    path = Path(__file__).resolve().parent / "pfs"
    loader = importlib.machinery.SourceFileLoader("pfs_under_test", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    loader.exec_module(module)
    return module


pfs = load_pfs()


def statvfs(free: int, readonly: bool = False):
    return SimpleNamespace(
        f_flag=os.ST_RDONLY if readonly else 0,
        f_bavail=free,
        f_frsize=1,
    )


def xattrs(branches: str, minfreespace: str):
    return {
        "user.mergerfs.branches": branches.encode(),
        "user.mergerfs.minfreespace": minfreespace.encode(),
    }


GIB = 1024 ** 3
DiskUsage = namedtuple("DiskUsage", "total used free")


class CreateBranchCheckTest(unittest.TestCase):
    def check(self, branches, minfreespace, stats, **mergerfs_kwargs):
        attrs = xattrs(branches, str(minfreespace))
        fs = pfs.Mergerfs(
            name="test", pools=[], mountpoint="/pp", **mergerfs_kwargs
        )

        def fake_getxattr(path, key):
            return attrs[key]

        def fake_statvfs(path):
            return stats[path]

        with patch.object(os, "getxattr", side_effect=fake_getxattr), patch.object(
            os, "statvfs", side_effect=fake_statvfs
        ):
            return fs._create_branch_check()

    def test_parse_size_suffixes(self):
        self.assertEqual(pfs.parse_size("10G"), 10 * GIB)
        self.assertEqual(pfs.parse_size("1T"), 1024 * GIB)
        self.assertEqual(pfs.parse_size("512M"), 512 * 1024 ** 2)
        self.assertEqual(pfs.parse_size("64K"), 64 * 1024)
        self.assertEqual(pfs.parse_size("1234"), 1234)
        self.assertEqual(pfs.parse_size("10g"), 10 * GIB)

    def test_no_eligible_branch_reports_reason(self):
        reason = self.check(
            "/a=RW:/b=RO:/c=NC",
            150 * GIB,
            {
                "/a": statvfs(100 * GIB),
                "/b": statvfs(500 * GIB),
                "/c": statvfs(500 * GIB),
            },
        )
        self.assertEqual(
            reason,
            "NO-CREATE-BRANCH(minfreespace=150.0GB,ro_nc=2,low=1)",
        )

    def test_one_eligible_branch_returns_none(self):
        reason = self.check(
            "/a=RW:/b=RO",
            150 * GIB,
            {"/a": statvfs(200 * GIB), "/b": statvfs(500 * GIB)},
        )
        self.assertIsNone(reason)

    def test_runtime_minfreespace_overrides_config(self):
        reason = self.check(
            "/a=RW",
            200 * GIB,
            {"/a": statvfs(100 * GIB)},
            mergerfs_options={"minfreespace": "10G"},
        )
        self.assertEqual(
            reason,
            "NO-CREATE-BRANCH(minfreespace=200.0GB,ro_nc=0,low=1)",
        )

    def test_per_branch_minfreespace_override_excludes_branch(self):
        reason = self.check(
            "/a=RW,200G:/b=RW,5G",
            5 * GIB,
            {"/a": statvfs(100 * GIB), "/b": statvfs(4 * GIB)},
        )
        self.assertEqual(
            reason,
            "NO-CREATE-BRANCH(minfreespace=5.0GB,ro_nc=0,low=2)",
        )

    def test_readonly_filesystem_counts_as_ro_nc(self):
        reason = self.check(
            "/a=RW",
            1 * GIB,
            {"/a": statvfs(100 * GIB, readonly=True)},
        )
        self.assertEqual(
            reason,
            "NO-CREATE-BRANCH(minfreespace=1.0GB,ro_nc=1,low=0)",
        )

    def test_missing_xattr_skips_check(self):
        fs = pfs.Mergerfs(name="test", pools=[], mountpoint="/pp")
        with patch.object(os, "getxattr", side_effect=OSError(61, "No data")):
            self.assertIsNone(fs._create_branch_check())

    def test_degraded_includes_create_branch_reason(self):
        pool = SimpleNamespace(
            name="pool",
            mountpoint="/pool1",
            mounted=True,
            bytes=SimpleNamespace(total=100, unavail=0),
        )
        fs = pfs.Mergerfs(name="test", pools=[pool], mountpoint="/pp")
        attrs = xattrs("/a=RW", str(GIB))
        reason = "NO-CREATE-BRANCH(minfreespace=1.0GB,ro_nc=0,low=1)"
        with patch.object(
            os, "getxattr", side_effect=lambda path, key: attrs[key]
        ), patch.object(
            os, "statvfs", side_effect=lambda path: statvfs(0)
        ), patch.object(
            pfs, "run", return_value=SimpleNamespace(stdout="pool\n", stderr="", returncode=0)
        ), patch.object(
            pfs.shutil, "disk_usage", return_value=DiskUsage(100, 0, 100)
        ), patch.object(pfs, "get_zfs_slop", return_value=5):
            self.assertEqual(fs.degraded, [reason])
            self.assertFalse(fs.online)


if __name__ == "__main__":
    unittest.main()
