import importlib.machinery
import importlib.util
import os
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


class FailedExtractionTests(unittest.TestCase):
    def test_removes_partial_output_and_reraises_extractor_failure(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            parsed = punar.ParsedPath(
                user_input="archive.zip",
                abspath="/archive.zip",
                extension=".zip",
                basepath="archive",
                extract_command="7z x",
                basedir=temp_dir,
            )
            created_directories = []
            make_directory = os.makedirs

            def record_makedirs(path):
                created_directories.append(path)
                make_directory(path)

            failure = RuntimeError("extract failed")
            with patch.object(punar.os, "makedirs", side_effect=record_makedirs), patch.object(
                punar.subprocess, "check_output", side_effect=failure
            ):
                with self.assertRaisesRegex(RuntimeError, "extract failed"):
                    punar.extract_to_temp(parsed)

            self.assertEqual(len(created_directories), 1)
            self.assertFalse(os.path.exists(created_directories[0]))
            self.assertIsNone(parsed.extractedpath)


if __name__ == "__main__":
    unittest.main()
