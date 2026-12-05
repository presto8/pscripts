import importlib.util
import sys
import unittest
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from io import StringIO
from pathlib import Path
from types import SimpleNamespace


SCRIPT = Path(__file__).resolve().parents[1] / "pfs"
LOADER = SourceFileLoader("pfs_script", str(SCRIPT))
SPEC = importlib.util.spec_from_loader("pfs_script", LOADER)
pfs = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = pfs
SPEC.loader.exec_module(pfs)


class ListCommandTests(unittest.TestCase):
    def test_list_prints_each_pool(self):
        pools = ["Pool(tank mounted on /tank)", "Pool(backup NOT_MOUNTED)"]
        work = pfs.Work(SimpleNamespace(pools=pools))
        output = StringIO()

        with redirect_stdout(output):
            work.list()

        self.assertEqual(output.getvalue().splitlines(), pools)


if __name__ == "__main__":
    unittest.main()
