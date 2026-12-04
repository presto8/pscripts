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


class MissingTemperatureTests(unittest.TestCase):
    def make_smartctl_response(self, temperature_marker=None):
        response = {
            "smartctl": {"messages": [], "exit_status": 0},
            "model_name": "Test disk",
            "serial_number": "serial",
            "user_capacity": {"bytes": 1000},
            "power_on_time": {"hours": 100},
        }
        if temperature_marker is not None:
            response["temperature"] = temperature_marker
        return response

    def get_info(self, response):
        pdrives.ARGS = SimpleNamespace(debug=False)
        with patch.object(pdrives, "run_smartctl", return_value=response), \
             patch.object(pdrives, "run_lsblk", return_value={"blockdevices": [{"name": "sda"}]}), \
             patch.object(pdrives, "badblocks_running", return_value=None):
            return pdrives.get_drive_info("/dev/sda")

    def test_drive_without_temperature_sensor_is_still_discovered(self):
        info = self.get_info(self.make_smartctl_response())

        self.assertIsNotNone(info)
        self.assertIsNone(info.temp_c)

    def test_temperature_is_retained_when_available(self):
        info = self.get_info(self.make_smartctl_response({"current": 37}))

        self.assertEqual(info.temp_c, 37)


if __name__ == "__main__":
    unittest.main()
