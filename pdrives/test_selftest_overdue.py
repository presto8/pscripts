import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class SelftestOverdueTests(unittest.TestCase):
    def test_pre_wrap_extended_test_is_not_moved_into_the_future(self):
        data = {
            "power_on_time": {"hours": 69057},
            "ata_smart_self_test_log": {"standard": {"table": [
                {"type": {"value": 2}, "lifetime_hours": 65302, "status": {"passed": True}},
                {"type": {"value": 1}, "lifetime_hours": 65285, "status": {"passed": True}},
            ]}},
        }

        self.assertEqual(
            pdrives.parse_selftest_log(data),
            pdrives.SelftestLog(65285, True, 65302, True),
        )

    def test_post_wrap_test_hours_are_unwrapped(self):
        data = {
            "power_on_time": {"hours": 69057},
            "ata_smart_self_test_log": {"standard": {"table": [
                {"type": {"value": 2}, "lifetime_hours": 1000, "status": {"passed": True}},
            ]}},
        }

        self.assertEqual(pdrives.parse_selftest_log(data).long_last_hours, 66536)

    def test_both_overdue_test_types_are_reported(self):
        pdrives.ARGS = SimpleNamespace(selftest_short_overdue_days=2, selftest_long_overdue_days=28)
        log = pdrives.SelftestLog(
            short_last_hours=65285, short_last_passed=True,
            long_last_hours=65302, long_last_passed=True,
        )
        drive = pdrives.DriveInfo(
            name="sda", path="/dev/sda", model="Model", serial="serial",
            capacity_bytes=1, hours=69057, temp_c=30,
            failing_smart_attributes=[], partitions=[], labels="", fstypes="",
            selftest=pdrives.AtaSelfTest(0, 0, log, 0), nvmhealth=None,
            badblocks_running=None, type=None,
        )

        self.assertEqual(
            pdrives.format_alert(drive),
            ["short-selftest-overdue", "long-selftest-overdue"],
        )


if __name__ == "__main__":
    unittest.main()
