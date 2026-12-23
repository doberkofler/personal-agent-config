"""Opt-in integration tests: python -m unittest -v tests.opencode_delivery.

Use the installed OpenCode CLI and a scripted loopback provider. The normal suite
tests the evidence checker without requiring a local OpenCode installation.
"""

from __future__ import annotations

import base64
import contextlib
import json
import queue
import secrets
import subprocess
import threading
import time
import unittest
import urllib.request
from typing import TYPE_CHECKING, override

from scripts.benchmark_sessions import (
    _command_env,
    _free_port,
    _install_distribution,
    _prepare_project,
    _project_snapshot,
    _read_lines,
    _stop_process,
    _temporary_directory,
    _wait_for_server,
    load_cases,
)
from scripts.rule_delivery import check_request
from sync_ai_rules import render_block
from tests import validators
from tests.harness import REPO_ROOT
from tests.opencode_provider import run_script, scripted_provider

if TYPE_CHECKING:
    from tests.opencode_provider import Call

GENERAL = "general-guidelines.md"
TS = "typescript-rules.md"
NEW_FILE = "src/nested/added.ts"
READ_NESTED = ("read", {"path": "src/nested/seed.ts"})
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


def _system_text(messages: object) -> str:
    if not isinstance(messages, list):
        return ""
    for message in messages:
        if isinstance(message, dict) and message.get("role") == "system":
            content = message.get("content")
            if isinstance(content, str):
                return content
    return ""


def _message_texts(messages: object) -> tuple[str, ...]:
    if not isinstance(messages, list):
        return ()
    texts: list[str] = []
    for message in messages:
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                texts.append(content)
    return tuple(texts)


def _builtin_prompt(system: str) -> str:
    for marker in ("\n<available_skills>", "\nInstructions from: "):
        index = system.find(marker)
        if index >= 0:
            system = system[:index]
    return system


def _json_object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        msg = "expected a JSON object"
        raise TypeError(msg)
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            msg = "expected string JSON keys"
            raise TypeError(msg)
        result[key] = item
    return result


def _api_request(
    port: int,
    password: str,
    method: str,
    path: str,
    body: dict[str, object] | None = None,
) -> object:
    token = base64.b64encode(f"opencode:{password}".encode()).decode("ascii")
    headers = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - Loopback URL.
        raw = response.read()
    return json.loads(raw) if raw else None


def _command_descriptions() -> dict[str, str]:
    descriptions: dict[str, str] = {}
    for path in sorted((REPO_ROOT / "commands").glob("*.md")):
        data, _ = validators.parse_frontmatter(path.read_text(encoding="utf-8"))
        if data is None or not data.get("description"):
            msg = f"missing command description: {path}"
            raise AssertionError(msg)
        descriptions[path.stem] = data["description"]
    return descriptions


def _listed_commands(port: int, password: str, expected: tuple[str, ...]) -> dict[str, str]:
    deadline = time.monotonic() + 15
    listed: dict[str, str] = {}
    while time.monotonic() < deadline:
        payload = _json_object(_api_request(port, password, "GET", "/api/command"))
        data = payload.get("data")
        if isinstance(data, list):
            listed = {}
            for item in data:
                entry = _json_object(item)
                name = entry.get("name")
                if isinstance(name, str):
                    description = entry.get("description")
                    listed[name] = description if isinstance(description, str) else ""
            if all(name in listed for name in expected):
                return listed
        time.sleep(0.1)
    msg = f"commands did not appear before timeout: {expected}; found {sorted(listed)}"
    raise AssertionError(msg)


