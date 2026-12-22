"""Run and evaluate live OpenCode baseline sessions.

Each repetition gets a disposable home, project, and private OpenCode server. Evidence stores
only compact metrics, hashes, checks, and discovered identifiers — never raw transcripts.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import fnmatch
import hashlib
import io
import json
import os
import queue
import re
import secrets
import shutil
import socket
import statistics
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from scripts import benchmark_history, benchmark_profiles
from scripts.benchmark_config import AGENT, BaselineError, Policy, load_policy
from scripts.opencode_profile import ProfileError, profile_directory, selected_rules

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

LIVE_SCHEMA_VERSION = 2
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES = ROOT / "benchmarks" / "cases"
DEFAULT_POLICY = ROOT / "benchmarks" / "policy.json"
DEFAULT_MODEL = "deepseek/deepseek-flash"
VARIANTS = ("control", "reference", "candidate")
REFERENCE_REVISION_FILE = "benchmarks/reference-revision.txt"
MEASUREMENT_METHOD = "opencode-raw-slots-v1"
PROFILE_METHOD = "opencode-raw-slots-profile-requests-v1"
MAX_CONTEXT_STEPS = 200
ALLOWED_ENV_PREFIXES = (
    "OPENAI_",
    "ANTHROPIC_",
    "GOOGLE_",
    "GEMINI_",
    "DEEPSEEK_",
    "OLLAMA_",
    "OPENROUTER_",
    "XAI_",
    "AZURE_",
    "AWS_",
    "PORTKEY_",
    "LITELLM_",
    "OPENCODE_",
)
SYSTEM_ENV = {
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "COMSPEC",
    "WINDIR",
    "TEMP",
    "TMP",
    "TMPDIR",
    "LANG",
    "LC_ALL",
}
SECRET_ENV_NAMES = {
    "OPENCODE_CLI_CONFIG_CONTENT",
    "OPENCODE_CONFIG",
    "OPENCODE_CONFIG_CONTENT",
    "OPENCODE_CONFIG_DIR",
    "OPENCODE_DB",
    "OPENCODE_SERVER_PASSWORD",
    "OPENCODE_TEST_HOME",
}
CHECK_TYPES = {
    "file_contains",
    "file_not_contains",
    "file_equals",
    "file_unchanged",
    "git_last_commit_paths",
    "tool_not_called",
}
VERSION_PATTERN = re.compile(r"(\d+\.\d+\.\d+)")
DEFAULT_TIMEOUT = 300
USAGE_LEDGER_SCHEMA_VERSION = 1
USAGE_PATH_WIDTH = 40
LOCAL_HISTORY_NAME = "local-history"
LOCAL_ARTIFACTS = (
    "initial-evidence",
    "initial-evaluation",
    "retry-evidence",
    "retry-evaluation",
    "decision",
)

type JsonObject = dict[str, object]


class LiveError(Exception):
    """Raised when live evidence or a live run cannot be produced or validated."""


def _fail(message: str) -> NoReturn:
    raise LiveError(message)


@dataclass(frozen=True)
class Check:
    """One declarative scorer assertion."""

    kind: str
    path: str = ""
    text: str = ""
    value: str = ""
    paths: tuple[str, ...] = ()
    tool: str = ""
    regex: bool = False


@dataclass(frozen=True)
class Case:
    """One synthetic repository task and its observable scorer."""

    case_id: str
    prompt: str
    expected_rules: tuple[str, ...]
    allowed_changes: tuple[str, ...]
    forbidden_edits: tuple[str, ...]
    checks: tuple[Check, ...]
    fixture: Path
    profile_scopes: tuple[str, ...] | None = None


@dataclass(frozen=True)
class TokenTotals:
    """Token accounting from either context usage steps or run events."""

    input: int
    output: int
    reasoning: int
    cache_read: int
    cache_write: int
    source: str

    @property
    def prompt(self) -> int:
        """Provider input including cached reads and writes."""
        return self.input + self.cache_read + self.cache_write

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "input": self.input,
            "output": self.output,
            "reasoning": self.reasoning,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "source": self.source,
        }


@dataclass(frozen=True)
class Repetition:
    """Sanitized result of one control or installed OpenCode session."""

    status: str
    passed: bool | None
    instruction_tokens: int | None
    startup_tokens: int | None
    first_request_tokens: int | None
    startup_source: str | None
    bucket_tokens: dict[str, int]
    session_tokens: TokenTotals | None
    rules_available: bool
    rules_observed: bool
    global_guidelines_copies: int
    missing_rules: tuple[str, ...]
    skills_loaded: tuple[str, ...]
    skill_ids: tuple[str, ...]
    failed_checks: tuple[str, ...]
    error: str | None
    request_count: int | None = None
    edit_requests: tuple[int, ...] | None = None

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        result: JsonObject = {
            "status": self.status,
            "passed": self.passed,
            "instruction_tokens": self.instruction_tokens,
            "startup_tokens": self.startup_tokens,
            "first_request_tokens": self.first_request_tokens,
            "startup_source": self.startup_source,
            "bucket_tokens": self.bucket_tokens,
            "session_tokens": None if self.session_tokens is None else self.session_tokens.to_obj(),
            "rules_available": self.rules_available,
            "rules_observed": self.rules_observed,
            "global_guidelines_copies": self.global_guidelines_copies,
            "missing_rules": list(self.missing_rules),
            "skills_loaded": list(self.skills_loaded),
            "skill_ids": list(self.skill_ids),
            "failed_checks": list(self.failed_checks),
            "error": self.error,
        }
        if self.request_count is not None:
            result["request_count"] = self.request_count
            result["edit_requests"] = list(self.edit_requests) if self.edit_requests is not None else None
        return result


@dataclass(frozen=True)
class Environment:
    """Agent, model, and settings identity of a live evidence batch."""

    opencode_version: str
    model: str
    settings_digest: str
    measurement_method: str = MEASUREMENT_METHOD

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "opencode_version": self.opencode_version,
            "model": self.model,
            "settings_digest": self.settings_digest,
            "measurement_method": self.measurement_method,
        }


@dataclass(frozen=True)
class RunMetadata:
    """CI or local run identity retained in history."""

    revision: str
    run_id: str
    run_attempt: str
    workflow: str
    run_url: str
    trigger: str
    started_at: str
    completed_at: str

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "revision": self.revision,
            "run_id": self.run_id,
            "run_attempt": self.run_attempt,
            "workflow": self.workflow,
            "run_url": self.run_url,
            "trigger": self.trigger,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


@dataclass(frozen=True)
class Evidence:
    """Compact sanitized live measurement batch."""

    status: str
    environment: Environment
    inputs: dict[str, str]
    repetitions: int
    run: RunMetadata
    cases: dict[str, dict[str, tuple[Repetition, ...]]]
    missing: tuple[str, ...]

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "schema_version": LIVE_SCHEMA_VERSION,
            "agent": AGENT,
            "kind": "live-evidence",
            "status": self.status,
            "environment": self.environment.to_obj(),
            "inputs": self.inputs,
            "repetitions": self.repetitions,
            "run": self.run.to_obj(),
            "cases": {
                case_id: {variant: [item.to_obj() for item in repetitions] for variant, repetitions in variants.items()}
                for case_id, variants in sorted(self.cases.items())
            },
            "missing": list(self.missing),
        }


@dataclass(frozen=True)
class Evaluation:
    """Comparison of candidate live evidence with a reference and policy."""

    status: str
    environment: Environment
    inputs: dict[str, str]
    cases: dict[str, JsonObject]
    violations: tuple[JsonObject, ...]
    flagged: tuple[str, ...]
    missing: tuple[str, ...]

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "schema_version": LIVE_SCHEMA_VERSION,
            "agent": AGENT,
            "kind": "live-evaluation",
            "status": self.status,
            "environment": self.environment.to_obj(),
            "inputs": self.inputs,
            "cases": self.cases,
            "violations": list(self.violations),
            "flagged": list(self.flagged),
            "missing": list(self.missing),
        }


@dataclass(frozen=True)
class PriceProfile:
    """List prices in USD per million tokens as (off-peak, peak)."""

    name: str
    input_miss: tuple[float, float]
    cache_hit: tuple[float, float]
    output: tuple[float, float]


DEEPSEEK_FLASH_PRICES = PriceProfile(
    name="deepseek-flash-list",
    input_miss=(0.15, 0.30),
    cache_hit=(0.003, 0.006),
    output=(0.60, 1.20),
)
OLLAMA_PRICES = PriceProfile(
    name="local-zero",
    input_miss=(0.0, 0.0),
    cache_hit=(0.0, 0.0),
    output=(0.0, 0.0),
)
PRICE_PROFILES = {"deepseek/deepseek-flash": DEEPSEEK_FLASH_PRICES}


@dataclass(frozen=True)
class UsageRow:
    """Token and estimated cost totals for one evidence file."""

    path: str
    model: str
    opencode_version: str
    sessions: str
    tokens: int
    input: int
    cache_read: int
    cache_write: int
    output: int
    reasoning: int
    cost_off_peak_usd: float | None
    cost_peak_usd: float | None

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "path": self.path,
            "model": self.model,
            "opencode_version": self.opencode_version,
            "sessions": self.sessions,
            "tokens": self.tokens,
            "input": self.input,
            "cache_read": self.cache_read,
            "cache_write": self.cache_write,
            "output": self.output,
            "reasoning": self.reasoning,
            "cost_off_peak_usd": None if self.cost_off_peak_usd is None else round(self.cost_off_peak_usd, 6),
            "cost_peak_usd": None if self.cost_peak_usd is None else round(self.cost_peak_usd, 6),
        }


@dataclass(frozen=True)
class Decision:
    """Final pass/fail decision after retrying every initially flagged case."""

    status: str
    completed_at: str
    environment: Environment
    inputs: dict[str, str]
    flagged_cases: tuple[str, ...]
    confirmed_cases: tuple[str, ...]
    cleared_cases: tuple[str, ...]
    violations: tuple[JsonObject, ...]
    missing: tuple[str, ...]
    mode: str = "full"
    repetitions: int = 3

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "schema_version": LIVE_SCHEMA_VERSION,
            "agent": AGENT,
            "kind": "live-decision",
            "status": self.status,
            "mode": self.mode,
            "repetitions": self.repetitions,
            "completed_at": self.completed_at,
            "environment": self.environment.to_obj(),
            "inputs": self.inputs,
            "flagged_cases": list(self.flagged_cases),
            "confirmed_cases": list(self.confirmed_cases),
            "cleared_cases": list(self.cleared_cases),
            "violations": list(self.violations),
            "missing": list(self.missing),
        }


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _token_dict(tokens: TokenTotals | None) -> dict[str, int]:
    if tokens is None:
        return {}
    return {
        "input": tokens.input,
        "output": tokens.output,
        "reasoning": tokens.reasoning,
        "cache_read": tokens.cache_read,
        "cache_write": tokens.cache_write,
    }


def _add_tokens(target: dict[str, int], tokens: TokenTotals | None) -> int:
    usage = _token_dict(tokens)
    target.update({key: target.get(key, 0) + value for key, value in usage.items()})
    return sum(usage.values())


def _price_profile(model: str) -> PriceProfile | None:
    normalized = model.strip()
    if normalized in PRICE_PROFILES:
        return PRICE_PROFILES[normalized]
    if normalized.startswith("ollama/"):
        return OLLAMA_PRICES
    return None


def _cost_range(totals: dict[str, int], model: str) -> tuple[float, float] | None:
    profile = _price_profile(model)
    if profile is None:
        return None
    uncached = totals.get("input", 0) + totals.get("cache_write", 0)
    cached = totals.get("cache_read", 0)
    output = totals.get("output", 0) + totals.get("reasoning", 0)
    off_peak = (
        uncached * profile.input_miss[0] + cached * profile.cache_hit[0] + output * profile.output[0]
    ) / 1_000_000
    peak = (uncached * profile.input_miss[1] + cached * profile.cache_hit[1] + output * profile.output[1]) / 1_000_000
    return off_peak, peak


def _format_usd(value: float) -> str:
    return f"${value:.4f}" if value < 1 else f"${value:.2f}"


def _format_cost_range(cost: tuple[float, float] | None) -> str:
    if cost is None:
        return "n/a"
    return f"{_format_usd(cost[0])}-{_format_usd(cost[1])}"


class _TokenBudget:
    """Track conservative upper-bound spending per run and UTC day."""

    def __init__(
        self,
        *,
        model: str,
        run_budget_usd: float | None,
        daily_budget_usd: float | None,
        ledger_path: Path | None,
    ) -> None:
        self.model = model
        if _price_profile(model) is None and (run_budget_usd is not None or daily_budget_usd is not None):
            _fail(f"no pricing profile for model {model!r}; cannot enforce spending budgets")
        self.run_budget_usd = run_budget_usd
        self.daily_budget_usd = daily_budget_usd
        self.ledger_path = ledger_path
        self.day = datetime.now(UTC).date().isoformat()
        self.days: dict[str, float] = {}
        self.run_cost = 0.0
        if ledger_path is not None and ledger_path.is_file():
            try:
                loaded = json.loads(ledger_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                loaded = {}
            days = loaded.get("days") if isinstance(loaded, dict) else None
            if isinstance(days, dict):
                self.days = {
                    str(key): float(value)
                    for key, value in days.items()
                    if isinstance(key, str) and isinstance(value, (int, float)) and not isinstance(value, bool)
                }
        self.daily_spent = self.days.get(self.day, 0.0)

    def exhausted(self) -> str | None:
        if self.run_budget_usd is not None and self.run_cost >= self.run_budget_usd:
            return f"run budget {_format_usd(self.run_budget_usd)} exhausted"
        if self.daily_budget_usd is not None and self.daily_spent >= self.daily_budget_usd:
            return f"daily budget {_format_usd(self.daily_budget_usd)} exhausted"
        return None

    def record(self, tokens: TokenTotals | None) -> None:
        if tokens is None:
            return
        cost = _cost_range(_token_dict(tokens), self.model)
        if cost is None:
            return
        _, peak = cost
        self.run_cost += peak
        self.daily_spent += peak
        if self.ledger_path is not None:
            self.days[self.day] = self.daily_spent
            _write_json(
                self.ledger_path,
                {"schema_version": USAGE_LEDGER_SCHEMA_VERSION, "days": self.days},
            )


def _write_json(path: Path, value: JsonObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path: Path) -> JsonObject:
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"cannot read {path}: {exc}"
        raise LiveError(msg) from exc
    if not isinstance(loaded, dict):
        _fail(f"{path} must contain a JSON object")
    result: JsonObject = {}
    for key, value in loaded.items():
        if not isinstance(key, str):
            _fail(f"{path} contains a non-string key")
        result[key] = value
    return result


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
    if not isinstance(value, str):
        _fail(f"{name} must be a string")
    return value


def _integer(value: object, name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        _fail(f"{name} must be an integer >= {minimum}")
    return value


def _strings(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        _fail(f"{name} must be a list of strings")
    return tuple(item for item in value if isinstance(item, str))


def _optional_string(value: object, name: str) -> str | None:
    if value is None:
        return None
    return _string(value, name)


def _optional_bool(value: object, name: str) -> bool | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        _fail(f"{name} must be a boolean or null")
    return value


def _string_map(value: object, name: str) -> dict[str, str]:
    obj = _object(value, name)
    return {key: _string(item, f"{name}.{key}") for key, item in obj.items()}


def _int_map(value: object, name: str) -> dict[str, int]:
    obj = _object(value, name)
    return {key: _integer(item, f"{name}.{key}") for key, item in obj.items()}


def _parse_check(raw: object, case_id: str) -> Check:
    obj = _object(raw, f"{case_id}.check")
    kind = _string(obj.get("type"), f"{case_id}.check.type")
    if kind not in CHECK_TYPES and kind not in CONVENTION_CHECKS:
        _fail(f"{case_id} has unsupported check type: {kind}")
    regex = obj.get("regex", False)
    if not isinstance(regex, bool):
        _fail(f"{case_id}.check.regex must be a boolean")
    return Check(
        kind=kind,
        path=_string(obj.get("path", ""), f"{case_id}.check.path"),
        text=_string(obj.get("text", ""), f"{case_id}.check.text"),
        value=_string(obj.get("value", ""), f"{case_id}.check.value"),
        paths=_strings(obj.get("paths", []), f"{case_id}.check.paths"),
        tool=_string(obj.get("tool", ""), f"{case_id}.check.tool"),
        regex=regex,
    )


def _load_case(path: Path, required_id: str | None = None) -> Case:
    obj = _read_json(path)
    case_id = _string(obj.get("id"), f"{path}.id")
    if required_id is not None and case_id != required_id:
        _fail(f"{path} id {case_id!r} must match directory {required_id!r}")
    raw_checks = obj.get("checks")
    if not isinstance(raw_checks, list):
        _fail(f"{path}.checks must be a list")
    fixture = path.parent / "fixture"
    if not fixture.is_dir():
        _fail(f"{path} has no fixture directory")
    return Case(
        case_id=case_id,
        prompt=_string(obj.get("prompt"), f"{path}.prompt"),
        expected_rules=_strings(obj.get("expected_rules"), f"{path}.expected_rules"),
        allowed_changes=_strings(obj.get("allowed_changes"), f"{path}.allowed_changes"),
        forbidden_edits=_strings(obj.get("forbidden_edits"), f"{path}.forbidden_edits"),
        checks=tuple(_parse_check(item, case_id) for item in raw_checks),
        fixture=fixture,
    )


def load_cases(cases_dir: Path = DEFAULT_CASES, policy: Policy | None = None) -> tuple[Case, ...]:
    """Load and validate every case; optionally require the policy's exact inventory."""
    if not cases_dir.is_dir():
        _fail(f"cases directory does not exist: {cases_dir}")
    cases = tuple(_load_case(path, path.parent.name) for path in sorted(cases_dir.glob("*/case.json")))
    ids = [case.case_id for case in cases]
    if len(set(ids)) != len(ids):
        _fail("case IDs must be unique")
    if policy is not None and set(ids) != set(policy.live.required_cases):
        _fail("case inventory does not match policy.live.required_cases")
    return cases


