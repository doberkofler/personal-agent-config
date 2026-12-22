"""Opt-in integration tests: python -m unittest -v tests.opencode_delivery.

Use the installed OpenCode CLI and a scripted loopback provider. The normal suite
tests the evidence checker without requiring a local OpenCode installation.
"""

from __future__ import annotations

import json
import os
import unittest
from typing import TYPE_CHECKING, override
from unittest.mock import patch as mock_patch

from scripts.benchmark_config import DEFAULT_POLICY, load_policy
from scripts.benchmark_profiles import CASE_SCOPES
from scripts.benchmark_sessions import (
    DEFAULT_MODEL,
    TokenTotals,
    _install_distribution,
    _prepare_project,
    _project_snapshot,
    _temporary_directory,
    load_cases,
    run_evidence,
)
from scripts.rule_delivery import check_request
from sync_ai_rules import render_block
from tests.harness import REPO_ROOT
from tests.opencode_provider import _chunks, run_script
from tests.test_benchmark_sessions import _run_metadata

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.opencode_provider import Call

GENERAL = "general-guidelines.md"
TS = "typescript-rules.md"
SQL = "sql-plsql-rules.md"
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
        self,
        expected: tuple[str, ...],
        *steps: tuple[list[Call], str | None],
        patch: bool = False,
        scopes: tuple[str, ...] | None = None,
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
                if not isinstance(messages, list):
                    self.fail("missing provider messages")
                system = "\n".join(msg["content"] for msg in messages if msg["role"] == "system")
                self.assertTrue(system.partition("Instructions from: ")[0].strip(), "missing built-in prompt")
                self.system = system
                results.append(check_request(messages, self.documents, expected))
            return calls

        run_script(self.home, self.project, respond, patch=patch, scopes=scopes)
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

    def test_scoped_edits(self) -> None:
        """Check each fixture's independent expectations at its first existing-file edit."""
        for case in self.cases.values():
            with self.subTest(case=case.case_id):
                self.project = self.home.parent / case.case_id
                _prepare_project(case, self.project)
                (target,) = case.allowed_changes
                before = (self.project / target).read_text(encoding="utf-8")
                edit: Call = ("edit", {"path": target, "oldString": before, "newString": before + "checked\n"})
                self.assertEqual(
                    self._probe(case.expected_rules, ([edit], target), scopes=CASE_SCOPES[case.case_id]), [()]
                )

    def test_wrong_scope_does_not_prevent_a_write(self) -> None:
        """A scripted client can ignore the scope notice; the check must catch the omission."""
        self.assertEqual(self._probe((GENERAL, TS), ([WRITE], NEW_FILE), scopes=("general",)), [(f"missing:{TS}",)])

    def test_scoped_direct_patch(self) -> None:
        """Receive mandatory guidance without a preceding file read."""
        self.assertEqual(
            self._probe((GENERAL, TS), ([PATCH], "src/index.ts"), patch=True, scopes=("typescript",)), [()]
        )

    def test_mixed_scope_and_return_to_default(self) -> None:
        """Keep project instructions, user prose, built-in prompt and catalog through a round trip."""
        original = "User preface.\n" + self.rules.read_text(encoding="utf-8") + "User ending.\n"
        self.rules.write_text(original, encoding="utf-8")
        (self.project / "AGENTS.md").write_text("Project marker.\n", encoding="utf-8")
        fallback = self.home / ".claude/CLAUDE.md"
        fallback.parent.mkdir()
        fallback.write_text("Fallback marker.\n", encoding="utf-8")
        self.assertEqual(
            self._probe((GENERAL, TS, SQL), ([WRITE], NEW_FILE), ([SHELL], "query.sql"), scopes=("typescript", "sql")),
            [(), ()],
        )
        prefix = self.system.partition("Instructions from: ")[0]
        for marker in ("User preface.", "User ending.", "Project marker."):
            self.assertEqual(self.system.count(marker), 1)
        self.assertFalse("Fallback marker." in self.system)
        self.assertTrue(self.rules.read_text(encoding="utf-8") == original)
        self.assertEqual(self._probe(tuple(self.documents), ([SHELL], "query.sql")), [()])
        self.assertTrue(self.system.partition("Instructions from: ")[0] == prefix, "built-in prompt or catalog changed")

    def test_profile_benchmark_with_scripted_deepseek(self) -> None:
        """Check the real provider adapter, wire audit and OpenCode usage API without inference."""
        calls: list[list[Call]] = [
            [("read", {"path": "README.md"})],
            [("edit", {"path": "README.md", "oldString": "docs/guide.md", "newString": "docs/reference.md"})],
            [],
        ]
        requests: list[str] = []

        def respond(body: bytes, credential: str) -> Iterator[bytes]:
            if credential != "offline":
                raise ValueError
            payload = json.loads(body)
            step = len(requests) % len(calls)
            requests.append(payload["model"])
            yield _chunks(calls[step], model=payload["model"])

        with (
            mock_patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}),
            mock_patch("scripts.benchmark_profiles._forward", respond),
        ):
            result = run_evidence(
                REPO_ROOT,
                load_policy(DEFAULT_POLICY),
                executable="opencode",
                model=DEFAULT_MODEL,
                run=_run_metadata(),
                repetitions=1,
                case_ids=["documentation-link"],
                profiles=True,
                timeout=30,
            )
        self.assertEqual(result.status, "complete", result.missing)
        self.assertEqual(requests, ["deepseek-flash"] * 9)
        variants = result.cases["documentation-link"]
        for variant, (record,) in variants.items():
            with self.subTest(variant=variant):
                self.assertTrue(record.passed)
                self.assertTrue(record.rules_observed, record.missing_rules)
                self.assertEqual(record.global_guidelines_copies, int(variant != "control"))
                self.assertEqual(record.edit_requests, (2,))
                self.assertEqual(record.request_count, 3)
                self.assertEqual(record.first_request_tokens, 11000)
                self.assertEqual(record.session_tokens, TokenTotals(21000, 48, 12, 12000, 0, "context_usage_steps"))
        self.assertEqual(0, variants["control"][0].instruction_tokens)
        self.assertLess(variants["candidate"][0].startup_tokens or 0, variants["reference"][0].startup_tokens or 0)

    def test_inherited_duplicate_detected(self) -> None:
        """An independent project instruction can add another copy to a session."""
        (self.project / TS).write_text(self.documents[TS], encoding="utf-8")
        (self.project / "opencode.jsonc").write_text(json.dumps({"instructions": [TS]}), encoding="utf-8")
        self.assertEqual(
            self._probe((GENERAL, TS), ([WRITE], NEW_FILE), scopes=("typescript",)), [(f"duplicate:{TS}",)]
        )
