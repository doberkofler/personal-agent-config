"""Verify that every required quality check can block a change."""

import io
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import PackageNotFoundError
from unittest.mock import patch

from scripts import run_tests, verify_python


class QualityTests(unittest.TestCase):
    def test_missing_tool_blocks_verification(self) -> None:
        with patch.object(verify_python, "version", side_effect=PackageNotFoundError), redirect_stderr(io.StringIO()):
            self.assertNotEqual(0, verify_python.main())

    def test_failure_stops_at_each_required_check(self) -> None:
        checks = (
            ("ruff", "format", "--check", "."),
            ("ruff", "check", "."),
            ("mypy", "--no-incremental", "."),
            ("coverage", "erase"),
            ("coverage", "run", "-m", "scripts.run_tests"),
            ("coverage", "report"),
        )
        for index, check in enumerate(checks):
            with (
                self.subTest(check=check),
                patch.object(verify_python, "_check_versions", return_value=True),
                patch.object(subprocess, "run") as run,
                redirect_stdout(io.StringIO()),
            ):
                run.side_effect = [subprocess.CompletedProcess([], 0)] * index + [subprocess.CompletedProcess([], 2)]
                self.assertEqual(2, verify_python.main())
                self.assertEqual(index + 1, run.call_count)
                self.assertEqual(list(check), run.call_args.args[0][2:])

    def test_empty_skipped_and_failed_suites_block_verification(self) -> None:
        def skipped() -> None:
            self.skipTest("required test unavailable")

        def failed() -> None:
            self.fail("deliberate test failure")

        for case in (None, skipped, failed):
            suite = unittest.TestSuite()
            if case is not None:
                suite.addTest(unittest.FunctionTestCase(case))
            with (
                self.subTest(case=case),
                patch.object(unittest.defaultTestLoader, "discover", return_value=suite),
                redirect_stderr(io.StringIO()),
            ):
                self.assertNotEqual(0, run_tests.main())
