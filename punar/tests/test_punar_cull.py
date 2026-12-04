import importlib.machinery
import importlib.util
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "punar"
SPEC = importlib.util.spec_from_loader(
    "punar_script", importlib.machinery.SourceFileLoader("punar_script", str(SCRIPT))
)
punar = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = punar
SPEC.loader.exec_module(punar)


class CullTests(unittest.TestCase):
    def test_culls_exact_names_and_macosx_contents_only(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            names = ["desktop.ini", "Thumbs.db", ".DS_Store", "ini", ".DS", "mydesktop.ini.bak"]
            for name in names:
                (root / name).write_text("metadata")
            macosx_file = root / "__MACOSX" / "nested" / "resource"
            macosx_file.parent.mkdir(parents=True)
            macosx_file.write_text("metadata")

            punar.ARGS = Namespace(cull=True)
            parsed = punar.ParsedPath(
                user_input="archive.zip",
                abspath="/archive.zip",
                extension=".zip",
                basepath="archive",
                extract_command="7z x",
                basedir=temp_dir,
                extractedpath=temp_dir,
            )

            punar.cull(parsed)

            self.assertEqual(parsed.culled_count, 4)
            self.assertEqual(
                {name for name in names if (root / name).exists()},
                {"ini", ".DS", "mydesktop.ini.bak"},
            )
            self.assertFalse(macosx_file.exists())


if __name__ == "__main__":
    unittest.main()
