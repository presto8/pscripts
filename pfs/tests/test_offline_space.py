import importlib.util
import sys
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import PropertyMock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "pfs"
LOADER = SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("pfs_script", LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pfs
SPEC.loader.exec_module(pfs)


class OfflineSpaceTests(unittest.TestCase):
    def test_offline_filesystem_has_zero_byte_stats(self):
        fs = pfs.Mergerfs(name="test", pools=[], mountpoint="/mnt/test")

        with patch.object(pfs.Mergerfs, "mounted", new_callable=PropertyMock, return_value=False):
            stats = fs.bytes

        self.assertEqual((stats.total, stats.used, stats.avail, stats.unavail), (0, 0, 0, 0))

    def test_free_space_planner_handles_offline_filesystem(self):
        fs = pfs.Mergerfs(name="test", pools=[], mountpoint="/mnt/test")

        with patch.object(pfs.Mergerfs, "mounted", new_callable=PropertyMock, return_value=False):
            with patch("builtins.print"):
                pfs.delete_until_free(fs, 1)


if __name__ == "__main__":
    unittest.main()
