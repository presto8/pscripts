import importlib.machinery
import importlib.util
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path


BUMP_PATH = Path(__file__).resolve().parent.parent / "bump"
_loader = importlib.machinery.SourceFileLoader("bump_script", str(BUMP_PATH))
_spec = importlib.util.spec_from_loader("bump_script", _loader)
assert _spec is not None
bump = importlib.util.module_from_spec(_spec)
_loader.exec_module(bump)


class BumpTests(unittest.TestCase):
    def test_next_version_rollover(self):
        self.assertEqual(bump.next_version("2025.8.24", today=date(2026, 12, 27)), "2026.12.27")
        self.assertEqual(bump.next_version("2026.12.26.3", today=date(2026, 12, 27)), "2026.12.27")

    def test_next_version_same_day(self):
        today = date(2026, 12, 27)
        self.assertEqual(bump.next_version("2026.12.27", today=today), "2026.12.27.1")
        self.assertEqual(bump.next_version("2026.12.27.1", today=today), "2026.12.27.2")
        self.assertEqual(bump.next_version("2026.12.27.9", today=today), "2026.12.27.10")

    def test_next_version_rejects_future_and_invalid(self):
        with self.assertRaisesRegex(ValueError, "ahead of today"):
            bump.next_version("2026.12.28", today=date(2026, 12, 27))
        for bad in ("1.2", "2026-12-27", "2026.01.05", ""):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "unsupported version"):
                    bump.next_version(bad, today=date(2026, 12, 27))

    def test_write_version_writes_single_line_with_trailing_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            version_file = Path(tmp) / "VERSION"
            version_file.write_text("2026.12.26\n", encoding="utf-8")

            old = bump.write_version("2026.12.27", path=version_file)
            self.assertEqual(old, "2026.12.26")
            self.assertEqual(version_file.read_text(encoding="utf-8"), "2026.12.27\n")

    def test_dry_run_and_no_git_do_not_modify_version_on_dry_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            version_file = Path(tmp) / "VERSION"
            version_file.write_text("2026.12.26\n", encoding="utf-8")

            out = io.StringIO()
            with redirect_stdout(out):
                rc = bump.main(["-n", "--no-git"], version_path=version_file, today=date(2026, 12, 27))

            self.assertEqual(rc, 0)
            self.assertIn("2026.12.26 -> 2026.12.27", out.getvalue())
            self.assertEqual(version_file.read_text(encoding="utf-8"), "2026.12.26\n")

            out = io.StringIO()
            with redirect_stdout(out):
                rc = bump.main(["--no-git"], version_path=version_file, today=date(2026, 12, 27))

            self.assertEqual(rc, 0)
            self.assertEqual(version_file.read_text(encoding="utf-8"), "2026.12.27\n")


if __name__ == "__main__":
    unittest.main()