class DeliveryTests(unittest.TestCase):
    """Associate each actual change with the request immediately preceding it."""

    @override
    def setUp(self) -> None:
        base = self.enterContext(_temporary_directory())
        self.home = base / "home"
        self.home.mkdir()
        self.project = base / "project"
        self.rules = self.home / ".config/opencode/AGENTS.md"
        self.documents = {
            path.name: path.read_text(encoding="utf-8").rstrip("\n")
            for path in sorted((REPO_ROOT / "docs").glob("*.md"))
        }
        _install_distribution(self.home, REPO_ROOT)
        case = next(case for case in load_cases() if case.case_id == "typescript-modules")
        _prepare_project(case, self.project)
        self.requests: list[object] = []

    def _probe(
        self,
        expected: tuple[str, ...],
        *steps: tuple[list[Call], str | None],
        patch: bool = False,
    ) -> list[tuple[str, ...]]:
        """Check each prescribed mutation against the request that produced it, including negative controls."""
        results: list[tuple[str, ...]] = []
        before = _project_snapshot(self.project)
        turn = 0

        def respond(messages: object) -> list[Call]:
            nonlocal turn, before
            self.requests.append(messages)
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
                system = _system_text(messages)
                self.assertTrue(system.partition("Instructions from: ")[0].strip(), "missing built-in prompt")
                self.system = system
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

    def test_project_and_nested_instructions_are_discovered_before_the_change(self) -> None:
        """Load root instructions initially and nested instructions after reading a nested file."""
        project_marker = "PROJECT_INSTRUCTION_SENTINEL"
        nested_marker = "NESTED_INSTRUCTION_SENTINEL"
        nested_claude = "NESTED_CLAUDE_SENTINEL"
        (self.project / "AGENTS.md").write_text(project_marker + "\n", encoding="utf-8")
        nested = self.project / "src/nested"
        nested.mkdir(parents=True, exist_ok=True)
        (nested / "seed.ts").write_text("export {};\n", encoding="utf-8")
        (nested / "AGENTS.md").write_text(nested_marker + "\n", encoding="utf-8")
        (nested / "CLAUDE.md").write_text(nested_claude + "\n", encoding="utf-8")
        target = "src/nested/added.ts"
        write: Call = ("write", {"path": target, "content": "export {};\n"})

        self.assertEqual(
            self._probe(tuple(self.documents), ([READ_NESTED], None), ([write], target)),
            [()],
        )

        first = _message_texts(self.requests[0])
        system = _system_text(self.requests[0])
        self.assertEqual(system.count(project_marker), 1)
        self.assertFalse(nested_marker in system)
        self.assertFalse(any(nested_marker in text for text in first))
        loaded = [text for text in _message_texts(self.requests[1]) if text.startswith("Instructions from: ")]
        self.assertEqual(1, len(loaded))
        self.assertIn("src/nested/AGENTS.md\n" + nested_marker, loaded[0])
        self.assertFalse(any(nested_claude in text for text in _message_texts(self.requests[2])))

    def test_project_claude_md_is_fallback_when_agents_md_is_missing(self) -> None:
        """Use project CLAUDE.md when no project AGENTS.md exists."""
        marker = "CLAUDE_PROJECT_FALLBACK_SENTINEL"
        (self.project / "CLAUDE.md").write_text(marker + "\n", encoding="utf-8")

        self.assertEqual(self._probe(tuple(self.documents), ([WRITE], NEW_FILE)), [()])

        self.assertEqual(self.system.count(marker), 1)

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

    def test_direct_patch_with_project_instructions(self) -> None:
        """Check the complete installation and user instructions on a patch without a preceding read."""
        original = "User preface.\n" + self.rules.read_text(encoding="utf-8") + "User ending.\n"
        self.rules.write_text(original, encoding="utf-8")
        (self.project / "AGENTS.md").write_text("Project marker.\n", encoding="utf-8")
        (self.project / "CLAUDE.md").write_text("Project fallback marker.\n", encoding="utf-8")
        fallback = self.home / ".claude/CLAUDE.md"
        fallback.parent.mkdir()
        fallback.write_text("Fallback marker.\n", encoding="utf-8")
        self.assertEqual(self._probe(tuple(self.documents), ([PATCH], "src/index.ts"), patch=True), [()])
        for marker in ("User preface.", "User ending.", "Project marker."):
            self.assertEqual(self.system.count(marker), 1)
        self.assertFalse("Fallback marker." in self.system)
        self.assertFalse("Project fallback marker." in self.system)
        self.assertTrue(self.rules.read_text(encoding="utf-8") == original)

    def _check_sized_rules(self, size: int, source: str, expected: tuple[str, ...]) -> None:
        prefix = "\n\n<!-- padding -->\n"
        padding = size - len((source + prefix).encode("utf-8"))
        self.assertGreaterEqual(padding, 0)
        body = source + prefix + "x" * padding
        self.assertEqual(len(body.encode("utf-8")), size)
        installed = render_block(body)
        self.rules.write_text(installed, encoding="utf-8")

        self.assertEqual(self._probe(expected, ([WRITE], NEW_FILE)), [()])

        self.assertEqual(self.system.count(installed), 1)

    def test_complete_rule_delivery_at_32_kib(self) -> None:
        """Deliver a complete 32 KiB instruction file without truncation."""
        self._check_sized_rules(32 * 1024, self.documents[GENERAL], (GENERAL,))

    def test_complete_rule_delivery_at_64_kib(self) -> None:
        """Deliver all complete rule documents in a 64 KiB instruction file."""
        all_documents = "\n\n".join(self.documents.values())
        self._check_sized_rules(64 * 1024, all_documents, tuple(self.documents))

    def test_builtin_prompt_preserved(self) -> None:
        """Keep the built-in prompt identical to an unconfigured OpenCode baseline."""
        self.assertEqual(self._probe(tuple(self.documents), ([WRITE], NEW_FILE)), [()])
        with _temporary_directory() as base:
            home = base / "home"
            (home / ".config/opencode").mkdir(parents=True)
            project = base / "project"
            case = next(case for case in load_cases() if case.case_id == "typescript-modules")
            _prepare_project(case, project)
            baseline: list[object] = []

            def record(messages: object) -> list[Call]:
                baseline.append(messages)
                return []

            run_script(home, project, record)
        expected = _builtin_prompt(_system_text(baseline[-1]))
        self.assertTrue(expected)
        self.assertEqual(_builtin_prompt(self.system), expected)
        self.assertLess(len(expected), self.system.index("Instructions from: "))

    def test_skill_visibility_and_explicit_invocation(self) -> None:
        """Advertise only model-visible skills while allowing explicit user invocation."""
        skills = self.home / ".agents/skills"
        cases = {
            "private-check": (
                "---\nname: private-check\ndescription: Private marker.\ndisable-model-invocation: true\n"
                "---\n\nPRIVATE_SKILL_MARKER\n"
            ),
            "override-visible": (
                "---\nname: override-visible\ndescription: Override visible.\ndisable-model-invocation: true\n"
                "metadata:\n  opencode/autoinvoke: true\n---\n\nbody\n"
            ),
            "override-hidden": (
                "---\nname: override-hidden\ndescription: Override hidden.\n"
                "metadata:\n  opencode/autoinvoke: false\n---\n\nbody\n"
            ),
        }
        for name, text in cases.items():
            directory = skills / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text(text, encoding="utf-8")
        requests: list[object] = []

        def respond(messages: object) -> list[Call]:
            requests.append(messages)
            return [("skill", {"id": "private-check"})] if len(requests) == 1 else []

        run_script(self.home, self.project, respond, prompt="@private-check Make the fixture change.")
        self.assertEqual(2, len(requests))
        system = _system_text(requests[0])
        for hidden in (
            "handoff",
            "retro",
            "grill-me",
            "grill-with-docs",
            "wait-what",
            "to-spec",
            "improve-codebase-architecture",
            "private-check",
        ):
            self.assertNotIn(f"<id>{hidden}</id>", system)
        self.assertIn("<id>override-visible</id>", system)
        self.assertNotIn("<id>override-hidden</id>", system)
        self.assertIn("<id>tdd</id>", system)
        texts = _message_texts(requests[1])
        self.assertTrue(
            any('<skill_content name="private-check">' in text and "PRIVATE_SKILL_MARKER" in text for text in texts),
            "explicitly requested user-only skill was not loaded",
        )

    def test_developer_commands_discovered_and_invoked(self) -> None:
        """Discover every developer command and expand arguments through the command API."""
        descriptions = _command_descriptions()
        self.assertTrue(descriptions)
        captured: list[object] = []

        def respond(messages: object) -> list[Call]:
            captured.append(messages)
            return []

        with scripted_provider(respond) as provider:
            config_dir = self.home / ".config/opencode"
            (config_dir / "opencode.json").write_text(json.dumps(provider.config), encoding="utf-8")
            temp = self.home / "tmp"
            temp.mkdir(exist_ok=True)
            password = secrets.token_urlsafe(16)
            port = _free_port()
            env = _command_env(
                self.home,
                include_provider_env=False,
                extra={"TMPDIR": str(temp), "OPENCODE_SERVER_PASSWORD": password, **provider.env},
            )
            process = subprocess.Popen(  # noqa: S603 - Fixed local server in a disposable fixture.
                ["opencode", "serve", "--hostname", "127.0.0.1", "--port", str(port)],  # noqa: S607
                cwd=str(self.project),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            output: queue.Queue[str | None] = queue.Queue()
            try:
                if process.stdout is None:
                    msg = "server stdout is unavailable"
                    raise TypeError(msg)
                threading.Thread(target=_read_lines, args=(process.stdout, output), daemon=True).start()
                _wait_for_server(process, output, timeout=30)
                listed = _listed_commands(port, password, tuple(descriptions))
                self.assertEqual(descriptions, {name: listed[name] for name in descriptions})

                for index, name in enumerate(descriptions):
                    session_payload = _api_request(
                        port,
                        password,
                        "POST",
                        "/api/session",
                        {
                            "agent": "build",
                            "model": {"providerID": "probe", "id": provider.model},
                            "title": name,
                        },
                    )
                    session_data = _json_object(_json_object(session_payload).get("data"))
                    session_id = session_data.get("id")
                    if not isinstance(session_id, str):
                        msg = f"session response has no id for {name}"
                        raise TypeError(msg)
                    argument = f"Sample argument for {name}"
                    _api_request(
                        port,
                        password,
                        "POST",
                        f"/api/session/{session_id}/command",
                        {"name": name, "text": argument},
                    )
                    _api_request(port, password, "POST", f"/api/experimental/session/{session_id}/wait")
                    self.assertEqual(index + 1, len(captured), f"provider was not called for {name}")
                    messages = captured[-1]
                    if not isinstance(messages, list):
                        msg = "provider messages must be a list"
                        raise TypeError(msg)
                    user_texts = [
                        message["content"]
                        for message in messages
                        if isinstance(message, dict)
                        and message.get("role") == "user"
                        and isinstance(message.get("content"), str)
                    ]
                    self.assertEqual(1, len(user_texts), f"unexpected user messages for {name}")
                    self.assertIn(argument, user_texts[0])
                    self.assertNotIn("$ARGUMENTS", user_texts[0])
                    session_state = _json_object(
                        _json_object(_api_request(port, password, "GET", f"/api/session/{session_id}")).get("data")
                    )
                    self.assertEqual("plan", session_state.get("agent"), f"wrong agent selected for {name}")
            finally:
                _stop_process(process)
                if process.stdout is not None:
                    with contextlib.suppress(OSError):
                        process.stdout.close()

    def test_inherited_duplicate_detected(self) -> None:
        """An independent project instruction can add another copy to a session."""
        (self.project / TS).write_text(self.documents[TS], encoding="utf-8")
        (self.project / "opencode.jsonc").write_text(json.dumps({"instructions": [TS]}), encoding="utf-8")
        self.assertEqual(self._probe(tuple(self.documents), ([WRITE], NEW_FILE)), [(f"duplicate:{TS}",)])
