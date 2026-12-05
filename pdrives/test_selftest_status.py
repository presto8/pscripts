import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class SelftestStatusTests(unittest.TestCase):
    def parse(self, status):
        return pdrives.parse_selftest_log({
            "power_on_time": {"hours": 1000},
            "ata_smart_self_test_log": {"standard": {"table": [
                {"type": {"value": 2}, "lifetime_hours": 900, "status": status},
                {"type": {"value": 1}, "lifetime_hours": 950, "status": status},
            ]}},
        })

    def test_numeric_success_status_fills_missing_passed_field(self):
        log = self.parse({"value": 0, "string": "Completed without error"})

        self.assertEqual(log, pdrives.SelftestLog(950, True, 900, True))

    def test_numeric_failure_status_fills_missing_passed_field(self):
        log = self.parse({"value": 7, "string": "Completed with read failure"})

        self.assertEqual(log, pdrives.SelftestLog(950, False, 900, False))

    def test_explicit_passed_value_takes_precedence(self):
        log = self.parse({"value": 7, "passed": True})

        self.assertEqual(log, pdrives.SelftestLog(950, True, 900, True))


if __name__ == "__main__":
    unittest.main()
