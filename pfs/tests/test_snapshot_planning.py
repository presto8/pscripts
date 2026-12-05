import importlib.util
from importlib.machinery import SourceFileLoader
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "pfs"
LOADER = SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("pfs_script", LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pfs
SPEC.loader.exec_module(pfs)


class SnapshotPlanningTests(unittest.TestCase):
    def test_get_snapshots_replaces_previous_results(self):
        pool = pfs.Pool.__new__(pfs.Pool)
        pool.pool = "tank"
        pool.dataset = None
        pool.snapshots = [SimpleNamespace(name="stale")]
        output = "tank/data@zfs-auto-snap_daily-2023-11-14-0000\t10\t1700000000\n"

        with patch.object(pfs, "run", return_value=SimpleNamespace(stdout=output)):
            first = pool.get_snapshots()
            second = pool.get_snapshots()

        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0].name, "tank/data@zfs-auto-snap_daily-2023-11-14-0000")

    def test_delete_oldest_snapshots_handles_no_snapshots(self):
        pool = SimpleNamespace(snapshots=[], get_snapshots=lambda: [])
        self.assertEqual(pfs.delete_oldest_snapshots([pool]), 0)

    def test_delete_until_free_stops_after_all_generations(self):
        fs = SimpleNamespace(
            bytes=SimpleNamespace(avail=0),
            pools=[object()],
            snapshot_generations=[object(), object()],
        )

        with patch.object(pfs, "delete_oldest_snapshots", return_value=1) as delete:
            with patch("builtins.print") as output:
                pfs.delete_until_free(fs, 1)

        self.assertEqual(delete.call_count, 2)
        self.assertIn("unable to reach target", " ".join(str(call) for call in output.call_args_list))


if __name__ == "__main__":
    unittest.main()
