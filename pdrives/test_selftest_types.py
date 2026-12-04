import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class SelftestTypeTests(unittest.TestCase):
    def test_conveyance_test_is_not_mistaken_for_extended_test(self):
        data = {
            "power_on_time": {"hours": 1000},
            "ata_smart_self_test_log": {"standard": {"table": [
                {"type": {"value": 3}, "lifetime_hours": 990, "status": {"passed": False}},
                {"type": {"value": 2}, "lifetime_hours": 900, "status": {"passed": True}},
                {"type": {"value": 1}, "lifetime_hours": 950, "status": {"passed": True}},
            ]}},
        }

        self.assertEqual(
            pdrives.parse_selftest_log(data),
            pdrives.SelftestLog(950, True, 900, True),
        )


if __name__ == "__main__":
    unittest.main()
