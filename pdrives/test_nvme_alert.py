import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class NvmeAlertTests(unittest.TestCase):
    def test_available_spare_alert_includes_percentage(self):
        pdrives.ARGS = SimpleNamespace(selftest_short_overdue_days=2, selftest_long_overdue_days=28)
        drive = SimpleNamespace(
            failing_smart_attributes=[], selftest=None,
            nvmhealth=pdrives.NvmHealth(available_spare=92),
            badblocks_running=None, fstypes="", labels="",
        )

        self.assertEqual(pdrives.format_alert(drive), ["available-spare-92%"])


if __name__ == "__main__":
    unittest.main()
