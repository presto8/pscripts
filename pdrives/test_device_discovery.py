import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class DeviceDiscoveryTests(unittest.TestCase):
    def test_discovers_multi_digit_nvme_and_extended_sd_names(self):
        names = ["nvme10n1", "nvme0n10", "sdaa", "sda", "nvmeXn1", "sda1"]
        with patch.object(pdrives.os, "listdir", return_value=names):
            self.assertEqual(
                list(pdrives.get_drive_paths()),
                ["/dev/nvme10n1", "/dev/nvme0n10", "/dev/sdaa", "/dev/sda"],
            )

    def test_query_filter_recognizes_extended_names(self):
        pdrives.ARGS = SimpleNamespace(query=["sdaa", "nvme10n1"])
        self.assertEqual(list(pdrives.get_drives_query()), ["/dev/sdaa", "/dev/nvme10n1"])


if __name__ == "__main__":
    unittest.main()
