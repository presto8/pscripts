import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class NvmeHealthTests(unittest.TestCase):
    def make_drive(self, health):
        return SimpleNamespace(
            failing_smart_attributes=[], selftest=None, nvmhealth=health,
            badblocks_running=None, fstypes="", labels="",
        )

    def test_critical_warning_media_errors_and_wear_are_reported(self):
        data = {"nvme_smart_health_information_log": {
            "available_spare": 100,
            "critical_warning": 1,
            "media_errors": 7,
            "percentage_used": 105,
        }}

        health = pdrives.get_nvmhealth(data)

        self.assertEqual(pdrives.format_alert(self.make_drive(health)), [
            "nvme-critical-warning-1",
            "nvme-media-errors-7",
            "nvme-percentage-used-105%",
        ])

    def test_healthy_nvme_does_not_add_health_alerts(self):
        data = {"nvme_smart_health_information_log": {
            "available_spare": 100,
            "critical_warning": 0,
            "media_errors": 0,
            "percentage_used": 99,
        }}

        health = pdrives.get_nvmhealth(data)

        self.assertEqual(pdrives.format_alert(self.make_drive(health)), [])

    def test_missing_optional_nvme_fields_use_safe_defaults(self):
        health = pdrives.get_nvmhealth({"nvme_smart_health_information_log": {"available_spare": 100}})

        self.assertEqual(health, pdrives.NvmHealth(available_spare=100))


if __name__ == "__main__":
    unittest.main()
