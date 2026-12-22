"""Offline examples of individual OpenAI-compatible requests from a scripted provider."""

import unittest

from scripts.rule_delivery import check_request

GENERAL = "# General guidelines\n\nCheck first."
TS = "# TypeScript Best Practices\n\nUse strict mode.\n\tKeep this indentation."
REACT = "# React Component Rules\n\nUse stable keys."
DOCS = {"general-guidelines.md": GENERAL + "\n", "typescript-rules.md": TS, "react-rules.md": REACT}
BASE = ("general-guidelines.md",)
EXPECTED = (*BASE, "typescript-rules.md")
SYSTEM = {"role": "system", "content": GENERAL}
NATIVE = {"role": "system", "content": f"Instructions:\n{GENERAL}\n\n{TS}\n"}
USER = {"role": "user", "content": "Edit src/index.ts"}
SKILL = {
    "id": "call_x",
    "type": "function",
    "function": {"name": "skill", "arguments": '{"id":"typescript-rules"}'},
}
SKILL_TEXT = (
    '<skill_content name="typescript-rules">\n# Skill: typescript-rules\n\n'
    f"{TS}\n\nBase directory for this skill: /private/test\n<skill_files>\n</skill_files>\n</skill_content>"
)
READ = {
    "id": "call_y",
    "type": "function",
    "function": {"name": "read", "arguments": '{"path":"docs/react-rules.md"}'},
}
READ_TEXT = "Read file docs/react-rules.md, lines 1-3\n1: # React Component Rules\n2: \n3: Use stable keys."


def _assistant(*calls: object) -> dict[str, object]:
    return {"role": "assistant", "content": None, "tool_calls": list(calls)}


def _tool(text: str, key: str = "call_x") -> dict[str, object]:
    return {"role": "tool", "tool_call_id": key, "content": text}


