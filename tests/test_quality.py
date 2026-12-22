"""Verify that every required quality check can block a change."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from unittest.mock import patch

from scripts import run_tests, verify
from tests.harness import REPO_ROOT


class QualityTests(unittest.TestCase):
    def test_missing_tool_blocks_verification(self) -> None:
        with (
            patch.object(verify, "version", side_effect=PackageNotFoundError),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertNotEqual(0, verify.main())

    def test_failure_stops_at_each_required_check(self) -> None:
        benchmark = (
            "scripts.benchmark_config",
            "check",
            "--report-json",
            str(verify.BASELINE_DIR / "report.json"),
            "--report-markdown",
            str(verify.BASELINE_DIR / "report.md"),
        )
        checks = (
            benchmark,
            ("coverage", "erase"),
            ("ruff", "format", "--check", "."),
            ("ruff", "check", "."),
            ("mypy", "--no-incremental", "."),
            ("coverage", "run", "-m", "scripts.run_tests"),
            ("coverage", "report", "--format=total"),
        )
        clear = {"BASELINE_COMPARISON_REF": "", "BASELINE_COMMIT": "", "BASELINE_RUN_URL": ""}
        for index, check in enumerate(checks):
            with (
                self.subTest(check=check),
                patch.dict(os.environ, clear),
                patch.object(verify, "_check_versions", return_value=True),
                patch.object(subprocess, "run") as run,
                redirect_stdout(io.StringIO()),
            ):
                run.side_effect = [subprocess.CompletedProcess([], 0)] * index + [subprocess.CompletedProcess([], 2)]
                self.assertEqual(2, verify.main())
                self.assertEqual(index + 1, run.call_count)
                self.assertEqual(list(check), run.call_args.args[0][2:])

    def test_benchmark_check_receives_ci_context(self) -> None:
        env = {
            "BASELINE_COMPARISON_REF": "abc123",
            "BASELINE_COMMIT": "def456",
            "BASELINE_RUN_URL": "https://example.invalid/run/1",
        }
        with patch.dict(os.environ, env), patch.object(subprocess, "run") as run, redirect_stdout(io.StringIO()):
            run.side_effect = [subprocess.CompletedProcess([], 2)]
            self.assertEqual(2, verify.main())
            args = list(run.call_args.args[0][2:])
        self.assertIn("abc123", args)
        self.assertIn("def456", args)
        self.assertIn("https://example.invalid/run/1", args)
        self.assertEqual(args[args.index("--comparison-ref") + 1], "abc123")
        self.assertEqual(args[args.index("--commit") + 1], "def456")
        self.assertEqual(args[args.index("--run-url") + 1], "https://example.invalid/run/1")

    def test_success_summary_and_detailed_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            baseline_dir = Path(tmp)
            report = {
                "status": "passed",
                "deltas": {
                    "global_rules": {"bytes_after": 57538, "bytes_delta": 0},
                    "skill_metadata": {"bytes_after": 2574, "bytes_delta": 0},
                },
            }
            (baseline_dir / "report.json").write_text(json.dumps(report), encoding="utf-8")
            results = [
                subprocess.CompletedProcess([], 0, stdout="report", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="65 files already formatted", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="All checks passed!", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="Success: no issues found in 23 source files", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="Ran 113 tests in 1.000s\nOK", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="85.86\n", stderr=""),
                subprocess.CompletedProcess([], 0, stdout="Name Stmts Miss Cover\nTOTAL 100 10 85.86%", stderr=""),
            ]
            env = {
                "BASELINE_COMMIT": "38568e5abcdef",
                "BASELINE_COMPARISON_REF": "38568e5abcdef",
                "VERIFY_BRANCH": "main",
                "VERIFY_DIRTY": "1",
            }
            with (
                patch.dict(os.environ, env),
                patch.object(verify, "BASELINE_DIR", baseline_dir),
                patch.object(verify, "_check_versions", return_value=True),
                patch.object(subprocess, "run", side_effect=results),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(0, verify.main(["--verbose", "--coverage", "--no-color"]))
        rendered = output.getvalue()
        self.assertIn("main", rendered)
        self.assertIn("38568e5", rendered)
        self.assertIn("Working tree (modified)", rendered)
        self.assertIn("7/7 checks", rendered)
        self.assertIn("113 tests", rendered)
        self.assertIn("Global rules", rendered)
        self.assertIn("85.86% coverage", rendered)
        self.assertIn("TOTAL 100 10 85.86%", rendered)

    def test_git_hooks_stop_staged_and_outgoing_regressions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            repo.mkdir()
            shutil.copytree(REPO_ROOT / ".githooks", repo / ".githooks")
            (repo / "file.txt").write_text("baseline\n", encoding="utf-8")
            fake_python = repo / ".venv-quality" / "bin" / "python"
            fake_python.parent.mkdir(parents=True)
            fake_python.write_text("#!/bin/sh\necho 'fake verification failure' >&2\nexit 9\n", encoding="utf-8")
            fake_python.chmod(0o755)
            git_bin = shutil.which("git") or "git"

            def git(*args: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(  # noqa: S603 - Fixed Git test operations in a disposable repository.
                    [git_bin, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                    cwd=repo,
                    capture_output=True,
                    text=True,
                    check=False,
                )

            self.assertEqual(0, git("init", "-q", "-b", "main").returncode)
            self.assertEqual(0, git("add", "file.txt", ".githooks").returncode)
            self.assertEqual(0, git("commit", "-q", "-m", "initial").returncode)
            tree = git("write-tree")
            self.assertEqual(0, tree.returncode)
            staged = subprocess.run(  # noqa: S603 - Execute the repository hook in a disposable repository.
                ["sh", ".githooks/verify-snapshot", "staged", tree.stdout.strip()],  # noqa: S607 - Use system sh.
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(0, staged.returncode)
            self.assertIn("fake verification failure", staged.stderr)

            remote = base / "remote.git"
            self.assertEqual(
                0,
                subprocess.run(  # noqa: S603 - Initialize a disposable local remote.
                    [git_bin, "init", "-q", "--bare", str(remote)], capture_output=True, check=False
                ).returncode,
            )
            self.assertEqual(0, git("remote", "add", "origin", str(remote)).returncode)
            pushed = subprocess.run(  # noqa: S603 - Exercise the pre-push hook in a disposable repository.
                [git_bin, "-c", "core.hooksPath=.githooks", "push", "origin", "main:regression"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(0, pushed.returncode)
            self.assertIn("Verifying refs/heads/regression", pushed.stderr)
            absent = subprocess.run(  # noqa: S603 - Query the disposable local remote.
                [git_bin, "--git-dir", str(remote), "show-ref", "--verify", "refs/heads/regression"],
                capture_output=True,
                check=False,
            )
            self.assertNotEqual(0, absent.returncode)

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
