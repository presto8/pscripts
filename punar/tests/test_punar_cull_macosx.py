import importlib.machinery
import importlib.util
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "punar"
SPEC = importlib.util.spec_from_loader(
    "punar_script", importlib.machinery.SourceFileLoader("punar_script", str(SCRIPT))
)
punar = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = punar
SPEC.loader.exec_module(punar)


def parsed_path(root):
    return punar.ParsedPath(
        user_input="archive.zip",
        abspath="/archive.zip",
        extension=".zip",
        basepath="archive",
        extract_command="7z x",
        basedir=str(root),
        extractedpath=str(root),
    )


class CullMacosxDirectoryTests(unittest.TestCase):
    def setUp(self):
        punar.ARGS = Namespace(cull=True)

    def test_removes_macosx_directories_including_empty_and_nested_ones(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "__MACOSX" / "project" / "deep").mkdir(parents=True)
            (root / "__MACOSX" / "project" / "._file").write_text("x")
            (root / "__MACOSX" / "empty").mkdir()
            (root / "project" / "__MACOSX").mkdir(parents=True)
            (root / "project" / "__MACOSX" / "._other").write_text("x")
            (root / "project" / "real.txt").write_text("keep")
            parsed = parsed_path(root)

            punar.cull(parsed)

            self.assertFalse((root / "__MACOSX").exists())
            self.assertFalse((root / "project" / "__MACOSX").exists())
            self.assertEqual((root / "project" / "real.txt").read_text(), "keep")
            self.assertEqual(parsed.culled_count, 2)

    def test_keeps_similarly_named_entries(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "__MACOSX_notes").mkdir()
            (root / "__MACOSX_notes" / "a.txt").write_text("keep")
            (root / "my__MACOSX").write_text("keep")
            parsed = parsed_path(root)

            punar.cull(parsed)

            self.assertTrue((root / "__MACOSX_notes" / "a.txt").exists())
            self.assertTrue((root / "my__MACOSX").exists())
            self.assertEqual(parsed.culled_count, 0)

    def test_only_paths_inside_the_extraction_are_considered(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "__MACOSX" / "extracted"
            root.mkdir(parents=True)
            (root / "real.txt").write_text("keep")
            parsed = parsed_path(root)

            punar.cull(parsed)

            self.assertEqual((root / "real.txt").read_text(), "keep")
            self.assertEqual(parsed.culled_count, 0)

    def test_wrapper_directory_is_unwrapped_after_culling_macosx(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            extracted = base / "archive.tmp"
            (extracted / "project").mkdir(parents=True)
            (extracted / "project" / "real.txt").write_text("keep")
            (extracted / "__MACOSX" / "project").mkdir(parents=True)
            (extracted / "__MACOSX" / "project" / "._real.txt").write_text("x")
            parsed = parsed_path(base)

            def fake_extract(p):
                p.extractedpath = str(extracted)

            with patch.object(punar, "parse_path", return_value=parsed), patch.object(
                punar, "validate_archive", return_value=True
            ), patch.object(punar, "extract_to_temp", side_effect=fake_extract):
                result = punar.extract_archive("archive.zip")

            self.assertEqual(result.finaldir, "project")
            self.assertEqual(result.filecount, 1)
            self.assertEqual((base / "project" / "real.txt").read_text(), "keep")
            self.assertFalse(extracted.exists())

    def test_does_nothing_without_cull_flag(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "__MACOSX").mkdir()
            punar.ARGS = Namespace(cull=False)

            punar.cull(parsed_path(root))

            self.assertTrue((root / "__MACOSX").exists())


if __name__ == "__main__":
    unittest.main()
