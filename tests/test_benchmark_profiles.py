"""Verify the experimental profile benchmark without a provider login or model."""

import io
import json
import os
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from scripts import benchmark_history, benchmark_sessions
from scripts.benchmark_config import DEFAULT_POLICY, load_policy
from scripts.benchmark_profiles import CASE_SCOPES, Delivery, _credential, _forward
from scripts.benchmark_sessions import DEFAULT_MODEL, PROFILE_METHOD, load_cases, load_evidence, main
from scripts.opencode_profile import ProfileError
from tests.test_benchmark_sessions import _rep
from tests.test_rule_delivery import BASE, DOCS, EXPECTED, NATIVE, SYSTEM, USER


class DeliveryTests(unittest.TestCase):
    def test_change_keeps_earlier_request_failure_even_if_later_corrected(self) -> None:
        files = {"index.ts": b"before"}
        audit = Delivery(DOCS, EXPECTED, files.copy, files.copy(), ("index.ts",))
        audit.observe([SYSTEM, USER])
        files["index.ts"] = b"changed"
        audit.observe([NATIVE, USER])
        self.assertEqual([1], audit.edits)
        self.assertEqual({"request-1:missing:typescript-rules.md"}, audit.failures)
        self.assertIsNone(audit.incomplete(2, files))
        self.assertIsNotNone(audit.incomplete(3, files))
        self.assertIsNotNone(audit.incomplete(2, {}))

    def test_outside_scope_even_when_reverted_in_another_turn(self) -> None:
        files: dict[str, bytes] = {}
        audit = Delivery(DOCS, BASE, files.copy, {}, ("notes.txt",))
        audit.observe([SYSTEM, USER])
        files["index.ts"] = b"outside"
        audit.observe([SYSTEM, USER])
        files.clear()
        audit.observe([SYSTEM, USER])
        self.assertEqual([1, 2], audit.edits)
        self.assertEqual({"outside-fixture-scope"}, audit.failures)

    def test_unknown_order_and_malformed_history_are_incomplete(self) -> None:
        files = {"notes.txt": b"before"}
        early = Delivery(DOCS, BASE, files.copy, {}, ("notes.txt",))
        early.observe([SYSTEM, USER])
        self.assertIsNotNone(early.incomplete(1, files))
        bad = Delivery(DOCS, BASE, files.copy, files, ("notes.txt",))
        bad.observe([SYSTEM, None])
        self.assertIsNotNone(bad.incomplete(1, files))

    def test_control_and_unexpected_standards(self) -> None:
        audit = Delivery(DOCS, (), dict, {}, ())
        audit.observe([USER])
        self.assertFalse(audit.failures)
        audit.observe([SYSTEM, USER])
        self.assertEqual({"request-2:unexpected:general-guidelines.md"}, audit.failures)
        candidate = Delivery(DOCS, BASE, dict, {}, ())
        candidate.observe([NATIVE, USER])
        self.assertEqual({"request-1:unexpected:typescript-rules.md"}, candidate.failures)
        candidate.observe([SYSTEM, SYSTEM, USER])
        self.assertIn("request-2:duplicate:general-guidelines.md", candidate.failures)

    def test_only_selected_login_is_used_and_never_forwarded_to_ollama(self) -> None:
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"HOME": home}, clear=True):
            self.assertRaises(ProfileError, _credential, DEFAULT_MODEL)  # noqa: PT027 - unittest.
            self.assertRaises(ProfileError, _credential, "ollama/model:cloud")  # noqa: PT027 - unittest.
            auth = Path(home) / ".local/share/opencode/auth.json"
            auth.parent.mkdir(parents=True)
            auth.write_text('{"deepseek":{"type":"api","key":"fixture"}}', encoding="utf-8")
            self.assertEqual("fixture", _credential(DEFAULT_MODEL))
            self.assertEqual("", _credential("ollama/local"))
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "explicit"}):
                self.assertEqual("explicit", _credential(DEFAULT_MODEL))

    def test_fixed_provider_destination_and_no_redirects(self) -> None:
        with (
            patch("scripts.benchmark_profiles.HTTPSConnection") as remote,
            patch("scripts.benchmark_profiles.HTTPConnection") as local,
        ):
            for login, transport in (("fixture", remote), ("", local)):
                response = transport.return_value.getresponse.return_value.__enter__.return_value
                response.status = 200
                response.headers.get_content_type.return_value = "text/event-stream"
                response.__iter__.return_value = [b"data: [DONE]\n"]
                self.assertEqual(list(_forward(b"body", login)), [b"data: [DONE]\n"])
                headers = {"Content-Type": "application/json"}
                if login:
                    headers["Authorization"] = "Bearer fixture"
                transport.return_value.request.assert_called_once_with("POST", "/v1/chat/completions", b"body", headers)
                response.status = 307
                with self.assertRaises(ProfileError):  # noqa: PT027 - unittest.
                    list(_forward(b"body", login))
            self.assertEqual("api.deepseek.com", remote.call_args.args[0])
            self.assertEqual(("127.0.0.1", 11434), local.call_args.args)


class ProfileCommandTests(unittest.TestCase):
    def test_experiment_runs_one_flagged_batch_and_keeps_history_separate(self) -> None:
        passed = replace(_rep(), request_count=2, edit_requests=(1,))
        control = replace(passed, global_guidelines_copies=0, instruction_tokens=0)
        failed = replace(passed, passed=False)
        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()),
            patch.object(benchmark_sessions, "_version", return_value="2.6.7"),
            patch.object(benchmark_sessions, "_run_session") as run,
        ):
            run.side_effect = [control, passed, failed, passed, failed, control, failed, control, passed] * 13
            self.assertEqual(1, main(["profiles", "--opencode", "offline"]))
            self.assertEqual(117, run.call_count)
            for call in run.call_args_list:
                case = call.kwargs["case"]
                self.assertEqual(CASE_SCOPES[case.case_id], case.profile_scopes)
            base = Path(".baseline")
            (path,) = (base / "profiles").glob("*/evidence.json")
            evidence = load_evidence(path)
            self.assertEqual("complete", evidence.status)
            self.assertEqual(PROFILE_METHOD, evidence.environment.measurement_method)
            self.assertIn("profiles", evidence.inputs)
            self.assertEqual("flagged", json.loads(path.with_name("evaluation.json").read_bytes())["status"])
            self.assertFalse(list(base.rglob("decision.json")))
            self.assertFalse((base / "local-history").exists())
            self.assertTrue((base / "usage-ledger.json").is_file())
            with self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest.
                benchmark_history.record(
                    history_dir=base,
                    record_path=path,
                    kind="live",
                    revision="unknown",
                    run_id="offline",
                    run_attempt="1",
                    workflow="local",
                    run_url="",
                    trigger="profiles",
                    label="evidence",
                )

    def test_wrong_profile_fails_before_any_session(self) -> None:
        policy = load_policy(DEFAULT_POLICY)
        self.assertEqual(set(CASE_SCOPES), {case.case_id for case in load_cases(policy=policy)})
        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            redirect_stderr(io.StringIO()) as errors,
            redirect_stdout(io.StringIO()),
            patch.object(benchmark_sessions, "_version", return_value="2.6.7"),
            patch.object(benchmark_sessions, "_run_session") as run,
            patch.dict(CASE_SCOPES, {"typescript-input": ("general",)}),
        ):
            self.assertEqual(1, main(["profiles", "--opencode", "offline"]))
            self.assertIn("typescript-input", errors.getvalue())
            run.assert_not_called()
