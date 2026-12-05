import importlib.util
import sys
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "pfs"
LOADER = SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("pfs_script", LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pfs
SPEC.loader.exec_module(pfs)


class ReadonlySpaceAccountingTests(unittest.TestCase):
    def test_merge_free_space_is_not_subtracted_twice(self):
        pool = SimpleNamespace(bytes=SimpleNamespace(unavail=100))
        fs = pfs.Mergerfs(name="media", pools=[pool], mountpoint="/mnt/media")

        with patch.object(pfs.Mergerfs, "mounted", new_callable=PropertyMock, return_value=True):
            with patch.object(pfs.shutil, "disk_usage", return_value=(1000, 500, 300)):
                stats = fs.bytes

        self.assertEqual(stats.avail, 300)
        self.assertEqual(stats.unavail, 100)


if __name__ == "__main__":
    unittest.main()
