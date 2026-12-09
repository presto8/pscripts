import configparser
import importlib.util
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "pfs"
LOADER = SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("pfs_script", LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pfs
SPEC.loader.exec_module(pfs)


class ConfigSafetyTests(unittest.TestCase):
    def test_missing_config_file_raises_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.conf"
            with self.assertRaisesRegex(pfs.Fail, "unable to read config file"):
                pfs.read_config(missing)

    def test_optional_config_values_use_defaults(self):
        config = configparser.ConfigParser(delimiters=["="])
        config.read_string("[media]\nmountpoint=/mnt/media\npools=tank\n")

        with patch.object(pfs, "Pool", return_value=object()):
            fs = next(pfs.config_to_mergerfs(config))

        self.assertIsNone(fs.warn_low_gb)
        self.assertIsNone(fs.warn_days_without_snapshot)
        self.assertEqual(fs.zfs_slop, 5)

    def test_missing_post_mount_action_does_not_run_a_command(self):
        fs = pfs.Mergerfs(name="media", pools=[], mountpoint="/mnt/media", actions={"post_mount": None})

        with patch.object(pfs, "run") as run:
            fs.do_action("post_mount")

        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
