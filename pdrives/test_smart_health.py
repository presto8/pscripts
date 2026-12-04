import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class SmartHealthTests(unittest.TestCase):
    def test_smart_status_failure_is_alerted_and_critical(self):
        data = {
            "smart_status": {"passed": False},
            "smartctl": {"exit_status": 0},
            "ata_smart_attributes": {"table": []},
        }

        alerts = pdrives.get_failing_smart_attributes(data)

        self.assertIn("smart-status-failed", alerts)
        self.assertEqual(pdrives.format_status(SimpleNamespace(), alerts), "FAILING")

    def test_smartctl_failure_bits_are_used_without_smart_status_object(self):
        data = {"smartctl": {"exit_status": 0x8}, "ata_smart_attributes": {"table": []}}

        self.assertEqual(pdrives.get_failing_smart_attributes(data), ["smart-status-failed"])

    def test_unrelated_smartctl_error_bit_is_not_a_health_failure(self):
        data = {"smartctl": {"exit_status": 0x4}, "ata_smart_attributes": {"table": []}}

        self.assertEqual(pdrives.get_failing_smart_attributes(data), [])


if __name__ == "__main__":
    unittest.main()