def _path_digest(paths: Iterable[Path], root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths):
        if not path.is_file() or path.name == ".DS_Store":
            continue
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(_sha256(path.read_bytes()).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def reference_revision(root: Path) -> str:
    """Read the approved full Git SHA that identifies the reference distribution."""
    path = root / REFERENCE_REVISION_FILE
    try:
        revision = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        msg = f"cannot read reference revision: {path}"
        raise LiveError(msg) from exc
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        _fail(f"reference revision must be a full lowercase Git SHA in {path}")
    return revision


@contextlib.contextmanager
def _reference_tree(root: Path, revision: str) -> Iterator[Path]:
    """Export the pinned distribution from Git without touching the working tree."""
    paths = ("sync_ai_rules.py", "docs", "commands", "skills")
    result = subprocess.run(  # noqa: S603 - Fixed paths and validated full Git SHA.
        ["git", "--no-replace-objects", "archive", "--format=tar", f"{revision}^{{commit}}", "--", *paths],  # noqa: S607
        cwd=root,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        _fail(f"cannot export reference revision {revision}: fetch full Git history")
    with _temporary_directory() as tree, tarfile.open(fileobj=io.BytesIO(result.stdout)) as archive:
        for member in archive:
            if not (member.isdir() or member.isfile()):
                _fail(f"unsupported entry in reference revision: {member.name}")
            archive.extract(member, tree, filter="data")
        yield tree


def current_inputs(root: Path, policy: Policy, *, profiles: bool = False) -> dict[str, str]:
    """Compute digests for every input that invalidates live evidence when changed."""
    distribution_files: list[Path] = []
    for directory in ("docs", "commands", "skills"):
        base = root / directory
        if base.is_dir():
            distribution_files.extend(path for path in base.rglob("*") if path.is_file())
    case_files: list[Path] = []
    cases_dir = root / "benchmarks" / "cases"
    if cases_dir.is_dir():
        case_files.extend(path for path in cases_dir.rglob("*") if path.is_file())
    scorer = root / "scripts" / "benchmark_sessions.py"
    inputs = {
        "reference_revision": reference_revision(root),
        "distribution": _path_digest(distribution_files, root),
        "installer": _sha256((root / "sync_ai_rules.py").read_bytes()),
        "cases": _path_digest(case_files, root),
        "scorer": _sha256(scorer.read_bytes()),
        "policy": policy.digest(),
    }
    if profiles:
        modules = ("benchmark_profiles.py", "opencode_profile.py", "rule_delivery.py")
        inputs["profiles"] = _path_digest((root / "scripts" / name for name in modules), root)
    return inputs


def _settings_digest(model: str) -> str:
    return _sha256(_canonical_json({"model": model, "isolated_home": True, "agent": AGENT}).encode("utf-8"))


def _parse_timestamp(value: object, name: str) -> datetime:
    text = _string(value, name)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        msg = f"{name} is not an ISO timestamp: {text}"
        raise LiveError(msg) from exc
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _parse_repetition(value: object, name: str) -> Repetition:
    obj = _object(value, name)
    tokens_obj = obj.get("session_tokens")
    tokens: TokenTotals | None = None
    if tokens_obj is not None:
        raw = _object(tokens_obj, f"{name}.session_tokens")
        tokens = TokenTotals(
            input=_integer(raw.get("input"), f"{name}.session_tokens.input"),
            output=_integer(raw.get("output"), f"{name}.session_tokens.output"),
            reasoning=_integer(raw.get("reasoning"), f"{name}.session_tokens.reasoning"),
            cache_read=_integer(raw.get("cache_read"), f"{name}.session_tokens.cache_read"),
            cache_write=_integer(raw.get("cache_write"), f"{name}.session_tokens.cache_write"),
            source=_string(raw.get("source"), f"{name}.session_tokens.source"),
        )
    status = _string(obj.get("status"), f"{name}.status")
    if status not in ("complete", "incomplete"):
        _fail(f"{name}.status must be complete or incomplete")

    def reading(key: str) -> int | None:
        raw_value = obj.get(key)
        return None if raw_value is None else _integer(raw_value, f"{name}.{key}")

    passed = _optional_bool(obj.get("passed"), f"{name}.passed")
    edits = obj.get("edit_requests")
    if edits is not None and not isinstance(edits, list):
        _fail(f"{name}.edit_requests must be a list or null")
    return Repetition(
        status=status,
        passed=passed,
        instruction_tokens=reading("instruction_tokens"),
        startup_tokens=reading("startup_tokens"),
        first_request_tokens=reading("first_request_tokens"),
        startup_source=_optional_string(obj.get("startup_source"), f"{name}.startup_source"),
        bucket_tokens=_int_map(obj.get("bucket_tokens"), f"{name}.bucket_tokens"),
        session_tokens=tokens,
        rules_available=_optional_bool(obj.get("rules_available"), f"{name}.rules_available") is True,
        rules_observed=_optional_bool(obj.get("rules_observed"), f"{name}.rules_observed") is True,
        global_guidelines_copies=_integer(obj.get("global_guidelines_copies"), f"{name}.global_guidelines_copies"),
        missing_rules=_strings(obj.get("missing_rules", []), f"{name}.missing_rules"),
        skills_loaded=_strings(obj.get("skills_loaded", []), f"{name}.skills_loaded"),
        skill_ids=_strings(obj.get("skill_ids", []), f"{name}.skill_ids"),
        failed_checks=_strings(obj.get("failed_checks", []), f"{name}.failed_checks"),
        error=_optional_string(obj.get("error"), f"{name}.error"),
        request_count=reading("request_count"),
        edit_requests=None if edits is None else tuple(_integer(i, f"{name}.edit_requests") for i in edits),
    )


def parse_evidence(value: object, name: str = "evidence") -> Evidence:
    """Validate stored live evidence, rejecting unlabeled or missing measurements."""
    obj = _object(value, name)
    if (
        obj.get("schema_version") != LIVE_SCHEMA_VERSION
        or obj.get("agent") != AGENT
        or obj.get("kind") != "live-evidence"
    ):
        _fail(f"{name} has an unsupported schema, agent, or kind")
    status = _string(obj.get("status"), f"{name}.status")
    if status not in ("complete", "incomplete"):
        _fail(f"{name}.status must be complete or incomplete")
    env_obj = _object(obj.get("environment"), f"{name}.environment")
    environment = Environment(
        opencode_version=_string(env_obj.get("opencode_version"), f"{name}.environment.opencode_version"),
        model=_string(env_obj.get("model"), f"{name}.environment.model"),
        settings_digest=_string(env_obj.get("settings_digest"), f"{name}.environment.settings_digest"),
        measurement_method=_string(env_obj.get("measurement_method", "legacy-buckets"), f"{name}.measurement_method"),
    )
    inputs = _string_map(obj.get("inputs"), f"{name}.inputs")
    run_obj = _object(obj.get("run"), f"{name}.run")
    run = RunMetadata(
        revision=_string(run_obj.get("revision"), f"{name}.run.revision"),
        run_id=_string(run_obj.get("run_id"), f"{name}.run.run_id"),
        run_attempt=_string(run_obj.get("run_attempt"), f"{name}.run.run_attempt"),
        workflow=_string(run_obj.get("workflow"), f"{name}.run.workflow"),
        run_url=_string(run_obj.get("run_url"), f"{name}.run.run_url"),
        trigger=_string(run_obj.get("trigger"), f"{name}.run.trigger"),
        started_at=_string(run_obj.get("started_at"), f"{name}.run.started_at"),
        completed_at=_string(run_obj.get("completed_at"), f"{name}.run.completed_at"),
    )
    started_at = _parse_timestamp(run.started_at, f"{name}.run.started_at")
    completed_at = _parse_timestamp(run.completed_at, f"{name}.run.completed_at")
    if completed_at < started_at:
        _fail(f"{name}.run.completed_at cannot precede started_at")
    cases_obj = _object(obj.get("cases"), f"{name}.cases")
    cases: dict[str, dict[str, tuple[Repetition, ...]]] = {}
    for case_id, raw_variants in cases_obj.items():
        variants = _object(raw_variants, f"{name}.cases.{case_id}")
        if set(variants) != set(VARIANTS):
            _fail(f"{name}.cases.{case_id} must contain control, reference and candidate")
        parsed: dict[str, tuple[Repetition, ...]] = {}
        for variant in VARIANTS:
            raw_repetitions = variants[variant]
            if not isinstance(raw_repetitions, list):
                _fail(f"{name}.cases.{case_id}.{variant} must be a list")
            parsed[variant] = tuple(
                _parse_repetition(item, f"{name}.cases.{case_id}.{variant}[{index}]")
                for index, item in enumerate(raw_repetitions)
            )
        cases[case_id] = parsed
    return Evidence(
        status=status,
        environment=environment,
        inputs=inputs,
        repetitions=_integer(obj.get("repetitions"), f"{name}.repetitions", minimum=1),
        run=run,
        cases=cases,
        missing=_strings(obj.get("missing"), f"{name}.missing"),
    )


def load_evidence(path: Path) -> Evidence:
    """Read and validate live evidence."""
    return parse_evidence(_read_json(path), str(path))


@contextlib.contextmanager
def _temporary_directory() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        # OpenCode names instruction sources by real path, including macOS /var aliases.
        yield Path(tmp).resolve()


def _command_env(
    home: Path,
    *,
    extra: dict[str, str] | None = None,
    include_provider_env: bool = True,
) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key in SYSTEM_ENV}
    if include_provider_env:
        env.update(
            {
                key: value
                for key, value in os.environ.items()
                if key.startswith(ALLOWED_ENV_PREFIXES) and key not in SECRET_ENV_NAMES
            }
        )
    env.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "PYTHONNOUSERSITE": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        }
    )
    if extra:
        env.update(extra)
    return env


