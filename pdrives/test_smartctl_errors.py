import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import contextlib
import io
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class SmartctlErrorTests(unittest.TestCase):
    def test_invalid_json_after_retries_raises_with_diagnostic(self):
        completed = SimpleNamespace(stdout=b"not-json", stderr=b"device timed out")
        with patch.object(pdrives, "maybe_root", side_effect=lambda command: command), \
             patch.object(pdrives.subprocess, "run", return_value=completed) as run:
            with self.assertRaisesRegex(pdrives.Fail, "device timed out"):
                pdrives.run_smartctl("-a", "/dev/sda", retries=2)
        self.assertEqual(run.call_count, 2)

    def test_incomplete_json_response_skips_drive_with_message(self):
        output = io.StringIO()
        with patch.object(pdrives, "run_smartctl", return_value={}), contextlib.redirect_stdout(output):
            self.assertIsNone(pdrives.get_drive_info("/dev/sda"))
        self.assertIn("unable to read drive info", output.getvalue())


if __name__ == "__main__":
    unittest.main()
