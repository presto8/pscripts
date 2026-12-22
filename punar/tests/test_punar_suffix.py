import importlib.machinery
import importlib.util
import sys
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


class ParsePathSuffixTests(unittest.TestCase):
    def test_removes_only_the_recognized_compound_suffix(self):
        parsed = punar.parse_path("clip.tar.gz")

        self.assertEqual(parsed.extension, ".tar.gz")
        self.assertEqual(parsed.basepath, "clip")

    def test_magic_detected_archive_keeps_its_stem(self):
        with patch.object(punar.subprocess, "run", return_value=type("Result", (), {"stdout": b"Zip archive data"})()):
            parsed = punar.parse_path("clip.data")

        self.assertEqual(parsed.basepath, "clip")
        self.assertEqual(parsed.extension, ".data")
        self.assertEqual(parsed.extract_command, "unzip -o")


if __name__ == "__main__":
    unittest.main()
