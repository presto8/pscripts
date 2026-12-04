import importlib.machinery
import importlib.util
import io
import sys
import unittest
from argparse import Namespace
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "punar"
SPEC = importlib.util.spec_from_loader(
    "punar_script", importlib.machinery.SourceFileLoader("punar_script", str(SCRIPT))
)
punar = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = punar
SPEC.loader.exec_module(punar)


class UnsupportedArchiveTests(unittest.TestCase):
    def test_unknown_type_returns_failure_without_raising(self):
        error = io.StringIO()
        with patch.object(punar, "parse_path", return_value=None), redirect_stderr(error):
            result = punar.extract_archive("unknown.bin")

        self.assertIsNone(result)
        self.assertIn("unsupported archive: unknown.bin", error.getvalue())

    def test_main_continues_after_an_unsupported_archive_and_returns_failure(self):
        successful_result = punar.ExtractArchiveResult("known", 1)
        with patch.object(punar, "extract_archive", side_effect=[None, successful_result]) as extract:
            punar.ARGS = Namespace(archives=["unknown.bin", "known.zip"], rm=False)
            result = punar.main()

        self.assertEqual(result, 1)
        self.assertEqual(extract.call_count, 2)


if __name__ == "__main__":
    unittest.main()
