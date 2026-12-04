import importlib.util
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest


SCRIPT = Path(__file__).with_name("pdrives")
SPEC = importlib.util.spec_from_loader("pdrives_script", SourceFileLoader("pdrives_script", str(SCRIPT)))
pdrives = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pdrives)


class RoutineTestsTests(unittest.TestCase):
    def test_routine_and_test_flags_start_selftests_once(self):
        pdrives.ARGS = SimpleNamespace(query=[], routine=True, test=True, badblocks=False, raw=False, debug=False)
        drive = object()
        analysis = SimpleNamespace(match=lambda *query: True)
        with patch.object(pdrives, "get_drive_info_parallel", return_value=[drive]), \
             patch.object(pdrives, "analyze_drive_info", return_value=analysis), \
             patch.object(pdrives, "do_routine_tasks") as routine, \
             patch.object(pdrives, "do_self_tests") as selftests, \
             patch.object(pdrives, "display_status"):
            pdrives.main()

        routine.assert_called_once_with([analysis])
        selftests.assert_not_called()


if __name__ == "__main__":
    unittest.main()
