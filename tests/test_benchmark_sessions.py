"""Tests for OpenCode live evidence collection, evaluation, and release gates."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sqlite3
import stat
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast, override
from unittest.mock import patch

from scripts import benchmark_config, benchmark_sessions
from scripts.benchmark_sessions import (
    Decision,
    Environment,
    Evidence,
    LiveError,
    Repetition,
    RunMetadata,
    TokenTotals,
    _command_env,
)
from tests.harness import REPO_ROOT

FAKE_OPENCODE = r"""
import base64
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


def handler_class():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def send_json(self, status, value):
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            expected = "Basic " + base64.b64encode(
                ("opencode:" + os.environ.get("OPENCODE_SERVER_PASSWORD", "")).encode()
            ).decode()
            if self.headers.get("Authorization") != expected:
                self.send_json(401, {"error": "unauthorized"})
                return
            path = urlparse(self.path).path
            home = Path(os.environ["HOME"])
            rules = home / ".config/opencode/AGENTS.md"
            is_installed = rules.is_file()
            if path.endswith("/context/usage"):
                if os.environ.get("OPENCODE_FAKE_USAGE_ERROR"):
                    self.send_json(500, {"error": "unavailable"})
                    return
                startup = os.environ.get("OPENCODE_FAKE_STARTUP")
                global_tokens = int(startup) if startup is not None else (12000 if is_installed else 0)
                buckets = [
                    {"id": "baseline", "tokens": 1000},
                    {"id": "cm_catalog", "tokens": 2000},
                    {"id": "agents_local", "tokens": global_tokens},
                    {"id": "skills", "tokens": 3107},
                ]
                system = [{"tokens": 1000}, {"tokens": 500}]
                if is_installed:
                    system.append({"tokens": global_tokens})
                self.send_json(
                    200,
                    {
                        "buckets": buckets,
                        "sessionID": "ses_fake", "throughSeq": 23, "compacted": False, "compactionCount": 0,
                        "prompt": {"source": "live", "system": system, "tools": [{"tokens": 2000}]},
                        "steps": [
                            {"seq": 7, "messageID": "msg_1", "prompt": 5003, "input": 5000,
                             "output": 200, "reasoning": 10, "cacheRead": 1, "cacheWrite": 2},
                            {"seq": 15, "messageID": "msg_2", "prompt": 103, "input": 100,
                             "output": 20, "reasoning": 5, "cacheRead": 1, "cacheWrite": 2}
                        ],
                    },
                )
                return
            if "/context/raw" in path:
                if os.environ.get("OPENCODE_FAKE_RAW_ERROR"):
                    self.send_json(500, {"error": "unavailable"})
                    return
                # The pinned reference and candidate can install different rules.
                text = rules.read_text(encoding="utf-8") if is_installed else ""
                missing = os.environ.get("OPENCODE_FAKE_MISSING_RULE")
                if missing:
                    doc = Path(os.environ["OPENCODE_FAKE_ROOT"]) / "docs" / missing
                    text = text.replace(doc.read_text(encoding="utf-8").rstrip("\n"), "")
                if os.environ.get("OPENCODE_FAKE_DUPLICATE_GUIDELINES"):
                    text = text + "\n\n" + text
                parts = [("system", "baseline", 1000, "built-in"), ("system", "skills", 500, "catalog")]
                if is_installed:
                    size = int(os.environ.get("OPENCODE_FAKE_STARTUP", 12000))
                    parts.append(("system", "agents_local", size, f"Instructions from: {rules.resolve()}\n{text}"))
                parts.extend([("tools", "cm_catalog", 2000, "definitions"), ("messages", "skills", 2607, "late")])
                parts.append(("messages", "agents_local", 100, rules.read_text() if is_installed else "late"))
                self.send_json(200, {"data": {
                    "sessionID": "ses_fake", "throughSeq": 23, "source": "live", "measuredPrompt": 103,
                    "parts": [{"index": i, "slot": slot, "category": cat, "tokens": count, "text": txt}
                              for i,(slot,cat,count,txt) in enumerate(parts)]}})
                return
            if path == "/api/skill":
                skills = []
                base = home / ".agents/skills"
                if base.is_dir():
                    for child in sorted(base.iterdir()):
                        if (child / "SKILL.md").is_file():
                            skills.append({"id": child.name})
                if os.environ.get("OPENCODE_FAKE_SKILL_PAYLOAD") == "list":
                    self.send_json(200, skills)
                else:
                    self.send_json(200, {"data": skills})
                return
            self.send_json(404, {"error": "not found"})
    return Handler


args = sys.argv[1:]
if args == ["--version"]:
    print("opencode v" + os.environ.get("OPENCODE_FAKE_VERSION", "2.6.7"))
    sys.exit(0)
if args and args[0] == "serve":
    host = "127.0.0.1"
    port = 0
    index = 1
    while index < len(args):
        if args[index] == "--hostname":
            host = args[index + 1]
            index += 2
        elif args[index] == "--port":
            port = int(args[index + 1])
            index += 2
        else:
            index += 1
    server = ThreadingHTTPServer((host, port), handler_class())
    print(f"server listening on http://{host}:{port}", flush=True)
    server.serve_forever()
if args and args[0] == "run":
    if os.environ.get("OPENCODE_FAKE_RUN_FAIL"):
        print("provider failure", file=sys.stderr)
        sys.exit(2)
    sleep_for = float(os.environ.get("OPENCODE_FAKE_RUN_SLEEP", "0"))
    if sleep_for:
        time.sleep(sleep_for)
    prompt = args[-1]
    write = re.search(r"WRITE (\S+) (.*)", prompt)
    if write:
        target = Path.cwd() / write.group(1)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(write.group(2) + "\n", encoding="utf-8")
    print(json.dumps({"type":"step_start","sessionID":"ses_fake","part":{"type":"step-start","messageID":"msg_1"}}))
    print(json.dumps({"type":"step_finish","sessionID":"ses_fake","part":{
        "type":"step-finish","messageID":"msg_1","tokens":{"input":5000,"output":200,"reasoning":10,
        "cache":{"read":1,"write":2}}}}))
    print(json.dumps({"type":"step_start","sessionID":"ses_fake","part":{"type":"step-start","messageID":"msg_2"}}))
    print(json.dumps({"type": "text", "sessionID": "ses_fake", "part": {"type": "text", "text": "done"}}))
    skill = re.search(r"SKILL (\S+)", prompt)
    if skill:
        print(json.dumps({
            "type": "tool_use",
            "sessionID": "ses_fake",
            "part": {"type": "tool", "tool": "skill", "state": {"input": {"id": skill.group(1)}}},
        }))
    print(json.dumps({
        "type": "step_finish",
        "sessionID": "ses_fake",
        "part": {
            "type": "step-finish",
            "messageID": "msg_2",
            "tokens": {"input": 100, "output": 20, "reasoning": 5, "cache": {"read": 1, "write": 2}, "total": 128},
        },
    }))
    sys.exit(0)
print("unsupported fake invocation", file=sys.stderr)
sys.exit(3)
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError
    return cast("dict[str, object]", value)


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _fake_opencode(directory: Path) -> Path:
    executable = directory / "opencode"
    executable.write_text(f"#!{sys.executable}\n{textwrap.dedent(FAKE_OPENCODE)}", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | stat.S_IEXEC)
    return executable


