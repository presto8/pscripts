import importlib.util
import sys
import unittest
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "pfs"
LOADER = SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("pfs_script", LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pfs
SPEC.loader.exec_module(pfs)


class MountFailureTests(unittest.TestCase):
    def test_mergerfs_command_failure_is_reported(self):
        pool = SimpleNamespace(mounted=True, mountpoint_with_branchmode="/pool")
        fs = pfs.Mergerfs(
            name="media",
            pools=[pool],
            mountpoint="/mnt/media",
            mergerfs_options={},
        )
        result = SimpleNamespace(returncode=1, stderr="mount failed", stdout="")

        with patch.object(pfs.Mergerfs, "mounted", new_callable=PropertyMock, return_value=False):
            with patch.object(pfs, "run", return_value=result):
                with patch("builtins.print"):
                    with self.assertRaisesRegex(pfs.Fail, "mergerfs mount failed: mount failed"):
                        fs._mount_mergerfs()

    def test_mount_does_not_run_post_actions_if_mountpoint_is_absent(self):
        fs = pfs.Mergerfs(name="media", pools=[], mountpoint="/mnt/media", mergerfs_options={})

        with patch.object(pfs.Mergerfs, "mounted", new_callable=PropertyMock, return_value=False):
            with patch.object(fs, "_mount_pools"):
                with patch.object(fs, "_mount_mergerfs"):
                    with patch.object(fs, "do_action") as do_action:
                        with patch.object(fs, "enable_linger") as enable_linger:
                            self.assertFalse(fs.mount())

        do_action.assert_not_called()
        enable_linger.assert_not_called()

    def test_work_does_not_claim_failed_mount_or_set_slop(self):
        fs = SimpleNamespace(mounted=False, mount=Mock(return_value=False), set_zfs_slop=Mock())
        work = pfs.Work(fs)
        output = StringIO()

        with redirect_stdout(output):
            work.mount()

        self.assertIn("mount failed:", output.getvalue())
        fs.set_zfs_slop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
