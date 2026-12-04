import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class BadblocksStatusTests(unittest.TestCase):
    def test_running_scan_with_empty_log_has_no_progress_not_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "badblocks.log"
            log.write_text("")
            process = SimpleNamespace(returncode=0, stdout="123 badblocks -n -s /dev/sda\n")
            with patch.object(pdrives, "BADBLOCKS_LOG_TEMPLATE", str(log)), \
                 patch.object(pdrives.subprocess, "run", return_value=process):
                self.assertEqual(pdrives.badblocks_running("sda"), "")

    def test_device_names_are_matched_as_whole_arguments(self):
        process = SimpleNamespace(returncode=0, stdout="123 badblocks -n -s /dev/sdaa\n")
        with patch.object(pdrives.subprocess, "run", return_value=process):
            self.assertIsNone(pdrives.badblocks_running("sda"))

    def test_running_scan_without_progress_is_not_started_again(self):
        analysis = SimpleNamespace(
            info=SimpleNamespace(name="sda", path="/dev/sda", badblocks_running=""),
            print=Mock(),
        )
        with patch.object(pdrives.subprocess, "Popen") as popen:
            pdrives.run_badblocks(analysis)

        popen.assert_not_called()
        analysis.print.assert_called_once_with("badblocks already running")


if __name__ == "__main__":
    unittest.main()
