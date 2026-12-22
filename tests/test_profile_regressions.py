"""Offline regression tests for profile measurements and release eligibility."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from scripts import benchmark_config
from scripts import benchmark_sessions as sessions
from tests.harness import REPO_ROOT
from tests.test_benchmark_sessions import _evidence, _policy, _rep, _write_json

PROFILE_DIGEST = "a" * 64


def _profile(startup: int = 1000) -> sessions.Evidence:
    base = _evidence(startup=startup)
    variants = base.cases["probe"]
    for name, (record,) in variants.items():
        variants[name] = (replace(record, first_request_tokens=25, request_count=4, edit_requests=(1, 3)),) * 3
    return replace(
        base,
        environment=replace(base.environment, measurement_method=sessions.PROFILE_METHOD),
        inputs=base.inputs | {"profiles": PROFILE_DIGEST},
        repetitions=3,
    )


class ProfileRegressionTests(unittest.TestCase):
    def test_round_trip_preserves_no_edits_and_task_pass_threshold(self) -> None:
        batch = _profile()
        variants = batch.cases["probe"]
        passed = variants["candidate"][0]
        failed = replace(_rep(passed=False), request_count=1, edit_requests=())
        variants["candidate"] = (passed, passed, failed)
        restored = sessions.parse_evidence(json.loads(json.dumps(batch.to_obj())))
        self.assertEqual(batch, restored)
        self.assertEqual("pass", sessions.evaluate_evidence(restored, _policy(3)).status)

        variants["candidate"] = (passed, failed, failed)
        result = sessions.evaluate_evidence(batch, _policy(3))
        self.assertEqual("flagged", result.status)
        self.assertEqual(("probe",), result.flagged)
        self.assertEqual({"task_pass_regressed"}, {item["code"] for item in result.violations})

        variants["candidate"] = (passed, passed, replace(failed, edit_requests=None))
        self.assertEqual("incomplete", sessions.evaluate_evidence(batch, _policy(3)).status)

    def test_startup_growth_must_exceed_both_token_and_percentage_limits(self) -> None:
        for baseline, limit in ((1000, 1100), (4000, 4200)):
            with self.subTest(baseline=baseline):
                batch = _profile(baseline)
                variants = batch.cases["probe"]
                at_limit = replace(variants["candidate"][0], startup_tokens=limit)
                over = replace(at_limit, startup_tokens=limit + 1)
                variants["candidate"] = (at_limit, at_limit, over)
                self.assertEqual("pass", sessions.evaluate_evidence(batch, _policy(3)).status)
                variants["candidate"] = (at_limit, over, over)
                result = sessions.evaluate_evidence(batch, _policy(3))
                self.assertEqual("flagged", result.status)
                self.assertEqual({"startup_tokens_regressed"}, {item["code"] for item in result.violations})

    def test_one_verified_guidance_failure_fails_without_retry(self) -> None:
        batch = _profile()
        variants = batch.cases["probe"]
        good = variants["candidate"][0]
        # A single global copy can still lack the required profile guidance.
        for copies in (0, 1, 2):
            with self.subTest(copies=copies):
                bad = replace(good, rules_observed=False, global_guidelines_copies=copies)
                variants["candidate"] = (good, bad, good)
                result = sessions.evaluate_evidence(batch, _policy(3))
                self.assertEqual("fail", result.status)
                self.assertEqual({"required_guidance_missing"}, {item["code"] for item in result.violations})
                self.assertEqual("fail", sessions.confirm(result, batch, None, None).status)

    def test_each_variant_requires_known_ordered_edits_before_the_final_request(self) -> None:
        policy = _policy(3)
        invalid = ((None, (1,)), (4, None), (4, ()), (4, (0,)), (4, (4,)), (4, (5,)), (4, (2, 2)), (4, (2, 1)))
        for variant in sessions.VARIANTS:
            for count, edits in invalid:
                with self.subTest(variant=variant, count=count, edits=edits):
                    batch = _profile()
                    good = batch.cases["probe"][variant][0]
                    bad = replace(good, request_count=count, edit_requests=edits)
                    batch.cases["probe"][variant] = (good, bad, good)
                    result = sessions.evaluate_evidence(batch, policy)
                    self.assertEqual("incomplete", result.status)
                    self.assertEqual("incomplete", result.cases["probe"]["status"])

    def test_ordinary_evidence_without_request_fields_still_passes(self) -> None:
        ordinary = _evidence()
        stored = json.loads(json.dumps(ordinary.to_obj()))
        for records in stored["cases"]["probe"].values():
            records[0].pop("request_count", None)
            records[0].pop("edit_requests", None)
        restored = sessions.parse_evidence(stored)
        self.assertEqual(ordinary, restored)
        self.assertEqual("pass", sessions.evaluate_evidence(restored, _policy()).status)

    def test_verify_release_excludes_profile_method_and_digest_independently(self) -> None:
        policy = benchmark_config.load_policy(sessions.DEFAULT_POLICY)
        normal = sessions.Decision(
            status="pass",
            completed_at="2026-12-20T10:00:00+00:00",
            environment=sessions.Environment(policy.vendor_limits.verified_version, sessions.DEFAULT_MODEL, "settings"),
            inputs=sessions.current_inputs(REPO_ROOT, policy),
            flagged_cases=(),
            confirmed_cases=(),
            cleared_cases=(),
            violations=(),
            missing=(),
            repetitions=policy.live.repetitions,
        )
        method = replace(normal.environment, measurement_method=sessions.PROFILE_METHOD)
        inputs = normal.inputs | {"profiles": PROFILE_DIGEST}
        with tempfile.TemporaryDirectory() as history, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            args = ["verify-release", "--history-dir", history, "--now", "2026-12-21T10:00:00+00:00"]
            path = Path(history) / "decision.json"
            _write_json(path, normal.to_obj())
            self.assertEqual(0, sessions.main(args))
            for decision in (
                replace(normal, environment=method),
                replace(normal, inputs=inputs),
                replace(normal, environment=method, inputs=inputs),
            ):
                with self.subTest(
                    method=decision.environment.measurement_method, profiles="profiles" in decision.inputs
                ):
                    _write_json(path, decision.to_obj())
                    self.assertEqual(10, sessions.main(args))
