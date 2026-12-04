import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class AlertModelTests(unittest.TestCase):
    def test_alert_generation_is_list_valued_and_does_not_mutate_drive(self):
        pdrives.ARGS = SimpleNamespace(selftest_short_overdue_days=2, selftest_long_overdue_days=28)
        original_alerts = ["16-pending-sectors"]
        drive = pdrives.DriveInfo(
            name="sda", path="/dev/sda", model="Model", serial="serial",
            capacity_bytes=1, hours=100, temp_c=30,
            failing_smart_attributes=original_alerts, partitions=[], labels="", fstypes="",
            selftest=None, nvmhealth=None, badblocks_running=None, type=None,
        )

        alerts = pdrives.format_alert(drive)

        self.assertEqual(alerts, ["16-pending-sectors"])
        self.assertIsInstance(alerts, list)
        self.assertEqual(original_alerts, ["16-pending-sectors"])
        self.assertEqual(pdrives.format_status(drive, alerts), "FAILING")

        analysis = pdrives.DriveAnalysis(drive, 0.1, 0.0, alerts, "FAILING", "!")
        self.assertEqual(analysis.display["alerts"], "16-pending-sectors")


if __name__ == "__main__":
    unittest.main()
