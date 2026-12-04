import importlib.machinery
import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "punar"
SPEC = importlib.util.spec_from_loader(
    "punar_script", importlib.machinery.SourceFileLoader("punar_script", str(SCRIPT))
)
punar = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = punar
SPEC.loader.exec_module(punar)


class ZipExtractionTests(unittest.TestCase):
    def test_zip_extraction_does_not_buffer_output_or_wait_for_input(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = Path(temp_dir) / "archive.zip"
            archive.touch()
            parsed = punar.parse_path(str(archive))
            self.assertEqual(parsed.extract_command, "7z x -y")

            with patch.object(punar.subprocess, "run") as run:
                punar.extract_to_temp(parsed)

            run.assert_called_once_with(
                ["7z", "x", "-y", str(archive)],
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )

    def test_magic_detected_zip_uses_unzip_overwrite_flag(self):
        result = type("Result", (), {"stdout": b"Zip archive data"})()
        with patch.object(punar.subprocess, "run", return_value=result):
            parsed = punar.parse_path("archive.data")

        self.assertEqual(parsed.extract_command, "unzip -o")


if __name__ == "__main__":
    unittest.main()