def _run_metadata(started_at: str = "2026-12-20T10:00:00+00:00") -> RunMetadata:
    return RunMetadata(
        revision="abc123",
        run_id="42",
        run_attempt="1",
        workflow="test",
        run_url="https://example.invalid/run/42",
        trigger="manual",
        started_at=started_at,
        completed_at="2026-12-20T10:05:00+00:00",
    )


def _probe_case(cases_dir: Path) -> None:
    fixture = cases_dir / "probe" / "fixture"
    _write(fixture / "answer.txt", "draft\n")
    _write(
        cases_dir / "probe" / "case.json",
        json.dumps(
            {
                "id": "probe",
                "description": "Probe",
                "prompt": "WRITE answer.txt done",
                "expected_rules": ["general-guidelines.md"],
                "allowed_changes": ["answer.txt"],
                "forbidden_edits": [],
                "checks": [{"type": "file_equals", "path": "answer.txt", "value": "done\n"}],
            }
        ),
    )


def _policy(repetitions: int = 1, required_cases: tuple[str, ...] = ("probe",)) -> benchmark_config.Policy:
    policy = benchmark_config.load_policy(REPO_ROOT / "benchmarks" / "policy.json")
    return replace(
        policy,
        live=replace(
            policy.live,
            repetitions=repetitions,
            min_pass_repetitions=min(policy.live.min_pass_repetitions, repetitions),
            required_cases=required_cases,
        ),
    )


def _rep(  # noqa: PLR0913 - test fixture exposes each repetition field.
    *,
    startup: int = 1000,
    passed: bool = True,
    status: str = "complete",
    rules_observed: bool = True,
    missing_rules: tuple[str, ...] = (),
    copies: int = 1,
) -> Repetition:
    return Repetition(
        status=status,
        passed=passed if status == "complete" else None,
        instruction_tokens=50 if copies else 0,
        first_request_tokens=100,
        startup_tokens=startup if status == "complete" else None,
        startup_source="live",
        bucket_tokens={"baseline": 100, "cm_catalog": 200} if status == "complete" else {},
        session_tokens=(
            TokenTotals(input=100, output=20, reasoning=0, cache_read=0, cache_write=0, source="context_usage_steps")
            if status == "complete"
            else None
        ),
        rules_available=status == "complete",
        rules_observed=rules_observed,
        global_guidelines_copies=copies,
        missing_rules=missing_rules,
        skills_loaded=(),
        skill_ids=("alpha",),
        failed_checks=() if passed else ("file_equals:answer.txt",),
        error=None if status == "complete" else "timeout",
    )


def _evidence(  # noqa: PLR0913 - test fixture exposes each evidence dimension.
    *,
    startup: int = 1000,
    passed: bool = True,
    rules_observed: bool = True,
    missing_rules: tuple[str, ...] = (),
    copies: int = 1,
    cases: tuple[str, ...] = ("probe",),
    version: str = "2.6.7",
    model: str = "test/model",
    status: str = "complete",
    missing: tuple[str, ...] = (),
    candidate_startup: int | None = None,
    candidate_passed: bool | None = None,
) -> Evidence:
    built: dict[str, dict[str, tuple[Repetition, ...]]] = {}
    for case_id in cases:
        control = _rep(startup=startup, passed=passed, copies=0)
        reference = _rep(startup=startup, passed=passed)
        candidate = _rep(
            startup=startup if candidate_startup is None else candidate_startup,
            passed=passed if candidate_passed is None else candidate_passed,
            rules_observed=rules_observed,
            missing_rules=missing_rules,
            copies=copies,
        )
        built[case_id] = {"control": (control,), "reference": (reference,), "candidate": (candidate,)}
    return Evidence(
        status=status,
        environment=Environment(version, model, "settings"),
        inputs={
            "reference_revision": "f" * 40,
            "distribution": "a",
            "installer": "b",
            "cases": "c",
            "scorer": "d",
            "policy": "e",
        },
        repetitions=1,
        run=_run_metadata(),
        cases=built,
        missing=missing,
    )


class FakeOpencodeTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.executable = _fake_opencode(self.root)
        self.cases = self.root / "cases"
        _probe_case(self.cases)
        self.policy = _policy()

    def _env(self, **values: str) -> contextlib.AbstractContextManager[dict[str, str]]:
        base = {"OPENCODE_FAKE_ROOT": str(REPO_ROOT)}
        base.update(values)
        return patch.dict(os.environ, base)

    def test_command_env_isolates_opencode_config_and_preserves_provider_auth(self) -> None:
        home = self.root / "home"
        overrides = {
            "OPENCODE_CLI_CONFIG_CONTENT": '{"theme":{"name":"sentinel"}}',
            "OPENCODE_CONFIG": str(self.root / "sentinel.json"),
            "OPENCODE_CONFIG_CONTENT": '{"username":"sentinel"}',
            "OPENCODE_CONFIG_DIR": str(self.root / "sentinel-config"),
            "OPENCODE_TEST_HOME": str(self.root / "sentinel-home"),
        }
        auth = {"DEEPSEEK_API_KEY": "sentinel-deepseek", "OPENCODE_API_KEY": "sentinel-opencode"}
        with patch.dict(os.environ, overrides | auth, clear=True):
            env = _command_env(home)
        self.assertEqual(str(home), env["HOME"])
        self.assertEqual(str(home), env["USERPROFILE"])
        self.assertFalse(overrides.keys() & env.keys())
        for key, value in auth.items():
            self.assertEqual(value, env[key])

    def test_real_case_inventory_matches_required_tasks(self) -> None:
        cases = benchmark_sessions.load_cases(
            REPO_ROOT / "benchmarks" / "cases", benchmark_config.load_policy(REPO_ROOT / "benchmarks" / "policy.json")
        )
        self.assertEqual(13, len(cases))
        self.assertEqual(
            {
                "git-commit-scope",
                "documentation-link",
                "typescript-input",
                "typescript-modules",
                "typescript-suppression",
                "react-derived-state",
                "mui-theme-tokens",
                "lint-fix-preserve-policy",
                "sql-left-join",
                "sql-leading-commas",
                "plsql-null-behavior",
                "plsql-private-procedure",
                "unrelated-plain-edit",
            },
            {case.case_id for case in cases},
        )

    def test_invalid_cases_and_policy_inventory_are_rejected(self) -> None:
        with self._env(), self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.load_cases(self.cases, _policy(required_cases=("other",)))
        bad = self.root / "bad" / "badcase" / "case.json"
        _write(bad, "not json")
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.load_cases(self.root / "bad")
        _write(
            bad,
            json.dumps(
                {
                    "id": "wrong",
                    "prompt": "x",
                    "expected_rules": [],
                    "allowed_changes": [],
                    "forbidden_edits": [],
                    "checks": [],
                }
            ),
        )
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.load_cases(self.root / "bad")
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.load_cases(self.root / "missing")

    def test_run_evidence_observes_startup_tokens_and_rule_discovery(self) -> None:
        with self._env(OPENCODE_FAKE_VERSION="2.8.0"), redirect_stdout(io.StringIO()):
            evidence = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
            )
        self.assertEqual("complete", evidence.status)
        self.assertEqual((), evidence.missing)
        self.assertEqual("2.8.0", evidence.environment.opencode_version)
        variants = evidence.cases["probe"]
        candidate = variants["candidate"][0]
        reference = variants["reference"][0]
        control = variants["control"][0]
        for installed in (candidate, reference):
            self.assertTrue(installed.passed)
            self.assertEqual((), installed.missing_rules)
            self.assertTrue(installed.rules_observed)
            self.assertEqual(1, installed.global_guidelines_copies)
            self.assertEqual(15500, installed.startup_tokens)
            self.assertEqual(12000, installed.instruction_tokens)
            self.assertEqual(5003, installed.first_request_tokens)
            self.assertEqual(TokenTotals(5100, 220, 15, 2, 4, "context_usage_steps"), installed.session_tokens)
            self.assertEqual("live", installed.startup_source)
            if installed.session_tokens is not None:
                self.assertEqual("context_usage_steps", installed.session_tokens.source)
            self.assertTrue(installed.skill_ids)
        self.assertEqual(3500, control.startup_tokens)
        self.assertEqual(0, control.instruction_tokens)
        rendered = json.dumps(evidence.to_obj())
        self.assertNotIn("prompt", rendered)
        self.assertNotIn("done", rendered)

    def test_sqlite_setup_failure_keeps_usage_and_marks_results_incomplete(self) -> None:
        with self._env(), patch("scripts.benchmark_sql.sqlite3.connect", side_effect=sqlite3.OperationalError):
            batch = benchmark_sessions.run_evidence(
                REPO_ROOT,
                benchmark_config.load_policy(benchmark_sessions.DEFAULT_POLICY),
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                case_ids=("sql-left-join",),
            )
        self.assertEqual("incomplete", batch.status)
        for variant, (record,) in batch.cases["sql-left-join"].items():
            with self.subTest(variant=variant):
                self.assertIsNone(record.passed)
                self.assertIn("SQLite scoring unavailable", record.error or "")
                self.assertEqual(TokenTotals(5100, 220, 15, 2, 4, "run_events"), record.session_tokens)

    def test_run_evidence_stops_launching_sessions_after_budget(self) -> None:
        ledger = self.root / "usage-ledger.json"
        with self._env(), redirect_stdout(io.StringIO()):
            evidence = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model=benchmark_sessions.DEFAULT_MODEL,
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
                budget_usd=1e-12,
                ledger_path=ledger,
            )
        self.assertEqual("incomplete", evidence.status)
        self.assertTrue(any("budget" in marker for marker in evidence.missing))
        variants = evidence.cases["probe"]
        self.assertEqual(1, sum(rep.status == "complete" for reps in variants.values() for rep in reps))
        stored = json.loads(ledger.read_text(encoding="utf-8"))
        self.assertEqual(1, stored["schema_version"])
        self.assertTrue(stored["days"])

    def test_run_evidence_resumes_only_missing_sessions_and_checkpoints_progress(self) -> None:
        checkpoint = self.root / "checkpoint.json"
        real = benchmark_sessions._run_session  # noqa: SLF001 - exercise resume around the real runner.
        first_calls: list[str] = []

        def first_session(  # noqa: PLR0913 - mirrors the runner signature under test.
            *,
            root: Path,
            case: benchmark_sessions.Case,
            variant: str,
            executable: str,
            model: str,
            timeout: int,
            repetition_number: int,
        ) -> Repetition:
            first_calls.append(variant)
            if variant == "reference":
                return benchmark_sessions._incomplete(  # noqa: SLF001 - simulate a failed session.
                    repetition_number, "simulated failure"
                )
            return real(
                root=root,
                case=case,
                variant=variant,
                executable=executable,
                model=model,
                timeout=timeout,
                repetition_number=repetition_number,
            )

        with self._env(), patch.object(benchmark_sessions, "_run_session", side_effect=first_session):
            partial = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
                on_update=lambda item: _write_json(checkpoint, item.to_obj()),
            )
        self.assertEqual(["control", "reference", "candidate"], first_calls)
        self.assertEqual("incomplete", partial.status)
        stored = benchmark_sessions.load_evidence(checkpoint)
        self.assertEqual("incomplete", stored.status)
        self.assertEqual("incomplete", stored.cases["probe"]["reference"][0].status)
        # A damaged checkpoint must be collected again even when its label survived.
        stored.cases["probe"]["reference"] = (replace(stored.cases["probe"]["candidate"][0], startup_tokens=None),)

        resumed_calls: list[str] = []

        def second_session(  # noqa: PLR0913 - mirrors the runner signature under test.
            *,
            root: Path,
            case: benchmark_sessions.Case,
            variant: str,
            executable: str,
            model: str,
            timeout: int,
            repetition_number: int,
        ) -> Repetition:
            resumed_calls.append(variant)
            return real(
                root=root,
                case=case,
                variant=variant,
                executable=executable,
                model=model,
                timeout=timeout,
                repetition_number=repetition_number,
            )

        with (
            self._env(),
            patch.object(benchmark_sessions, "_run_session", side_effect=second_session),
        ):
            resumed = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
                previous=stored,
            )
        self.assertEqual(["reference"], resumed_calls)
        self.assertEqual("complete", resumed.status)
        self.assertEqual(1, len(resumed.cases["probe"]["reference"]))
        self.assertEqual("complete", resumed.cases["probe"]["reference"][0].status)
        mismatch_calls: list[str] = []

        def mismatch_session(  # noqa: PLR0913 - mirrors the runner signature under test.
            *,
            root: Path,
            case: benchmark_sessions.Case,
            variant: str,
            executable: str,
            model: str,
            timeout: int,
            repetition_number: int,
        ) -> Repetition:
            mismatch_calls.append(variant)
            return real(
                root=root,
                case=case,
                variant=variant,
                executable=executable,
                model=model,
                timeout=timeout,
                repetition_number=repetition_number,
            )

        incompatible = replace(resumed, environment=replace(resumed.environment, model="other/model"))
        with (
            self._env(),
            patch.object(benchmark_sessions, "_run_session", side_effect=mismatch_session),
        ):
            fresh = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
                previous=incompatible,
            )
        self.assertEqual(["control", "reference", "candidate"], mismatch_calls)
        self.assertEqual("complete", fresh.status)
        mismatch_calls.clear()
        stale = replace(
            resumed,
            run=replace(
                resumed.run,
                started_at="2020-01-01T00:00:00+00:00",
                completed_at="2020-01-01T00:05:00+00:00",
            ),
        )
        with (
            self._env(),
            patch.object(benchmark_sessions, "_run_session", side_effect=mismatch_session),
        ):
            refreshed = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
                previous=stale,
            )
        self.assertEqual(["control", "reference", "candidate"], mismatch_calls)
        self.assertEqual("complete", refreshed.status)

    def test_run_evidence_marks_failures_and_missing_telemetry_incomplete(self) -> None:
        with self._env(OPENCODE_FAKE_RUN_FAIL="1"):
            failed = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
            )
        self.assertEqual("incomplete", failed.status)
        self.assertTrue(failed.missing)
        with self._env(OPENCODE_FAKE_USAGE_ERROR="1"):
            no_usage = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
            )
        self.assertEqual("incomplete", no_usage.status)
        self.assertTrue(no_usage.cases["probe"]["candidate"][0].passed)
        self.assertEqual(
            TokenTotals(5100, 220, 15, 2, 4, "run_events"), no_usage.cases["probe"]["candidate"][0].session_tokens
        )
        with self._env(OPENCODE_FAKE_SKILL_PAYLOAD="list"):
            listed = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
            )
        self.assertTrue(listed.cases["probe"]["candidate"][0].skill_ids)

    def test_missing_rule_and_run_command_errors(self) -> None:
        with self._env(OPENCODE_FAKE_MISSING_RULE="general-guidelines.md"):
            evidence = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
            )
        self.assertIn("general-guidelines.md", evidence.cases["probe"]["candidate"][0].missing_rules)
        with self._env(OPENCODE_FAKE_DUPLICATE_GUIDELINES="1"):
            duplicate = benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                repetitions=1,
                cases_dir=self.cases,
            )
        self.assertEqual(2, duplicate.cases["probe"]["candidate"][0].global_guidelines_copies)
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model=" ",
                run=_run_metadata(),
                cases_dir=self.cases,
            )
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.run_evidence(
                REPO_ROOT,
                self.policy,
                executable=str(self.executable),
                model="test/model",
                run=_run_metadata(),
                cases_dir=self.cases,
                case_ids=("unknown",),
            )


class EvaluationTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.policy = _policy()

    def test_unlabeled_measurements_remain_readable_but_cannot_pass_or_clear_a_retry(self) -> None:
        serialized = _evidence().to_obj()
        del _mapping(serialized["environment"])["measurement_method"]
        legacy = benchmark_sessions.parse_evidence(serialized)
        self.assertEqual("legacy-buckets", legacy.environment.measurement_method)
        retry = benchmark_sessions.evaluate_evidence(legacy, self.policy)
        self.assertEqual("incomplete", retry.status)
        initial = _evidence(candidate_passed=False)
        decision = benchmark_sessions.confirm(
            benchmark_sessions.evaluate_evidence(initial, self.policy), initial, retry, legacy
        )
        self.assertEqual("incomplete", decision.status)
        self.assertEqual((), decision.cleared_cases)

    def test_reject_incomplete_or_inconsistent_provider_steps(self) -> None:
        step = {
            "messageID": "m",
            "seq": 7,
            "input": 0,
            "output": 1,
            "cacheRead": 2,
            "cacheWrite": 3,
            "reasoning": 0,
            "prompt": 5,
        }
        tokens = TokenTotals(0, 1, 0, 2, 3, "run_events")
        events = benchmark_sessions._RunEvents("s", ("m",), (("m", tokens),), (), (), valid=True)  # noqa: SLF001 - telemetry fixture.
        usage: dict[str, object] = {"steps": [step], "compacted": False, "compactionCount": 0, "throughSeq": 10}
        collect = benchmark_sessions._context_steps  # noqa: SLF001 - exercise wire validation.
        self.assertEqual(5, collect(usage, events)[0].prompt)
        mutations: tuple[dict[str, object], ...] = (
            {"steps": [{}]},
            {"steps": []},
            {"steps": [step | {"prompt": 0}]},
            {"steps": [step | {"input": False}]},
            {"steps": [step | {"reasoning": None}]},
            {"steps": [step | {"messageID": "other"}]},
            {"steps": [step | {"output": 2}]},
            {"throughSeq": 5},
            {"compacted": True},
            {"compactionCount": 1},
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.assertRaises(LiveError, collect, usage | mutation, events)  # noqa: PT027 - unittest.
        for damaged in (
            replace(events, starts=("earlier", "m")),
            replace(events, finishes=()),
            replace(events, starts=("m",) * 201, finishes=events.finishes * 201),
        ):
            self.assertRaises(LiveError, collect, usage, damaged)  # noqa: PT027 - unittest.

    def test_raw_estimates_require_the_same_complete_snapshot(self) -> None:
        usage: dict[str, object] = {
            "throughSeq": 9,
            "sessionID": "s",
            "prompt": {"source": "live", "system": [{"tokens": 7}], "tools": [{"tokens": 2}]},
        }
        parts = [
            {"index": 0, "slot": "system", "category": "baseline", "tokens": 7, "text": "base"},
            {"index": 1, "slot": "tools", "category": "cm_catalog", "tokens": 2, "text": "catalog"},
            {"index": 2, "slot": "messages", "category": "skills", "tokens": 500},
        ]
        raw: dict[str, object] = {
            "sessionID": "s",
            "throughSeq": 9,
            "measuredPrompt": 42,
            "source": "live",
            "parts": parts,
        }
        collect = benchmark_sessions._startup  # noqa: SLF001 - exercise wire validation.
        self.assertEqual(9, collect(usage, raw, "s", 42).total)
        mutations: tuple[dict[str, object], ...] = (
            {"sessionID": "other"},
            {"throughSeq": 10},
            {"source": "estimated"},
            {"measuredPrompt": 7},
            {"parts": []},
            {"parts": parts[:1]},
            {"parts": [parts[0] | {"text": None}, *parts[1:]]},
            {"parts": [parts[0] | {"slot": "unknown"}, *parts[1:]]},
            {"parts": parts[::-1]},
            {"parts": [parts[0] | {"tokens": 0}, *parts[1:]]},
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.assertRaises(LiveError, collect, usage, raw | mutation, "s", 42)  # noqa: PT027 - unittest.

    def test_only_completed_skill_calls_count_as_loaded(self) -> None:
        events = benchmark_sessions._parse_run_events(  # noqa: SLF001 - CLI event format.
            "\n".join(
                json.dumps(
                    {"type": "tool_use", "part": {"tool": "skill", "state": {"status": status, "input": {"id": name}}}}
                )
                for name, status in (("ready", "completed"), ("denied", "error"), ("waiting", "pending"))
            )
        )
        self.assertEqual(("ready",), events.skills)
        self.assertEqual(3, len(events.tools))

    def test_partial_measurements_never_hide_a_task_regression(self) -> None:
        batch = replace(_evidence(candidate_passed=False), repetitions=3)
        variants = batch.cases["probe"]
        for variant in variants:
            variants[variant] *= 3
        candidate = variants["candidate"][0]
        for damaged in (
            replace(candidate, startup_tokens=None),
            replace(candidate, instruction_tokens=None),
            replace(candidate, first_request_tokens=None),
            replace(candidate, first_request_tokens=101),
            replace(candidate, session_tokens=None),
            replace(candidate, bucket_tokens={}),
            replace(candidate, startup_source=None),
        ):
            for count in (1, 3):
                with self.subTest(damaged=damaged, count=count):
                    variants["candidate"] = (damaged,) * count + (candidate,) * (3 - count)
                    result = benchmark_sessions.evaluate_evidence(batch, _policy(3))
                    self.assertEqual("incomplete", result.status)
                    self.assertEqual("incomplete", result.cases["probe"]["status"])
                    self.assertEqual(("probe",), result.flagged)
                    self.assertIn("task_pass_regressed", {item["code"] for item in result.violations})
                    self.assertEqual("incomplete", benchmark_sessions.confirm(result, batch, None, None).status)

    def test_evaluation_flags_startup_growth_and_pass_drop_above_thresholds(self) -> None:
        no_flag = benchmark_sessions.evaluate_evidence(_evidence(candidate_startup=1100, passed=True), self.policy)
        self.assertEqual("pass", no_flag.status)
        self.assertEqual((), no_flag.flagged)
        flagged = benchmark_sessions.evaluate_evidence(
            _evidence(candidate_startup=1102, candidate_passed=False), self.policy
        )
        self.assertEqual("flagged", flagged.status)
        self.assertEqual(("probe",), flagged.flagged)
        codes = {item["code"] for item in flagged.violations}
        self.assertEqual({"startup_tokens_regressed", "task_pass_regressed"}, codes)

    def test_full_suite_uses_medians_and_majorities_but_requires_guidance_every_time(self) -> None:
        policy = _policy(3)
        for baseline, limit in ((1000, 1100), (4000, 4200)):
            with self.subTest(baseline=baseline):
                batch = replace(_evidence(startup=baseline), repetitions=3)
                variants = batch.cases["probe"]
                variants["control"] *= 3
                variants["reference"] *= 3
                passed = _rep(startup=limit)
                failed = _rep(startup=limit + 1, passed=False)
                variants["candidate"] = (passed, passed, failed)
                self.assertEqual("pass", benchmark_sessions.evaluate_evidence(batch, policy).status)
                variants["candidate"] = (passed, failed, failed)
                flagged = benchmark_sessions.evaluate_evidence(batch, policy)
                self.assertEqual("flagged", flagged.status)
                self.assertEqual(
                    {"startup_tokens_regressed", "task_pass_regressed"}, {item["code"] for item in flagged.violations}
                )
                variants["candidate"] = (passed, passed, replace(passed, rules_observed=False))
                result = benchmark_sessions.evaluate_evidence(batch, policy)
                self.assertEqual("fail", benchmark_sessions.confirm(result, batch, None, None).status)

    def test_evaluation_guidance_version_and_incomplete_handling(self) -> None:
        missing_guidance = benchmark_sessions.evaluate_evidence(
            _evidence(rules_observed=False, missing_rules=("general-guidelines.md",)),
            self.policy,
        )
        self.assertEqual("fail", missing_guidance.status)
        self.assertIn("required_guidance_missing", {item["code"] for item in missing_guidance.violations})
        duplicate = benchmark_sessions.evaluate_evidence(_evidence(copies=2), self.policy)
        self.assertEqual("fail", duplicate.status)
        self.assertEqual("fail", duplicate.cases["probe"]["status"])
        upgraded = benchmark_sessions.evaluate_evidence(_evidence(version="2.7.0"), self.policy)
        self.assertEqual("pass", upgraded.status)
        self.assertEqual("2.7.0", upgraded.environment.opencode_version)
        incomplete = benchmark_sessions.evaluate_evidence(
            _evidence(status="incomplete", missing=("boom",)), self.policy
        )
        self.assertEqual("incomplete", incomplete.status)
        absent = benchmark_sessions.evaluate_evidence(_evidence(cases=("other",)), self.policy)
        self.assertEqual("incomplete", absent.status)

    def test_confirmation_pass_fail_clear_incomplete_and_guidance(self) -> None:
        initial = benchmark_sessions.evaluate_evidence(
            _evidence(candidate_startup=5000, candidate_passed=False), self.policy
        )
        passing_retry = benchmark_sessions.evaluate_evidence(
            _evidence(candidate_startup=1000, passed=True), self.policy
        )
        decision = benchmark_sessions.confirm(
            initial,
            _evidence(candidate_startup=5000, candidate_passed=False),
            passing_retry,
            _evidence(),
            completed_at="2026-12-20T11:00:00+00:00",
        )
        self.assertEqual("pass", decision.status)
        self.assertEqual(("probe",), decision.cleared_cases)
        failing_retry = benchmark_sessions.evaluate_evidence(
            _evidence(candidate_startup=5000, candidate_passed=False), self.policy
        )
        confirmed = benchmark_sessions.confirm(
            initial,
            _evidence(candidate_startup=5000, candidate_passed=False),
            failing_retry,
            _evidence(candidate_startup=5000, candidate_passed=False),
        )
        self.assertEqual("fail", confirmed.status)
        self.assertEqual(("probe",), confirmed.confirmed_cases)
        guidance_retry = benchmark_sessions.evaluate_evidence(_evidence(copies=2), self.policy)
        guidance_decision = benchmark_sessions.confirm(
            initial,
            _evidence(candidate_startup=5000, candidate_passed=False),
            guidance_retry,
            _evidence(copies=2),
        )
        self.assertEqual("fail", guidance_decision.status)
        self.assertEqual(("probe",), guidance_decision.confirmed_cases)
        self.assertEqual((), guidance_decision.cleared_cases)
        changed_retry = benchmark_sessions.evaluate_evidence(
            _evidence(status="incomplete", missing=("benchmark inputs changed during collection",)),
            self.policy,
            case_ids=initial.flagged,
        )
        changed_decision = benchmark_sessions.confirm(
            initial,
            _evidence(candidate_startup=5000, candidate_passed=False),
            changed_retry,
            _evidence(status="incomplete", missing=("benchmark inputs changed during collection",)),
        )
        self.assertEqual("incomplete", changed_decision.status)
        self.assertEqual((), changed_decision.cleared_cases)
        self.assertIn("benchmark inputs changed during collection", changed_decision.missing)
        missing_retry = benchmark_sessions.confirm(
            initial, _evidence(candidate_startup=5000, candidate_passed=False), None, None
        )
        self.assertEqual("incomplete", missing_retry.status)
        clean = benchmark_sessions.evaluate_evidence(_evidence(), self.policy)
        self.assertEqual(
            "pass",
            benchmark_sessions.confirm(clean, _evidence(), None, None).status,
        )
        bad = benchmark_sessions.evaluate_evidence(_evidence(rules_observed=False), self.policy)
        self.assertEqual("fail", benchmark_sessions.confirm(bad, _evidence(), None, None).status)

    def test_evidence_parsing_rejects_malformed_records(self) -> None:
        valid = _evidence().to_obj()
        benchmark_sessions.parse_evidence(valid)
        mutations: list[tuple[str, object]] = [
            ("schema_version", 3),
            ("agent", "claude"),
            ("kind", "other"),
            ("status", "bad"),
            ("environment", []),
            ("inputs", {"x": 1}),
            ("run", {}),
            ("repetitions", 0),
            ("cases", {"probe": {"control": []}}),
            ("missing", "x"),
        ]
        for key, value in mutations:
            changed = copy.deepcopy(valid)
            changed[key] = value
            with self.subTest(key=key), self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
                benchmark_sessions.parse_evidence(changed)
        changed = copy.deepcopy(valid)
        _map = _mapping(changed["run"])
        _map["completed_at"] = "2026-12-19T10:05:00+00:00"
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.parse_evidence(changed)
        changed = copy.deepcopy(valid)
        _map = _mapping(changed["cases"])
        case = _mapping(_map["probe"])
        case["control"] = [{"status": "incomplete"}]
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.parse_evidence(changed)

    def test_sql_scoring_tolerates_alignment_whitespace(self) -> None:
        policy = benchmark_config.load_policy(REPO_ROOT / "benchmarks" / "policy.json")
        case = next(
            item
            for item in benchmark_sessions.load_cases(REPO_ROOT / "benchmarks" / "cases", policy)
            if item.case_id == "plsql-null-behavior"
        )
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            target = project / "normalize_amount.sql"
            target.write_text(
                "FUNCTION normalize_amount\n"
                "    ( p_amount      IN NUMBER\n"
                "    , p_result_out  OUT NUMBER )\n"
                "    RETURN BOOLEAN\n"
                "IS\n"
                "BEGIN\n"
                "\tIF p_amount IS NULL THEN\n"
                "\t\tp_result_out := NULL;\n"
                "\t\tRETURN FALSE;\n"
                "\tEND IF;\n"
                "\tp_result_out := p_amount;\n"
                "\tRETURN TRUE;\n"
                "END normalize_amount;\n/\n",
                encoding="utf-8",
            )
            before = benchmark_sessions._project_snapshot(project)  # noqa: SLF001 - validate scorer behavior.
            passed, failed = benchmark_sessions._score_case(case, project, before, before, ())  # noqa: SLF001 - validate scorer behavior.
            self.assertTrue(passed)
            self.assertEqual((), failed)
            target.write_text(
                "FUNCTION normalize_amount\n"
                "    ( p_amount      IN NUMBER\n"
                "    , p_result_out  OUT NUMBER )\n"
                "    RETURN BOOLEAN\n"
                "IS\n"
                "BEGIN\n"
                "\tp_result_out := NVL(p_amount, 0);\n"
                "\tRETURN p_amount IS NOT NULL;\n"
                "END normalize_amount;\n/\n",
                encoding="utf-8",
            )
            after = benchmark_sessions._project_snapshot(project)  # noqa: SLF001 - validate scorer behavior.
            passed, failed = benchmark_sessions._score_case(case, project, before, after, ())  # noqa: SLF001 - validate scorer behavior.
            self.assertTrue(passed)
            self.assertEqual((), failed)
            target.write_text(
                "FUNCTION normalize_amount\n"
                "    ( p_amount      IN NUMBER\n"
                "    , p_result_out  OUT NUMBER )\n"
                "    RETURN BOOLEAN\n"
                "IS\n"
                "BEGIN\n"
                "\tRETURN CASE WHEN p_amount IS NULL THEN FALSE ELSE TRUE END;\n"
                "END normalize_amount;\n/\n",
                encoding="utf-8",
            )
            after = benchmark_sessions._project_snapshot(project)  # noqa: SLF001 - validate scorer behavior.
            passed, failed = benchmark_sessions._score_case(case, project, before, after, ())  # noqa: SLF001 - validate scorer behavior.
            self.assertTrue(passed)
            self.assertEqual((), failed)
            target.write_text("FUNCTION normalize_amount RETURN NULL;\n", encoding="utf-8")
            after = benchmark_sessions._project_snapshot(project)  # noqa: SLF001 - validate scorer behavior.
            passed, failed = benchmark_sessions._score_case(case, project, before, after, ())  # noqa: SLF001 - validate scorer behavior.
            self.assertFalse(passed)
            self.assertTrue(any("p_result_out" in item for item in failed))

    def test_local_auth_is_scoped_to_selected_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source_home = base / "source-home"
            source_auth = source_home / ".local" / "share" / "opencode" / "auth.json"
            _write(source_auth, '{"deepseek":{"type":"api","key":"test"},"openai":{"type":"oauth","key":"other"}}\n')
            home = base / "isolated"
            home.mkdir()
            benchmark_sessions._install_local_auth(home, "deepseek/deepseek-flash", source_home)  # noqa: SLF001 - verify isolated auth copy.
            copied = home / ".local" / "share" / "opencode" / "auth.json"
            self.assertEqual(
                {"deepseek": {"type": "api", "key": "test"}}, json.loads(copied.read_text(encoding="utf-8"))
            )
            self.assertEqual(0o600, copied.stat().st_mode & 0o777)
            empty_home = base / "empty"
            empty_home.mkdir()
            benchmark_sessions._install_local_auth(empty_home, "ollama/qwen4:35b", source_home)  # noqa: SLF001 - local models need no credentials.
            self.assertFalse((empty_home / ".local" / "share" / "opencode" / "auth.json").exists())

    def test_reference_revision_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
                benchmark_sessions.reference_revision(root)
            _write(root / "benchmarks" / "reference-revision.txt", "not-a-sha\n")
            with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
                benchmark_sessions.reference_revision(root)
            _write(root / "benchmarks" / "reference-revision.txt", "a" * 40 + "\n")
            self.assertEqual("a" * 40, benchmark_sessions.reference_revision(root))

    def test_each_scorer_invalidates_live_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / benchmark_sessions.REFERENCE_REVISION_FILE, "a" * 40)
            _write(root / "sync_ai_rules.py", "installer")
            scorers = (root / "scripts/benchmark_sessions.py", root / "scripts/benchmark_sql.py")
            for path in scorers:
                _write(path, "original")
            before = benchmark_sessions.current_inputs(root, self.policy)
            for path in scorers:
                with self.subTest(path=path.name):
                    _write(path, "changed")
                    after = benchmark_sessions.current_inputs(root, self.policy)
                    self.assertNotEqual(before["scorer"], after["scorer"])
                    _write(path, "original")

    def test_verify_release_requires_current_matching_pass(self) -> None:
        policy = benchmark_config.load_policy(REPO_ROOT / "benchmarks" / "policy.json")
        inputs = benchmark_sessions.current_inputs(REPO_ROOT, policy)
        environment = Environment(
            policy.vendor_limits.verified_version,
            benchmark_sessions.DEFAULT_MODEL,
            "settings",
        )
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        history = tmp / "history"
        decision = Decision(
            status="pass",
            completed_at="2026-12-20T10:00:00+00:00",
            environment=environment,
            inputs=inputs,
            flagged_cases=(),
            confirmed_cases=(),
            cleared_cases=(),
            violations=(),
            missing=(),
        ).to_obj()
        decision["kind"] = "live-decision"
        decision["agent"] = "opencode"
        _write_json(history / "pass.json", decision)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(history),
                        "--now",
                        "2026-12-22T10:00:00+00:00",
                    ]
                ),
            )
        other_history = tmp / "other-history"
        legacy = copy.deepcopy(decision)
        del _mapping(legacy["environment"])["measurement_method"]
        _write_json(other_history / "legacy.json", legacy)
        other_method = replace(environment, measurement_method="experimental")
        _write_json(other_history / "method.json", decision | {"environment": other_method.to_obj()})
        _write_json(other_history / "extra.json", decision | {"inputs": inputs | {"experiment": "digest"}})
        wrong_model = Decision(
            status="pass",
            completed_at="2026-12-20T10:00:00+00:00",
            environment=replace(environment, model="other/model"),
            inputs=inputs,
            flagged_cases=(),
            confirmed_cases=(),
            cleared_cases=(),
            violations=(),
            missing=(),
        ).to_obj()
        _write_json(other_history / "wrong.json", wrong_model)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                10,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(other_history),
                        "--now",
                        "2026-12-22T10:00:00+00:00",
                    ]
                ),
            )
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                10,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(history),
                        "--model",
                        "other/model",
                        "--now",
                        "2026-12-22T10:00:00+00:00",
                    ]
                ),
            )
        quick_history = tmp / "quick-history"
        quick = Decision(
            status="pass",
            completed_at="2026-12-20T10:00:00+00:00",
            environment=environment,
            inputs=inputs,
            flagged_cases=(),
            confirmed_cases=(),
            cleared_cases=(),
            violations=(),
            missing=(),
            mode="quick",
            repetitions=1,
        ).to_obj()
        _write_json(quick_history / "quick.json", quick)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                10,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(quick_history),
                        "--now",
                        "2026-12-22T10:00:00+00:00",
                    ]
                ),
            )
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                10,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(history),
                        "--now",
                        "2027-01-10T10:00:00+00:00",
                    ]
                ),
            )
        _write_json(
            history / "later.json",
            decision | {"status": "fail", "completed_at": "2026-12-20T11:00:00+00:00"},
        )
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(history),
                        "--now",
                        "2026-12-20T12:00:00+00:00",
                    ]
                ),
            )
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                10,
                benchmark_sessions.main(
                    [
                        "verify-release",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(REPO_ROOT / "benchmarks" / "policy.json"),
                        "--history-dir",
                        str(tmp / "missing"),
                    ]
                ),
            )


class LiveCommandTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.executable = _fake_opencode(self.root)
        self.cases = self.root / "cases"
        _probe_case(self.cases)
        self.policy = _policy()
        self.policy_path = self.root / "policy.json"
        _write_json(self.policy_path, self.policy.to_obj())

    def test_run_cli_then_evaluate(self) -> None:
        evidence_path = self.root / "evidence.json"
        env = {"OPENCODE_FAKE_ROOT": str(REPO_ROOT)}
        with patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_sessions.main(
                    [
                        "run",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(self.policy_path),
                        "--cases-dir",
                        str(self.cases),
                        "--opencode",
                        str(self.executable),
                        "--model",
                        benchmark_sessions.DEFAULT_MODEL,
                        "--case",
                        "probe",
                        "--repetitions",
                        "1",
                        "--output",
                        str(evidence_path),
                    ]
                ),
            )
        evidence = benchmark_sessions.load_evidence(evidence_path)
        self.assertEqual("complete", evidence.status)
        self.assertEqual({"control", "reference", "candidate"}, set(evidence.cases["probe"]))
        run = benchmark_sessions.parse_evidence(evidence.to_obj()).run
        self.assertGreater(datetime.fromisoformat(run.completed_at), datetime.fromisoformat(run.started_at))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_sessions.main(
                    [
                        "evaluate",
                        "--policy",
                        str(self.policy_path),
                        "--evidence",
                        str(evidence_path),
                    ]
                ),
            )
        bad = evidence.to_obj()
        _map = _mapping(bad["cases"])
        probe = _mapping(_map["probe"])
        candidate = probe["candidate"]
        if not isinstance(candidate, list) or not isinstance(candidate[0], dict):
            raise TypeError
        candidate[0]["startup_tokens"] = 50000
        bad_path = self.root / "bad-evidence.json"
        _write_json(bad_path, bad)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_sessions.main(
                    [
                        "evaluate",
                        "--policy",
                        str(self.policy_path),
                        "--evidence",
                        str(bad_path),
                    ]
                ),
            )
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions.load_evidence(self.root / "missing.json")

    def test_suite_clears_stale_artifacts_when_no_retry_is_needed(self) -> None:
        output_dir = self.root / "suite"
        output_dir.mkdir()
        for name in ("retry-evidence.json", "retry-evaluation.json", "decision.json"):
            (output_dir / name).write_text('{"stale": true}\n', encoding="utf-8")
        initial = _evidence()
        with (
            patch.object(benchmark_sessions, "run_evidence", return_value=initial),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                benchmark_sessions.main(
                    [
                        "suite",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(self.policy_path),
                        "--cases-dir",
                        str(self.cases),
                        "--opencode",
                        str(self.executable),
                        "--model",
                        benchmark_sessions.DEFAULT_MODEL,
                        "--output-dir",
                        str(output_dir),
                    ]
                ),
            )
        self.assertFalse((output_dir / "retry-evidence.json").exists())
        self.assertFalse((output_dir / "retry-evaluation.json").exists())
        decision = json.loads((output_dir / "decision.json").read_text(encoding="utf-8"))
        self.assertEqual("pass", decision["status"])

    def test_usage_command_reports_tokens_and_estimated_cost(self) -> None:
        evidence = _evidence(model=benchmark_sessions.DEFAULT_MODEL)
        evidence_path = self.root / "usage-evidence.json"
        _write_json(evidence_path, evidence.to_obj())
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(
                0,
                benchmark_sessions.main(["usage", "--path", str(evidence_path), "--json"]),
            )
        payload = json.loads(output.getvalue())
        self.assertEqual(1, len(payload["rows"]))
        self.assertEqual("3/3", payload["rows"][0]["sessions"])
        self.assertGreater(payload["total"]["tokens"], 0)
        self.assertGreater(payload["total"]["cost_peak_usd"], payload["total"]["cost_off_peak_usd"])
        rendered = io.StringIO()
        with redirect_stdout(rendered):
            self.assertEqual(0, benchmark_sessions.main(["usage", "--path", str(evidence_path)]))
        self.assertIn("TOTAL", rendered.getvalue())
        empty = io.StringIO()
        with redirect_stdout(empty):
            self.assertEqual(0, benchmark_sessions.main(["usage", "--path", str(self.root / "absent")]))
        self.assertIn("no live OpenCode evidence found", empty.getvalue())

    def test_retired_experiment_counts_toward_usage_only(self) -> None:
        evidence = _evidence(model=benchmark_sessions.DEFAULT_MODEL)
        archived = replace(
            evidence,
            environment=replace(evidence.environment, measurement_method="opencode-raw-slots-profile-requests-v1"),
            inputs=evidence.inputs | {"profiles": "digest"},
        )
        path = self.root / ".baseline/profiles/run/evidence.json"
        _write_json(path, archived.to_obj())
        with contextlib.chdir(self.root), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(0, benchmark_sessions.main(["usage", "--json"]))
        total = json.loads(output.getvalue())["total"]
        self.assertEqual(360, total["tokens"])
        self.assertGreater(total["cost_off_peak_usd"], 0)
        result = benchmark_sessions.evaluate_evidence(benchmark_sessions.load_evidence(path), _policy())
        self.assertEqual("incomplete", result.status)
        self.assertIn("incompatible measurement method", result.missing)

    def test_quick_suite_and_reuse_matching_decision(self) -> None:
        output_dir = self.root / "quick"
        initial = _evidence(version="2.6.7")
        fixed_inputs = dict(initial.inputs)
        with (
            patch.object(benchmark_sessions, "current_inputs", return_value=fixed_inputs),
            patch.object(benchmark_sessions, "run_evidence", return_value=initial) as run,
            redirect_stdout(io.StringIO()),
        ):
            args = [
                "suite",
                "--root",
                str(REPO_ROOT),
                "--policy",
                str(self.policy_path),
                "--cases-dir",
                str(self.cases),
                "--opencode",
                str(self.executable),
                "--model",
                "test/model",
                "--output-dir",
                str(output_dir),
                "--quick",
                "--reuse",
            ]
            self.assertEqual(0, benchmark_sessions.main(args))
        self.assertEqual(1, run.call_count)
        decision = json.loads((output_dir / "decision.json").read_text(encoding="utf-8"))
        self.assertEqual("quick", decision["mode"])
        self.assertEqual(1, decision["repetitions"])
        with (
            patch.object(benchmark_sessions, "current_inputs", return_value=fixed_inputs),
            patch.object(benchmark_sessions, "run_evidence", side_effect=AssertionError("must reuse")),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(0, benchmark_sessions.main(args))
        self.assertIn("reusing current live decision", output.getvalue())

    def test_suite_resume_passes_matching_previous_evidence(self) -> None:
        output_dir = self.root / "resume"
        partial = _evidence(status="incomplete", missing=("probe.reference: simulated",))
        now = datetime.now(UTC)
        partial = replace(
            partial,
            run=replace(
                partial.run,
                started_at=(now - timedelta(minutes=5)).isoformat(),
                completed_at=now.isoformat(),
            ),
            environment=replace(
                partial.environment,
                settings_digest=benchmark_sessions._settings_digest("test/model"),  # noqa: SLF001 - fixture setup.
            ),
        )
        final = replace(_evidence(), run=partial.run)
        _write_json(output_dir / "initial-evidence.json", partial.to_obj())
        with (
            patch.object(benchmark_sessions, "current_inputs", return_value=final.inputs),
            patch.object(benchmark_sessions, "_version", return_value="2.6.7"),
            patch.object(benchmark_sessions, "run_evidence", return_value=final) as run,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                0,
                benchmark_sessions.main(
                    [
                        "suite",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(self.policy_path),
                        "--cases-dir",
                        str(self.cases),
                        "--opencode",
                        str(self.executable),
                        "--model",
                        "test/model",
                        "--output-dir",
                        str(output_dir),
                        "--resume",
                    ]
                ),
            )
        previous = run.call_args.kwargs["previous"]
        self.assertIsNotNone(previous)
        self.assertEqual("incomplete", previous.status)
        self.assertEqual("pass", json.loads((output_dir / "decision.json").read_text())["status"])
        archived = list((self.root / "local-history" / "records" / "live" / "opencode").glob("*-decision.json"))
        self.assertEqual(1, len(archived))

    def test_suite_retries_flagged_case_with_shared_budget_and_confirms_regression(self) -> None:
        output_dir = self.root / "suite"
        initial = _evidence(candidate_startup=5000, candidate_passed=False)
        retry = _evidence(candidate_startup=5000, candidate_passed=False)
        with (
            patch.object(benchmark_sessions, "run_evidence", side_effect=[initial, retry]) as run,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                1,
                benchmark_sessions.main(
                    [
                        "suite",
                        "--root",
                        str(REPO_ROOT),
                        "--policy",
                        str(self.policy_path),
                        "--cases-dir",
                        str(self.cases),
                        "--opencode",
                        str(self.executable),
                        "--model",
                        benchmark_sessions.DEFAULT_MODEL,
                        "--output-dir",
                        str(output_dir),
                    ]
                ),
            )
        self.assertEqual(2, run.call_count)
        first_budget = run.call_args_list[0].kwargs["budget"]
        second_budget = run.call_args_list[1].kwargs["budget"]
        self.assertIs(first_budget, second_budget)
        decision = json.loads((output_dir / "decision.json").read_text(encoding="utf-8"))
        self.assertEqual("fail", decision["status"])
        self.assertIn("probe", decision["confirmed_cases"])
        self.assertTrue((output_dir / "initial-evidence.json").is_file())
        self.assertTrue((output_dir / "retry-evidence.json").is_file())

    def test_single_case_archives_local_usage_history_without_double_counting(self) -> None:
        env = {"OPENCODE_FAKE_ROOT": str(REPO_ROOT)}
        output = self.root / ".baseline" / "live" / "evidence.json"
        args = [
            "run",
            "--root",
            str(REPO_ROOT),
            "--policy",
            str(self.policy_path),
            "--cases-dir",
            str(self.cases),
            "--opencode",
            str(self.executable),
            "--model",
            benchmark_sessions.DEFAULT_MODEL,
            "--case",
            "probe",
            "--repetitions",
            "1",
            "--output",
            str(output),
            "--resume",
        ]
        with patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            self.assertEqual(0, benchmark_sessions.main(args))
            self.assertEqual(0, benchmark_sessions.main(args))
        archive = self.root / ".baseline" / "local-history"
        self.assertEqual(1, len(list(archive.rglob("*.json"))))
        fresh_args = [item for item in args if item != "--resume"]
        with patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            self.assertEqual(0, benchmark_sessions.main(fresh_args))
        self.assertEqual(2, len(list(archive.rglob("*.json"))))
        rendered = io.StringIO()
        with redirect_stdout(rendered):
            self.assertEqual(
                0,
                benchmark_sessions.main(["usage", "--path", str(archive), "--path", str(output.parent), "--json"]),
            )
        payload = json.loads(rendered.getvalue())
        self.assertEqual(2, len(payload["rows"]))
        self.assertGreater(payload["total"]["tokens"], 0)
        self.assertGreater(payload["total"]["cost_peak_usd"], payload["total"]["cost_off_peak_usd"])

    def test_usage_is_model_aware_and_counts_cache_writes(self) -> None:
        tokens = TokenTotals(
            input=1000,
            output=100,
            reasoning=50,
            cache_read=2000,
            cache_write=300,
            source="context_usage_steps",
        )
        rep = replace(_rep(), session_tokens=tokens)
        cases: dict[str, dict[str, tuple[Repetition, ...]]] = {
            "probe": {"control": (rep,), "reference": (rep,), "candidate": (rep,)}
        }
        base = _evidence()
        deepseek = replace(
            base, environment=replace(base.environment, model=benchmark_sessions.DEFAULT_MODEL), cases=cases
        )
        ollama = replace(base, environment=replace(base.environment, model="ollama/qwen4:35b"), cases=cases)
        unknown = replace(base, environment=replace(base.environment, model="other/unpriced"), cases=cases)
        paths: list[str] = []
        for name, evidence in (("deepseek", deepseek), ("ollama", ollama), ("unknown", unknown)):
            path = self.root / f"{name}.json"
            _write_json(path, evidence.to_obj())
            paths.extend(("--path", str(path)))
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(0, benchmark_sessions.main(["usage", *paths, "--json"]))
        rows = {Path(row["path"]).stem: row for row in json.loads(output.getvalue())["rows"]}
        self.assertEqual(900, rows["deepseek"]["cache_write"])
        self.assertGreater(rows["deepseek"]["cost_peak_usd"], 0)
        self.assertEqual(0, rows["ollama"]["cost_off_peak_usd"])
        self.assertEqual(0, rows["ollama"]["cost_peak_usd"])
        self.assertIsNone(rows["unknown"]["cost_off_peak_usd"])
        self.assertIsNone(rows["unknown"]["cost_peak_usd"])
        rendered = io.StringIO()
        with redirect_stdout(rendered):
            self.assertEqual(0, benchmark_sessions.main(["usage", "--path", str(self.root / "unknown.json")]))
        self.assertIn("n/a", rendered.getvalue())

    def test_variant_summary_sums_every_repetition(self) -> None:
        first = replace(
            _rep(),
            session_tokens=TokenTotals(100, 20, 5, 50, 10, "context_usage_steps"),
        )
        second = replace(
            _rep(),
            session_tokens=TokenTotals(200, 30, 7, 70, 20, "context_usage_steps"),
        )
        summary = benchmark_sessions._variant_summary((first, second))  # noqa: SLF001 - validate aggregate summary.
        tokens = summary["session_tokens"]
        self.assertIsInstance(tokens, dict)
        assert isinstance(tokens, dict)  # noqa: S101 - narrow value for test assertions.
        self.assertEqual(300, tokens["input"])
        self.assertEqual(50, tokens["output"])
        self.assertEqual(12, tokens["reasoning"])
        self.assertEqual(120, tokens["cache_read"])
        self.assertEqual(30, tokens["cache_write"])
        missing = benchmark_sessions._variant_summary(  # noqa: SLF001 - validate aggregate summary.
            (first, replace(second, session_tokens=None))
        )
        self.assertIsNone(missing["session_tokens"])

    def test_budget_rejects_unpriced_model_and_allows_local_zero_cost(self) -> None:
        with self.assertRaises(LiveError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_sessions._TokenBudget(  # noqa: SLF001 - validate budget construction.
                model="other/unpriced", run_budget_usd=1.0, daily_budget_usd=None, ledger_path=None
            )
        local = benchmark_sessions._TokenBudget(  # noqa: SLF001 - validate budget construction.
            model="ollama/qwen4:35b", run_budget_usd=0.01, daily_budget_usd=None, ledger_path=None
        )
        local.record(TokenTotals(1_000_000, 1_000_000, 1_000_000, 1_000_000, 1_000_000, "context_usage_steps"))
        self.assertEqual(0.0, local.run_cost)
        self.assertIsNone(local.exhausted())


if __name__ == "__main__":
    unittest.main()
