"""Tests for compact baseline history, trends, and stale-run alerts."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from typing import override

from scripts import benchmark_history


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def _offline(status: str = "passed") -> dict[str, object]:
    return {
        "schema_version": 1,
        "agent": "opencode",
        "status": status,
        "commit": "abc123",
        "comparison_revision": "def456",
        "run_url": "https://example.invalid/run/1",
        "deltas": {},
        "violations": [{"code": "budget_exceeded", "target": "opencode.global_rules", "message": "over budget"}]
        if status == "failed"
        else [],
        "missing_evidence": [],
        "measurement": {
            "categories": {
                "global_rules": {"bytes": 120},
                "skill_metadata": {"bytes": 30},
            }
        },
    }


def _decision(status: str = "fail") -> dict[str, object]:
    return {
        "kind": "live-decision",
        "agent": "opencode",
        "status": status,
        "completed_at": "2026-12-20T10:00:00+00:00",
        "confirmed_cases": ["probe"] if status == "fail" else [],
        "violations": [{"code": "task_pass_regressed", "target": "opencode.probe", "message": "passes dropped"}],
        "inputs": {},
        "environment": {"model": "deepseek/deepseek-flash"},
    }


class HistoryTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.history = self.root / "history"

    def _record(
        self,
        payload: dict[str, object],
        *,
        kind: str = "offline",
        label: str = "offline",
        recorded_at: str = "2026-12-20T10:00:00+00:00",
        run_id: str = "7",
    ) -> Path:
        path = self.root / f"{label}.json"
        _write(path, payload)
        return benchmark_history.record(
            history_dir=self.history,
            record_path=path,
            kind=kind,
            revision="abc123",
            run_id=run_id,
            run_attempt="1",
            workflow="CI",
            run_url="https://example.invalid/run/7",
            trigger="push",
            label=label,
            recorded_at=recorded_at,
        )

    def test_record_is_compact_sanitized_and_idempotent(self) -> None:
        target = self._record(_offline())
        stored = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual("offline-record", stored["kind"])
        self.assertEqual("abc123", stored["history"]["revision"])
        self.assertEqual("def456", stored["comparison_revision"])
        self.assertEqual(
            target,
            self._record(_offline(), label="offline"),
        )
        changed = _offline()
        changed["status"] = "failed"
        with self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest assertion used by this repository.
            self._record(changed, label="offline")
        bad = self._record(_offline(), label="offline")
        self.assertEqual(target, bad)

    def test_record_rejects_raw_fields_invalid_kinds_and_agents(self) -> None:
        payload = _offline()
        payload["deltas"] = {"stdout": "secret transcript"}
        with self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest assertion used by this repository.
            self._record(payload, label="raw")
        payload = _offline()
        payload["violations"] = [{"code": "x", "message": "ok", "raw": "secret"}]
        with self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest assertion used by this repository.
            self._record(payload, label="nested")
        with self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest assertion used by this repository.
            self._record(_offline(), kind="bad", label="badkind")
        for label, change in (
            ("wrongagent", {"agent": "claude"}),
            ("wrongkind", {"kind": "other"}),
            ("experiment", {"inputs": {"profiles": "digest"}}),
        ):
            with self.subTest(label=label), self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest.
                self._record(_decision("pass") | change, kind="live", label=label)
        invalid = self.root / "invalid.json"
        invalid.write_text("not json", encoding="utf-8")
        with self.assertRaises(benchmark_history.HistoryError):  # noqa: PT027 - unittest assertion used by this repository.
            benchmark_history.record(
                history_dir=self.history,
                record_path=invalid,
                kind="offline",
                revision="abc123",
                run_id="7",
                run_attempt="1",
                workflow="CI",
                run_url="",
                trigger="push",
                label="invalid",
            )

    def test_trends_include_reference_last_success_candidate_and_cases(self) -> None:
        self._record(_offline())
        failed = self._record(
            _offline("failed"), label="offline-fail", run_id="8", recorded_at="2026-12-21T10:00:00+00:00"
        )
        self.assertTrue(failed.is_file())
        self._record(_decision("pass"), kind="live", label="decision-pass")
        self._record(
            _decision("fail"), kind="live", label="decision-fail", run_id="9", recorded_at="2026-12-21T10:00:00+00:00"
        )
        evaluation: dict[str, object] = {
            "kind": "live-evaluation",
            "environment": {"measurement_method": "raw-test"},
            "agent": "opencode",
            "status": "flagged",
            "cases": {
                "probe": {
                    "status": "flagged",
                    "variants": {
                        "control": {"startup_tokens": 100, "passes": 3},
                        "reference": {"startup_tokens": 120, "passes": 2},
                        "candidate": {"startup_tokens": 150, "passes": 1},
                    },
                }
            },
        }
        self._record(evaluation, kind="live", label="evaluation")
        reference = self.root / "reference.json"
        _write(
            reference,
            {
                "categories": {
                    "global_rules": {"bytes": 100},
                    "skill_metadata": {"bytes": 20},
                }
            },
        )
        live_reference = self.root / "reference-revision.txt"
        live_reference.write_text("1234567890abcdef1234567890abcdef12345678\n", encoding="utf-8")
        rendered = benchmark_history.trends(
            self.history,
            reference_path=reference,
            reference_revision_path=live_reference,
        )
        self.assertIn("| global_rules bytes | 100 | 120 | 120 |", rendered)
        self.assertIn("| skill_metadata bytes (installed) | 20 | 30 | 30 |", rendered)
        self.assertIn("| live decision | 1234567890ab | pass | fail |", rendered)
        self.assertIn("| probe | flagged | 100 | 120 | 150 | 3 | 2 | 1 |", rendered)
        self.assertIn("1234567890ab", rendered)
        self.assertIn("## Recent live decisions", rendered)
        self.assertIn("Startup estimates: raw-test", rendered)
        self.assertIn("deepseek/deepseek-flash", rendered)
        self.assertIn("| fail |", rendered)
        empty = benchmark_history.trends(self.root / "missing")
        self.assertIn("n/a", empty)
        broken_reference = self.root / "broken.json"
        broken_reference.write_text("[]", encoding="utf-8")
        self.assertIn("n/a", benchmark_history.trends(self.root / "missing", reference_path=broken_reference))
        _write(broken_reference, {"categories": {"global_rules": {"bytes": True}}})
        self.assertIn("n/a", benchmark_history.trends(self.root / "missing", reference_path=broken_reference))

    def test_trends_separate_skill_metadata_accounting_methods(self) -> None:
        self._record(_offline(), label="pass-installed", recorded_at="2026-12-20T10:00:00+00:00")
        current = _offline("failed")
        current_measurement = current["measurement"]
        if not isinstance(current_measurement, dict):
            raise TypeError
        current_measurement["skill_metadata_method"] = "advertised"
        categories = current_measurement["categories"]
        if not isinstance(categories, dict) or not isinstance(categories["skill_metadata"], dict):
            raise TypeError
        categories["skill_metadata"]["bytes"] = 20
        self._record(current, label="candidate-advertised", run_id="9", recorded_at="2026-12-21T10:00:00+00:00")
        reference = self.root / "reference.json"
        _write(
            reference,
            {
                "skill_metadata_method": "advertised",
                "categories": {
                    "global_rules": {"bytes": 100},
                    "skill_metadata": {"bytes": 20},
                },
            },
        )
        rendered = benchmark_history.trends(self.history, reference_path=reference)
        self.assertIn("| skill_metadata bytes (installed) | n/a | 30 | n/a |", rendered)
        self.assertIn("| skill_metadata bytes (advertised) | 20 | n/a | 20 |", rendered)

    def test_model_upgrade_preserves_prior_history(self) -> None:
        old = _decision("pass")
        old["environment"] = {"model": "deepseek/deepseek-flash"}
        first = self._record(old, kind="live", label="model-old", run_id="20", recorded_at="2026-12-20T10:00:00+00:00")
        new = _decision("pass")
        new["environment"] = {"model": "deepseek/deepseek-next"}
        second = self._record(new, kind="live", label="model-new", run_id="21", recorded_at="2026-12-21T10:00:00+00:00")
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_file())
        self.assertTrue(second.is_file())
        rendered = benchmark_history.trends(self.history)
        self.assertIn("deepseek/deepseek-flash", rendered)
        self.assertIn("deepseek/deepseek-next", rendered)

    def test_missing_live_detects_absent_and_stale_records(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=UTC)
        absent = benchmark_history.missing_live(self.history, now=now, max_gap_days=8)
        self.assertTrue(absent["missing"])
        self._record(_decision(), kind="live", label="recent", recorded_at="2026-12-20T10:00:00+00:00")
        recent = benchmark_history.missing_live(self.history, now=now, max_gap_days=8)
        self.assertFalse(recent["missing"])
        stale = benchmark_history.missing_live(self.history, now=datetime(2027, 1, 10, tzinfo=UTC), max_gap_days=8)
        self.assertTrue(stale["missing"])

    def test_active_issues_cover_offline_live_and_stale_then_recover(self) -> None:
        now = datetime(2026, 12, 22, tzinfo=UTC)
        self._record(_offline("failed"), label="offline")
        self._record(_decision("fail"), kind="live", label="decision")
        issues = benchmark_history.active_issues(self.history, now=now, max_gap_days=8)
        titles = {issue["title"] for issue in issues}
        self.assertEqual(
            {
                "[baseline] OpenCode offline regression",
                "[baseline] OpenCode live regression: probe",
            },
            titles,
        )
        stale_issues = benchmark_history.active_issues(
            self.history,
            now=datetime(2027, 1, 10, tzinfo=UTC),
            max_gap_days=8,
        )
        self.assertIn("[baseline] OpenCode live baseline is stale", {issue["title"] for issue in stale_issues})
        self._record(_offline("passed"), label="offline-fixed", run_id="12", recorded_at="2026-12-21T09:00:00+00:00")
        self._record(
            _decision("pass"), kind="live", label="decision-fixed", run_id="13", recorded_at="2026-12-21T10:00:00+00:00"
        )
        recovered = benchmark_history.active_issues(
            self.history,
            now=datetime(2026, 12, 22, tzinfo=UTC),
            max_gap_days=8,
        )
        self.assertEqual([], recovered)
        clean = self.root / "clean"
        path = self.root / "clean-offline.json"
        _write(path, _offline("passed"))
        benchmark_history.record(
            history_dir=clean,
            record_path=path,
            kind="offline",
            revision="abc123",
            run_id="10",
            run_attempt="1",
            workflow="CI",
            run_url="",
            trigger="push",
            label="offline",
            recorded_at="2026-12-21T10:00:00+00:00",
        )
        path = self.root / "clean-live.json"
        _write(path, _decision("pass"))
        benchmark_history.record(
            history_dir=clean,
            record_path=path,
            kind="live",
            revision="abc123",
            run_id="11",
            run_attempt="1",
            workflow="Live",
            run_url="",
            trigger="schedule",
            label="decision",
            recorded_at="2026-12-21T10:00:00+00:00",
        )
        self.assertEqual(
            [],
            benchmark_history.active_issues(clean, now=now, max_gap_days=8),
        )

    def test_cli_record_trends_missing_and_issues(self) -> None:
        record = self.root / "cli.json"
        _write(record, _offline("failed"))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_history.main(
                    [
                        "record",
                        "--history-dir",
                        str(self.history),
                        "--record",
                        str(record),
                        "--kind",
                        "offline",
                        "--revision",
                        "abc123",
                        "--run-id",
                        "1",
                        "--label",
                        "offline",
                        "--recorded-at",
                        "2026-12-20T10:00:00+00:00",
                    ]
                ),
            )
        trends_file = self.root / "trends.md"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_history.main(["trends", "--history-dir", str(self.history), "--output", str(trends_file)]),
            )
        self.assertIn("# OpenCode baseline trends", trends_file.read_text(encoding="utf-8"))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_history.main(["trends", "--history-dir", str(self.history)]),
            )
        missing_file = self.root / "missing.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_history.main(
                    [
                        "missing",
                        "--history-dir",
                        str(self.history),
                        "--now",
                        "2027-01-10T10:00:00+00:00",
                        "--output",
                        str(missing_file),
                    ]
                ),
            )
        self.assertTrue(json.loads(missing_file.read_text(encoding="utf-8"))["missing"])
        policy = self.root / "policy.json"
        _write(policy, {"live": {"missing_run_days": 8}})
        issues_file = self.root / "issues.json"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_history.main(
                    [
                        "issues",
                        "--history-dir",
                        str(self.history),
                        "--policy",
                        str(policy),
                        "--now",
                        "2026-12-21T10:00:00+00:00",
                        "--output",
                        str(issues_file),
                    ]
                ),
            )
        titles = [issue["title"] for issue in json.loads(issues_file.read_text(encoding="utf-8"))["issues"]]
        self.assertIn("[baseline] OpenCode offline regression", titles)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(
                0,
                benchmark_history.main(
                    ["issues", "--history-dir", str(self.history), "--now", "2026-12-21T10:00:00+00:00"]
                ),
            )
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_history.main(["missing", "--history-dir", str(self.history), "--now", "bad"]),
            )
        with redirect_stderr(io.StringIO()):
            self.assertEqual(
                1,
                benchmark_history.main(
                    [
                        "record",
                        "--history-dir",
                        str(self.history),
                        "--record",
                        str(self.root / "absent.json"),
                        "--kind",
                        "offline",
                        "--revision",
                        "x",
                        "--run-id",
                        "1",
                        "--label",
                        "x",
                    ]
                ),
            )


if __name__ == "__main__":
    unittest.main()
