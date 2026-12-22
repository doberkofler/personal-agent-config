"""Exercise the offline comparison with serialized profile evidence."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from scripts.benchmark_config import load_policy
from scripts.benchmark_sessions import DEFAULT_MODEL, DEFAULT_POLICY, PROFILE_METHOD, Evidence, TokenTotals
from scripts.compare_profiles import main
from tests.test_benchmark_sessions import _evidence, _rep


def _profiles() -> Evidence:
    policy = load_policy(DEFAULT_POLICY)
    batch = _evidence(cases=policy.live.required_cases, model=DEFAULT_MODEL)
    control = replace(_rep(copies=0, passed=False), request_count=1, edit_requests=())
    reference = replace(_rep(), request_count=3, edit_requests=(1, 2))
    selective = replace(
        reference,
        instruction_tokens=20,
        startup_tokens=700,
        first_request_tokens=70,
        session_tokens=TokenTotals(1000, 100, 50, 200, 30, "context_usage_steps"),
    )
    skipped = replace(_rep(passed=False), request_count=1, edit_requests=())
    for variants in batch.cases.values():
        variants["control"] = (control,) * 3
        variants["reference"] = (reference,) * 3
        variants["candidate"] = (selective, selective, skipped)
    return replace(
        batch,
        environment=replace(batch.environment, measurement_method=PROFILE_METHOD),
        inputs=batch.inputs | {"profiles": "f" * 64, "policy": policy.digest()},
        repetitions=3,
    )


class CompareProfilesTests(unittest.TestCase):
    def _run(self, batch: Evidence, *, success: bool = True) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "evidence.json"
            original = json.dumps(batch.to_obj())
            path.write_text(original, encoding="utf-8")
            with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
                status = main([str(path)])
            self.assertEqual(original, path.read_text(encoding="utf-8"))
            self.assertEqual([path], list(path.parent.iterdir()))
        if success:
            self.assertEqual(0, status, errors.getvalue())
            self.assertEqual("", errors.getvalue())
            return output.getvalue()
        self.assertNotEqual(0, status)
        self.assertEqual("", output.getvalue())
        self.assertIn("profile comparison error", errors.getvalue())
        return errors.getvalue()

    def test_flagged_run_counts_sessions_and_uses_all_readings(self) -> None:
        batch = _profiles()
        case = batch.cases["documentation-link"]
        first, second, skipped = case["candidate"]
        case["candidate"] = (first, replace(second, passed=False), skipped)
        report = self._run(batch)
        self.assertIn("evaluation: flagged", report)
        self.assertIn("| Metric | control | reference | selective |", report)
        self.assertIn("| Task passes | 0/39 | 39/39 | 25/39 |", report)
        self.assertIn("| Majority-passing cases | 0/13 | 13/13 | 12/13 |", report)
        self.assertIn("| Sessions with verified edits | 0/39 | 39/39 | 26/39 |", report)
        self.assertIn("| Mean instruction tokens (estimate) | 0.0 | 50.0 | 30.0 |", report)
        self.assertIn("| Mean static startup tokens (estimate) | 1,000.0 | 1,000.0 | 800.0 |", report)
        self.assertIn("| Mean provider first-request tokens | 100.0 | 100.0 | 80.0 |", report)
        self.assertIn("| Whole-session tokens | 4,680 | 4,680 | 37,440 |", report)
        self.assertIn("| Estimated cost (USD) | $0.0011-$0.0021 | $0.0011-$0.0021 | $0.0067-$0.0134 |", report)
        self.assertIn("| Passes: documentation-link | 0/3 | 3/3 | 1/3 |", report)
        self.assertIn("| Passes: unrelated-plain-edit | 0/3 | 3/3 | 2/3 |", report)

    def test_measured_guidance_failure_and_unknown_prices_are_reported(self) -> None:
        batch = _profiles()
        case = batch.cases["documentation-link"]
        first, *rest = case["candidate"]
        case["candidate"] = (replace(first, rules_observed=False), *rest)
        report = self._run(replace(batch, environment=replace(batch.environment, model="test/unpriced")))
        self.assertIn("evaluation: fail", report)
        self.assertIn("| Rules observed | 39/39 | 39/39 | 38/39 |", report)
        self.assertIn("| Estimated cost (USD) | n/a | n/a | n/a |", report)

    def test_rejects_non_profile_or_partial_batches(self) -> None:
        batch = _profiles()
        self._run(_evidence(), success=False)
        self._run(replace(batch, inputs={}), success=False)
        self._run(replace(batch, status="incomplete"), success=False)
        self._run(replace(batch, repetitions=1), success=False)
        self._run(replace(batch, cases={}), success=False)
        batch.cases["documentation-link"]["control"] = ()
        self._run(batch, success=False)

    def test_guidance_failure_cannot_mask_missing_measurements(self) -> None:
        batch = _profiles()
        case = batch.cases["documentation-link"]
        first, *rest = case["candidate"]
        for damaged in (
            replace(first, instruction_tokens=None),
            replace(first, startup_tokens=None),
            replace(first, first_request_tokens=None),
            replace(first, session_tokens=None),
            replace(first, request_count=None),
            replace(first, edit_requests=None),
        ):
            with self.subTest(damaged=damaged):
                case["candidate"] = (replace(damaged, rules_observed=False), *rest)
                self.assertIn("incomplete", self._run(batch, success=False))
