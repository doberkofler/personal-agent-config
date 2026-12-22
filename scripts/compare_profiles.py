"""Compare a complete OpenCode profile evidence file offline."""

import argparse
import sys
from pathlib import Path
from statistics import fmean

from scripts.benchmark_config import BaselineError, Policy, load_policy
from scripts.benchmark_sessions import (
    DEFAULT_POLICY,
    PROFILE_METHOD,
    VARIANTS,
    Evidence,
    LiveError,
    _cost_range,
    _fail,
    _format_cost_range,
    _sum_tokens,
    _token_dict,
    evaluate_evidence,
    load_evidence,
)


def _required[T](reading: T | None) -> T:
    if reading is None:
        _fail("incomplete profile measurement")
    return reading


def _column(evidence: Evidence, policy: Policy, variant: str) -> dict[str, str]:
    cases = {name: evidence.cases[name][variant] for name in policy.live.required_cases}
    passes = {name: sum(rep.passed is True for rep in reps) for name, reps in cases.items()}
    majority = sum(count >= policy.live.min_pass_repetitions for count in passes.values())
    sessions = [rep for reps in cases.values() for rep in reps]
    total = len(sessions)
    verified = sum(rep.rules_observed and bool(rep.edit_requests) for rep in sessions)
    usage = _token_dict(_sum_tokens([_required(rep.session_tokens) for rep in sessions]))
    return {
        "Task passes": f"{sum(passes.values())}/{total}",
        "Majority-passing cases": f"{majority}/{len(cases)}",
        "Rules observed": f"{sum(rep.rules_observed for rep in sessions)}/{total}",
        "Sessions with verified edits": f"{verified}/{total}",
        "Mean instruction tokens (estimate)": f"{fmean(_required(rep.instruction_tokens) for rep in sessions):,.1f}",
        "Mean static startup tokens (estimate)": f"{fmean(_required(rep.startup_tokens) for rep in sessions):,.1f}",
        "Mean provider first-request tokens": f"{fmean(_required(rep.first_request_tokens) for rep in sessions):,.1f}",
        "Whole-session tokens": f"{sum(usage.values()):,}",
        "Estimated cost (USD)": _format_cost_range(_cost_range(usage, evidence.environment.model)),
        **{f"Passes: {name}": f"{count}/{evidence.repetitions}" for name, count in passes.items()},
    }


def compare(evidence: Evidence, policy: Policy) -> str:
    """Render measured profile outcomes, including complete flagged and failed runs."""
    env = evidence.environment
    if env.measurement_method != PROFILE_METHOD or not evidence.inputs.get("profiles"):
        _fail("expected profile evidence with a profiles digest")
    if set(evidence.cases) != set(policy.live.required_cases):
        _fail("profile cases must match the policy inventory")
    evaluation = evaluate_evidence(evidence, policy)
    # A guidance failure can take precedence over incomplete measurements in the status.
    if evaluation.missing:
        _fail(f"incomplete profile evidence: {'; '.join(evaluation.missing)}")

    columns = [_column(evidence, policy, variant) for variant in VARIANTS]
    lines = [
        f"OpenCode {env.opencode_version} · {env.model} · profile evaluation: {evaluation.status}",
        "",
        "For control, “Rules observed” counts sessions with no installed instructions detected.",
        "",
        "| Metric | control | reference | selective |",
        "| --- | ---: | ---: | ---: |",
    ]
    lines.extend(f"| {metric} | " + " | ".join(column[metric] for column in columns) + " |" for metric in columns[0])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Print the comparison or report why the evidence cannot be compared."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help=".baseline/profiles/<run>/evidence.json")
    args = parser.parse_args(argv)
    try:
        sys.stdout.write(compare(load_evidence(args.evidence), load_policy(DEFAULT_POLICY)))
    except (BaselineError, LiveError, UnicodeError) as exc:
        sys.stderr.write(f"profile comparison error: {exc}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