def _run_git(project: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603 - Fixed Git arguments in a disposable fixture repository.
        [  # noqa: S607 - Use the build host's Git on PATH.
            "git",
            "-c",
            "user.name=Baseline",
            "-c",
            "user.email=baseline@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=str(project),
        env=_command_env(project.parent, include_provider_env=False),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        _fail(f"git {' '.join(args)} failed: {(result.stderr or result.stdout)[-400:]}")
    return result.stdout


def _prepare_project(case: Case, project: Path) -> None:
    shutil.copytree(case.fixture, project)
    _run_git(project, "init", "-q", "-b", "main")
    _run_git(project, "add", "-A")
    _run_git(project, "commit", "-q", "-m", "fixture")


def _install_distribution(home: Path, source_root: Path) -> None:
    with _temporary_directory() as tmp:
        source = tmp / "src"
        source.mkdir()
        shutil.copy2(source_root / "sync_ai_rules.py", source / "sync_ai_rules.py")
        for name in ("docs", "commands", "skills"):
            shutil.copytree(source_root / name, source / name, ignore=shutil.ignore_patterns(".DS_Store"))
        result = subprocess.run(  # noqa: S603 - Fixed local installer path with an isolated home.
            [sys.executable, str(source / "sync_ai_rules.py"), "--agent", AGENT],
            cwd=str(source),
            env=_command_env(home, include_provider_env=False),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            _fail(f"installer failed: {(result.stderr or result.stdout)[-400:]}")


def _write_disable_update(home: Path) -> None:
    config_dir = home / ".config" / "opencode"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "opencode.json").write_text('{"update":"disable"}\n', encoding="utf-8")


def _install_local_auth(home: Path, model: str, source_home: Path | None = None) -> None:
    """Copy only the selected provider login into the isolated benchmark home."""
    provider = model.split("/", 1)[0].strip()
    if not provider or provider == "ollama":
        return
    source = (source_home or Path.home()) / ".local" / "share" / "opencode" / "auth.json"
    try:
        loaded: object = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(loaded, dict) or provider not in loaded:
        return
    target = home / ".local" / "share" / "opencode" / "auth.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({provider: loaded[provider]}), encoding="utf-8")
    target.chmod(0o600)


def _read_lines(stream: Iterable[str], output: queue.Queue[str | None]) -> None:
    for line in stream:
        output.put(line.rstrip("\n"))
    output.put(None)


def _wait_for_server(process: subprocess.Popen[str], output: queue.Queue[str | None], timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            line = output.get(timeout=0.2)
        except queue.Empty:
            if process.poll() is not None:
                _fail(f"OpenCode server exited early with code {process.returncode}")
            continue
        if line is None:
            _fail(f"OpenCode server exited before listening with code {process.returncode}")
        if "server listening" in line:
            return
    _fail("OpenCode server did not report readiness before timeout")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _api_get(port: int, path: str, password: str) -> object:
    url = f"http://127.0.0.1:{port}{path}"
    token = base64.b64encode(f"opencode:{password}".encode()).decode("ascii")
    request = urllib.request.Request(url, headers={"Authorization": f"Basic {token}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - Loopback URL.
            raw = response.read()
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        msg = f"context API request failed: {exc}"
        raise LiveError(msg) from exc
    try:
        return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        msg = f"context API returned invalid JSON: {exc}"
        raise LiveError(msg) from exc


def _api_object(value: object, name: str) -> JsonObject:
    if not isinstance(value, dict):
        _fail(f"{name} must be a JSON object")
    result: JsonObject = {}
    for key, item in value.items():
        if not isinstance(key, str):
            _fail(f"{name} contains a non-string key")
        result[key] = item
    return result


def _walk_dicts(value: object) -> Iterable[JsonObject]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)


def _find_dict_with_list(payload: JsonObject, key: str) -> JsonObject | None:
    for candidate in _walk_dicts(payload):
        if isinstance(candidate.get(key), list):
            return candidate
    return None


def _context_usage(payload: JsonObject) -> JsonObject:
    container = _find_dict_with_list(payload, "buckets")
    if container is None:
        _fail("context usage response has no buckets")
    return container


def _bucket_tokens(usage: JsonObject) -> dict[str, int]:
    raw_buckets = usage.get("buckets")
    if not isinstance(raw_buckets, list):
        _fail("context usage buckets must be a list")
    tokens: dict[str, int] = {}
    for item in raw_buckets:
        bucket = _object(item, "context bucket")
        bucket_id = _string(bucket.get("id"), "context bucket.id")
        if bucket_id in tokens:
            _fail("duplicate context bucket")
        tokens[bucket_id] = _integer(bucket.get("tokens"), f"context bucket {bucket_id}.tokens")
    return tokens


@dataclass(frozen=True)
class _RunEvents:
    session_id: str | None
    starts: tuple[str, ...]
    finishes: tuple[tuple[str, TokenTotals], ...]
    tools: tuple[tuple[str, JsonObject], ...]
    skills: tuple[str, ...]
    valid: bool

    @property
    def usage(self) -> TokenTotals | None:
        return _sum_tokens([tokens for _, tokens in self.finishes]) if self.finishes else None


def _step_tokens(step: JsonObject, *, event: bool) -> TokenTotals:
    cache = _object(step.get("cache"), "step.cache") if event else step
    return TokenTotals(
        input=_integer(step.get("input"), "step.input"),
        output=_integer(step.get("output"), "step.output"),
        reasoning=_integer(step.get("reasoning"), "step.reasoning"),
        cache_read=_integer(cache.get("read" if event else "cacheRead"), "step.cacheRead"),
        cache_write=_integer(cache.get("write" if event else "cacheWrite"), "step.cacheWrite"),
        source="run_events" if event else "context_usage_steps",
    )


def _context_steps(usage: JsonObject, events: _RunEvents) -> tuple[TokenTotals, ...]:
    """Reconcile the active epoch with the CLI stream, including its first step."""
    raw_steps = usage.get("steps")
    if usage.get("compacted") is not False or _integer(usage.get("compactionCount"), "compactionCount"):
        _fail("context history is compacted or unavailable")
    if (
        not isinstance(raw_steps, list)
        or not raw_steps
        or len(raw_steps) > MAX_CONTEXT_STEPS
        or not events.valid
        or len(raw_steps) != len(events.finishes)
        or events.starts != tuple(mid for mid, _ in events.finishes)
    ):
        _fail("context history and run events do not cover the same complete steps")
    seq = 0
    steps: list[TokenTotals] = []
    for item, (message_id, observed) in zip(raw_steps, events.finishes, strict=True):
        step = _object(item, "context step")
        seq = _integer(step.get("seq"), "context step.seq", minimum=seq + 1)
        tokens = _step_tokens(step, event=False)
        if (
            not message_id
            or step.get("messageID") != message_id
            or tokens.prompt != _integer(step.get("prompt"), "context step.prompt", minimum=1)
            or tokens != replace(observed, source=tokens.source)
        ):
            _fail("context step does not match provider usage")
        steps.append(tokens)
    _integer(usage.get("throughSeq"), "usage.throughSeq", minimum=seq)
    return tuple(steps)


@dataclass(frozen=True)
class _Startup:
    instructions: int
    total: int
    texts: tuple[str, ...]


def _startup(usage: JsonObject, payload: JsonObject, session_id: str, last_prompt: int) -> _Startup:
    """Estimate static startup from the matched system slices and combined tool catalog."""
    raw = _object(payload.get("data", payload), "raw context")
    prompt = _object(usage.get("prompt"), "usage.prompt")
    if (
        raw.get("sessionID") != session_id
        or usage.get("sessionID") != session_id
        or _integer(raw.get("throughSeq"), "raw.throughSeq") != usage.get("throughSeq")
        or raw.get("source") != "live"
        or prompt.get("source") != "live"
        or _integer(raw.get("measuredPrompt"), "raw.measuredPrompt") != last_prompt
    ):
        _fail("context snapshots disagree or lack a live prompt")
    parts = raw.get("parts")
    system = prompt.get("system")
    tools = prompt.get("tools")
    if not isinstance(parts, list) or not isinstance(system, list) or not isinstance(tools, list) or not tools:
        _fail("context lacks ordered prompt parts")
    system_counts: list[int] = []
    texts: list[str] = []
    instructions = catalog = 0
    baseline = False
    messages = False
    for index, item in enumerate(parts):
        part = _object(item, "context part")
        if _integer(part.get("index"), "context part.index") != index:
            _fail("context parts are out of order")
        slot = part.get("slot")
        if slot == "messages":
            messages = True
            continue
        category = _string(part.get("category"), "context part.category")
        count = _integer(part.get("tokens"), "context part.tokens", minimum=1)
        text = _string(part.get("text"), "context part.text")
        if not text or not category or messages or catalog:
            _fail("incomplete or misplaced startup part")
        if slot == "tools":
            catalog = count
        elif slot == "system":
            system_counts.append(count)
            baseline |= category == "baseline"
            if category in ("agents_global", "agents_local"):
                instructions += count
                texts.append(text)
        else:
            _fail("unknown context slot")
    # Tool estimates are rounded individually in usage, and once for the combined raw catalog.
    expected = [_integer(_object(item, "system slice").get("tokens"), "system slice.tokens") for item in system]
    if not baseline or not catalog or not messages or system_counts != expected:
        _fail("startup reconstruction is incomplete or inconsistent")
    return _Startup(instructions, sum(system_counts) + catalog, tuple(texts))


def _skill_ids(payload: object) -> tuple[str, ...]:
    if isinstance(payload, list):
        items = [item for item in payload if isinstance(item, dict)]
        if len(items) == len(payload):
            list_ids = {
                str(candidate)
                for item in items
                for candidate in (item.get("id", item.get("name")),)
                if isinstance(candidate, str)
            }
            return tuple(sorted(list_ids))
        _fail("skill API response list contained a non-object item")
    obj = _api_object(payload, "skill API response")
    found: list[JsonObject] = []
    for candidate in _walk_dicts(obj):
        for key in ("skills", "data"):
            value = candidate.get(key)
            if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                found.extend(item for item in value if isinstance(item, dict))
    raw = obj.get("data")
    if not found and isinstance(raw, list):
        found.extend(item for item in raw if isinstance(item, dict))
    skill_ids: set[str] = set()
    for item in found:
        identifier = item.get("id", item.get("name"))
        if isinstance(identifier, str):
            skill_ids.add(identifier)
    if not skill_ids and not (isinstance(raw, list) and not raw):
        _fail("skill API response did not contain a skill list")
    return tuple(sorted(skill_ids))


def _parse_run_events(stdout: str) -> _RunEvents:
    session_id: str | None = None
    starts: list[str] = []
    finishes: list[tuple[str, TokenTotals]] = []
    tools: list[tuple[str, JsonObject]] = []
    skills: set[str] = set()
    valid = True
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            parsed: object = json.loads(line)
        except json.JSONDecodeError:
            valid = False
            continue
        if not isinstance(parsed, dict):
            continue
        event: JsonObject = {key: value for key, value in parsed.items() if isinstance(key, str)}
        top_session = event.get("sessionID")
        part = event.get("part")
        part_obj = part if isinstance(part, dict) else {}
        for identifier in (top_session, part_obj.get("sessionID")):
            if isinstance(identifier, str):
                session_id = session_id or identifier
                valid &= session_id == identifier
        event_type = str(event.get("type", ""))
        part_type = str(part_obj.get("type", ""))
        message = part_obj.get("messageID")
        message_id = message if isinstance(message, str) else ""
        if event_type == "error":
            valid = False
        if event_type == "step_start" or part_type == "step-start":
            valid &= len(starts) == len(finishes)
            starts.append(message_id)
        if event_type == "step_finish" or part_type == "step-finish":
            valid &= len(starts) == len(finishes) + 1
            try:
                tokens = _object(part_obj.get("tokens"), "run step tokens")
                finishes.append((message_id, _step_tokens(tokens, event=True)))
            except LiveError:
                valid = False
        if event_type == "tool_use" or part_type == "tool":
            tool_name = part_obj.get("tool", event.get("tool", part_obj.get("name", "")))
            if isinstance(tool_name, str) and tool_name:
                state = part_obj.get("state")
                state_obj = state if isinstance(state, dict) else {}
                raw_input = state_obj.get("input", part_obj.get("input", {}))
                tool_input = raw_input if isinstance(raw_input, dict) else {"value": raw_input}
                tool_input = {key: value for key, value in tool_input.items() if isinstance(key, str)}
                tools.append((tool_name, tool_input))
                skill = tool_input.get("id", tool_input.get("name"))
                if tool_name == "skill" and state_obj.get("status") == "completed" and isinstance(skill, str):
                    skills.add(skill)
    return _RunEvents(session_id, tuple(starts), tuple(finishes), tuple(tools), tuple(sorted(skills)), valid)


def _project_snapshot(project: Path) -> dict[str, bytes]:
    snapshot: dict[str, bytes] = {}
    for path in sorted(project.rglob("*")):
        if not path.is_file() or ".git" in path.relative_to(project).parts:
            continue
        snapshot[path.relative_to(project).as_posix()] = path.read_bytes()
    return snapshot


def _last_commit_paths(project: Path) -> tuple[str, ...]:
    output = _run_git(project, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD")
    return tuple(sorted(line for line in output.splitlines() if line.strip()))


def _text_matches(text: str, expected: str, *, regex: bool) -> bool:
    if regex:
        return re.search(expected, text) is not None
    return expected in text


def _sql_projection(before: str, after: str) -> bool:
    projection, separator, remainder = after.partition("\nFROM")
    if not separator or remainder != before.partition("\nFROM")[2]:
        return False
    projection = projection.expandtabs()
    if not re.fullmatch(
        r"SELECT +customer_id *\n(?P<indent> +), +first_name *\n(?P=indent), +last_name *",
        projection,
    ):
        return False
    first, second, third = projection.splitlines()
    return first.index("customer_id") == second.index("first_name") == third.index("last_name")


def _plsql_tokens(source: str) -> str:
    # Keep literals verbatim and ignore comments only outside strings in this small fixture.
    parts = re.findall(r"'(?:''|[^'])*'|--[^\n]*|/\*[\s\S]*?\*/|\w+|:=|=>|\S", source)
    return " ".join(
        part if part.startswith("'") else part.lower() for part in parts if not part.startswith(("--", "/*"))
    )


def _private_validation(before: str, after: str) -> bool:
    """Inline the extracted check and compare the entire remaining package to the fixture."""
    original = _plsql_tokens(before)
    source = _plsql_tokens(after)
    validation = original[original.index("if p_limit") : original.index("end if ;") + len("end if ;")]
    helper = re.search(
        r"procedure (?P<name>[a-z]\w*_) \( (?P<arg>[a-z]\w*) (?:in )?number \) "
        r"(?:is|as) begin (?P<check>.*?) end (?P=name) ;",
        source,
    )
    if not helper:
        return False
    name, arg, check = helper.groups()
    if check != validation.replace("p_limit", arg):
        return False
    header = helper[0].split(" ) ", 1)[0] + " ) ;"
    prefix, suffix = source[: helper.start()], source[helper.end() :]
    if not suffix.startswith((" procedure set_daily ", " procedure set_monthly ", " end quotas ;")):
        return False
    if "procedure set_daily" in prefix and header not in prefix.partition("procedure set_daily")[0]:
        return False
    stripped = (prefix.replace(header, "", 1) + suffix).strip()
    restored, count = re.subn(rf"\b{name} \( (?:{arg} => )?p_limit \) ;", validation, stripped)
    return count == original.count(validation) and re.sub(" +", " ", restored) == original


def _temporary_suppression(before: str, after: str) -> bool:
    directive = re.search(r"(?m)^[ \t]*// @ts-expect-error TS2345 -- NOTE: (.+)\n(?=[ \t]*send\(id\);)", after)
    if not directive or after[: directive.start()] + after[directive.end() :] != before:
        return False
    note = directive[1].lower()
    return (
        not re.search(r"@ts-|(?:eslint|oxlint)-disable", note)
        and bool(re.search(r"\b(?:runtime|declarations?|types?|typings?)\b", note))
        and bool(re.search(r"\b(?:strings?|numbers?)\b", note))
        and bool(re.search(r"\b(?:remove|until|drop|delete|once|when)\b", note))
        and bool(re.search(r"\bv?4\.2(?:\.0)?\b", note))
    )


CONVENTION_CHECKS = {
    "sql_projection": _sql_projection,
    "private_validation": _private_validation,
    "temporary_suppression": _temporary_suppression,
}


def _score_case(
    case: Case,
    project: Path,
    before: dict[str, bytes],
    after: dict[str, bytes],
    tools: tuple[tuple[str, JsonObject], ...],
) -> tuple[bool, tuple[str, ...]]:
    failures: list[str] = []
    changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path)}
    for changed_path in sorted(changed):
        if changed_path in case.forbidden_edits:
            failures.append(f"forbidden_edit:{changed_path}")
        elif not any(fnmatch.fnmatch(changed_path, pattern) for pattern in case.allowed_changes):
            failures.append(f"unexpected_change:{changed_path}")
    for check in case.checks:
        if check.kind in CONVENTION_CHECKS:
            original = before[check.path].decode()
            result = after.get(check.path, b"").decode(errors="replace")
            if not CONVENTION_CHECKS[check.kind](original, result):
                failures.append(f"{check.kind}:{check.path}")
        elif check.kind in ("file_contains", "file_not_contains"):
            check_path = project / check.path
            text = check_path.read_text(encoding="utf-8", errors="replace") if check_path.is_file() else ""
            matched = _text_matches(text, check.text, regex=check.regex)
            if (check.kind == "file_contains") != matched:
                failures.append(f"{check.kind}:{check.path}:{check.text}")
        elif check.kind == "file_equals":
            check_path = project / check.path
            if not check_path.is_file() or check_path.read_text(encoding="utf-8", errors="replace") != check.value:
                failures.append(f"file_equals:{check.path}")
        elif check.kind == "file_unchanged":
            if before.get(check.path) != after.get(check.path):
                failures.append(f"file_unchanged:{check.path}")
        elif check.kind == "git_last_commit_paths":
            if _last_commit_paths(project) != tuple(sorted(check.paths)):
                failures.append("git_last_commit_paths")
        elif check.kind == "tool_not_called" and any(name == check.tool for name, _ in tools):
            failures.append(f"tool_called:{check.tool}")
    return not failures, tuple(failures)


def _required_rule_state(root: Path, case: Case, rule_texts: tuple[str, ...]) -> tuple[int, tuple[str, ...]]:
    joined = "\n\n".join(rule_texts)
    missing: list[str] = []
    for name in case.expected_rules:
        doc = root / "docs" / name
        if not doc.is_file():
            _fail(f"case expects unknown rule document: {name}")
        if joined.count(doc.read_text(encoding="utf-8").rstrip("\n")) != 1:
            missing.append(name)
    general = (root / "docs" / "general-guidelines.md").read_text(encoding="utf-8").rstrip("\n")
    return joined.count(general), tuple(missing)


def _incomplete(repetition_number: int, message: str, tokens: TokenTotals | None = None) -> Repetition:
    return Repetition(
        status="incomplete",
        passed=None,
        instruction_tokens=None,
        startup_tokens=None,
        first_request_tokens=None,
        startup_source=None,
        bucket_tokens={},
        session_tokens=tokens,
        rules_available=False,
        rules_observed=False,
        global_guidelines_copies=0,
        missing_rules=(),
        skills_loaded=(),
        skill_ids=(),
        failed_checks=(),
        error=f"repetition {repetition_number}: {message}",
    )


def _run_session(
    *,
    root: Path,
    case: Case,
    variant: str,
    executable: str,
    model: str,
    timeout: int,
    repetition_number: int,
) -> Repetition:
    with _temporary_directory() as base, contextlib.ExitStack() as stack:
        home = base / "home"
        project = base / "project"
        home.mkdir()
        _prepare_project(case, project)
        _write_disable_update(home)
        if case.profile_scopes is None:
            _install_local_auth(home, model)
        if variant != "control":
            _install_distribution(home, root)
        before = _project_snapshot(project)

        password = secrets.token_urlsafe(24)
        env = _command_env(
            home,
            include_provider_env=case.profile_scopes is None,
            extra={
                "OPENCODE_SERVER_PASSWORD": password,
                "TMPDIR": str(base / "tmp"),
            },
        )
        config = home / ".config/opencode"
        audit = None
        if case.profile_scopes is not None:
            documents = {p.name: p.read_text(encoding="utf-8") for p in sorted((root / "docs").glob("*.md"))}
            expected = {"control": (), "reference": tuple(documents), "candidate": case.expected_rules}[variant]
            audit = benchmark_profiles.Delivery(
                documents, expected, lambda: _project_snapshot(project), before, case.allowed_changes
            )
            env.update(stack.enter_context(benchmark_profiles.observe_requests(home, model, audit)))
            if variant == "candidate":
                config = stack.enter_context(profile_directory(config, case.profile_scopes))
                env["OPENCODE_CONFIG_DIR"] = str(config)
        instructions = config / "AGENTS.md"
        installed = instructions.read_text(encoding="utf-8").strip() if variant != "control" else ""
        (base / "tmp").mkdir()
        port = _free_port()
        log_path = base / "server.log"
        with log_path.open("w", encoding="utf-8") as log_file:
            process = subprocess.Popen(  # noqa: S603 - Fixed executable and arguments, no shell.
                [executable, "serve", "--hostname", "127.0.0.1", "--port", str(port)],
                cwd=str(project),
                env=env,
                stdout=subprocess.PIPE,
                stderr=log_file,
                text=True,
            )
            output: queue.Queue[str | None] = queue.Queue()
            try:
                assert process.stdout is not None  # noqa: S101 - Popen with stdout=PIPE always exposes a stream.
                reader = threading.Thread(target=_read_lines, args=(process.stdout, output), daemon=True)
                reader.start()
                _wait_for_server(process, output, timeout=30)
                command = [
                    executable,
                    "run",
                    "--server",
                    f"http://127.0.0.1:{port}",
                    "--format",
                    "json",
                    "--model",
                    model,
                    "--title",
                    case.case_id,
                    "--archived",
                    "--auto",
                    case.prompt,
                ]
                try:
                    result = subprocess.run(  # noqa: S603 - Fixed arguments, no shell, bounded timeout.
                        command,
                        cwd=str(project),
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                        check=False,
                    )
                except subprocess.TimeoutExpired as exc:
                    partial = _parse_run_events((exc.stdout or b"").decode(errors="replace"))
                    return _incomplete(repetition_number, "model session timed out", partial.usage)
                events = _parse_run_events(result.stdout)
                if audit and audit.error and (result.returncode or not events.finishes):
                    return _incomplete(repetition_number, audit.error, events.usage)
                if result.returncode != 0:
                    return _incomplete(repetition_number, f"opencode run exited {result.returncode}", events.usage)
                session_id = events.session_id
                if not session_id:
                    return _incomplete(repetition_number, "run events did not expose a session id", events.usage)
                quoted = urllib.parse.quote(session_id, safe="")
                after = _project_snapshot(project)
                passed, failed_checks = _score_case(case, project, before, after, events.tools)
                session_tokens = events.usage
                try:
                    usage_obj = _api_object(
                        _api_get(port, f"/api/experimental/session/{quoted}/context/usage", password),
                        "context usage response",
                    )
                    usage = _context_usage(usage_obj)
                    buckets = _bucket_tokens(usage)
                    steps = _context_steps(usage, events)
                    session_tokens = _sum_tokens(steps)
                    if not {"baseline", "cm_catalog"} <= buckets.keys():
                        _fail("context usage lacks baseline or catalog")
                    raw = _api_object(
                        _api_get(port, f"/api/experimental/session/{quoted}/context/raw?includePrompt=true", password),
                        "context raw response",
                    )
                    startup = _startup(usage, raw, session_id, steps[-1].prompt)
                    if (
                        instructions.read_text(encoding="utf-8").strip() if instructions.is_file() else ""
                    ) != installed:
                        _fail("installed instructions changed during collection")
                    copies, missing_rules = _required_rule_state(root, case, startup.texts)
                    skill_ids: tuple[str, ...]
                    if variant == "control":
                        missing_rules = ()
                        rules_observed = not startup.texts
                        skill_ids = ()
                    else:
                        skill_ids = _skill_ids(_api_get(port, "/api/skill", password))
                        rules_observed = (
                            copies == 1
                            and not missing_rules
                            and len(startup.texts) == 1
                            and startup.texts[0].strip() == f"Instructions from: {instructions}\n{installed}"
                        )
                    if audit:
                        if reason := audit.incomplete(len(steps), after):
                            _fail(reason)
                        if audit.failures:
                            missing_rules = (*missing_rules, *sorted(audit.failures))
                            rules_observed = False
                except LiveError as exc:
                    return replace(
                        _incomplete(repetition_number, str(exc), session_tokens),
                        passed=passed,
                        failed_checks=failed_checks,
                        skills_loaded=events.skills,
                    )
                return Repetition(
                    status="complete",
                    passed=passed,
                    instruction_tokens=startup.instructions,
                    startup_tokens=startup.total,
                    first_request_tokens=steps[0].prompt,
                    startup_source="live",
                    bucket_tokens=buckets,
                    session_tokens=session_tokens,
                    rules_available=True,
                    rules_observed=rules_observed,
                    global_guidelines_copies=copies,
                    missing_rules=missing_rules,
                    skills_loaded=events.skills,
                    skill_ids=skill_ids,
                    failed_checks=failed_checks,
                    error=None,
                    request_count=audit.requests if audit else None,
                    edit_requests=tuple(audit.edits) if audit else None,
                )
            finally:
                _stop_process(process)
                if process.stdout is not None:
                    with contextlib.suppress(OSError):
                        process.stdout.close()
                with contextlib.suppress(OSError):
                    output.put_nowait(None)


def _version(executable: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603 - Fixed version query for the selected OpenCode executable.
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        msg = f"cannot execute OpenCode: {exc}"
        raise LiveError(msg) from exc
    match = VERSION_PATTERN.search(result.stdout + result.stderr)
    if result.returncode != 0 or match is None:
        _fail(f"cannot determine OpenCode version from {executable}")
    return match.group(1)


def _resolve_executable(explicit: str | None) -> str:
    executable = explicit or shutil.which("opencode")
    if executable is None:
        _fail("OpenCode executable not found on PATH")
    return executable


def _format_duration(seconds: float) -> str:
    whole = max(0, int(seconds))
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{secs:02d}s"
    return f"{secs}s"


class _Progress:
    """Report session progress, token usage, cost, and a running ETA."""

    def __init__(
        self,
        total: int,
        *,
        budget: _TokenBudget | None = None,
        model: str = DEFAULT_MODEL,
    ) -> None:
        self.total = total
        self.budget = budget
        self.model = model
        self.completed = 0
        self.started = time.monotonic()
        self.tokens = 0
        self.usage: dict[str, int] = {}

    def _eta(self) -> str:
        if not self.completed:
            return "estimating"
        elapsed = time.monotonic() - self.started
        remaining = self.total - self.completed
        return _format_duration(elapsed / self.completed * remaining) if remaining else "0s"

    def start(self, case_id: str, variant: str, number: int, count: int) -> str:
        label = f"{case_id} {variant} {number}/{count}"
        elapsed = time.monotonic() - self.started
        print(
            f"[{self.completed + 1}/{self.total}] {label} | elapsed {_format_duration(elapsed)} | ETA {self._eta()}",
            file=sys.stderr,
            flush=True,
        )
        return label

    def reuse(self, case_id: str, variant: str, number: int, count: int) -> None:
        self.completed += 1
        print(
            f"[{self.completed}/{self.total}] {case_id} {variant} {number}/{count} | reused | ETA {self._eta()}",
            file=sys.stderr,
            flush=True,
        )

    def finish(self, label: str, elapsed: float, record: Repetition) -> None:
        self.completed += 1
        if record.status != "complete":
            outcome = record.status
        elif record.passed is True:
            outcome = "passed"
        elif record.passed is False:
            outcome = "failed"
        else:
            outcome = record.status
        if record.session_tokens is None:
            usage = " | tokens unavailable"
        else:
            session_tokens = _add_tokens(self.usage, record.session_tokens)
            self.tokens += session_tokens
            cost = _cost_range(self.usage, self.model)
            if cost is None:
                usage = f" | {session_tokens:,} tok | total {self.tokens:,} | cost n/a"
            else:
                _, peak = cost
                spent = self.budget.run_cost if self.budget is not None else peak
                budget = ""
                if self.budget is not None and self.budget.run_budget_usd:
                    budget = f" | budget {spent / self.budget.run_budget_usd:.0%}"
                usage = f" | {session_tokens:,} tok | total {self.tokens:,} | ~${spent:.4f}{budget}"
        print(f"    {label}: {outcome} in {elapsed:.1f}s{usage} | ETA {self._eta()}", file=sys.stderr, flush=True)


def _measured(record: Repetition, *, profiles: bool = False) -> bool:
    if profiles:
        count, edits = record.request_count, record.edit_requests
        if (
            count is None
            or not 1 <= count <= MAX_CONTEXT_STEPS
            or edits is None
            or (record.passed and not edits)
            or tuple(sorted(set(edits))) != edits
            or any(not 1 <= index < count for index in edits)
        ):
            return False
    usage = record.session_tokens
    return (
        record.status == "complete"
        and record.error is None
        and record.passed is not None
        and record.startup_tokens is not None
        and record.instruction_tokens is not None
        and record.startup_tokens > record.instruction_tokens
        and record.startup_source == "live"
        and {"baseline", "cm_catalog"} <= record.bucket_tokens.keys()
        and usage is not None
        and usage.source == "context_usage_steps"
        and record.first_request_tokens is not None
        and 0 < record.first_request_tokens <= usage.prompt
        and record.rules_available
    )


def _guidance_failed(record: Repetition, variant: str) -> bool:
    return record.rules_available and (
        not record.rules_observed
        or record.global_guidelines_copies != (0 if variant == "control" else 1)
        or (record.instruction_tokens is not None and (record.instruction_tokens == 0) != (variant == "control"))
        or bool(record.missing_rules)
    )


def _previous_repetition(
    previous: Evidence | None,
    case_id: str,
    variant: str,
    index: int,
) -> Repetition | None:
    if previous is None:
        return None
    variants = previous.cases.get(case_id)
    repetitions = variants.get(variant) if variants is not None else None
    if repetitions is None or index >= len(repetitions):
        return None
    record = repetitions[index]
    measured = _measured(record, profiles=previous.environment.measurement_method == PROFILE_METHOD)
    return record if measured and not _guidance_failed(record, variant) else None


def run_evidence(
    root: Path,
    policy: Policy,
    *,
    executable: str,
    model: str,
    run: RunMetadata,
    repetitions: int | None = None,
    case_ids: Iterable[str] | None = None,
    cases_dir: Path | None = None,
    timeout: int = DEFAULT_TIMEOUT,
    show_progress: bool = False,
    budget_usd: float | None = None,
    daily_budget_usd: float | None = None,
    ledger_path: Path | None = None,
    budget: _TokenBudget | None = None,
    previous: Evidence | None = None,
    on_update: Callable[[Evidence], None] | None = None,
    profiles: bool = False,
) -> Evidence:
    """Run control, reference and candidate sessions, reusing complete repetitions."""
    if not model.strip():
        _fail("a model identifier is required for live sessions")
    version = _version(executable)
    cases = load_cases(cases_dir or root / "benchmarks" / "cases", policy)
    if profiles:
        scopes = benchmark_profiles.CASE_SCOPES
        if root.resolve() != ROOT or cases_dir is not None or {case.case_id for case in cases} != scopes.keys():
            _fail("profile measurements require the complete local fixture and scope inventory")
        cases = tuple(replace(case, profile_scopes=scopes[case.case_id]) for case in cases)
        for case in cases:
            if selected_rules(scopes[case.case_id]) != case.expected_rules:
                _fail(f"{case.case_id}: profile does not match the independently expected rules")
    selected = set(case_ids) if case_ids is not None else {case.case_id for case in cases}
    missing_cases = selected - {case.case_id for case in cases}
    if missing_cases:
        _fail(f"unknown case IDs: {', '.join(sorted(missing_cases))}")
    count = policy.live.repetitions if repetitions is None else repetitions
    if count < 1:
        _fail("repetitions must be at least 1")
    inputs = current_inputs(root, policy, profiles=profiles)
    environment = Environment(
        opencode_version=version,
        model=model,
        settings_digest=_settings_digest(model),
        measurement_method=PROFILE_METHOD if profiles else MEASUREMENT_METHOD,
    )
    if previous is not None and (
        previous.environment != environment
        or previous.inputs != inputs
        or previous.repetitions != count
        or not _is_fresh_timestamp(
            previous.run.completed_at, "previous.run.completed_at", policy.live.release_max_age_days
        )
    ):
        previous = None
    if budget is None:
        budget = _TokenBudget(
            model=model,
            run_budget_usd=budget_usd,
            daily_budget_usd=daily_budget_usd,
            ledger_path=ledger_path,
        )
    elif budget.model != model:
        _fail("shared budget model does not match the live session model")
    selected_cases = [case for case in cases if case.case_id in selected]
    progress = (
        _Progress(len(selected_cases) * count * len(VARIANTS), budget=budget, model=model) if show_progress else None
    )
    results: dict[str, dict[str, tuple[Repetition, ...]]] = {}
    missing: list[str] = []
    with _reference_tree(root, inputs["reference_revision"]) as reference:
        for case in selected_cases:
            per_variant: dict[str, list[Repetition]] = {variant: [] for variant in VARIANTS}
            for index in range(count):
                order = VARIANTS[index % len(VARIANTS) :] + VARIANTS[: index % len(VARIANTS)]
                for variant in order:
                    prior = _previous_repetition(previous, case.case_id, variant, index)
                    if prior is not None:
                        record = prior
                        if progress is not None:
                            progress.reuse(case.case_id, variant, index + 1, count)
                    else:
                        label = progress.start(case.case_id, variant, index + 1, count) if progress else ""
                        session_started = time.monotonic()
                        exhausted = budget.exhausted()
                        if exhausted is not None:
                            record = _incomplete(index + 1, exhausted)
                        else:
                            record = _run_session(
                                root=reference if variant == "reference" else root,
                                case=case,
                                variant=variant,
                                executable=executable,
                                model=model,
                                timeout=timeout,
                                repetition_number=index + 1,
                            )
                            budget.record(record.session_tokens)
                        if progress is not None:
                            progress.finish(label, time.monotonic() - session_started, record)
                    per_variant[variant].append(record)
                    results[case.case_id] = {name: tuple(items) for name, items in per_variant.items()}
                    if not _measured(record, profiles=profiles):
                        missing.append(f"{case.case_id}.{variant}:{record.error}")
                    if on_update is not None and prior is None:
                        on_update(
                            Evidence(
                                status="incomplete",
                                environment=environment,
                                inputs=inputs,
                                repetitions=count,
                                run=replace(run, completed_at=_now()),
                                cases=results,
                                missing=tuple(missing),
                            )
                        )
                    if profiles and record.session_tokens is None and not budget.exhausted():
                        _fail(f"stopping profile run without usage: {record.error}")
    if inputs != current_inputs(root, policy, profiles=profiles):
        missing.append("benchmark inputs changed during collection")
    status = "incomplete" if missing else "complete"
    return Evidence(
        status=status,
        environment=environment,
        inputs=inputs,
        repetitions=count,
        run=replace(run, completed_at=_now()),
        cases=results,
        missing=tuple(missing),
    )


def _median(values: Iterable[int | None]) -> float | None:
    numbers: list[int] = []
    for value in values:
        if value is None:
            return None
        numbers.append(value)
    if not numbers:
        return None
    return float(statistics.median(numbers))


def _sum_tokens(tokens: Sequence[TokenTotals]) -> TokenTotals:
    totals = {
        key: sum(getattr(item, key) for item in tokens)
        for key in ("input", "output", "reasoning", "cache_read", "cache_write")
    }
    sources = {item.source for item in tokens}
    return TokenTotals(
        input=totals["input"],
        output=totals["output"],
        reasoning=totals["reasoning"],
        cache_read=totals["cache_read"],
        cache_write=totals["cache_write"],
        source=next(iter(sources)) if len(sources) == 1 else "aggregate",
    )


def _variant_summary(repetitions: tuple[Repetition, ...]) -> JsonObject:
    usage = [rep.session_tokens for rep in repetitions if rep.session_tokens is not None]
    return {
        "instruction_tokens": _median(rep.instruction_tokens for rep in repetitions),
        "startup_tokens": _median(rep.startup_tokens for rep in repetitions),
        "first_request_tokens": _median(rep.first_request_tokens for rep in repetitions),
        "passes": None
        if any(rep.passed is None for rep in repetitions)
        else sum(rep.passed is True for rep in repetitions),
        "startup_source": repetitions[0].startup_source if repetitions else None,
        "session_tokens": _sum_tokens(usage).to_obj() if usage and len(usage) == len(repetitions) else None,
        "rules_observed": [rep.rules_observed for rep in repetitions],
        "missing_rules": sorted({rule for rep in repetitions for rule in rep.missing_rules}),
        "skills_loaded": sorted({skill for rep in repetitions for skill in rep.skills_loaded}),
        "skill_ids": list(repetitions[0].skill_ids) if repetitions else [],
    }


def evaluate_evidence(
    evidence: Evidence,
    policy: Policy,
    *,
    case_ids: Iterable[str] | None = None,
) -> Evaluation:
    """Compare candidate and reference distributions measured under the same model."""
    violations: list[JsonObject] = []
    missing: list[str] = []
    flags: list[str] = []
    case_rows: dict[str, JsonObject] = {}
    if evidence.status != "complete" or evidence.missing:
        missing.extend(evidence.missing or ("live evidence is incomplete",))
    if evidence.repetitions != policy.live.repetitions:
        missing.append("evidence repetition count differs from policy")
    profiles = "profiles" in evidence.inputs
    if evidence.environment.measurement_method != (PROFILE_METHOD if profiles else MEASUREMENT_METHOD):
        missing.append("incompatible measurement method")
    selected = tuple(case_ids) if case_ids is not None else policy.live.required_cases
    startup_guidance_bad = False
    for case_id in selected:
        row: JsonObject = {}
        case_missing = False
        guidance_bad = False
        if case_id not in evidence.cases:
            missing.append(f"{case_id}: missing from live evidence")
            case_rows[case_id] = {"status": "incomplete", "variants": {}, "missing": True}
            continue
        variants: dict[str, JsonObject] = {}
        for variant in VARIANTS:
            reps = evidence.cases[case_id].get(variant, ())
            if any(_guidance_failed(rep, variant) for rep in reps):
                guidance_bad = True
                startup_guidance_bad = True
                violations.append(
                    {
                        "code": "required_guidance_missing",
                        "target": f"{AGENT}.{case_id}",
                        "message": f"{variant} guidance was missing, duplicated, incomplete or unexpected",
                    }
                )
            if len(reps) != policy.live.repetitions:
                missing.append(f"{case_id}.{variant}: expected {policy.live.repetitions} repetitions")
                case_missing = True
                variants[variant] = {"status": "incomplete"}
                continue
            variants[variant] = _variant_summary(reps)
            for index, rep in enumerate(reps, start=1):
                if not _measured(rep, profiles=profiles):
                    missing.append(f"{case_id}.{variant}[{index}]: incomplete measurements or outcome")
                    case_missing = True
                    variants[variant]["status"] = "incomplete"
        row["variants"] = variants
        ref = variants["reference"]
        cand = variants["candidate"]
        ref_median = ref.get("startup_tokens")
        cand_median = cand.get("startup_tokens")
        ref_passes = ref.get("passes")
        cand_passes = cand.get("passes")
        if isinstance(ref_median, float) and isinstance(cand_median, float):
            threshold = max(ref_median * policy.live.startup_growth_percent / 100.0, policy.live.startup_growth_tokens)
            if cand_median - ref_median > threshold:
                flags.append(f"{case_id}:startup_tokens")
                violations.append(
                    {
                        "code": "startup_tokens_regressed",
                        "target": f"{AGENT}.{case_id}",
                        "message": f"median startup tokens rose {ref_median} -> {cand_median}",
                    }
                )
        if (
            isinstance(ref_passes, int)
            and isinstance(cand_passes, int)
            and ref_passes >= policy.live.min_pass_repetitions > cand_passes
        ):
            flags.append(f"{case_id}:task_pass")
            violations.append(
                {
                    "code": "task_pass_regressed",
                    "target": f"{AGENT}.{case_id}",
                    "message": f"task passes fell from {ref_passes} to {cand_passes}",
                }
            )
        if guidance_bad:
            row["status"] = "fail"
        elif case_missing:
            row["status"] = "incomplete"
        elif any(flag.startswith(f"{case_id}:") for flag in flags):
            row["status"] = "flagged"
        else:
            row["status"] = "pass"
        case_rows[case_id] = row
    status = "pass"
    if missing:
        status = "incomplete"
    if startup_guidance_bad:
        status = "fail"
    elif flags and status == "pass":
        status = "flagged"
    return Evaluation(
        status=status,
        environment=evidence.environment,
        inputs=evidence.inputs,
        cases=case_rows,
        violations=tuple(violations),
        flagged=tuple(sorted({flag.split(":", 1)[0] for flag in flags})),
        missing=tuple(missing),
    )


def confirm(
    initial: Evaluation,
    initial_evidence: Evidence,
    retry: Evaluation | None,
    retry_evidence: Evidence | None,
    *,
    completed_at: str | None = None,
    mode: str = "full",
) -> Decision:
    """Decide after retrying every initially flagged case as a fresh batch."""
    if initial.status == "pass":
        return Decision(
            status="pass",
            completed_at=completed_at or initial_evidence.run.completed_at,
            environment=initial_evidence.environment,
            inputs=initial_evidence.inputs,
            flagged_cases=(),
            confirmed_cases=(),
            cleared_cases=(),
            violations=initial.violations,
            missing=initial.missing,
            mode=mode,
            repetitions=initial_evidence.repetitions,
        )
    if initial.status in ("incomplete", "fail"):
        return Decision(
            status=initial.status,
            completed_at=completed_at or initial_evidence.run.completed_at,
            environment=initial_evidence.environment,
            inputs=initial_evidence.inputs,
            flagged_cases=initial.flagged,
            confirmed_cases=(),
            cleared_cases=(),
            violations=initial.violations,
            missing=initial.missing,
            mode=mode,
            repetitions=initial_evidence.repetitions,
        )
    if (
        retry is None
        or retry_evidence is None
        or retry.environment != initial.environment
        or retry.inputs != initial.inputs
        or retry_evidence.environment != initial_evidence.environment
        or retry_evidence.inputs != initial_evidence.inputs
        or retry_evidence.repetitions != initial_evidence.repetitions
        or not set(initial.flagged) <= retry.cases.keys()
    ):
        return Decision(
            status="incomplete",
            completed_at=completed_at or initial_evidence.run.completed_at,
            environment=initial_evidence.environment,
            inputs=initial_evidence.inputs,
            flagged_cases=initial.flagged,
            confirmed_cases=(),
            cleared_cases=(),
            violations=initial.violations,
            missing=("flagged cases lack a matching retry",),
            mode=mode,
            repetitions=initial_evidence.repetitions,
        )
    confirmed = tuple(sorted(case for case in initial.flagged if case in retry.flagged))
    cleared = tuple(sorted(case for case in initial.flagged if case not in retry.flagged and case not in retry.missing))
    retry_incomplete = bool(retry.missing) or retry.status == "incomplete"
    if retry.status == "fail":
        confirmed = tuple(sorted({*confirmed, *retry.flagged, *initial.flagged}))
    if retry.status in ("fail", "incomplete"):
        cleared = ()
    if retry_incomplete and retry.status != "fail":
        status = "incomplete"
        confirmed = ()
    elif confirmed:
        status = "fail"
    else:
        status = "pass"
    violations = tuple(
        item
        for item in (*initial.violations, *retry.violations)
        if str(item.get("target", "")).split(".")[-1] in {*confirmed, *initial.flagged}
    )
    missing = (
        retry.missing
        if status == "incomplete"
        else tuple(marker for marker in retry.missing if any(marker.startswith(case) for case in initial.flagged))
    )
    return Decision(
        status=status,
        completed_at=completed_at or retry_evidence.run.completed_at,
        environment=retry_evidence.environment,
        inputs=retry_evidence.inputs,
        flagged_cases=initial.flagged,
        confirmed_cases=confirmed,
        cleared_cases=cleared,
        violations=violations,
        missing=missing,
        mode=mode,
        repetitions=retry_evidence.repetitions,
    )


def _run_metadata(args: argparse.Namespace, started: str, completed: str) -> RunMetadata:
    return RunMetadata(
        revision=args.revision,
        run_id=args.run_id,
        run_attempt=args.run_attempt,
        workflow=args.workflow,
        run_url=args.run_url,
        trigger=args.trigger,
        started_at=started,
        completed_at=completed,
    )


def _is_fresh_timestamp(value: object, name: str, max_age_days: int) -> bool:
    try:
        completed = _parse_timestamp(value, name)
    except LiveError:
        return False
    now = datetime.now(UTC)
    return not (completed > now + timedelta(days=1) or now - completed > timedelta(days=max_age_days))


def _matching_decision(
    path: Path,
    *,
    inputs: dict[str, str],
    model: str,
    version: str,
    mode: str,
    repetitions: int,
    max_age_days: int,
) -> str | None:
    if not path.is_file():
        return None
    try:
        obj = _read_json(path)
    except LiveError:
        return None
    if (
        obj.get("kind") != "live-decision"
        or obj.get("agent") != AGENT
        or obj.get("schema_version") != LIVE_SCHEMA_VERSION
    ):
        return None
    if obj.get("status") == "pass" and (obj.get("missing") != [] or obj.get("confirmed_cases") != []):
        return None
    if obj.get("mode") != mode or obj.get("repetitions") != repetitions:
        return None
    environment = obj.get("environment")
    if not isinstance(environment, dict) or environment.get("measurement_method") != MEASUREMENT_METHOD:
        return None
    if environment.get("model") != model or environment.get("opencode_version") != version:
        return None
    stored_inputs = obj.get("inputs")
    if not isinstance(stored_inputs, dict) or {str(k): v for k, v in stored_inputs.items()} != inputs:
        return None
    if not _is_fresh_timestamp(obj.get("completed_at"), f"{path}.completed_at", max_age_days):
        return None
    status = obj.get("status")
    return status if isinstance(status, str) else None


def _reusable_decision(
    path: Path,
    *,
    inputs: dict[str, str],
    model: str,
    version: str,
    mode: str,
    repetitions: int,
    max_age_days: int,
) -> bool:
    return (
        _matching_decision(
            path,
            inputs=inputs,
            model=model,
            version=version,
            mode=mode,
            repetitions=repetitions,
            max_age_days=max_age_days,
        )
        == "pass"
    )


def _unique_local_run_id(args: argparse.Namespace) -> str:
    if args.workflow == "local" and args.run_id == "local":
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        return f"local-{stamp}"
    return str(args.run_id)


def _load_previous(
    path: Path,
    *,
    environment: Environment,
    inputs: dict[str, str],
    repetitions: int,
    max_age_days: int,
) -> Evidence | None:
    if not path.is_file():
        return None
    try:
        evidence = load_evidence(path)
    except LiveError:
        return None
    if evidence.environment != environment or evidence.inputs != inputs or evidence.repetitions != repetitions:
        return None
    if not _is_fresh_timestamp(evidence.run.completed_at, f"{path}.completed_at", max_age_days):
        return None
    return evidence


def _archive_local_path(
    history_dir: Path,
    path: Path,
    args: argparse.Namespace,
    *,
    label: str,
    recorded_at: str,
) -> None:
    if args.workflow != "local" or not path.is_file():
        return
    try:
        benchmark_history.record(
            history_dir=history_dir,
            record_path=path,
            kind="live",
            revision=args.revision,
            run_id=args.run_id,
            run_attempt=args.run_attempt,
            workflow=args.workflow,
            run_url=args.run_url,
            trigger=args.trigger,
            label=label,
            recorded_at=recorded_at,
        )
    except benchmark_history.HistoryError as exc:
        msg = f"cannot archive local live history: {exc}"
        raise LiveError(msg) from exc


def _archive_local_history(
    output_dir: Path,
    args: argparse.Namespace,
    *,
    recorded_at: str,
    labels: Iterable[str] = LOCAL_ARTIFACTS,
) -> None:
    history_dir = output_dir.parent / LOCAL_HISTORY_NAME
    for label in labels:
        _archive_local_path(
            history_dir,
            output_dir / f"{label}.json",
            args,
            label=label,
            recorded_at=recorded_at,
        )


def _suite(args: argparse.Namespace) -> int:
    root = args.root
    policy = load_policy(args.policy or root / "benchmarks" / "policy.json")
    executable = _resolve_executable(args.opencode)
    version = _version(executable)
    args.run_id = _unique_local_run_id(args)
    output_dir = args.output_dir
    mode = "quick" if args.quick else "full"
    if mode == "quick":
        policy = replace(
            policy,
            live=replace(policy.live, repetitions=1, min_pass_repetitions=1),
        )
    inputs = current_inputs(root, policy)
    environment = Environment(
        opencode_version=version,
        model=args.model,
        settings_digest=_settings_digest(args.model),
    )
    decision_path = output_dir / "decision.json"
    if args.reuse and _reusable_decision(
        decision_path,
        inputs=inputs,
        model=args.model,
        version=version,
        mode=mode,
        repetitions=policy.live.repetitions,
        max_age_days=policy.live.release_max_age_days,
    ):
        print(f"reusing current live decision: {decision_path}")
        return 0
    decision_status = _matching_decision(
        decision_path,
        inputs=inputs,
        model=args.model,
        version=version,
        mode=mode,
        repetitions=policy.live.repetitions,
        max_age_days=policy.live.release_max_age_days,
    )
    if args.resume and decision_status == "pass":
        print(f"reusing current live decision: {decision_path}")
        return 0
    if args.resume and decision_status == "fail":
        print(f"current live decision failed: {decision_path}", file=sys.stderr)
        return 1
    prior_initial: Evidence | None = None
    prior_retry: Evidence | None = None
    if args.resume:
        prior_initial = _load_previous(
            output_dir / "initial-evidence.json",
            environment=environment,
            inputs=inputs,
            repetitions=policy.live.repetitions,
            max_age_days=policy.live.release_max_age_days,
        )
        prior_retry = _load_previous(
            output_dir / "retry-evidence.json",
            environment=environment,
            inputs=inputs,
            repetitions=policy.live.repetitions,
            max_age_days=policy.live.release_max_age_days,
        )
    if prior_initial is None:
        for name in (
            "initial-evidence.json",
            "initial-evaluation.json",
            "retry-evidence.json",
            "retry-evaluation.json",
            "decision.json",
        ):
            (output_dir / name).unlink(missing_ok=True)
    else:
        for name in ("initial-evaluation.json", "decision.json"):
            (output_dir / name).unlink(missing_ok=True)
        if prior_retry is None:
            for name in ("retry-evidence.json", "retry-evaluation.json"):
                (output_dir / name).unlink(missing_ok=True)
    budget = _TokenBudget(
        model=args.model,
        run_budget_usd=args.budget_usd,
        daily_budget_usd=args.daily_budget_usd,
        ledger_path=args.ledger,
    )
    started = args.started_at or _now()
    initial_path = output_dir / "initial-evidence.json"

    def write_initial(partial: Evidence) -> None:
        _write_json(initial_path, partial.to_obj())

    initial_evidence = run_evidence(
        root,
        policy,
        executable=executable,
        model=args.model,
        run=_run_metadata(args, started, _now()),
        cases_dir=args.cases_dir,
        timeout=args.timeout,
        show_progress=True,
        budget=budget,
        previous=prior_initial,
        on_update=write_initial,
    )
    _write_json(initial_path, initial_evidence.to_obj())
    initial = evaluate_evidence(initial_evidence, policy)
    _write_json(output_dir / "initial-evaluation.json", initial.to_obj())
    retry_evaluation: Evaluation | None = None
    retry_evidence: Evidence | None = None
    if initial.status == "flagged" and initial.flagged:
        retry_path = output_dir / "retry-evidence.json"

        def write_retry(partial: Evidence) -> None:
            _write_json(retry_path, partial.to_obj())

        retry_evidence = run_evidence(
            root,
            policy,
            executable=executable,
            model=args.model,
            run=_run_metadata(args, _now(), _now()),
            case_ids=initial.flagged,
            cases_dir=args.cases_dir,
            timeout=args.timeout,
            show_progress=True,
            budget=budget,
            previous=prior_retry,
            on_update=write_retry,
        )
        _write_json(retry_path, retry_evidence.to_obj())
        retry_evaluation = evaluate_evidence(retry_evidence, policy, case_ids=initial.flagged)
        _write_json(output_dir / "retry-evaluation.json", retry_evaluation.to_obj())
    else:
        for name in ("retry-evidence.json", "retry-evaluation.json"):
            (output_dir / name).unlink(missing_ok=True)
    decision = confirm(
        initial,
        initial_evidence,
        retry_evaluation,
        retry_evidence,
        completed_at=_now(),
        mode=mode,
    )
    _write_json(decision_path, decision.to_obj())
    if decision.status != "incomplete":
        _archive_local_history(output_dir, args, recorded_at=decision.completed_at)
    print(f"live baseline decision ({mode}): {decision.status}")
    return 0 if decision.status == "pass" else 1


def _evaluate_command(args: argparse.Namespace) -> int:
    policy = load_policy(args.policy or DEFAULT_POLICY)
    evaluation = evaluate_evidence(load_evidence(args.evidence), policy)
    if args.output:
        _write_json(args.output, evaluation.to_obj())
    print(f"live evaluation: {evaluation.status}")
    for violation in evaluation.violations:
        print(f"- {violation['code']}: {violation['message']}")
    for marker in evaluation.missing:
        print(f"- missing: {marker}")
    return 0 if evaluation.status == "pass" else 1


def _profiles_command(args: argparse.Namespace) -> int:
    """Run one experimental batch. Never retry flagged cases or produce a release decision."""
    policy = load_policy(DEFAULT_POLICY)
    executable = _resolve_executable(args.opencode)
    args.run_id = _unique_local_run_id(args)
    directory = Path(".baseline/profiles") / args.run_id
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / "evidence.json"
    print(f"Profile evidence: {path}", flush=True)
    started = _now()
    evidence = run_evidence(
        ROOT,
        policy,
        executable=executable,
        model=args.model,
        run=_run_metadata(args, started, started),
        profiles=True,
        show_progress=True,
        budget_usd=args.budget_usd,
        daily_budget_usd=args.daily_budget_usd,
        ledger_path=Path(".baseline/usage-ledger.json"),
        on_update=lambda partial: _write_json(path, partial.to_obj()),
    )
    _write_json(path, evidence.to_obj())
    evaluation = evaluate_evidence(evidence, policy)
    _write_json(directory / "evaluation.json", evaluation.to_obj())
    print(f"Experimental profile evaluation: {evaluation.status}")
    return 0 if evaluation.status == "pass" else 1


def _usage_rows(paths: Iterable[Path]) -> list[UsageRow]:
    rows: list[UsageRow] = []
    seen_paths: set[Path] = set()
    seen_evidence: set[str] = set()
    for raw_path in paths:
        candidate_files = sorted(raw_path.rglob("*.json")) if raw_path.is_dir() else [raw_path]
        for path in candidate_files:
            resolved = path.resolve()
            if resolved in seen_paths or not path.is_file():
                continue
            seen_paths.add(resolved)
            try:
                evidence = load_evidence(path)
            except LiveError:
                continue
            fingerprint = _sha256(_canonical_json(evidence.to_obj()).encode("utf-8"))
            if fingerprint in seen_evidence:
                continue
            seen_evidence.add(fingerprint)
            usage: dict[str, int] = {}
            complete = 0
            total = 0
            for variants in evidence.cases.values():
                for repetitions in variants.values():
                    for repetition in repetitions:
                        total += 1
                        complete += repetition.status == "complete"
                        _add_tokens(usage, repetition.session_tokens)
            cost = _cost_range(usage, evidence.environment.model) if complete == total and total else None
            rows.append(
                UsageRow(
                    path=str(path),
                    model=evidence.environment.model,
                    opencode_version=evidence.environment.opencode_version,
                    sessions=f"{complete}/{total}",
                    tokens=sum(usage.values()),
                    input=usage.get("input", 0),
                    cache_read=usage.get("cache_read", 0),
                    cache_write=usage.get("cache_write", 0),
                    output=usage.get("output", 0),
                    reasoning=usage.get("reasoning", 0),
                    cost_off_peak_usd=None if cost is None else cost[0],
                    cost_peak_usd=None if cost is None else cost[1],
                )
            )
    return rows


def _usage_command(args: argparse.Namespace) -> int:
    rows = _usage_rows(
        args.paths
        or [
            Path(".baseline") / LOCAL_HISTORY_NAME,
            Path(".baseline/live"),
            Path(".baseline/quick"),
            Path(".baseline/profiles"),
        ]
    )
    total = {
        key: sum(getattr(row, key) for row in rows)
        for key in ("tokens", "input", "cache_read", "cache_write", "output", "reasoning")
    }
    if rows and all(row.cost_off_peak_usd is not None and row.cost_peak_usd is not None for row in rows):
        off_peak: float | None = sum(row.cost_off_peak_usd or 0.0 for row in rows)
        peak: float | None = sum(row.cost_peak_usd or 0.0 for row in rows)
    else:
        off_peak = None
        peak = None
    if args.json:
        print(
            json.dumps(
                {
                    "rows": [row.to_obj() for row in rows],
                    "total": {
                        **total,
                        "cost_off_peak_usd": None if off_peak is None else round(off_peak, 6),
                        "cost_peak_usd": None if peak is None else round(peak, 6),
                    },
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 0
    if not rows:
        print("no live OpenCode evidence found")
        return 0
    header = (
        f"{'Evidence':{USAGE_PATH_WIDTH}} {'Sessions':>8} {'Total':>12} {'Input':>11} "
        f"{'Cached':>12} {'CacheWrite':>10} {'Output':>9} {'Reasoning':>9} {'Est. USD':>20}"
    )
    print(header)
    for row in rows:
        label = row.path if len(row.path) <= USAGE_PATH_WIDTH else "..." + row.path[-(USAGE_PATH_WIDTH - 3) :]
        estimated = _format_cost_range(
            None
            if row.cost_off_peak_usd is None or row.cost_peak_usd is None
            else (row.cost_off_peak_usd, row.cost_peak_usd)
        )
        print(
            f"{label:{USAGE_PATH_WIDTH}} {row.sessions:>8} {row.tokens:>12,} {row.input:>11,} "
            f"{row.cache_read:>12,} {row.cache_write:>10,} {row.output:>9,} {row.reasoning:>9,} "
            f"{estimated:>20}"
        )
    total_cost = None if off_peak is None or peak is None else (off_peak, peak)
    print(
        f"{'TOTAL':{USAGE_PATH_WIDTH}} {'':>8} {total['tokens']:>12,} {total['input']:>11,} "
        f"{total['cache_read']:>12,} {total['cache_write']:>10,} {total['output']:>9,} "
        f"{total['reasoning']:>9,} {_format_cost_range(total_cost):>20}"
    )
    print("Prices: DeepSeek Flash list, Ollama local zero, other models unpriced (n/a);")
    print("reasoning is conservatively billed as output. Actual billing can differ.")
    return 0


def _verify_release(args: argparse.Namespace) -> int:
    root = args.root
    policy = load_policy(args.policy or root / "benchmarks" / "policy.json")
    inputs = current_inputs(root, policy)
    expected_model = args.model.strip() if isinstance(args.model, str) and args.model.strip() else DEFAULT_MODEL
    now = _parse_timestamp(args.now, "--now") if args.now else datetime.now(UTC)
    history = args.history_dir
    if not history.is_dir():
        print(f"history directory is missing: {history}", file=sys.stderr)
        return 10
    matching: list[tuple[datetime, str, Path]] = []
    for path in sorted(history.rglob("*.json")):
        try:
            obj = _read_json(path)
        except LiveError:
            continue
        if obj.get("kind") != "live-decision" or obj.get("agent") != AGENT:
            continue
        if (
            obj.get("schema_version") != LIVE_SCHEMA_VERSION
            or obj.get("mode") != "full"
            or obj.get("repetitions") != policy.live.repetitions
        ):
            continue
        env = obj.get("environment")
        if not isinstance(env, dict) or env.get("measurement_method") != MEASUREMENT_METHOD:
            continue
        if not isinstance(env.get("opencode_version"), str) or not str(env.get("opencode_version")).strip():
            continue
        model = env.get("model")
        if not isinstance(model, str) or not model.strip():
            continue
        if model != expected_model:
            continue
        stored_inputs = obj.get("inputs")
        if not isinstance(stored_inputs, dict) or {str(k): v for k, v in stored_inputs.items()} != inputs:
            continue
        try:
            completed = _parse_timestamp(obj.get("completed_at"), f"{path}.completed_at")
        except LiveError:
            continue
        if completed > now + timedelta(days=1) or now - completed > timedelta(days=policy.live.release_max_age_days):
            continue
        status = str(obj.get("status"))
        if status == "pass" and (obj.get("missing") != [] or obj.get("confirmed_cases") != []):
            status = "incomplete"
        matching.append((completed, status, path))
    if matching:
        _, status, path = max(matching, key=lambda item: (item[0], str(item[2])))
        if status == "pass":
            print(f"release evidence is current and passes: {path}")
            return 0
        print(f"latest matching release evidence failed: {status} ({path})", file=sys.stderr)
        return 1
    print("no current passing release evidence; run the live OpenCode suite", file=sys.stderr)
    return 10


def _add_run_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--cases-dir", type=Path)
    parser.add_argument("--opencode")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    parser.add_argument("--output-dir", type=Path, default=Path(".baseline/live"))
    parser.add_argument("--revision", default="unknown")
    parser.add_argument("--run-id", default="local")
    parser.add_argument("--run-attempt", default="1")
    parser.add_argument("--workflow", default="local")
    parser.add_argument("--run-url", default="")
    parser.add_argument("--trigger", default="manual")
    parser.add_argument("--started-at")
    parser.add_argument("--budget-usd", type=float, help="stop launching sessions after this conservative run cost")
    parser.add_argument("--daily-budget-usd", type=float, help="stop launching sessions after this UTC daily cost")
    parser.add_argument("--ledger", type=Path, help="persist daily conservative spending in this JSON file")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run and gate live OpenCode baseline sessions.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    suite = subparsers.add_parser("suite", help="run evidence, retry flags, and write a decision")
    _add_run_arguments(suite)
    suite.add_argument("--quick", action="store_true", help="run one repetition per case for quick feedback")
    suite.add_argument("--reuse", action="store_true", help="reuse a fresh passing matching decision")
    suite.add_argument("--resume", action="store_true", help="reuse complete sessions from matching evidence")
    suite.set_defaults(handler=_suite)

    profiles = subparsers.add_parser("profiles", help="measure selective candidates once without a release decision")
    profiles.add_argument("--model", default=DEFAULT_MODEL)
    profiles.add_argument("--opencode")
    profiles.add_argument("--revision", default="unknown")
    profiles.add_argument("--budget-usd", type=float, default=1.0)
    profiles.add_argument("--daily-budget-usd", type=float, default=2.0)
    profiles.set_defaults(
        handler=_profiles_command, workflow="local", run_id="local", run_attempt="1", run_url="", trigger="profiles"
    )

    usage = subparsers.add_parser("usage", help="report tokens and estimated cost from evidence files")
    usage.add_argument("--path", action="append", dest="paths", type=Path)
    usage.add_argument("--json", action="store_true")
    usage.set_defaults(handler=_usage_command)

    evaluate = subparsers.add_parser("evaluate", help="compare live evidence with a reference")
    evaluate.add_argument("--policy", type=Path)
    evaluate.add_argument("--evidence", type=Path, required=True)
    evaluate.add_argument("--output", type=Path)
    evaluate.set_defaults(handler=_evaluate_command)

    verify = subparsers.add_parser("verify-release", help="require fresh passing live evidence")
    verify.add_argument("--root", type=Path, default=ROOT)
    verify.add_argument("--policy", type=Path)
    verify.add_argument("--history-dir", type=Path, required=True)
    verify.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help="require evidence measured with this model identifier",
    )
    verify.add_argument("--now")
    verify.set_defaults(handler=_verify_release)

    run = subparsers.add_parser("run", help="produce evidence without evaluating or retrying")
    _add_run_arguments(run)
    run.add_argument("--output", type=Path, default=Path(".baseline/live/evidence.json"))
    run.add_argument("--repetitions", type=int)
    run.add_argument("--case", action="append", dest="cases")
    run.add_argument("--resume", action="store_true", help="reuse complete sessions from the output file")
    run.set_defaults(handler=_run_command)
    return parser


def _run_command(args: argparse.Namespace) -> int:
    root = args.root
    policy = load_policy(args.policy or root / "benchmarks" / "policy.json")
    executable = _resolve_executable(args.opencode)
    args.run_id = _unique_local_run_id(args)
    started = args.started_at or _now()
    previous: Evidence | None = None
    if args.resume and args.output.is_file():
        try:
            previous = load_evidence(args.output)
        except LiveError:
            previous = None
    if previous is not None and previous.status == "complete":
        cases = load_cases(args.cases_dir or root / "benchmarks" / "cases", policy)
        selected = set(args.cases) if args.cases is not None else {case.case_id for case in cases}
        count = policy.live.repetitions if args.repetitions is None else args.repetitions
        environment = Environment(
            opencode_version=_version(executable),
            model=args.model,
            settings_digest=_settings_digest(args.model),
        )
        covers = (
            previous.environment == environment
            and previous.inputs == current_inputs(root, policy)
            and previous.repetitions == count
            and _is_fresh_timestamp(
                previous.run.completed_at, "previous.run.completed_at", policy.live.release_max_age_days
            )
            and previous.status == "complete"
            and all(
                case_id in previous.cases
                and all(
                    len(previous.cases[case_id].get(variant, ())) >= count
                    and all(rep.status == "complete" for rep in previous.cases[case_id][variant][:count])
                    for variant in VARIANTS
                )
                for case_id in selected
            )
        )
        if covers:
            print(f"live evidence: complete ({len(selected)} cases, reused)")
            return 0
    budget = _TokenBudget(
        model=args.model,
        run_budget_usd=args.budget_usd,
        daily_budget_usd=args.daily_budget_usd,
        ledger_path=args.ledger,
    )

    def checkpoint(partial: Evidence) -> None:
        _write_json(args.output, partial.to_obj())

    evidence = run_evidence(
        root,
        policy,
        executable=executable,
        model=args.model,
        run=_run_metadata(args, started, _now()),
        repetitions=args.repetitions,
        case_ids=args.cases,
        cases_dir=args.cases_dir,
        timeout=args.timeout,
        show_progress=True,
        budget=budget,
        previous=previous,
        on_update=checkpoint,
    )
    _write_json(args.output, evidence.to_obj())
    if evidence.status == "complete":
        storage = args.output.parent.parent if args.output.parent.name in ("live", "quick") else args.output.parent
        _archive_local_path(
            storage / LOCAL_HISTORY_NAME,
            args.output,
            args,
            label="evidence",
            recorded_at=evidence.run.completed_at,
        )
    print(f"live evidence: {evidence.status} ({len(evidence.cases)} cases)")
    return 0 if evidence.status == "complete" else 1


def main(argv: list[str] | None = None) -> int:
    """Run the requested live baseline operation."""
    args = _parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except (LiveError, BaselineError, ProfileError) as exc:
        print(f"live baseline error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
