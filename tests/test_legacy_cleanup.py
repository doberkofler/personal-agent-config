"""User files in former installer directories survive sync and uninstall."""

from __future__ import annotations

from typing import override

from tests.test_installer import InstallerTestCase


class LegacyCleanupTests(InstallerTestCase):
    @override
    def setUp(self) -> None:
        super().setUp()
        result = self.fx.run()
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.user_files = (
            ".pi/agent/skills/alpha/SKILL.md",
            ".pi/agent/skills/alpha/scripts/local.py",
            ".claude/rules/rules.md",
            ".claude/rules/project/rules.md",
            ".claude/rules/project/.DS_Store",
            ".config/opencode/docs/rules.md",
            ".config/opencode/docs/project/rules.md",
            ".config/opencode/docs/project/.DS_Store",
        )
        for relative in self.user_files:
            path = self.fx.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"personal content\n")

    def _assert_cleanup(self, *args: str) -> None:
        managed = self.fx.commands_dir("pi") / "cmd.md"
        self.assertTrue(managed.is_file())
        self.fx.remove_command("cmd.md")
        result = self.fx.run(*args)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertFalse(managed.exists())
        for relative in self.user_files:
            with self.subTest(path=relative):
                path = self.fx.home / relative
                self.assertTrue(path.is_file())
                self.assertEqual(b"personal content\n", path.read_bytes())

    def test_sync_preserves_user_files(self) -> None:
        self._assert_cleanup()

    def test_forced_sync_preserves_user_files(self) -> None:
        self._assert_cleanup("--force")

    def test_uninstall_preserves_user_files(self) -> None:
        self._assert_cleanup("--uninstall")

    def test_forced_uninstall_preserves_user_files(self) -> None:
        self._assert_cleanup("--uninstall", "--force")
