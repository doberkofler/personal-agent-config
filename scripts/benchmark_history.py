"""Store, summarize, and alert on OpenCode baseline history."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable

AGENT = "opencode"
HISTORY_SCHEMA_VERSION = 1
DEFAULT_HISTORY = Path("baseline-history")
FORBIDDEN_KEYS = {"stdout", "stderr", "transcript", "transcripts", "messages", "raw", "prompt_text"}
SAFE_PATH = re.compile(r"[^A-Za-z0-9._-]+")

type JsonObject = dict[str, object]


class HistoryError(Exception):
    """Raised when a history record cannot be safely stored or read."""


def _fail(message: str) -> NoReturn:
    raise HistoryError(message)


def _object(value: object, name: str) -> JsonObject:
    if not isinstance(value, dict):
        _fail(f"{name} must be an object")
    result: JsonObject = {}
    for key, item in value.items():
        if not isinstance(key, str):
            _fail(f"{name} contains a non-string key")
        result[key] = item
    return result


def _string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(f"{name} must be a non-empty string")
    return value


def _read_json(path: Path) -> JsonObject:
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"cannot read {path}: {exc}"
        raise HistoryError(msg) from exc
    return _object(loaded, str(path))


def _write_json(path: Path, value: JsonObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sanitize(value: object, name: str = "record") -> object:
    if isinstance(value, dict):
        result: JsonObject = {}
        for key, item in value.items():
            if not isinstance(key, str):
                _fail(f"{name} contains a non-string key")
            if key in FORBIDDEN_KEYS:
                _fail(f"{name} contains disallowed raw field: {key}")
            result[key] = _sanitize(item, f"{name}.{key}")
        return result
    if isinstance(value, list):
        return [_sanitize(item, f"{name}[{index}]") for index, item in enumerate(value)]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    _fail(f"{name} contains a non-JSON value")


def _parse_time(value: object, name: str = "timestamp") -> datetime:
    text = _string(value, name)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        msg = f"{name} is not an ISO timestamp: {text}"
        raise HistoryError(msg) from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def record(
    *,
    history_dir: Path,
    record_path: Path,
    kind: str,
    revision: str,
    run_id: str,
    run_attempt: str,
    workflow: str,
    run_url: str,
    trigger: str,
    label: str,
    recorded_at: str | None = None,
) -> Path:
    """Store one compact sanitized record without overwriting a different record."""
    if kind not in ("offline", "live"):
        _fail("record kind must be offline or live")
    payload = _read_json(record_path)
    if kind == "offline":
        if payload.get("agent") not in (AGENT, None):
            _fail("offline record must be for opencode")
        compact: JsonObject = {
            key: payload[key]
            for key in (
                "schema_version",
                "agent",
                "status",
                "commit",
                "comparison_revision",
                "run_url",
                "deltas",
                "violations",
                "missing_evidence",
                "measurement",
            )
            if key in payload
        }
        compact["agent"] = AGENT
        compact["kind"] = "offline-record"
    else:
        if payload.get("agent") != AGENT or not str(payload.get("kind", "")).startswith("live-"):
            _fail("live record must be an OpenCode live evidence, evaluation, or decision")
        inputs = payload.get("inputs")
        if isinstance(inputs, dict) and "profiles" in inputs:
            _fail("experimental profile measurements are excluded from release history")
        compact = payload
    metadata: JsonObject = {
        "schema_version": HISTORY_SCHEMA_VERSION,
        "agent": AGENT,
        "revision": revision,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "workflow": workflow,
        "run_url": run_url,
        "trigger": trigger,
        "recorded_at": recorded_at or _now_iso(),
        "label": label,
    }
    compact["history"] = metadata
    sanitized = _object(_sanitize(compact), "record")
    safe_revision = SAFE_PATH.sub("-", revision)[:40]
    safe_run = SAFE_PATH.sub("-", run_id)[:40]
    safe_attempt = SAFE_PATH.sub("-", run_attempt)[:20]
    safe_label = SAFE_PATH.sub("-", label)[:40]
    filename = f"{safe_revision}-{safe_run}-{safe_attempt}-{safe_label}.json"
    directory = history_dir / "records" / kind / AGENT
    target = directory / filename
    if target.exists():
        existing = _read_json(target)
        comparable_existing = {key: value for key, value in existing.items() if key != "history"}
        comparable_new = {key: value for key, value in sanitized.items() if key != "history"}
        if _canonical(comparable_existing) == _canonical(comparable_new):
            return target
        _fail(f"refusing to overwrite existing history record: {target}")
    _write_json(target, sanitized)
    return target


def _records(history_dir: Path) -> list[JsonObject]:
    records: list[JsonObject] = []
    if not history_dir.is_dir():
        return records
    for path in sorted(history_dir.rglob("*.json")):
        try:
            records.append(_read_json(path))
        except HistoryError:
            continue
    return records


def _history_time(record_obj: JsonObject) -> datetime:
    history = record_obj.get("history")
    if isinstance(history, dict):
        value = history.get("recorded_at")
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                pass
            else:
                return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    for key in ("completed_at", "recorded_at"):
        value = record_obj.get(key)
        if isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError:
                continue
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return datetime.min.replace(tzinfo=UTC)


def _always(_record: JsonObject) -> bool:
    return True


def _latest(records: list[JsonObject], predicate: Callable[[JsonObject], bool]) -> JsonObject | None:
    matching = [record_obj for record_obj in records if predicate(record_obj)]
    return max(matching, key=_history_time) if matching else None


def _global_size(record_obj: JsonObject) -> int | None:
    measurement = record_obj.get("measurement")
    if not isinstance(measurement, dict):
        return None
    categories = measurement.get("categories")
    if not isinstance(categories, dict):
        return None
    category = categories.get("global_rules")
    if not isinstance(category, dict):
        return None
    size = category.get("bytes")
    return size if isinstance(size, int) and not isinstance(size, bool) else None


def _skill_metadata_method(container: JsonObject) -> str:
    method = container.get("skill_metadata_method")
    return method if isinstance(method, str) and method in ("installed", "advertised") else "installed"


def _skill_metadata_size(record_obj: JsonObject, method: str) -> int | None:
    measurement = record_obj.get("measurement")
    if not isinstance(measurement, dict) or _skill_metadata_method(measurement) != method:
        return None
    categories = measurement.get("categories")
    if not isinstance(categories, dict):
        return None
    category = categories.get("skill_metadata")
    if not isinstance(category, dict):
        return None
    size = category.get("bytes")
    return size if isinstance(size, int) and not isinstance(size, bool) else None


def _reference_sizes(reference_path: Path | None) -> tuple[int | None, int | None, str]:
    if reference_path is None or not reference_path.is_file():
        return None, None, "installed"
    try:
        obj = _read_json(reference_path)
    except HistoryError:
        return None, None, "installed"
    categories = obj.get("categories")
    if not isinstance(categories, dict):
        return None, None, "installed"
    result: list[int | None] = []
    for name in ("global_rules", "skill_metadata"):
        category = categories.get(name)
        size = category.get("bytes") if isinstance(category, dict) else None
        result.append(size if isinstance(size, int) and not isinstance(size, bool) else None)
    return result[0], result[1], _skill_metadata_method(obj)


def _cell(value: object) -> str:
    return "n/a" if value is None else str(value)


def _metadata_trend_rows(
    offline_pass: JsonObject | None,
    offline_last: JsonObject | None,
    ref_metadata: int | None,
    ref_method: str,
) -> list[str]:
    methods = {ref_method}
    for record_obj in (offline_pass, offline_last):
        if record_obj is not None:
            measurement = record_obj.get("measurement")
            if isinstance(measurement, dict):
                methods.add(_skill_metadata_method(measurement))
    rows: list[str] = []
    for method in sorted(methods):
        reference_value = ref_metadata if ref_method == method else None
        pass_value = _skill_metadata_size(offline_pass or {}, method)
        last_value = _skill_metadata_size(offline_last or {}, method)
        if reference_value is None and pass_value is None and last_value is None:
            continue
        rows.append(
            f"| skill_metadata bytes ({method}) | {_cell(reference_value)} | "
            f"{_cell(pass_value)} | {_cell(last_value)} |"
        )
    return rows or ["| skill_metadata bytes (installed) | n/a | n/a | n/a |"]


def trends(
    history_dir: Path,
    *,
    reference_path: Path | None = None,
    reference_revision_path: Path | None = None,
) -> str:
    """Render a compact Markdown trend table with reference, last pass, and candidate."""
    records = _records(history_dir)
    offline = [item for item in records if item.get("kind") == "offline-record"]
    offline_last = _latest(offline, _always)
    offline_pass = _latest(offline, lambda item: item.get("status") == "passed")
    ref_global, ref_metadata, ref_method = _reference_sizes(reference_path)
    global_row = (
        f"| global_rules bytes | {_cell(ref_global)} | {_cell(_global_size(offline_pass or {}))} | "
        f"{_cell(_global_size(offline_last or {}))} |"
    )
    metadata_rows = _metadata_trend_rows(offline_pass, offline_last, ref_metadata, ref_method)
    lines = [
        "# OpenCode baseline trends",
        "",
        "| Metric | Approved reference | Last successful | Candidate |",
        "| --- | ---: | ---: | ---: |",
        global_row,
        *metadata_rows,
    ]
    decisions = [item for item in records if item.get("kind") == "live-decision"]
    latest_decision = _latest(decisions, _always)
    passing_decision = _latest(decisions, lambda item: item.get("status") == "pass")
    decision_row = (
        f"| live decision | {_cell(_reference_revision_display(reference_revision_path))} | "
        f"{_cell((passing_decision or {}).get('status'))} | {_cell((latest_decision or {}).get('status'))} |"
    )
    lines.extend([decision_row, ""])
    if decisions:
        lines.extend(
            [
                "## Recent live decisions",
                "",
                "| Recorded | Revision | Model | Status |",
                "| --- | --- | --- | --- |",
            ]
        )
        for decision in sorted(decisions, key=_history_time, reverse=True)[:5]:
            history = decision.get("history")
            history_obj = history if isinstance(history, dict) else {}
            environment = decision.get("environment")
            environment_obj = environment if isinstance(environment, dict) else {}
            revision = _cell(history_obj.get("revision"))
            lines.append(
                f"| {_cell(decision.get('completed_at'))} | {revision[:12]} | "
                f"{_cell(environment_obj.get('model'))} | {_cell(decision.get('status'))} |"
            )
        lines.append("")
    evaluations = [item for item in records if item.get("kind") == "live-evaluation"]
    latest_eval = _latest(evaluations, _always)
    latest_cases = latest_eval.get("cases") if latest_eval is not None else None
    if isinstance(latest_cases, dict):
        env = latest_eval.get("environment") if latest_eval else None
        method = env.get("measurement_method") if isinstance(env, dict) else None
        lines.extend(
            [
                "## Latest live cases",
                "",
                f"Startup estimates: {_cell(method or 'legacy-buckets')}. Compare only within the same method.",
                "",
                (
                    "| Case | Status | Control tokens | Reference tokens | Candidate tokens "
                    "| Control passes | Reference passes | Candidate passes |"
                ),
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for case_id, row in sorted(latest_cases.items()):
            if not isinstance(row, dict):
                continue
            variants = row.get("variants")
            variant_rows = variants if isinstance(variants, dict) else {}
            values: list[object] = [case_id, row.get("status")]
            for variant in ("control", "reference", "candidate"):
                entry = variant_rows.get(variant)
                values.append(entry.get("startup_tokens") if isinstance(entry, dict) else None)
            for variant in ("control", "reference", "candidate"):
                entry = variant_rows.get(variant)
                values.append(entry.get("passes") if isinstance(entry, dict) else None)
            lines.append("| " + " | ".join(_cell(value) for value in values) + " |")
    return "\n".join(lines).rstrip() + "\n"


def _reference_revision_display(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    try:
        revision = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return revision[:12] if re.fullmatch(r"[0-9a-f]{40}", revision) else None


def missing_live(history_dir: Path, *, now: datetime, max_gap_days: int) -> JsonObject:
    """Report whether live evidence is stale beyond the allowed gap."""
    decisions = [item for item in _records(history_dir) if item.get("kind") == "live-decision"]
    latest = max(decisions, key=_history_time) if decisions else None
    if latest is None:
        return {
            "missing": True,
            "last_record": None,
            "gap_days": None,
            "max_gap_days": max_gap_days,
            "message": "no live OpenCode baseline record exists",
        }
    last_time = _history_time(latest)
    gap = now - last_time
    is_missing = gap > timedelta(days=max_gap_days)
    return {
        "missing": is_missing,
        "last_record": last_time.isoformat(),
        "gap_days": round(gap.total_seconds() / 86400, 2),
        "max_gap_days": max_gap_days,
        "message": "live OpenCode baseline is stale" if is_missing else "live OpenCode baseline is current",
    }


def _offline_issue(records: list[JsonObject]) -> JsonObject | None:
    offline = [item for item in records if item.get("kind") == "offline-record"]
    latest_offline = _latest(offline, _always)
    if latest_offline is None or latest_offline.get("status") == "passed":
        return None
    violations = latest_offline.get("violations")
    lines = ["The latest offline OpenCode baseline check failed.", ""]
    if isinstance(violations, list):
        lines.extend(
            f"- {item.get('code')}: {item.get('target')} — {item.get('message')}"
            for item in violations
            if isinstance(item, dict)
        )
    history = latest_offline.get("history")
    if isinstance(history, dict):
        lines.extend(
            [
                "",
                f"Revision: `{history.get('revision')}`; run: {history.get('run_url') or history.get('run_id')}",
            ]
        )
    return {
        "key": "offline-opencode-regression",
        "title": "[baseline] OpenCode offline regression",
        "body": "\n".join(lines),
    }


def _live_issues(records: list[JsonObject]) -> list[JsonObject]:
    decisions = [item for item in records if item.get("kind") == "live-decision"]
    latest_decision = _latest(decisions, _always)
    if latest_decision is None or latest_decision.get("status") != "fail":
        return []
    confirmed = latest_decision.get("confirmed_cases")
    cases = [case for case in confirmed if isinstance(case, str)] if isinstance(confirmed, list) else []
    issues: list[JsonObject] = []
    for case in cases:
        lines = [f"Confirmed live OpenCode regression for `{case}`.", ""]
        violations = latest_decision.get("violations")
        if isinstance(violations, list):
            lines.extend(
                f"- {item.get('code')}: {item.get('message')}"
                for item in violations
                if isinstance(item, dict) and str(item.get("target", "")).endswith(case)
            )
        history = latest_decision.get("history")
        if isinstance(history, dict):
            lines.extend(
                [
                    "",
                    f"Run: {history.get('run_url') or history.get('run_id')} (`{history.get('revision')}`)",
                ]
            )
        issues.append(
            {
                "key": f"live-opencode-regression-{case}",
                "title": f"[baseline] OpenCode live regression: {case}",
                "body": "\n".join(lines),
            }
        )
    return issues


def active_issues(
    history_dir: Path,
    *,
    now: datetime,
    max_gap_days: int,
) -> list[JsonObject]:
    """Return one issue body per active offline, live, or missing-run problem."""
    records = _records(history_dir)
    issues: list[JsonObject] = []
    offline_issue = _offline_issue(records)
    if offline_issue is not None:
        issues.append(offline_issue)
    issues.extend(_live_issues(records))
    stale = missing_live(history_dir, now=now, max_gap_days=max_gap_days)
    if stale["missing"]:
        issues.append(
            {
                "key": "live-opencode-stale",
                "title": "[baseline] OpenCode live baseline is stale",
                "body": f"{stale['message']}. Last record: {stale['last_record'] or 'none'}.",
            }
        )
    return issues


def _policy_missing_days(policy_path: Path | None) -> int:
    if policy_path is None or not policy_path.is_file():
        return 8
    try:
        obj = _read_json(policy_path)
    except HistoryError:
        return 8
    live = obj.get("live")
    if not isinstance(live, dict):
        return 8
    value = live.get("missing_run_days")
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 8


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Store and summarize OpenCode baseline history.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    record_parser = subparsers.add_parser("record", help="store one sanitized history record")
    record_parser.add_argument("--history-dir", type=Path, required=True)
    record_parser.add_argument("--record", type=Path, required=True)
    record_parser.add_argument("--kind", choices=("offline", "live"), required=True)
    record_parser.add_argument("--revision", required=True)
    record_parser.add_argument("--run-id", required=True)
    record_parser.add_argument("--run-attempt", default="1")
    record_parser.add_argument("--workflow", default="")
    record_parser.add_argument("--run-url", default="")
    record_parser.add_argument("--trigger", default="")
    record_parser.add_argument("--label", required=True)
    record_parser.add_argument("--recorded-at")

    trends_parser = subparsers.add_parser("trends", help="render baseline trends")
    trends_parser.add_argument("--history-dir", type=Path, required=True)
    trends_parser.add_argument("--reference", type=Path)
    trends_parser.add_argument("--reference-revision", type=Path)
    trends_parser.add_argument("--output", type=Path)

    missing_parser = subparsers.add_parser("missing", help="report stale or absent live records")
    missing_parser.add_argument("--history-dir", type=Path, required=True)
    missing_parser.add_argument("--max-gap-days", type=int, default=8)
    missing_parser.add_argument("--now")
    missing_parser.add_argument("--output", type=Path)

    issues_parser = subparsers.add_parser("issues", help="emit active regression and stale alerts")
    issues_parser.add_argument("--history-dir", type=Path, required=True)
    issues_parser.add_argument("--policy", type=Path)
    issues_parser.add_argument("--now")
    issues_parser.add_argument("--output", type=Path)
    return parser


def _parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        msg = f"invalid --now timestamp: {value}"
        raise HistoryError(msg) from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def main(argv: list[str] | None = None) -> int:
    """Run the requested history operation."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "record":
            target = record(
                history_dir=args.history_dir,
                record_path=args.record,
                kind=args.kind,
                revision=args.revision,
                run_id=args.run_id,
                run_attempt=args.run_attempt,
                workflow=args.workflow,
                run_url=args.run_url,
                trigger=args.trigger,
                label=args.label,
                recorded_at=args.recorded_at,
            )
            print(target)
            return 0
        if args.command == "trends":
            rendered = trends(
                args.history_dir,
                reference_path=args.reference,
                reference_revision_path=args.reference_revision,
            )
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered, encoding="utf-8")
            else:
                print(rendered, end="")
            return 0
        now = _parse_now(args.now)
        if args.command == "missing":
            report = missing_live(args.history_dir, now=now, max_gap_days=args.max_gap_days)
            if args.output:
                _write_json(args.output, report)
            print(json.dumps(report, sort_keys=True))
            return 1 if report["missing"] else 0
        issues = active_issues(
            args.history_dir,
            now=now,
            max_gap_days=_policy_missing_days(args.policy),
        )
        payload: JsonObject = {"issues": issues}
        if args.output:
            _write_json(args.output, payload)
        print(json.dumps(payload, sort_keys=True))
        return 0  # noqa: TRY300 - final successful history command result.
    except HistoryError as exc:
        print(f"baseline history error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
