import importlib.machinery
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "punar"
SPEC = importlib.util.spec_from_loader(
    "punar_script", importlib.machinery.SourceFileLoader("punar_script", str(SCRIPT))
)
punar = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = punar
SPEC.loader.exec_module(punar)


def parsed_path(basedir, extractedpath):
    return punar.ParsedPath(
        user_input="archive.zip",
        abspath="/archive.zip",
        extension=".zip",
        basepath="archive",
        extract_command="7z x",
        basedir=str(basedir),
        extractedpath=str(extractedpath),
    )


class OuterDirectoryCheckTests(unittest.TestCase):
    def test_single_file_is_not_treated_as_a_wrapper_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "extracted"
            root.mkdir()
            (root / "document.txt").write_text("contents")
            parsed = parsed_path(temp_dir, root)

            punar.outer_dir_check(parsed)

            self.assertEqual(parsed.extractedpath, str(root))
            self.assertEqual(punar.get_file_count(parsed.extractedpath), 1)
            self.assertEqual((root / "document.txt").read_text(), "contents")

    def test_single_directory_is_still_unwrapped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "extracted"
            nested = root / "wrapper"
            nested.mkdir(parents=True)
            (nested / "document.txt").write_text("contents")
            parsed = parsed_path(temp_dir, root)

            punar.outer_dir_check(parsed)

            self.assertEqual(parsed.extractedpath, str(Path(temp_dir) / "wrapper"))
            self.assertEqual(punar.get_file_count(parsed.extractedpath), 1)


if __name__ == "__main__":
    unittest.main()
