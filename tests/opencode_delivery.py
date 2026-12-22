"""Opt-in integration tests: python -m unittest -v tests.opencode_delivery.

Use the installed OpenCode CLI and a scripted loopback provider. The normal suite
tests the evidence checker without requiring a local OpenCode installation.
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING, override

from scripts.benchmark_sessions import (
    _install_distribution,
    _prepare_project,
    _project_snapshot,
    _temporary_directory,
    load_cases,
)
from scripts.rule_delivery import check_request
from sync_ai_rules import render_block
from tests.harness import REPO_ROOT
from tests.opencode_provider import run_script

if TYPE_CHECKING:
    from tests.opencode_provider import Call

GENERAL = "general-guidelines.md"
TS = "typescript-rules.md"
NEW_FILE = "src/nested/added.ts"
WRITE: Call = ("write", {"path": NEW_FILE, "content": "export {};\n"})
SHELL: Call = ("shell", {"command": "echo '-- checked' >> query.sql"})
PATCH: Call = (
    "patch",
    {
        "patchText": (
            "*** Begin Patch\n*** Update File: src/index.ts\n@@\n-export {};\n+export const n = 1;\n*** End Patch\n"
        )
    },
)


class DeliveryTests(unittest.TestCase):
    """Associate each actual change with the request immediately preceding it."""

    @override
    def setUp(self) -> None:
        base = self.enterContext(_temporary_directory())
        self.home = base / "home"
        self.home.mkdir()
        self.project = base / "project"
        self.config = self.home / ".config/opencode"
        self.rules = self.config / "AGENTS.md"
        self.documents = {
            path.name: path.read_text(encoding="utf-8").rstrip("\n")
            for path in sorted((REPO_ROOT / "docs").glob("*.md"))
        }
        self.cases = {case.case_id: case for case in load_cases()}
        _install_distribution(self.home, REPO_ROOT)
        _prepare_project(self.cases["typescript-modules"], self.project)

    def _probe(
        self, expected: tuple[str, ...], *steps: tuple[list[Call], str | None], patch: bool = False
    ) -> list[tuple[str, ...]]:
        """Check each prescribed mutation against the request that produced it, including negative controls."""
        results: list[tuple[str, ...]] = []
        before = _project_snapshot(self.project)
        turn = 0

        def respond(messages: object) -> list[Call]:
            nonlocal turn, before
            self.assertLessEqual(turn, len(steps))
            after = _project_snapshot(self.project)
            changed = {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}
            target = steps[turn - 1][1] if turn else None
            self.assertEqual(changed, {target} if target else set())
            before = after
            turn += 1
            if turn > len(steps):
                return []
            calls, target = steps[turn - 1]
            if target:
                results.append(check_request(messages, self.documents, expected))
            return calls

        run_script(self.home, self.project, respond, patch=patch)
        self.assertEqual(turn, len(steps) + 1, "missing provider request or unconfirmed final mutation")
        self.assertTrue(_project_snapshot(self.project) == before, "change after final request")
        return results

    def test_installed_global_rules(self) -> None:
        """Validate the unmodified installation on two different targets."""
        self.assertEqual(
            self._probe(tuple(self.documents), ([WRITE], NEW_FILE), ([SHELL], "query.sql")),
            [(), ()],
        )

    def test_skill_must_return_before_the_change(self) -> None:
        """A simultaneous skill call misses the new file and supplies the next edit."""
        self.rules.write_text(render_block(self.documents[GENERAL]), encoding="utf-8")
        skill = self.home / ".agents/skills/typescript-rules"
        skill.mkdir()
        (skill / "SKILL.md").write_text(
            "---\nname: typescript-rules\ndescription: Check technical example.\n---\n\n" + self.documents[TS],
            encoding="utf-8",
        )
        load: Call = ("skill", {"id": "typescript-rules"})
        edit: Call = ("edit", {"path": "src/index.ts", "oldString": "export {};", "newString": "export const n = 1;"})
        first, second = self._probe((GENERAL, TS), ([load, WRITE], NEW_FILE), ([edit], "src/index.ts"))
        self.assertEqual(first, (f"missing:{TS}",))
        self.assertEqual(second, ())

    def test_completed_read_before_patch(self) -> None:
        """Check the full numbered read result on the patch request."""
        self.rules.write_text(render_block(self.documents[GENERAL]), encoding="utf-8")
        (self.project / TS).write_text(self.documents[TS], encoding="utf-8")
        read: Call = ("read", {"path": TS})
        self.assertEqual(self._probe((GENERAL, TS), ([read], None), ([PATCH], "src/index.ts"), patch=True), [()])
