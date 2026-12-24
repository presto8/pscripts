import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "punar"


TOOL_STUB = '''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

tool = Path(sys.argv[0]).name
args = sys.argv[1:]
with open(os.environ["PUNAR_TEST_LOG"], "a") as log:
    log.write(json.dumps([tool, args]) + "\\n")

validation = (
    (tool == "7z" and args[0] == "t")
    or (tool == "unzip" and args[0] == "-t")
    or (tool == "unrar" and args[0] == "t")
    or (tool == "tar" and args[0] == "tf")
)
if validation:
    sys.exit(2 if Path(args[-1]).name.startswith("corrupt") else 0)

if Path(args[-1]).name.startswith("partial-dir"):
    Path("inner").mkdir(exist_ok=True)
    Path("inner/extracted.txt").write_text("extracted")
    print("simulated corrupt member warning", file=sys.stderr)
    sys.exit(2)

Path("extracted.txt").write_text("extracted")
if Path(args[-1]).name.startswith("partial-corrupt"):
    print("simulated partial corrupt warning", file=sys.stderr)
    sys.exit(2)
'''


class PunarValidationCliTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.bin_dir = self.root / "bin"
        self.bin_dir.mkdir()
        self.log = self.root / "commands.jsonl"

        for tool in ("7z", "unzip", "unrar", "tar"):
            stub = self.bin_dir / tool
            stub.write_text(TOOL_STUB)
            stub.chmod(0o755)

        file_stub = self.bin_dir / "file"
        file_stub.write_text("#!/usr/bin/env python3\nprint('Zip archive data')\n")
        file_stub.chmod(0o755)

        self.env = os.environ.copy()
        self.env["PATH"] = f"{self.bin_dir}{os.pathsep}{self.env['PATH']}"
        self.env["PUNAR_TEST_LOG"] = str(self.log)

    def tearDown(self):
        self.temp_dir.cleanup()

    def run_punar(self, *archive_names, verbose=False, allow_corrupt=False):
        archives = []
        for name in archive_names:
            archive = self.root / name
            archive.write_bytes(b"fixture archive")
            archives.append(str(archive))

        command = [sys.executable, str(SCRIPT)]
        if verbose:
            command.append("--verbose")
        if allow_corrupt:
            command.append("--allow-corrupt")
        result = subprocess.run(
            [*command, *archives],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
        )
        events = [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []
        return result, events

    def test_cli_validates_each_supported_format_before_extracting(self):
        cases = (
            ("valid.zip", "unzip", ["-t"], ["-o"]),
            ("valid.7z", "7z", ["t"], ["x"]),
            ("valid.rar", "unrar", ["t"], ["x"]),
            ("valid.tar.gz", "tar", ["tf"], ["xf"]),
        )

        for name, tool, validation_args, extraction_args in cases:
            with self.subTest(archive=name):
                self.log.unlink(missing_ok=True)
                result, events = self.run_punar(name)
                archive_path = str(self.root / name)

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    events,
                    [
                        [tool, [*validation_args, archive_path]],
                        [tool, [*extraction_args, archive_path]],
                    ],
                )

    def test_cli_skips_corrupt_archive_and_continues_with_later_input(self):
        result, events = self.run_punar("corrupt.zip", "valid.tar")

        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid archive", result.stderr.lower())
        self.assertEqual(
            events,
            [
                ["unzip", ["-t", str(self.root / "corrupt.zip")]],
                ["tar", ["tf", str(self.root / "valid.tar")]],
                ["tar", ["xf", str(self.root / "valid.tar")]],
            ],
        )
        self.assertFalse(any(path.is_dir() and path.name.startswith("corrupt.") for path in self.root.iterdir()))

    def test_verbose_logs_command_boundaries_and_suppresses_debug_by_default(self):
        result, _ = self.run_punar("valid.zip", verbose=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        debug_lines = [line for line in result.stderr.splitlines() if "[PUNAR-DEBUG]" in line]
        self.assertTrue(any("validate start" in line and "'unzip', '-t'" in line for line in debug_lines))
        self.assertTrue(any("validate done" in line for line in debug_lines))
        self.assertTrue(any("extract start" in line and "'unzip', '-o'" in line for line in debug_lines))
        self.assertTrue(any("extract done" in line for line in debug_lines))

        self.log.unlink()
        normal_result, _ = self.run_punar("normal.zip")
        self.assertEqual(normal_result.returncode, 0, normal_result.stderr)
        self.assertNotIn("[PUNAR-DEBUG]", normal_result.stderr)

    def test_cli_validates_extensionless_zip_with_unzip_test_mode(self):
        result, events = self.run_punar("extensionless")
        archive_path = str(self.root / "extensionless")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            events,
            [
                ["unzip", ["-t", archive_path]],
                ["unzip", ["-o", archive_path]],
            ],
        )

    def test_cli_allow_corrupt_extracts_archive_that_fails_validation(self):
        result, events = self.run_punar("corrupt.zip", allow_corrupt=True)
        archive_path = str(self.root / "corrupt.zip")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, [["unzip", ["-o", archive_path]]])
        extracted_dirs = [path for path in self.root.iterdir() if path.is_dir() and path.name.startswith("corrupt.")]
        self.assertEqual(len(extracted_dirs), 1)
        self.assertTrue((extracted_dirs[0] / "extracted.txt").exists())

    def test_cli_allow_corrupt_keeps_partial_output_when_extractor_exits_nonzero(self):
        result, events = self.run_punar("partial-corrupt.zip", allow_corrupt=True)
        archive_path = str(self.root / "partial-corrupt.zip")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("corrupt", result.stderr.lower())
        self.assertEqual(events, [["unzip", ["-o", archive_path]]])
        extracted_dirs = [path for path in self.root.iterdir() if path.is_dir() and path.name.startswith("partial-corrupt.")]
        self.assertEqual(len(extracted_dirs), 1)
        self.assertTrue((extracted_dirs[0] / "extracted.txt").exists())
        log_file = extracted_dirs[0] / "punar-extract.log"
        self.assertTrue(log_file.exists())
        self.assertIn("simulated partial corrupt warning", log_file.read_text())

    def test_cli_allow_corrupt_unwraps_single_outer_dir_and_writes_log(self):
        result, events = self.run_punar("partial-dir.zip", allow_corrupt=True)
        archive_path = str(self.root / "partial-dir.zip")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, [["unzip", ["-o", archive_path]]])
        self.assertFalse(any(path.is_dir() and path.name.startswith("partial-dir.") for path in self.root.iterdir()))
        unwrapped = self.root / "inner"
        self.assertTrue((unwrapped / "extracted.txt").exists())
        log_file = unwrapped / "punar-extract.log"
        self.assertTrue(log_file.exists())
        log_text = log_file.read_text()
        self.assertIn("simulated corrupt member warning", log_text)
        self.assertIn("exit=2", log_text)


if __name__ == "__main__":
    unittest.main()
