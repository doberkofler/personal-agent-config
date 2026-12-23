"""Tests for the offline OpenCode baseline measurement and regression checks."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import cast, override

from scripts import benchmark_config
from tests.harness import REPO_ROOT


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class BaselineFixture:
    """Small source tree that exercises the real installer offline."""

    def __init__(self, root: Path) -> None:
        """Create the miniature distribution fixture."""
        self.root = root
        shutil.copy2(REPO_ROOT / "sync_ai_rules.py", root / "sync_ai_rules.py")
        _write(root / "docs" / "general-guidelines.md", "General:\n- rule one\n")
        _write(root / "docs" / "other.md", "Other:\n- rule two\n")
        _write(root / "commands" / "cmd.md", "---\ndescription: C.\nagent: plan\n---\nbody\n")
        _write(
            root / "skills" / "alpha" / "SKILL.md",
            "---\nname: alpha\ndescription: Alpha skill.\n---\nSee [guide](GUIDE.md).\n",
        )
        _write(root / "skills" / "alpha" / "GUIDE.md", "# Guide\n")
        _write(root / "benchmarks" / "cases" / "case-one" / "case.json", "{}\n")

    def candidate(self, *, allow: bool = False) -> tuple[benchmark_config.Reference, benchmark_config.Policy]:
        return benchmark_config.candidate(
            self.root,
            reason="test candidate",
            evidence="unit test evidence",
            allow_policy_change=allow,
        )


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise TypeError
    return cast("dict[str, object]", value)


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603 - Fixed Git test operations in a temporary repository.
        [  # noqa: S607 - Use the checkout's Git on PATH.
            "git",
            "-c",
            "user.name=Baseline",
            "-c",
            "user.email=baseline@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


class OfflineBaselineTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.fx = BaselineFixture(self.root)

    def test_examples_are_measured_separately_and_links_checked_after_install(self) -> None:
        _write(self.root / "docs/other.md", "See [example](rule-examples/guide.md).\n")
        source = self.root / "docs/rule-examples/guide.md"
        _write(source, "# Guide\n")
        result = benchmark_config.measure(self.root)
        self.assertEqual((), result.checks.broken_references)
        self.assertEqual(len(source.read_bytes()), result.categories["rule_examples"].size)
        self.assertEqual("installed_on_demand", result.categories["rule_examples"].kind)
        source.unlink()
        damaged = benchmark_config.measure(self.root)
        self.assertEqual(result.categories["global_rules"], damaged.categories["global_rules"])
        self.assertEqual(1, len(damaged.checks.broken_references))

    def test_only_historical_references_may_omit_the_examples_category(self) -> None:
        reference, _ = self.fx.candidate()
        legacy = reference.to_obj()
        categories = _mapping(legacy["categories"])
        del categories["rule_examples"]
        self.assertEqual(reference, benchmark_config.parse_reference(legacy))
        measurement = benchmark_config.measure(self.root).to_obj()
        measurement["categories"] = categories
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_measurement(measurement)

    def test_measure_is_deterministic_and_inventories_expected_content(self) -> None:
        first = benchmark_config.measure(self.root)
        second = benchmark_config.measure(self.root)

        self.assertEqual(first.to_obj(), second.to_obj())
        self.assertEqual("unknown", first.source_revision)
        self.assertEqual(64, len(first.fixture_digest))
        expected_global = (
            f"{benchmark_config.BLOCK_BEGIN}\nGeneral:\n- rule one\n\nOther:\n- rule two\n"
            f"{benchmark_config.BLOCK_END}\n"
        ).encode()
        self.assertEqual(first.categories["global_rules"].size, len(expected_global))
        self.assertEqual(first.categories["project_rules"].size, 0)
        self.assertEqual(first.categories["project_rules"].kind, "not_distributed")
        self.assertEqual(first.categories["skill_metadata"].size, len(b"alpha\nAlpha skill.\n"))
        self.assertEqual(first.skill_metadata_method, "advertised")
        self.assertEqual(first.categories["skill_metadata"].kind, "advertised_name_description")
        self.assertTrue(first.checks.global_rules_complete)
        self.assertEqual(1, first.checks.general_guidelines_copies)
        self.assertTrue(first.checks.repeat_install_identical)
        self.assertTrue(first.checks.user_content_preserved)
        self.assertEqual((), first.checks.broken_references)
        rendered = first.to_obj()
        startup = rendered.get("observed_startup")
        self.assertIsInstance(startup, dict)
        if isinstance(startup, dict):
            self.assertEqual("unavailable", startup["status"])

    def test_skill_metadata_counts_only_advertised_skills_and_respects_autoinvoke(self) -> None:
        skills = {
            "alpha": "---\nname: alpha\ndescription: Alpha.\n---\nbody\n",
            "disabled": "---\nname: disabled\ndescription: Hidden.\ndisable-model-invocation: true\n---\nbody\n",
            "enabled-override": (
                "---\nname: enabled-override\ndescription: Override.\ndisable-model-invocation: true\n"
                "metadata:\n  opencode/autoinvoke: true\n---\nbody\n"
            ),
            "hidden-override": (
                "---\nname: hidden-override\ndescription: Hidden metadata.\n"
                "metadata:\n  opencode/autoinvoke: false\n---\nbody\n"
            ),
        }
        for name, text in skills.items():
            _write(self.root / "skills" / name / "SKILL.md", text)
        measurement = benchmark_config.measure(self.root)
        paths = {entry.path for entry in measurement.categories["skill_metadata"].files}
        self.assertEqual(
            {".agents/skills/alpha/SKILL.md#metadata", ".agents/skills/enabled-override/SKILL.md#metadata"},
            paths,
        )
        expected = len(b"alpha\nAlpha.\n") + len(b"enabled-override\nOverride.\n")
        self.assertEqual(expected, measurement.categories["skill_metadata"].size)

    def test_legacy_measurement_and_reference_keep_installed_accounting(self) -> None:
        self.fx.candidate()
        measurement = benchmark_config.measure(self.root).to_obj()
        measurement["skill_metadata_method"] = "installed"
        categories = _mapping(measurement["categories"])
        _mapping(categories["skill_metadata"])["kind"] = "installed_derived"
        parsed = benchmark_config.parse_measurement(measurement)
        self.assertEqual("installed", parsed.skill_metadata_method)
        legacy = benchmark_config.load_reference(self.root / "benchmarks" / "reference.json").to_obj()
        legacy.pop("skill_metadata_method")
        legacy_categories = _mapping(legacy["categories"])
        _mapping(legacy_categories["skill_metadata"])["kind"] = "installed_derived"
        self.assertEqual("installed", benchmark_config.parse_reference(legacy).skill_metadata_method)

    def test_metadata_accounting_mismatch_is_not_reported_as_removed_skills(self) -> None:
        self.fx.candidate()
        measurement = benchmark_config.measure(self.root)
        reference = benchmark_config.load_reference(self.root / "benchmarks" / "reference.json").to_obj()
        reference.pop("skill_metadata_method")
        categories = _mapping(reference["categories"])
        _mapping(categories["skill_metadata"])["kind"] = "installed_derived"
        old_reference = benchmark_config.parse_reference(reference)
        policy = benchmark_config.load_policy(self.root / "benchmarks" / "policy.json")
        violations, deltas, info = benchmark_config.evaluate(
            measurement,
            old_reference,
            policy,
            cases_dir=self.root / "benchmarks" / "cases",
        )
        self.assertEqual([], violations)
        metadata_delta = _mapping(deltas["skill_metadata"])
        self.assertFalse(metadata_delta["comparable"])
        self.assertEqual(0, metadata_delta["bytes_delta"])
        self.assertEqual([], metadata_delta["removed"])
        self.assertTrue(any("not directly comparable" in message for message in info))

    def test_expected_layout_generates_codex_manual_policy(self) -> None:
        skill = self.root / "skills" / "alpha" / "SKILL.md"
        _write(skill, "---\nname: alpha\ndescription: Alpha skill.\ndisable-model-invocation: true\n---\n")
        policy = b"policy:\n  allow_implicit_invocation: false\n"
        files = {entry.path: entry for entry in benchmark_config.measure(self.root).categories["skill_resources"].files}
        entry = files[".agents/skills/alpha/agents/openai.yaml"]
        self.assertEqual(len(policy), entry.size)
        self.assertEqual(hashlib.sha256(policy).hexdigest(), entry.sha256)

    def test_cli_measure_candidate_and_check_reports(self) -> None:
        output = self.root / "measure.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, benchmark_config.main(["measure", "--root", str(self.root), "--output", str(output)]))
        self.assertTrue(output.is_file())
        report_json = self.root / ".baseline" / "report.json"
        report_md = self.root / ".baseline" / "report.md"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_config.main(
                    [
                        "check",
                        "--root",
                        str(self.root),
                        "--report-json",
                        str(report_json),
                        "--report-markdown",
                        str(report_md),
                    ]
                ),
            )
        self.assertIn("baseline_invalid", report_json.read_text(encoding="utf-8"))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_config.main(
                    ["candidate", "--root", str(self.root), "--reason", "why", "--evidence", "proof"]
                ),
            )
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_config.main(
                    [
                        "check",
                        "--root",
                        str(self.root),
                        "--measurement",
                        str(output),
                        "--report-json",
                        str(report_json),
                        "--report-markdown",
                        str(report_md),
                    ]
                ),
            )
        rendered_report = report_md.read_text(encoding="utf-8")
        self.assertIn("PASSED", rendered_report)
        self.assertIn("Agent: OpenCode", rendered_report)
        self.assertIn("Deferred agents: Claude Code, Codex, Pi", rendered_report)
        self.assertIn("Live cases (1): case-one", rendered_report)
        report_payload = json.loads(report_json.read_text(encoding="utf-8"))
        self.assertEqual("passed", report_payload["status"])
        self.assertEqual("measured", report_payload["agents"]["opencode"])
        self.assertEqual("deferred", report_payload["agents"]["codex"])
        self.assertEqual(1, report_payload["live_cases"]["count"])

    def test_candidate_requires_reason_and_rejects_invalid_source(self) -> None:
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.candidate(self.root, reason=" ", evidence="proof")
        shutil.rmtree(self.root / "docs")
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_config.main(
                    ["candidate", "--root", str(self.root), "--reason", "why", "--evidence", "proof"]
                ),
            )

    def test_budget_growth_and_changed_file_are_reported(self) -> None:
        self.fx.candidate()
        (self.root / "docs" / "other.md").write_text("Other:\n- rule two!\n", encoding="utf-8")
        report = self.root / "report.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                1, benchmark_config.main(["check", "--root", str(self.root), "--report-json", str(report)])
            )
        payload = json.loads(report.read_text(encoding="utf-8"))
        codes = {item["code"] for item in payload["violations"]}
        self.assertIn("budget_exceeded", codes)
        delta = payload["deltas"]["global_rules"]
        self.assertEqual(1, delta["bytes_delta"])
        self.assertIn(".config/opencode/AGENTS.md", delta["changed"])

    def test_duplicate_general_guidelines_and_missing_general_guidelines_fail(self) -> None:
        self.fx.candidate()
        general = (self.root / "docs" / "general-guidelines.md").read_text(encoding="utf-8")
        (self.root / "docs" / "other.md").write_text("Other:\n" + general + general, encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.check(self.root))
        measurement = benchmark_config.measure(self.root)
        self.assertGreaterEqual(measurement.checks.general_guidelines_copies, 2)

        (self.root / "docs" / "general-guidelines.md").unlink()
        measurement = benchmark_config.measure(self.root)
        self.assertFalse(measurement.checks.global_rules_complete)
        self.assertEqual(0, measurement.checks.general_guidelines_copies)

    def test_broken_skill_reference_fails(self) -> None:
        self.fx.candidate()
        guide = self.root / "skills" / "alpha" / "GUIDE.md"
        guide.write_text("# Guide\n\n[missing](NOPE.md)\n", encoding="utf-8")
        measurement = benchmark_config.measure(self.root)
        self.assertTrue(any("NOPE.md" in entry for entry in measurement.checks.broken_references))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.check(self.root))

    def test_each_required_mutation_fails_independently(self) -> None:
        def bump_budget(root: Path) -> None:
            path = root / "docs" / "other.md"
            path.write_text(path.read_text(encoding="utf-8") + "!", encoding="utf-8")

        def duplicate_general(root: Path) -> None:
            general = (root / "docs" / "general-guidelines.md").read_text(encoding="utf-8")
            path = root / "docs" / "other.md"
            path.write_text(path.read_text(encoding="utf-8") + "\n" + general, encoding="utf-8")

        def remove_general(root: Path) -> None:
            (root / "docs" / "general-guidelines.md").unlink()

        def break_reference(root: Path) -> None:
            guide = root / "skills" / "alpha" / "GUIDE.md"
            guide.write_text("# Guide\n\n[missing](NOPE.md)\n", encoding="utf-8")

        mutations = (
            ("one byte over budget", bump_budget, "budget_exceeded", "opencode.global_rules"),
            ("duplicate guidelines", duplicate_general, "measurement_invalid", "opencode.measurement"),
            ("missing required rule", remove_general, "measurement_invalid", "opencode.measurement"),
            ("broken skill reference", break_reference, "measurement_invalid", "opencode.measurement"),
        )
        for name, mutate, expected_code, expected_target in mutations:
            with self.subTest(mutation=name), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                fixture = BaselineFixture(root)
                fixture.candidate()
                mutate(root)
                report = root / "report.json"
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(1, benchmark_config.check(root, report_json=report))
                violations = json.loads(report.read_text(encoding="utf-8"))["violations"]
                self.assertTrue(
                    any(item["code"] == expected_code and item["target"] == expected_target for item in violations),
                    violations,
                )

    def test_candidate_policy_change_requires_explicit_approval(self) -> None:
        _, old_policy = self.fx.candidate()
        (self.root / "docs" / "other.md").write_text("Other:\n- much longer rule two\n", encoding="utf-8")
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            self.fx.candidate()
        _, new_policy = self.fx.candidate(allow=True)
        self.assertGreater(new_policy.budgets["global_rules"], old_policy.budgets["global_rules"])
        approval = benchmark_config.approval_path(self.root / "benchmarks" / "approvals", new_policy)
        self.assertTrue(approval.is_file())

    def test_comparison_policy_blocks_budget_raise_without_approval(self) -> None:
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "sync_ai_rules.py", "docs", "commands", "skills", "benchmarks")
        _git(self.root, "commit", "-q", "-m", "before baseline")
        self.fx.candidate()
        _git(self.root, "add", "benchmarks")
        _git(self.root, "commit", "-q", "-m", "baseline")
        base = _git(self.root, "rev-parse", "HEAD")
        (self.root / "docs" / "other.md").write_text("Other:\n- longer rule two\n", encoding="utf-8")
        _, new_policy = self.fx.candidate(allow=True)
        approval = benchmark_config.approval_path(self.root / "benchmarks" / "approvals", new_policy)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, benchmark_config.check(self.root, comparison_ref=base, commit="current"))
        approval.unlink()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.check(self.root, comparison_ref=base, commit="current"))
        violations, _, _ = benchmark_config.evaluate(
            benchmark_config.measure(self.root),
            benchmark_config.load_reference(self.root / "benchmarks" / "reference.json"),
            new_policy,
            base_policy=benchmark_config.load_policy(self.root / "benchmarks" / "policy.json"),
        )
        self.assertTrue(violations)

    def test_comparison_bootstrap_and_unavailable_fail_closed(self) -> None:
        _git(self.root, "init", "-q", "-b", "main")
        _git(self.root, "add", "sync_ai_rules.py", "docs", "commands", "skills", "benchmarks")
        _git(self.root, "commit", "-q", "-m", "source")
        base = _git(self.root, "rev-parse", "HEAD")
        self.fx.candidate()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, benchmark_config.check(self.root, comparison_ref=base, commit="bootstrap"))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.check(self.root, comparison_ref="does-not-exist"))
        _git(self.root, "add", "benchmarks")
        _git(self.root, "commit", "-q", "-m", "baseline")
        baseline_file = self.root / "benchmarks" / "reference.json"
        baseline_file.write_text("{}\n", encoding="utf-8")
        _git(self.root, "add", "benchmarks")
        _git(self.root, "commit", "-q", "-m", "broken reference")
        broken_base = _git(self.root, "rev-parse", "HEAD")
        self.fx.candidate()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.check(self.root, comparison_ref=broken_base))

    def test_parse_measurement_rejects_incomplete_shapes(self) -> None:
        self.fx.candidate()
        obj = benchmark_config.measure(self.root).to_obj()
        benchmark_config.parse_measurement(obj)
        mutations: list[tuple[str, object]] = [
            ("schema_version", 2),
            ("agent", "claude"),
            ("skill_metadata_method", "unknown"),
            ("observed_startup", {"status": "available", "reason": "x"}),
            ("checks", []),
            ("categories", {}),
            ("fixture_digest", "short"),
        ]
        for key, value in mutations:
            changed = copy.deepcopy(obj)
            changed[key] = value
            with self.subTest(key=key), self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
                benchmark_config.parse_measurement(changed)
        changed = copy.deepcopy(obj)
        _mapping(_mapping(changed["categories"])["global_rules"])["bytes"] = 999
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_measurement(changed)
        changed = copy.deepcopy(obj)
        files = _mapping(_mapping(changed["categories"])["global_rules"])["files"]
        if not isinstance(files, list) or not isinstance(files[0], dict):
            raise TypeError
        files[0]["sha256"] = "bad"
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_measurement(changed)
        changed = copy.deepcopy(obj)
        _mapping(changed["checks"])["missing_files"] = ["x", 1]
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_measurement(changed)

    def test_invalid_saved_measurement_writes_failure_report(self) -> None:
        self.fx.candidate()
        bad = self.root / "bad.json"
        bad.write_text('{"schema_version": 2}\n', encoding="utf-8")
        report = self.root / "report.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_config.main(
                    ["check", "--root", str(self.root), "--measurement", str(bad), "--report-json", str(report)]
                ),
            )
        self.assertIn("measurement_invalid", report.read_text(encoding="utf-8"))
        bad.write_text("not json", encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.main(["check", "--root", str(self.root), "--measurement", str(bad)]))

    def test_policy_and_reference_validation_errors_are_reported(self) -> None:
        _, policy = self.fx.candidate()
        reference = benchmark_config.load_reference(self.root / "benchmarks" / "reference.json")
        policy_obj = policy.to_obj()
        mutations: list[tuple[str, object]] = [
            ("agent", "claude"),
            ("blocking_categories", ["global_rules", "bad"]),
            ("budgets", {}),
            ("vendor_limits", {"verified_version": "x", "max_global_rules_bytes": "bad"}),
            ("live", {"repetitions": 0}),
        ]
        for key, value in mutations:
            changed = copy.deepcopy(policy_obj)
            changed[key] = value
            with self.subTest(policy_key=key), self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
                benchmark_config.parse_policy(changed)
        ref_obj = reference.to_obj()
        ref_obj["expected_files"] = []
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_reference(ref_obj)
        ref_obj = reference.to_obj()
        ref_obj["schema_version"] = 9
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_reference(ref_obj)
        (self.root / "benchmarks" / "policy.json").write_text("[]\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(1, benchmark_config.check(self.root))

    def test_policy_weakening_detection_covers_live_and_vendor_limits(self) -> None:
        _, policy = self.fx.candidate()
        weaker = replace(
            policy,
            vendor_limits=replace(policy.vendor_limits, max_global_rules_bytes=10),
        )
        self.assertEqual([], benchmark_config.policy_weakenings(policy, weaker))
        self.assertTrue(benchmark_config.policy_weakenings(weaker, policy))
        live = replace(
            policy.live,
            repetitions=policy.live.repetitions - 1,
            startup_growth_percent=policy.live.startup_growth_percent + 1,
            startup_growth_tokens=policy.live.startup_growth_tokens + 1,
            min_pass_repetitions=1,
            release_max_age_days=policy.live.release_max_age_days + 1,
            missing_run_days=policy.live.missing_run_days + 1,
            required_cases=(),
        )
        budgets = {name: value + 1 for name, value in policy.budgets.items()}
        changes = benchmark_config.policy_weakenings(
            policy, replace(policy, live=live, budgets=budgets, blocking_categories=("global_rules",))
        )
        joined = "\n".join(changes)
        for marker in (
            "blocking categories removed",
            "budget increased",
            "live threshold weakened",
            "required live cases removed",
        ):
            self.assertIn(marker, joined)

    def test_vendor_limits_and_check_errors(self) -> None:
        _, policy = self.fx.candidate()
        measurement = benchmark_config.measure(self.root)
        size = measurement.categories["global_rules"].size
        reference = benchmark_config.load_reference(self.root / "benchmarks" / "reference.json")
        policy = replace(
            policy,
            blocking_categories=("global_rules",),
            budgets={"global_rules": policy.budgets["global_rules"]},
            vendor_limits=replace(
                policy.vendor_limits,
                max_global_rules_bytes=size - 1,
                recorded_violation_bytes=None,
            ),
        )
        violations, _, _ = benchmark_config.evaluate(measurement, reference, policy)
        self.assertIn("vendor_limit_exceeded", {item["code"] for item in violations})
        worsened = replace(policy, vendor_limits=replace(policy.vendor_limits, recorded_violation_bytes=size - 1))
        violations, _, _ = benchmark_config.evaluate(measurement, reference, worsened)
        self.assertIn("vendor_limit_worsened", {item["code"] for item in violations})
        recorded = replace(policy, vendor_limits=replace(policy.vendor_limits, recorded_violation_bytes=size))
        violations, _, _ = benchmark_config.evaluate(measurement, reference, recorded)
        self.assertNotIn("vendor_limit_worsened", {item["code"] for item in violations})
        bad_checks = replace(
            measurement,
            checks=replace(
                measurement.checks,
                general_guidelines_copies=2,
                global_rules_complete=False,
                missing_files=("missing",),
                unexpected_files=("extra",),
                changed_files=("changed",),
                broken_references=("broken",),
                repeat_install_identical=False,
                user_content_preserved=False,
            ),
        )
        violations, _, _ = benchmark_config.evaluate(bad_checks, reference, policy)
        codes = {item["code"] for item in violations}
        self.assertIn("measurement_invalid", codes)
        self.assertTrue(benchmark_config.approval_present(self.root / "none", policy) is False)
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.parse_measurement(
                benchmark_config.measure(self.root).to_obj() | {"observed_startup": {"status": "unavailable"}}
            )
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.load_policy(self.root / "missing.json")
        with self.assertRaises(benchmark_config.BaselineError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_config.load_reference(self.root / "missing.json")

    def test_real_repository_baseline_passes(self) -> None:
        report = Path(self._tmp.name) / "real-report.json"
        rendered = Path(self._tmp.name) / "real-report.md"
        first = benchmark_config.measure(REPO_ROOT).to_obj()
        second = benchmark_config.measure(REPO_ROOT).to_obj()
        self.assertEqual(first, second)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_config.check(REPO_ROOT, report_json=report, report_markdown=rendered),
            )
        payload = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual("opencode", payload["agent"])
        self.assertEqual(13, payload["live_cases"]["count"])
        self.assertEqual("deferred", payload["agents"]["claude-code"])
        markdown = rendered.read_text(encoding="utf-8")
        self.assertIn("Live cases (13):", markdown)
        self.assertIn("plsql-null-behavior", markdown)


if __name__ == "__main__":
    unittest.main()
