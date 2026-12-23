"""Run the same read-only Python checks locally and in CI."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
BASELINE_DIR = ROOT / ".baseline"
CHECK_WIDTH = 26
META_WIDTH = 18
SEPARATOR_WIDTH = 58
CATEGORY_LABELS = (
    ("global_rules", "Global rules"),
    ("skill_metadata", "Advertised skills"),
    ("project_rules", "Project rules"),
    ("commands", "Commands"),
    ("skill_resources", "Skill resources"),
    ("rule_examples", "Rule examples"),
)


def _style(text: str, code: str, *, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def _check_versions() -> bool:
    pins = (ROOT / "requirements-quality.txt").read_text(encoding="utf-8").splitlines()
    for pin in pins:
        package, expected = pin.split("==")
        try:
            actual = version(package)
        except PackageNotFoundError:
            actual = "missing"
        if actual != expected:
            print(f"Expected {pin}, found {actual}. Install requirements-quality.txt.", file=sys.stderr)
            return False
    return True


def _benchmark_check() -> tuple[str, ...]:
    args = [
        "scripts.benchmark_config",
        "check",
        "--report-json",
        str(BASELINE_DIR / "report.json"),
        "--report-markdown",
        str(BASELINE_DIR / "report.md"),
    ]
    mapping = (
        ("--comparison-ref", "BASELINE_COMPARISON_REF"),
        ("--commit", "BASELINE_COMMIT"),
        ("--run-url", "BASELINE_RUN_URL"),
    )
    for option, variable in mapping:
        value = os.environ.get(variable, "").strip()
        if value:
            args.extend((option, value))
    return tuple(args)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scripts.verify", description="Run local CI verification.")
    parser.add_argument("--verbose", action="store_true", help="show output from successful checks")
    parser.add_argument("--coverage", action="store_true", help="show the detailed coverage report")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI color")
    return parser


def _combined(result: subprocess.CompletedProcess[str]) -> str:
    text = result.stdout or ""
    error = result.stderr or ""
    if text and error:
        return f"{text.rstrip()}\n{error}"
    return text + error


def _execute(args: tuple[str, ...], env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], float]:
    started = time.monotonic()
    result = subprocess.run(  # noqa: S603 - Fixed modules run under the active interpreter.
        [sys.executable, "-m", *args],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    return result, time.monotonic() - started


def _print_header(*, color: bool) -> None:
    print(_style("Personal Agent Configuration · Verification", "1", enabled=color))
    print("─" * SEPARATOR_WIDTH)
    commit = os.environ.get("BASELINE_COMMIT", "").strip()
    comparison = os.environ.get("BASELINE_COMPARISON_REF", "").strip()
    branch = os.environ.get("VERIFY_BRANCH", "").strip()
    dirty = os.environ.get("VERIFY_DIRTY", "").strip() == "1"
    if branch:
        print(f" Branch       {branch}")
    if commit:
        print(f" HEAD         {commit[:7]}")
        target = "Working tree (modified)" if dirty else "Working tree"
        print(f" Target       {target}")
    if comparison:
        print(f" Baseline     compare with {comparison[:7]}")
    if branch or commit or comparison:
        print()


def _print_row(*, ok: bool, label: str, metadata: str, elapsed: float, color: bool) -> None:
    mark = _style("✓" if ok else "✗", "32" if ok else "31", enabled=color)
    print(f" {mark} {label:<{CHECK_WIDTH}} {metadata:<{META_WIDTH}} {elapsed:5.2f}s")


def _print_failure(result: subprocess.CompletedProcess[str]) -> None:
    output = _combined(result).strip()
    print()
    print(output or "No diagnostic output was captured.")
    print()


def _metadata(label: str, output: str) -> str:
    if label == "Ruff formatting":
        match = re.search(r"(\d+) files? already formatted", output)
        return f"{match.group(1)} files" if match else "clean"
    if label == "Ruff linting":
        return "clean"
    if label == "mypy":
        match = re.search(r"(\d+) source files", output)
        return f"{match.group(1)} files" if match else "clean"
    if label == "Unit tests":
        match = re.search(r"Ran (\d+) tests", output)
        return f"{match.group(1)} passed" if match else "passed"
    if label == "Coverage":
        match = re.search(r"(\d+(?:\.\d+)?)", output)
        return f"{match.group(1)}% coverage" if match else "covered"
    return ""


def _object(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, object] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            return None
        result[key] = item
    return result


def _load_report() -> dict[str, object] | None:
    path = BASELINE_DIR / "report.json"
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return _object(loaded)


def _benchmark_rows(report: dict[str, object] | None) -> list[tuple[str, int, str]]:
    if report is None:
        return []
    deltas = _object(report.get("deltas"))
    if deltas is None:
        return []
    rows: list[tuple[str, int, str]] = []
    for key, label in CATEGORY_LABELS:
        entry = _object(deltas.get(key))
        if entry is None:
            continue
        after = entry.get("bytes_after")
        delta = entry.get("bytes_delta")
        if not isinstance(after, int):
            continue
        if entry.get("comparable") is False:
            rows.append((label, after, "not comp."))
        elif isinstance(delta, int):
            rows.append((label, after, "0" if delta == 0 else f"{delta:+d}"))
    return rows


def _print_benchmark_table(rows: list[tuple[str, int, str]], *, color: bool) -> None:
    print()
    print(_style("OpenCode configuration", "1", enabled=color))
    print("─" * SEPARATOR_WIDTH)
    print(f" {'Category':<20} {'Bytes':>10} {'Delta':>10}   Status")
    mark = _style("✓", "32", enabled=color)
    for label, after, delta_text in rows:
        print(f" {label:<20} {after:>10,} {delta_text:>10}   {mark}")


def _print_final(*, color: bool, passed: int, total: int, tests: str, elapsed: float) -> int:
    print("─" * SEPARATOR_WIDTH)
    status = _style("PASSED", "32", enabled=color)
    print(f" {status}   {passed}/{total} checks   {tests} tests   {elapsed:.2f}s")
    return 0


def _run_steps(env: dict[str, str], *, color: bool, verbose: bool, started: float) -> tuple[int, int, int, str]:
    steps = (
        ("Ruff formatting", ("ruff", "format", "--check", ".")),
        ("Ruff linting", ("ruff", "check", ".")),
        ("mypy", ("mypy", "--no-incremental", ".")),
        ("Unit tests", ("coverage", "run", "-m", "scripts.run_tests")),
        ("Coverage", ("coverage", "report", "--format=total")),
    )
    passed = 2
    total = 2 + len(steps)
    tests_meta = ""
    for label, check_args in steps:
        result, elapsed = _execute(check_args, env)
        if result.returncode:
            _print_row(ok=False, label=label, metadata="", elapsed=elapsed, color=color)
            _print_failure(result)
            print("─" * SEPARATOR_WIDTH)
            remaining = total - passed - 1
            status = _style("FAILED", "31", enabled=color)
            print(f" {status}   {passed} passed   {remaining} remaining   {time.monotonic() - started:.2f}s")
            return result.returncode, passed, total, tests_meta
        metadata = _metadata(label, _combined(result))
        _print_row(ok=True, label=label, metadata=metadata, elapsed=elapsed, color=color)
        if verbose:
            print(_combined(result).strip())
        if label == "Unit tests":
            tests_meta = metadata
        passed += 1
    return 0, passed, total, tests_meta


def main(argv: Sequence[str] | None = None) -> int:
    """Stop at the first failed check, including missing tools and insufficient coverage."""
    args = _parser().parse_args([] if argv is None else argv)
    color = not args.no_color and sys.stdout.isatty() and "NO_COLOR" not in os.environ
    started = time.monotonic()
    _print_header(color=color)

    version_started = time.monotonic()
    if not _check_versions():
        _print_row(
            ok=False, label="Tool versions", metadata="", elapsed=time.monotonic() - version_started, color=color
        )
        return 1
    _print_row(ok=True, label="Tool versions", metadata="", elapsed=time.monotonic() - version_started, color=color)

    # Keep child coverage data outside disposable source trees. The release script's
    # /usr/bin/env python3 shebang must also use the quality environment.
    env = {
        **os.environ,
        "COVERAGE_FILE": str(ROOT / ".coverage"),
        "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ.get("PATH", ""))),
    }

    benchmark, benchmark_elapsed = _execute(_benchmark_check(), env)
    if benchmark.returncode:
        _print_row(ok=False, label="OpenCode benchmark", metadata="", elapsed=benchmark_elapsed, color=color)
        _print_failure(benchmark)
        return benchmark.returncode
    rows = _benchmark_rows(_load_report())
    benchmark_meta = f"{len(rows)} categories" if rows else "passed"
    _print_row(ok=True, label="OpenCode benchmark", metadata=benchmark_meta, elapsed=benchmark_elapsed, color=color)
    if args.verbose:
        print(_combined(benchmark).strip())

    erase_result, erase_elapsed = _execute(("coverage", "erase"), env)
    if erase_result.returncode:
        _print_row(ok=False, label="Coverage reset", metadata="", elapsed=erase_elapsed, color=color)
        _print_failure(erase_result)
        return erase_result.returncode

    returncode, passed, total, tests_meta = _run_steps(env, color=color, verbose=args.verbose, started=started)
    if returncode:
        return returncode
    if rows:
        _print_benchmark_table(rows, color=color)
    if args.coverage:
        coverage_result, _ = _execute(("coverage", "report"), env)
        print(_combined(coverage_result).rstrip())
    tests = tests_meta.split()[0] if tests_meta else "0"
    return _print_final(color=color, passed=passed, total=total, tests=tests, elapsed=time.monotonic() - started)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
