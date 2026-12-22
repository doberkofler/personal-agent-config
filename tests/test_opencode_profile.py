"""Offline tests for scoped OpenCode instructions and the standalone launcher."""

import io
import os
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from subprocess import CompletedProcess
from typing import override
from unittest.mock import patch

from scripts import opencode_profile as profile
from scripts.benchmark_config import DEFAULT_POLICY, load_policy
from scripts.benchmark_sessions import _install_distribution, _temporary_directory, load_cases
from sync_ai_rules import block_body, render_block
from tests.harness import REPO_ROOT, snapshot

# Choose scopes from the task, independently of both expected_rules and the launcher.
CASE_SCOPES = {
    "documentation-link": ("general",),
    "git-commit-scope": ("general",),
    "lint-fix-preserve-policy": ("lint",),
    "mui-theme-tokens": ("mui",),
    "plsql-null-behavior": ("sql",),
    "plsql-private-procedure": ("sql",),
    "react-derived-state": ("react",),
    "sql-leading-commas": ("sql",),
    "sql-left-join": ("sql",),
    "typescript-input": ("typescript",),
    "typescript-modules": ("typescript",),
    "typescript-suppression": ("typescript",),
    "unrelated-plain-edit": ("general",),
}


class ProfileTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        root = self.enterContext(_temporary_directory())
        home = root / "home"
        home.mkdir()
        _install_distribution(home, REPO_ROOT)
        self.config = home / ".config/opencode"
        self.rules = self.config / "AGENTS.md"
        self.project = root / "my project"
        self.project.mkdir()
        (self.project / "AGENTS.md").write_bytes(b"Project instructions\n")
        self.enterContext(patch.dict(os.environ, {"HOME": str(home), "TERM": "xterm"}, clear=True))
        self.find_cli = self.enterContext(patch("scripts.opencode_profile.shutil.which", return_value="bin/opencode"))
        self.launch = self.enterContext(patch("scripts.opencode_profile.subprocess.run"))
        self.stderr = self.enterContext(redirect_stderr(io.StringIO()))

    @override
    def tearDown(self) -> None:
        self.assertEqual(list(self.config.parent.iterdir()), [self.config])
        self._assert_project_unchanged()

    def _assert_project_unchanged(self) -> None:
        self.assertEqual(list(self.project.iterdir()), [self.project / "AGENTS.md"])
        self.assertEqual((self.project / "AGENTS.md").read_bytes(), b"Project instructions\n")

    def test_every_case_gets_exactly_its_canonical_rules_within_budget(self) -> None:
        policy = load_policy(DEFAULT_POLICY)
        cases = load_cases(policy=policy)
        self.assertEqual({case.case_id for case in cases}, CASE_SCOPES.keys())
        docs = {p.name: p.read_text(encoding="utf-8").rstrip("\n") for p in (REPO_ROOT / "docs").glob("*.md")}
        for case in cases:
            scopes = CASE_SCOPES[case.case_id]
            with self.subTest(case=case.case_id), profile.profile_directory(self.config, scopes) as directory:
                self.assertEqual(profile.selected_rules(scopes), case.expected_rules)
                text = (directory / "AGENTS.md").read_text(encoding="utf-8")
                body = block_body(text)
                self.assertLessEqual(len(render_block(body).encode()), policy.budgets["global_rules"])
                rules, _, notice = body.partition("\n\n## Session scope\n\n")
                self.assertEqual(rules, "\n\n".join(docs[name] for name in case.expected_rules))
                self.assertIn("stop before editing", notice)
                for name, doc in docs.items():
                    self.assertEqual(text.count(doc), int(name in case.expected_rules), name)

    def test_overlapping_scopes_compose_in_installation_order(self) -> None:
        scopes = ("sql", "mui", "react", "lint", "mui")
        with profile.profile_directory(self.config, scopes) as directory:
            self.assertEqual((directory / "AGENTS.md").read_bytes(), self.rules.read_bytes())

    def test_general_is_explicit_and_exclusive(self) -> None:
        self.assertEqual(profile.selected_rules(("general",)), ("general-guidelines.md",))
        for scopes in ((), ("unknown",), ("react", "unknown"), ("sql", "general")):
            with self.subTest(scopes=scopes), self.assertRaises(profile.ProfileError):  # noqa: PT027 - unittest.
                profile.selected_rules(scopes)

    def test_personal_text_settings_and_relative_examples_survive_an_exception(self) -> None:
        prefix, suffix = "Personal preamble\n\n", "\nPersonal footer\n"
        self.rules.write_text(prefix + self.rules.read_text(encoding="utf-8") + suffix, encoding="utf-8")
        (self.config / "opencode.json").write_bytes(b'{"update":"disable"}\n')
        before = snapshot(self.config, (Path(),))
        with (
            self.assertRaises(InterruptedError),  # noqa: PT027 - unittest.
            profile.profile_directory(self.config, ("typescript", "sql")) as directory,
        ):
            self.assertEqual(directory.parent, self.config.parent)
            text = (directory / "AGENTS.md").read_text(encoding="utf-8")
            self.assertEqual(text, prefix + render_block(block_body(text)) + suffix)
            self.assertIn("](rule-examples/typescript.md)", text)
            self.assertIn("](rule-examples/sql-plsql.md)", text)
            for name in ("opencode.json", "commands", "rule-examples/typescript.md", "rule-examples/sql-plsql.md"):
                self.assertTrue((directory / name).samefile(self.config / name))
            self.assertEqual(snapshot(self.config, (Path(),)), before)
            raise InterruptedError
        self.assertFalse(directory.exists())
        self.assertEqual(snapshot(self.config, (Path(),)), before)

    def test_preserve_line_endings_outside_the_block(self) -> None:
        original = b"Preamble\r\n" + self.rules.read_bytes().replace(b"\n", b"\r\n") + b"Footer\r\n"
        self.rules.write_bytes(original)
        with profile.profile_directory(self.config, ("general",)) as directory:
            data = (directory / "AGENTS.md").read_bytes()
            self.assertTrue(data.startswith(b"Preamble\r\n"))
            self.assertTrue(data.endswith(b"-->\r\nFooter\r\n"))
        self.assertTrue(self.rules.read_bytes() == original)

    def _assert_rejected(self, *scopes: str) -> None:
        with self.assertRaises(SystemExit) as error:  # noqa: PT027 - unittest.
            profile.main([str(self.project), *scopes])
        self.assertEqual(error.exception.code, 2)
        self.launch.assert_not_called()

    def test_corrupt_or_duplicate_installed_rules_block_even_a_general_session(self) -> None:
        original = self.rules.read_text(encoding="utf-8")
        technical = (REPO_ROOT / "docs/react-rules.md").read_text(encoding="utf-8").rstrip("\n")
        for issue, text in (
            ("altered", original.replace(technical, technical[:-1])),
            ("duplicate outside block", original + technical),
            ("indented outside block", original + "  " + technical),
            ("partial duplicate outside block", original + "  # React Component Rules  \nChanged\n"),
            ("duplicate block", original * 2),
        ):
            with self.subTest(issue=issue):
                self.rules.write_text(text, encoding="utf-8")
                self._assert_rejected("general")

    def test_missing_or_changed_example_blocks_launch(self) -> None:
        example = self.config / "rule-examples/typescript.md"
        example.unlink()
        self._assert_rejected("typescript")
        example.write_bytes(b"changed")
        self._assert_rejected("typescript")

    def test_missing_installation_blocks_launch(self) -> None:
        self.rules.unlink()
        self._assert_rejected("general")

    def test_instruction_limit_counts_personal_text_in_utf8_bytes(self) -> None:
        with self.rules.open("a", encoding="utf-8") as stream:
            stream.write("é" * (512 * 1024 // 2))
        self._assert_rejected("general")
        self.assertIn("limit", self.stderr.getvalue())

    def test_preview_reports_the_selected_file_size_without_launching(self) -> None:
        with profile.profile_directory(self.config, ("lint", "sql")) as directory:
            size = (directory / "AGENTS.md").stat().st_size
        self.assertEqual(profile.main([str(self.project), "lint", "sql", "--preview"]), 0)
        self.assertIn(f"{size:,} bytes", self.stderr.getvalue())
        expected = "general-guidelines.md, lint-rules.md, sql-plsql-rules.md, typescript-rules.md"
        self.assertIn(expected, self.stderr.getvalue())
        self.find_cli.assert_not_called()
        self.launch.assert_not_called()

    def test_missing_cli_aborts_without_running_a_project_executable(self) -> None:
        self.find_cli.return_value = None
        self._assert_rejected("typescript")
        self.find_cli.assert_called_once_with("opencode")

    def test_configuration_overrides_block_launch(self) -> None:
        for key in ("OPENCODE_CONFIG_DIR", "XDG_CONFIG_HOME", "OPENCODE_TEST_HOME"):
            with self.subTest(key=key), patch.dict(os.environ, {key: str(self.project)}):
                self._assert_rejected("react")

    def test_standalone_launch_uses_temporary_config_and_returns_child_status(self) -> None:
        def launch(argv: list[str], *, env: dict[str, str], cwd: Path, check: bool) -> CompletedProcess[bytes]:
            self.assertEqual(argv, [str(Path.cwd() / "bin/opencode"), "--standalone"])
            self.assertEqual(cwd, self.project)
            self._assert_project_unchanged()
            self.assertFalse(check)
            directory = Path(env["OPENCODE_CONFIG_DIR"])
            self.assertEqual(env, {**os.environ, "OPENCODE_CONFIG_DIR": str(directory)})
            self.assertEqual(directory.parent, self.config.parent)
            text = (directory / "AGENTS.md").read_text(encoding="utf-8")
            self.assertIn("# React Component Rules", text)
            self.assertNotIn("# MUI Rules", text)
            return CompletedProcess(argv, 17)

        self.launch.side_effect = launch
        self.assertEqual(profile.main([str(self.project), "react"]), 17)
        self.launch.assert_called_once()
        self.assertNotIn("OPENCODE_CONFIG_DIR", os.environ)