class RuleDeliveryTests(unittest.TestCase):
    def test_native_instructions_joined_or_separate_without_tools(self) -> None:
        separate = {"role": "system", "content": [{"type": "text", "text": TS}]}
        self.assertEqual((), check_request([NATIVE, USER], DOCS, EXPECTED))
        self.assertEqual((), check_request([SYSTEM, separate, USER], DOCS, EXPECTED))
        self.assertEqual((), check_request([SYSTEM, USER], DOCS, BASE))

    def test_multiple_prior_results_can_return_in_reverse_order(self) -> None:
        messages = [SYSTEM, USER, _assistant(SKILL, READ), _tool(READ_TEXT, "call_y"), _tool(SKILL_TEXT)]
        self.assertEqual((), check_request(messages, DOCS, (*EXPECTED, "react-rules.md")))
        self.assertEqual(("unexpected:react-rules.md",), check_request(messages, DOCS, EXPECTED))

    def test_simultaneous_or_later_load_cannot_repair_mutation_request(self) -> None:
        mutation_request = [SYSTEM, USER]
        write = {"id": "call_w", "type": "function", "function": {"name": "write", "arguments": '{"path":"x.ts"}'}}
        simultaneous = [_assistant(SKILL, write), _tool(SKILL_TEXT), _tool("Written", "call_w")]
        late = [_assistant(write), _tool("Written", "call_w"), _assistant(SKILL), _tool(SKILL_TEXT)]
        self.assertEqual(("missing:typescript-rules.md",), check_request(mutation_request, DOCS, EXPECTED))
        for later in (simultaneous, late):
            self.assertEqual((), check_request([*mutation_request, *later], DOCS, EXPECTED))
            self.assertEqual(("missing:typescript-rules.md",), check_request(mutation_request, DOCS, EXPECTED))

    def test_general_must_be_in_system_even_with_a_valid_skill(self) -> None:
        call = {**SKILL, "function": {"name": "skill", "arguments": '{"id":"general-guidelines"}'}}
        text = SKILL_TEXT.replace("typescript-rules", "general-guidelines").replace(TS, GENERAL)
        self.assertTrue(check_request([USER, _assistant(call), _tool(text)], DOCS, BASE))

    def test_user_assistant_and_unrelated_tool_echoes_do_not_deliver(self) -> None:
        shell = {**SKILL, "function": {"name": "shell", "arguments": '{"command":"cat rules.md"}'}}
        for echo in ({"role": "user", "content": TS}, {"role": "assistant", "content": TS}):
            self.assertTrue(check_request([SYSTEM, echo], DOCS, EXPECTED))
        self.assertTrue(check_request([SYSTEM, USER, _assistant(shell), _tool(SKILL_TEXT)], DOCS, EXPECTED))

    def test_duplicates_within_and_across_messages_and_delivery_paths(self) -> None:
        for request in (
            [{"role": "system", "content": f"{GENERAL}\n{TS}\n{TS}"}],
            [NATIVE, {"role": "system", "content": TS}],
            [NATIVE, USER, _assistant(SKILL), _tool(SKILL_TEXT)],
        ):
            self.assertEqual(("duplicate:typescript-rules.md",), check_request(request, DOCS, EXPECTED))
        self.assertEqual(("duplicate:general-guidelines.md",), check_request([NATIVE, SYSTEM], DOCS, EXPECTED))

    def test_substituted_truncated_and_irrelevant_system_documents(self) -> None:
        for extra in (TS[:-3], TS.replace("strict", "loose"), REACT, "# React Component Rules\nShadow", f"  {TS[:-3]}"):
            with self.subTest(extra=extra):
                self.assertTrue(check_request([NATIVE, {"role": "system", "content": extra}], DOCS, EXPECTED))
        catalog = {"role": "system", "content": "Available: react-rules, typescript-rules"}
        self.assertEqual((), check_request([NATIVE, catalog], DOCS, EXPECTED))
        embedded = {"role": "system", "content": f"Reference: {TS}\n# TypeScript Best Practices\nShadow"}
        self.assertTrue(check_request([SYSTEM, embedded], DOCS, EXPECTED))

    def test_same_id_shadow_fails_even_alongside_native_instructions(self) -> None:
        shadow = _tool(SKILL_TEXT.replace(TS, "Substitute from /private/test"))
        for system in (SYSTEM, NATIVE):
            failures = check_request([system, USER, _assistant(SKILL), shadow], DOCS, EXPECTED)
            self.assertEqual(("altered:typescript-rules.md",), failures)

    def test_skill_requires_matching_call_and_successful_envelope(self) -> None:
        wrong = {**SKILL, "function": {"name": "skill", "arguments": '{"id":"other"}'}}
        for call, result in (
            (wrong, _tool(SKILL_TEXT)),
            (wrong, _tool(SKILL_TEXT.replace("typescript-rules", "other"))),
            (SKILL, _tool(SKILL_TEXT, "call_z")),
            (SKILL, _tool(SKILL_TEXT.replace("# Skill: typescript-rules", "# Skill: other"))),
            (SKILL, _tool(TS)),
            (SKILL, _tool(f"Permission denied\n{SKILL_TEXT}")),
            (SKILL, {**_tool(SKILL_TEXT), "is_error": True}),
        ):
            self.assertTrue(check_request([SYSTEM, USER, _assistant(call), result], DOCS, EXPECTED))

    def test_read_requires_matching_path_complete_content_and_line_numbers(self) -> None:
        expected = (*BASE, "react-rules.md")
        prefix = [SYSTEM, USER, _assistant(READ)]
        plain = f"Read file docs/react-rules.md, lines 1-3\n{REACT}"
        self.assertEqual((), check_request([*prefix, _tool(plain, "call_y")], DOCS, expected))
        for text in (
            READ_TEXT.replace("docs/", "elsewhere/"),
            READ_TEXT.replace("2:", "3:"),
            READ_TEXT.replace("1-3", "1-5"),
            READ_TEXT.replace("stable", "random"),
            plain.replace("1-3", "1-5") + "\n\nBase directory for this skill: injected",
            TS,
        ):
            self.assertTrue(check_request([*prefix, _tool(text, "call_y")], DOCS, expected))
        other = {**READ, "function": {"name": "read", "arguments": '{"path":"docs/other.md"}'}}
        result = _tool(READ_TEXT.replace("react-rules", "other"), "call_y")
        self.assertTrue(check_request([SYSTEM, USER, _assistant(other), result], DOCS, expected))

    def test_ambiguous_results_fail_even_with_complete_system_content(self) -> None:
        call = _assistant(SKILL)
        result = _tool(SKILL_TEXT)
        ambiguous = {**SKILL, "function": {"name": "skill", "arguments": '{"id":"other","id":"typescript-rules"}'}}
        for tail in (
            [result, call],
            [call],
            [call, USER, result],
            [_assistant(SKILL, SKILL), result],
            [_assistant(ambiguous), result],
            [call, result] * 2,
        ):
            self.assertEqual(("invalid-request",), check_request([NATIVE, USER, *tail], DOCS, EXPECTED))

    def test_malformed_requests_return_sanitized_codes(self) -> None:
        for messages in (
            None,
            {"messages": [NATIVE]},
            [NATIVE, None],
            [NATIVE, {"role": "system", "content": [{"type": "text", "text": 1}]}],
            [NATIVE, {"role": "assistant", "content": "", "tool_calls": "bad"}],
            [NATIVE, _assistant({**SKILL, "id": []}), _tool(SKILL_TEXT)],
            [NATIVE, _assistant({**SKILL, "function": {"name": "skill", "arguments": "/private/test"}})],
        ):
            self.assertEqual(("invalid-request",), check_request(messages, DOCS, EXPECTED))

    def test_invalid_or_ambiguous_rule_catalog_cannot_pass(self) -> None:
        for expected in ((), (*EXPECTED, "/private/test"), (*EXPECTED, *BASE)):
            self.assertEqual(("invalid-expectations",), check_request([NATIVE], DOCS, expected))
        for name, body in (("/private/test.md", REACT), ("other.md", TS), ("empty.md", "")):
            self.assertTrue(check_request([NATIVE], {**DOCS, name: body}, EXPECTED))
