"""Measure and verify the installed OpenCode configuration baseline.

The offline check installs the real distribution into a disposable home, inventories the
installed files, and compares them with a versioned reference and policy. It never starts
OpenCode, uses the network, or reads credentials.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

SCHEMA_VERSION = 1
LEGACY_SKILL_METADATA_METHOD = "installed"
SKILL_METADATA_METHOD = "advertised"
SKILL_METADATA_METHODS = (LEGACY_SKILL_METADATA_METHOD, SKILL_METADATA_METHOD)
LEGACY_SKILL_METADATA_KIND = "installed_derived"
SKILL_METADATA_KIND = "advertised_name_description"
AGENT = "opencode"
AGENT_STATUS = {
    "opencode": "measured",
    "claude-code": "deferred",
    "codex": "deferred",
    "pi": "deferred",
}
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REFERENCE = ROOT / "benchmarks" / "reference.json"
DEFAULT_POLICY = ROOT / "benchmarks" / "policy.json"
DEFAULT_APPROVALS = ROOT / "benchmarks" / "approvals"
DEFAULT_CASES = ROOT / "benchmarks" / "cases"

BLOCK_BEGIN = "<!-- BEGIN personal-agent-config (managed) -->"
BLOCK_END = "<!-- END personal-agent-config -->"
GLOBAL_RULES_PATH = ".config/opencode/AGENTS.md"
EXAMPLE_DIR = ".config/opencode/rule-examples"
COMMAND_DIR = ".config/opencode/commands"
SKILL_DIR = ".agents/skills"
CATEGORIES = ("global_rules", "project_rules", "skill_metadata", "commands", "skill_resources", "rule_examples")
BLOCKING_CATEGORIES = ("global_rules", "skill_metadata")
DEFAULT_LIVE = {
    "repetitions": 3,
    "startup_growth_percent": 5.0,
    "startup_growth_tokens": 100,
    "min_pass_repetitions": 2,
    "release_max_age_days": 8,
    "missing_run_days": 8,
}
DEFAULT_VENDOR_LIMITS = {
    "verified_version": "2.6.7",
    "max_global_rules_bytes": None,
    "recorded_violation_bytes": None,
    "scope": "No global AGENTS.md truncation limit is documented for OpenCode V2.6.7; size alone is not truncation.",
}
_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_HEX = set("0123456789abcdef")
SHA256_HEX_LENGTH = 64

type JsonObject = dict[str, object]


class BaselineError(Exception):
    """Raised when a fixture, measurement, reference, or policy is invalid."""


def _fail(message: str) -> NoReturn:
    """Raise a baseline validation error with a lint-compliant message variable."""
    raise BaselineError(message)


@dataclass(frozen=True)
class FileMetric:
    """Size and digest of one measured file or derived metadata payload."""

    path: str
    size: int
    sha256: str

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {"path": self.path, "bytes": self.size, "sha256": self.sha256}


@dataclass(frozen=True)
class CategoryMetric:
    """Inventory for one measured category."""

    kind: str
    files: tuple[FileMetric, ...]
    size: int

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "kind": self.kind,
            "bytes": self.size,
            "files": [entry.to_obj() for entry in sorted(self.files, key=lambda entry: entry.path)],
        }


@dataclass(frozen=True)
class Checks:
    """Structural and installation invariants evaluated during measurement."""

    general_guidelines_copies: int
    global_rules_complete: bool
    missing_files: tuple[str, ...]
    unexpected_files: tuple[str, ...]
    changed_files: tuple[str, ...]
    broken_references: tuple[str, ...]
    repeat_install_identical: bool
    user_content_preserved: bool

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "general_guidelines_copies": self.general_guidelines_copies,
            "global_rules_complete": self.global_rules_complete,
            "missing_files": list(self.missing_files),
            "unexpected_files": list(self.unexpected_files),
            "changed_files": list(self.changed_files),
            "broken_references": list(self.broken_references),
            "repeat_install_identical": self.repeat_install_identical,
            "user_content_preserved": self.user_content_preserved,
        }


@dataclass(frozen=True)
class Measurement:
    """Deterministic offline measurement with no timestamps or run identifiers."""

    source_revision: str
    fixture_digest: str
    skill_metadata_method: str
    categories: dict[str, CategoryMetric]
    checks: Checks

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "schema_version": SCHEMA_VERSION,
            "agent": AGENT,
            "source_revision": self.source_revision,
            "fixture_digest": self.fixture_digest,
            "skill_metadata_method": self.skill_metadata_method,
            "observed_startup": {
                "status": "unavailable",
                "reason": "Offline checks measure installed files; live sessions measure startup tokens and discovery.",
            },
            "categories": {name: self.categories[name].to_obj() for name in CATEGORIES},
            "checks": self.checks.to_obj(),
        }


@dataclass(frozen=True)
class VendorLimit:
    """Verified vendor limit and any explicitly recorded pre-existing violation."""

    verified_version: str
    max_global_rules_bytes: int | None
    recorded_violation_bytes: int | None
    scope: str

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "verified_version": self.verified_version,
            "max_global_rules_bytes": self.max_global_rules_bytes,
            "recorded_violation_bytes": self.recorded_violation_bytes,
            "scope": self.scope,
        }


@dataclass(frozen=True)
class LivePolicy:
    """Thresholds and case inventory for live OpenCode measurements."""

    repetitions: int
    startup_growth_percent: float
    startup_growth_tokens: int
    min_pass_repetitions: int
    release_max_age_days: int
    missing_run_days: int
    required_cases: tuple[str, ...]

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "repetitions": self.repetitions,
            "startup_growth_percent": self.startup_growth_percent,
            "startup_growth_tokens": self.startup_growth_tokens,
            "min_pass_repetitions": self.min_pass_repetitions,
            "release_max_age_days": self.release_max_age_days,
            "missing_run_days": self.missing_run_days,
            "required_cases": list(self.required_cases),
        }


@dataclass(frozen=True)
class Policy:
    """Approved budgets, vendor limits, and live measurement thresholds."""

    blocking_categories: tuple[str, ...]
    budgets: dict[str, int]
    vendor_limits: VendorLimit
    live: LivePolicy

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "schema_version": SCHEMA_VERSION,
            "agent": AGENT,
            "blocking_categories": list(self.blocking_categories),
            "budgets": dict(self.budgets),
            "vendor_limits": self.vendor_limits.to_obj(),
            "live": self.live.to_obj(),
        }

    def digest(self) -> str:
        """Hash the canonical policy for change approval records."""
        return _sha256(_canonical_json(self.to_obj()).encode("utf-8"))


@dataclass(frozen=True)
class Reference:
    """Approved baseline inventory, budgets, and provenance."""

    source_revision: str
    fixture_digest: str
    skill_metadata_method: str
    expected_files: tuple[str, ...]
    categories: dict[str, CategoryMetric]
    reason: str
    evidence: str

    def to_obj(self) -> JsonObject:
        """Serialize deterministically."""
        return {
            "schema_version": SCHEMA_VERSION,
            "agent": AGENT,
            "source_revision": self.source_revision,
            "fixture_digest": self.fixture_digest,
            "skill_metadata_method": self.skill_metadata_method,
            "expected_files": list(self.expected_files),
            "affected_agents": [AGENT],
            "reason": self.reason,
            "evidence": self.evidence,
            "categories": {name: self.categories[name].to_obj() for name in CATEGORIES},
        }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _write_json(path: Path, value: JsonObject) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_json(path: Path) -> JsonObject:
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"cannot read {path}: {exc}"
        raise BaselineError(msg) from exc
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


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        _fail(f"{name} must be a non-negative number")
    return float(value)


def _boolean(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        _fail(f"{name} must be a boolean")
    return value


def _strings(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        _fail(f"{name} must be a list of strings")
    return tuple(item for item in value if isinstance(item, str))


def _digest_text(value: object, name: str) -> str:
    digest = _string(value, name)
    if len(digest) != SHA256_HEX_LENGTH or any(character not in _HEX for character in digest):
        _fail(f"{name} must be a lowercase SHA-256 digest")
    return digest


def _parse_file(value: object, name: str) -> FileMetric:
    obj = _object(value, name)
    return FileMetric(
        path=_string(obj.get("path"), f"{name}.path"),
        size=_integer(obj.get("bytes"), f"{name}.bytes"),
        sha256=_digest_text(obj.get("sha256"), f"{name}.sha256"),
    )


def _parse_category(value: object, name: str) -> CategoryMetric:
    obj = _object(value, name)
    raw_files = obj.get("files")
    if not isinstance(raw_files, list):
        _fail(f"{name}.files must be a list")
    files = tuple(_parse_file(item, f"{name}.files[{index}]") for index, item in enumerate(raw_files))
    category = CategoryMetric(
        kind=_string(obj.get("kind"), f"{name}.kind"),
        files=files,
        size=_integer(obj.get("bytes"), f"{name}.bytes"),
    )
    if category.size != sum(entry.size for entry in files):
        _fail(f"{name}.bytes does not match its files")
    if len({entry.path for entry in files}) != len(files):
        _fail(f"{name} contains duplicate file paths")
    return category


def _parse_categories(value: object, name: str) -> dict[str, CategoryMetric]:
    obj = _object(value, name)
    if set(obj) != set(CATEGORIES):
        _fail(f"{name} must contain exactly: {', '.join(CATEGORIES)}")
    return {category: _parse_category(obj[category], f"{name}.{category}") for category in CATEGORIES}


def _skill_metadata_method(value: object, name: str) -> str:
    method = _string(value, name)
    if method not in SKILL_METADATA_METHODS:
        _fail(f"{name} must be one of: {', '.join(SKILL_METADATA_METHODS)}")
    return method


def _validate_skill_metadata_method(method: str, categories: dict[str, CategoryMetric], name: str) -> None:
    expected_kind = SKILL_METADATA_KIND if method == SKILL_METADATA_METHOD else LEGACY_SKILL_METADATA_KIND
    if categories["skill_metadata"].kind != expected_kind:
        _fail(f"{name}.categories.skill_metadata.kind must be {expected_kind} for {method} accounting")


def parse_measurement(value: object) -> Measurement:
    """Validate a measurement supplied from storage or another process."""
    obj = _object(value, "measurement")
    if obj.get("schema_version") != SCHEMA_VERSION:
        _fail("measurement.schema_version is unsupported")
    if obj.get("agent") != AGENT:
        _fail("measurement.agent must be opencode")
    method = _skill_metadata_method(
        obj.get("skill_metadata_method", LEGACY_SKILL_METADATA_METHOD),
        "measurement.skill_metadata_method",
    )
    observed = _object(obj.get("observed_startup"), "measurement.observed_startup")
    if observed.get("status") != "unavailable" or not _string(observed.get("reason"), "observed_startup.reason"):
        _fail("measurement.observed_startup must explicitly mark offline observations unavailable")
    checks_obj = _object(obj.get("checks"), "measurement.checks")
    checks = Checks(
        general_guidelines_copies=_integer(
            checks_obj.get("general_guidelines_copies"), "checks.general_guidelines_copies"
        ),
        global_rules_complete=_boolean(checks_obj.get("global_rules_complete"), "checks.global_rules_complete"),
        missing_files=_strings(checks_obj.get("missing_files"), "checks.missing_files"),
        unexpected_files=_strings(checks_obj.get("unexpected_files"), "checks.unexpected_files"),
        changed_files=_strings(checks_obj.get("changed_files"), "checks.changed_files"),
        broken_references=_strings(checks_obj.get("broken_references"), "checks.broken_references"),
        repeat_install_identical=_boolean(
            checks_obj.get("repeat_install_identical"), "checks.repeat_install_identical"
        ),
        user_content_preserved=_boolean(checks_obj.get("user_content_preserved"), "checks.user_content_preserved"),
    )
    categories = _parse_categories(obj.get("categories"), "measurement.categories")
    _validate_skill_metadata_method(method, categories, "measurement")
    return Measurement(
        source_revision=_string(obj.get("source_revision"), "measurement.source_revision"),
        fixture_digest=_digest_text(obj.get("fixture_digest"), "measurement.fixture_digest"),
        skill_metadata_method=method,
        categories=categories,
        checks=checks,
    )


def parse_policy(value: object, name: str = "policy") -> Policy:
    """Validate the policy schema."""
    obj = _object(value, name)
    if obj.get("schema_version") != SCHEMA_VERSION or obj.get("agent") != AGENT:
        _fail(f"{name} has an unsupported schema or agent")
    blocking = _strings(obj.get("blocking_categories"), f"{name}.blocking_categories")
    if not blocking or any(category not in BLOCKING_CATEGORIES for category in blocking):
        _fail(f"{name}.blocking_categories contains an unsupported category")
    budgets_obj = _object(obj.get("budgets"), f"{name}.budgets")
    if set(budgets_obj) != set(blocking):
        _fail(f"{name}.budgets must match blocking_categories")
    budgets = {category: _integer(budgets_obj[category], f"{name}.budgets.{category}") for category in blocking}
    vendor_obj = _object(obj.get("vendor_limits"), f"{name}.vendor_limits")
    max_bytes_raw = vendor_obj.get("max_global_rules_bytes")
    recorded_raw = vendor_obj.get("recorded_violation_bytes")
    vendor = VendorLimit(
        verified_version=_string(vendor_obj.get("verified_version"), f"{name}.vendor_limits.verified_version"),
        max_global_rules_bytes=None
        if max_bytes_raw is None
        else _integer(max_bytes_raw, f"{name}.vendor_limits.max_global_rules_bytes"),
        recorded_violation_bytes=None
        if recorded_raw is None
        else _integer(recorded_raw, f"{name}.vendor_limits.recorded_violation_bytes"),
        scope=_string(vendor_obj.get("scope"), f"{name}.vendor_limits.scope"),
    )
    live_obj = _object(obj.get("live"), f"{name}.live")
    required_cases = _strings(live_obj.get("required_cases"), f"{name}.live.required_cases")
    if not required_cases or len(set(required_cases)) != len(required_cases):
        _fail(f"{name}.live.required_cases must contain unique case IDs")
    live = LivePolicy(
        repetitions=_integer(live_obj.get("repetitions"), f"{name}.live.repetitions", minimum=1),
        startup_growth_percent=_number(live_obj.get("startup_growth_percent"), f"{name}.live.startup_growth_percent"),
        startup_growth_tokens=_integer(live_obj.get("startup_growth_tokens"), f"{name}.live.startup_growth_tokens"),
        min_pass_repetitions=_integer(
            live_obj.get("min_pass_repetitions"), f"{name}.live.min_pass_repetitions", minimum=1
        ),
        release_max_age_days=_integer(
            live_obj.get("release_max_age_days"), f"{name}.live.release_max_age_days", minimum=1
        ),
        missing_run_days=_integer(live_obj.get("missing_run_days"), f"{name}.live.missing_run_days", minimum=1),
        required_cases=required_cases,
    )
    if live.min_pass_repetitions > live.repetitions:
        _fail(f"{name}.live.min_pass_repetitions cannot exceed repetitions")
    return Policy(blocking_categories=blocking, budgets=budgets, vendor_limits=vendor, live=live)


def parse_reference(value: object, name: str = "reference") -> Reference:
    """Validate the approved reference schema."""
    obj = _object(value, name)
    if obj.get("schema_version") != SCHEMA_VERSION or obj.get("agent") != AGENT:
        _fail(f"{name} has an unsupported schema or agent")
    method = _skill_metadata_method(
        obj.get("skill_metadata_method", LEGACY_SKILL_METADATA_METHOD),
        f"{name}.skill_metadata_method",
    )
    expected_files = _strings(obj.get("expected_files"), f"{name}.expected_files")
    raw_categories = _object(obj.get("categories"), f"{name}.categories")
    # Approved references predating optional examples have zero such files.
    # New measurements must always report the category, even if it is empty.
    if "rule_examples" not in raw_categories:
        raw_categories["rule_examples"] = CategoryMetric("installed_on_demand", (), 0).to_obj()
    categories = _parse_categories(raw_categories, f"{name}.categories")
    _validate_skill_metadata_method(method, categories, name)
    category_paths = {entry.path for category in categories.values() for entry in category.files}
    if set(expected_files) != category_paths:
        _fail(f"{name}.expected_files must list every categorized file")
    return Reference(
        source_revision=_string(obj.get("source_revision"), f"{name}.source_revision"),
        fixture_digest=_digest_text(obj.get("fixture_digest"), f"{name}.fixture_digest"),
        skill_metadata_method=method,
        expected_files=expected_files,
        categories=categories,
        reason=_string(obj.get("reason"), f"{name}.reason"),
        evidence=_string(obj.get("evidence"), f"{name}.evidence"),
    )


def load_policy(path: Path) -> Policy:
    """Read a policy file with schema validation."""
    return parse_policy(_read_json(path), str(path))


def load_reference(path: Path) -> Reference:
    """Read a reference file with schema validation."""
    return parse_reference(_read_json(path), str(path))


def _copy_source(root: Path, target: Path) -> None:
    target.mkdir(parents=True)
    shutil.copy2(root / "sync_ai_rules.py", target / "sync_ai_rules.py")
    for name in ("docs", "commands", "skills"):
        source = root / name
        if not source.is_dir():
            _fail(f"missing distribution directory: {source}")
        shutil.copytree(source, target / name, ignore=shutil.ignore_patterns(".DS_Store"))


def _fixture_digest(source: Path) -> str:
    digest = hashlib.sha256()
    files = sorted(path for path in source.rglob("*") if path.is_file())
    for path in files:
        relative = path.relative_to(source).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(_sha256(path.read_bytes()).encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def _installer_env(home: Path) -> dict[str, str]:
    allowed = {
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
    env = {key: value for key, value in os.environ.items() if key in allowed}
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
    return env


def _run_installer(source: Path, home: Path) -> None:
    env = _installer_env(home)
    result = subprocess.run(  # noqa: S603 - Fixed local installer run with an isolated home.
        [sys.executable, str(source / "sync_ai_rules.py"), "--agent", AGENT],
        cwd=str(source),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-800:]
        _fail(f"installer failed with exit {result.returncode}: {detail}")


def _snapshot(home: Path) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    rules = home / GLOBAL_RULES_PATH
    if rules.is_file():
        result[GLOBAL_RULES_PATH] = rules.read_bytes()
    for root in (home / COMMAND_DIR, home / SKILL_DIR, home / EXAMPLE_DIR):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file():
                result[path.relative_to(home).as_posix()] = path.read_bytes()
    return result


CODEX_MANUAL_SKILL_POLICY = b"policy:\n  allow_implicit_invocation: false\n"


def _skill_payload(skill: Path) -> dict[str, bytes]:
    payload: dict[str, bytes] = {}
    for path in sorted(skill.rglob("*")):
        if not path.is_file() or path.name == ".DS_Store":
            continue
        relative = path.relative_to(skill)
        if relative.parts[0] == "agents":
            continue
        payload[relative.as_posix()] = path.read_bytes()
    skill_file = skill / "SKILL.md"
    if skill_file.is_file():
        frontmatter = _frontmatter(skill_file.read_text(encoding="utf-8"))
        if frontmatter.get("disable-model-invocation", "").strip("'\"").lower() == "true":
            payload["agents/openai.yaml"] = CODEX_MANUAL_SKILL_POLICY
    return payload


def _frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    data: dict[str, str] = {}
    key: str | None = None
    for line in lines[1:]:
        if line.strip() == "---":
            return data
        if line and not line[0].isspace():
            name, separator, value = line.partition(":")
            if separator:
                key = name.strip()
                data[key] = value.strip()
        elif key and line[:1].isspace():
            data[key] = f"{data[key]} {line.strip()}".strip()
    return {}


def _opencode_boolean(value: str) -> bool | None:
    normalized = value.split("#", 1)[0].strip().strip("'\"").lower()
    if normalized in ("true", "yes", "on", "1"):
        return True
    if normalized in ("false", "no", "off", "0"):
        return False
    return None


def _inline_autoinvoke(value: str) -> bool | None:
    if not value.strip().startswith("{"):
        return None
    match = re.search(r"opencode/autoinvoke\s*:\s*([^,}]+)", value)
    return _opencode_boolean(match.group(1)) if match else None


def _skill_is_advertised(text: str) -> bool:
    """Mirror OpenCode's model-list filtering, including autoinvoke precedence."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return True
    disabled: bool | None = None
    autoinvoke: bool | None = None
    section = ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1].isspace():
            key, separator, value = line.strip().partition(":")
            if separator and section == "metadata" and key.strip() == "opencode/autoinvoke":
                autoinvoke = _opencode_boolean(value)
            continue
        key, separator, value = line.partition(":")
        section = key.strip() if separator else ""
        if section == "disable-model-invocation":
            disabled = _opencode_boolean(value)
        elif section == "metadata":
            autoinvoke = _inline_autoinvoke(value)
    return autoinvoke if autoinvoke is not None else disabled is not True


def _skill_metadata_entries(source: Path) -> dict[str, bytes]:
    entries: dict[str, bytes] = {}
    for skill in sorted((source / "skills").iterdir()):
        if not skill.is_dir() or skill.name.startswith("."):
            continue
        skill_file = skill / "SKILL.md"
        if not skill_file.is_file():
            continue
        text = skill_file.read_text(encoding="utf-8")
        frontmatter = _frontmatter(text)
        name = frontmatter.get("name", "").strip("'\"")
        description = frontmatter.get("description", "").strip("'\"")
        if not name or not description:
            _fail(f"{skill_file.relative_to(source)} must define name and description")
        if not _skill_is_advertised(text):
            continue
        path = f"{SKILL_DIR}/{skill.name}/SKILL.md#metadata"
        entries[path] = f"{name}\n{description}\n".encode()
    return entries


def _expected_layout(source: Path) -> tuple[dict[str, bytes], dict[str, CategoryMetric]]:
    docs = sorted(path for path in (source / "docs").glob("*.md") if path.is_file())
    if not docs:
        _fail("source has no rule documents")
    sections = [path.read_text(encoding="utf-8").rstrip("\n") for path in docs]
    body = "\n\n".join(sections)
    global_text = f"{BLOCK_BEGIN}\n{body}\n{BLOCK_END}\n"
    expected: dict[str, bytes] = {GLOBAL_RULES_PATH: global_text.encode("utf-8")}

    for example in sorted((source / "docs/rule-examples").glob("*.md")):
        if example.is_file():
            expected[f"{EXAMPLE_DIR}/{example.name}"] = example.read_bytes()
    for command in sorted((source / "commands").glob("*.md")):
        if command.is_file():
            expected[f"{COMMAND_DIR}/{command.name}"] = command.read_bytes()
    for skill in sorted((source / "skills").iterdir()):
        if skill.is_dir() and not skill.name.startswith("."):
            for relative, data in _skill_payload(skill).items():
                expected[f"{SKILL_DIR}/{skill.name}/{relative}"] = data
    metadata = _skill_metadata_entries(source)
    return expected, {
        "global_rules": _category("installed", [(GLOBAL_RULES_PATH, expected[GLOBAL_RULES_PATH])]),
        "project_rules": CategoryMetric("not_distributed", (), 0),
        "skill_metadata": _category(SKILL_METADATA_KIND, list(metadata.items())),
        "rule_examples": _category(
            "installed_on_demand",
            [(path, data) for path, data in expected.items() if path.startswith(f"{EXAMPLE_DIR}/")],
        ),
        "commands": _category(
            "installed_on_demand",
            [(path, data) for path, data in expected.items() if path.startswith(f"{COMMAND_DIR}/")],
        ),
        "skill_resources": _category(
            "installed_on_demand",
            [(path, data) for path, data in expected.items() if path.startswith(f"{SKILL_DIR}/")],
        ),
    }


def _category(kind: str, entries: list[tuple[str, bytes]]) -> CategoryMetric:
    files = tuple(
        FileMetric(path=path, size=len(data), sha256=_sha256(data))
        for path, data in sorted(entries, key=lambda item: item[0])
    )
    return CategoryMetric(kind=kind, files=files, size=sum(entry.size for entry in files))


def _markdown_links(text: str) -> list[str]:
    targets: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            targets.extend(_LINK.findall(line))
    return targets


def _broken_references(snapshot: dict[str, bytes]) -> tuple[str, ...]:
    broken: list[str] = []
    for path, data in sorted(snapshot.items()):
        if not path.endswith(".md"):
            continue
        text = data.decode("utf-8", errors="replace")
        for raw_target in _markdown_links(text):
            stripped = raw_target.strip().strip("<>")
            if not stripped:
                continue
            target = stripped.split()[0]
            if not target or target.startswith(("http://", "https://", "mailto:", "tel:", "data:", "#")):
                continue
            relative = target.split("#", 1)[0]
            if not relative:
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), relative))
            if resolved not in snapshot:
                broken.append(f"{path}: {target}")
    return tuple(broken)


def _global_rules_state(text: str, docs_body: str, general: str) -> tuple[bool, int]:
    expected = f"{BLOCK_BEGIN}\n{docs_body}\n{BLOCK_END}\n"
    copies = text.count(general.rstrip("\n"))
    return text == expected, copies


def _user_content_preserved(empty_home: Path, source: Path, docs_body: str) -> bool:
    rules = empty_home / GLOBAL_RULES_PATH
    rules.parent.mkdir(parents=True, exist_ok=True)
    before = "# User-owned\n\nkeep-before\n"
    after = "\n# User trailing\nkeep-after\n"
    rules.write_text(before, encoding="utf-8")
    _run_installer(source, empty_home)
    first = rules.read_text(encoding="utf-8")
    rules.write_text(first + after, encoding="utf-8")
    _run_installer(source, empty_home)
    text = rules.read_text(encoding="utf-8")
    if text.count(BLOCK_BEGIN) != 1 or text.count(BLOCK_END) != 1:
        return False
    start = text.index(BLOCK_BEGIN)
    stop = text.index(BLOCK_END) + len(BLOCK_END)
    return (
        text.count("keep-before") == 1
        and text.count("keep-after") == 1
        and text[:start].rstrip("\n") == before.rstrip("\n")
        and text[stop:].lstrip("\n") == after.lstrip("\n")
        and text[start:stop].split("\n", 1)[1].rsplit("\n", 1)[0] == docs_body
    )


def _source_revision(root: Path) -> str:
    if not (root / ".git").exists():
        return "unknown"
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - Use the checkout's Git on PATH.
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else "unknown"


def measure(root: Path = ROOT) -> Measurement:
    """Install OpenCode in a disposable home and inventory the result deterministically."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        source = base / "src"
        _copy_source(root, source)
        _, expected_categories = _expected_layout(source)

        empty_home = base / "empty"
        empty_home.mkdir()
        _run_installer(source, empty_home)
        first = _snapshot(empty_home)
        _run_installer(source, empty_home)
        second = _snapshot(empty_home)

        actual_categories = _measure_categories(first)
        expected_paths = {entry.path for category in expected_categories.values() for entry in category.files}
        actual_paths = {entry.path for category in actual_categories.values() for entry in category.files}
        missing = tuple(sorted(expected_paths - actual_paths))
        unexpected = tuple(sorted(actual_paths - expected_paths))
        expected_files = {entry.path: entry for category in expected_categories.values() for entry in category.files}
        actual_files = {entry.path: entry for category in actual_categories.values() for entry in category.files}
        changed_files = tuple(
            sorted(path for path in expected_paths & actual_paths if expected_files[path] != actual_files[path])
        )

        docs = sorted(path for path in (source / "docs").glob("*.md") if path.is_file())
        docs_body = "\n\n".join(path.read_text(encoding="utf-8").rstrip("\n") for path in docs)
        general_path = source / "docs" / "general-guidelines.md"
        global_text = first.get(GLOBAL_RULES_PATH, b"").decode("utf-8", errors="replace")
        if general_path.is_file():
            general = general_path.read_text(encoding="utf-8")
            complete, copies = _global_rules_state(global_text, docs_body, general)
        else:
            complete, copies = False, 0
        preserved = _user_content_preserved(base / "user", source, docs_body)

        checks = Checks(
            general_guidelines_copies=copies,
            global_rules_complete=complete,
            missing_files=missing,
            unexpected_files=unexpected,
            changed_files=changed_files,
            broken_references=_broken_references(first),
            repeat_install_identical=first == second,
            user_content_preserved=preserved,
        )
        return Measurement(
            source_revision=_source_revision(root),
            fixture_digest=_fixture_digest(source),
            skill_metadata_method=SKILL_METADATA_METHOD,
            categories=actual_categories,
            checks=checks,
        )


def _measure_categories(snapshot: dict[str, bytes]) -> dict[str, CategoryMetric]:
    rules = snapshot.get(GLOBAL_RULES_PATH)
    global_entries = [] if rules is None else [(GLOBAL_RULES_PATH, rules)]
    command_entries = [(path, data) for path, data in snapshot.items() if path.startswith(f"{COMMAND_DIR}/")]
    skill_entries = [(path, data) for path, data in snapshot.items() if path.startswith(f"{SKILL_DIR}/")]
    metadata: list[tuple[str, bytes]] = []
    for path, data in skill_entries:
        if not path.endswith("/SKILL.md"):
            continue
        text = data.decode("utf-8", errors="replace")
        frontmatter = _frontmatter(text)
        name = frontmatter.get("name", "").strip("'\"")
        description = frontmatter.get("description", "").strip("'\"")
        if name and description and _skill_is_advertised(text):
            metadata.append((f"{path}#metadata", f"{name}\n{description}\n".encode()))
    return {
        "global_rules": _category("installed", global_entries),
        "project_rules": CategoryMetric("not_distributed", (), 0),
        "skill_metadata": _category(SKILL_METADATA_KIND, metadata),
        "rule_examples": _category(
            "installed_on_demand",
            [(path, data) for path, data in snapshot.items() if path.startswith(f"{EXAMPLE_DIR}/")],
        ),
        "commands": _category("installed_on_demand", command_entries),
        "skill_resources": _category("installed_on_demand", skill_entries),
    }


def _case_ids(root: Path, cases_dir: Path | None = None) -> tuple[str, ...]:
    directory = cases_dir or root / "benchmarks" / "cases"
    if not directory.is_dir():
        return ()
    return tuple(sorted(path.parent.name for path in directory.glob("*/case.json")))


def _default_policy(root: Path, budgets: dict[str, int]) -> Policy:
    cases = _case_ids(root)
    if not cases:
        _fail("benchmarks/cases must contain case.json files")
    live = LivePolicy(
        repetitions=int(DEFAULT_LIVE["repetitions"]),
        startup_growth_percent=float(DEFAULT_LIVE["startup_growth_percent"]),
        startup_growth_tokens=int(DEFAULT_LIVE["startup_growth_tokens"]),
        min_pass_repetitions=int(DEFAULT_LIVE["min_pass_repetitions"]),
        release_max_age_days=int(DEFAULT_LIVE["release_max_age_days"]),
        missing_run_days=int(DEFAULT_LIVE["missing_run_days"]),
        required_cases=cases,
    )
    vendor = VendorLimit(
        verified_version=str(DEFAULT_VENDOR_LIMITS["verified_version"]),
        max_global_rules_bytes=None,
        recorded_violation_bytes=None,
        scope=str(DEFAULT_VENDOR_LIMITS["scope"]),
    )
    return Policy(blocking_categories=BLOCKING_CATEGORIES, budgets=budgets, vendor_limits=vendor, live=live)


def policy_weakenings(old: Policy, new: Policy) -> list[str]:
    """Describe any budget, threshold, limit, or case-inventory weakening."""
    changes: list[str] = []
    removed = [category for category in old.blocking_categories if category not in new.blocking_categories]
    if removed:
        changes.append(f"blocking categories removed: {', '.join(removed)}")
    for category, previous in old.budgets.items():
        current = new.budgets.get(category)
        if current is not None and current > previous:
            changes.append(f"budget increased for {category}: {previous} -> {current}")
    old_limit = old.vendor_limits.max_global_rules_bytes
    new_limit = new.vendor_limits.max_global_rules_bytes
    if old_limit is not None and (new_limit is None or new_limit > old_limit):
        changes.append(f"vendor limit weakened for global_rules: {old_limit} -> {new_limit}")
    old_live, new_live = old.live, new.live
    changes.extend(
        f"live threshold weakened for {name}"
        for name in ("repetitions", "min_pass_repetitions")
        if getattr(new_live, name) < getattr(old_live, name)
    )
    changes.extend(
        f"live threshold weakened for {name}"
        for name in ("startup_growth_percent", "startup_growth_tokens", "release_max_age_days", "missing_run_days")
        if getattr(new_live, name) > getattr(old_live, name)
    )
    removed_cases = sorted(set(old_live.required_cases) - set(new_live.required_cases))
    if removed_cases:
        changes.append(f"required live cases removed: {', '.join(removed_cases)}")
    return changes


def approval_path(approvals_dir: Path, policy: Policy) -> Path:
    """Return the approval record path for a policy digest."""
    return approvals_dir / f"{policy.digest()}.json"


def approval_present(approvals_dir: Path, policy: Policy) -> bool:
    """Return whether a valid approval exists for the policy digest."""
    path = approval_path(approvals_dir, policy)
    if not path.is_file():
        return False
    try:
        obj = _read_json(path)
    except BaselineError:
        return False
    return (
        obj.get("policy_digest") == policy.digest()
        and _string(obj.get("reason"), "approval.reason").strip() != ""
        and _string(obj.get("evidence"), "approval.evidence").strip() != ""
    )


def _write_approval(approvals_dir: Path, policy: Policy, reason: str, evidence: str) -> None:
    _write_json(
        approval_path(approvals_dir, policy),
        {
            "policy_digest": policy.digest(),
            "affected_agents": [AGENT],
            "reason": reason,
            "evidence": evidence,
        },
    )


def _clean_measurement(measurement: Measurement) -> list[str]:
    problems: list[str] = []
    checks = measurement.checks
    for code, values in (
        ("missing_file", checks.missing_files),
        ("unexpected_file", checks.unexpected_files),
        ("changed_file", checks.changed_files),
        ("broken_reference", checks.broken_references),
    ):
        problems.extend(f"{code}: {value}" for value in values)
    if checks.general_guidelines_copies != 1:
        problems.append(f"required_content_count: general-guidelines.md copies={checks.general_guidelines_copies}")
    if not checks.global_rules_complete:
        problems.append(
            "required_content_missing: installed global rules do not match the complete source concatenation"
        )
    if not checks.repeat_install_identical:
        problems.append("repeat_install_changed: second installation differs from the first")
    if not checks.user_content_preserved:
        problems.append("user_content_changed: user-owned rules content was not preserved")
    return problems


def _file_map(category: CategoryMetric) -> dict[str, FileMetric]:
    return {entry.path: entry for entry in category.files}


def _deltas(current: Measurement, reference: Reference) -> dict[str, JsonObject]:
    result: dict[str, JsonObject] = {}
    for name in CATEGORIES:
        now = current.categories[name]
        before = reference.categories[name]
        if name == "skill_metadata" and current.skill_metadata_method != reference.skill_metadata_method:
            result[name] = {
                "bytes_before": before.size,
                "bytes_after": now.size,
                "bytes_delta": 0,
                "added": [],
                "removed": [],
                "changed": [],
                "accounting_before": reference.skill_metadata_method,
                "accounting_after": current.skill_metadata_method,
                "comparable": False,
            }
            continue
        now_files, before_files = _file_map(now), _file_map(before)
        paths = sorted(set(now_files) | set(before_files))
        added: list[str] = []
        removed: list[str] = []
        changed: list[str] = []
        for path in paths:
            if path not in before_files:
                added.append(path)
            elif path not in now_files:
                removed.append(path)
            elif now_files[path] != before_files[path]:
                changed.append(path)
        result[name] = {
            "bytes_before": before.size,
            "bytes_after": now.size,
            "bytes_delta": now.size - before.size,
            "added": added,
            "removed": removed,
            "changed": changed,
            "comparable": True,
        }
    return result


def _budget_violations(measurement: Measurement, policy: Policy, source: str) -> list[JsonObject]:
    violations: list[JsonObject] = []
    for category in policy.blocking_categories:
        actual = measurement.categories[category].size
        budget = policy.budgets[category]
        if actual > budget:
            violations.append(
                {
                    "code": "budget_exceeded",
                    "target": f"{AGENT}.{category}",
                    "message": f"{source} budget {budget} bytes exceeded by {actual} bytes ({actual - budget} over)",
                    "previous": budget,
                    "current": actual,
                }
            )
    limit = policy.vendor_limits.max_global_rules_bytes
    if limit is not None:
        actual = measurement.categories["global_rules"].size
        if actual > limit:
            recorded = policy.vendor_limits.recorded_violation_bytes
            if recorded is None:
                violations.append(
                    {
                        "code": "vendor_limit_exceeded",
                        "target": f"{AGENT}.global_rules",
                        "message": f"verified vendor limit {limit} bytes exceeded by {actual} bytes",
                        "previous": limit,
                        "current": actual,
                    }
                )
            elif actual > recorded:
                violations.append(
                    {
                        "code": "vendor_limit_worsened",
                        "target": f"{AGENT}.global_rules",
                        "message": f"recorded vendor violation worsened: {recorded} -> {actual} bytes",
                        "previous": recorded,
                        "current": actual,
                    }
                )
    return violations


def _measurement_violations(measurement: Measurement) -> list[JsonObject]:
    return [
        {"code": "measurement_invalid", "target": f"{AGENT}.measurement", "message": message}
        for message in _clean_measurement(measurement)
    ]


def _git_show(root: Path, revision: str, relative: str) -> str | None:
    result = subprocess.run(  # noqa: S603 - Fixed Git query with an explicit revision and path.
        ["git", "show", f"{revision}:{relative}"],  # noqa: S607 - Use the checkout's Git on PATH.
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def _git_commit(root: Path, revision: str) -> str | None:
    result = subprocess.run(  # noqa: S603 - Fixed Git revision lookup.
        ["git", "rev-parse", "--verify", f"{revision}^{{commit}}"],  # noqa: S607 - Use checkout Git.
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 and result.stdout.strip() else None


def _comparison_objects(
    root: Path,
    comparison_ref: str,
    reference_path: Path,
    policy_path: Path,
) -> tuple[str, Reference | None, Policy | None]:
    commit = _git_commit(root, comparison_ref)
    if commit is None:
        _fail(f"comparison revision is unavailable: {comparison_ref}")
    try:
        reference_relative = reference_path.resolve().relative_to(root.resolve()).as_posix()
        policy_relative = policy_path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        msg = "comparison files must be inside the repository root"
        raise BaselineError(msg) from exc
    reference_text = _git_show(root, commit, reference_relative)
    policy_text = _git_show(root, commit, policy_relative)
    if reference_text is None and policy_text is None:
        return commit, None, None
    if reference_text is None or policy_text is None:
        _fail(f"comparison revision {comparison_ref} has incomplete baseline files")
    try:
        reference_obj: object = json.loads(reference_text)
        policy_obj: object = json.loads(policy_text)
    except json.JSONDecodeError as exc:
        msg = f"comparison revision has invalid JSON: {exc}"
        raise BaselineError(msg) from exc
    return commit, parse_reference(reference_obj), parse_policy(policy_obj)


def evaluate(
    measurement: Measurement,
    reference: Reference,
    policy: Policy,
    *,
    base_policy: Policy | None = None,
    approved_weakening: bool = False,
    cases_dir: Path | None = None,
) -> tuple[list[JsonObject], dict[str, JsonObject], list[str]]:
    """Return violations, deltas, and non-blocking informational messages."""
    violations = _measurement_violations(measurement)
    violations.extend(_budget_violations(measurement, policy, "current policy"))
    if base_policy is not None:
        skipped: set[str] = set()
        if approved_weakening:
            skipped = {
                category
                for category in policy.blocking_categories
                if category in base_policy.budgets and policy.budgets[category] > base_policy.budgets[category]
            }
        if skipped:
            temp_policy = Policy(
                blocking_categories=tuple(c for c in base_policy.blocking_categories if c not in skipped),
                budgets={k: v for k, v in base_policy.budgets.items() if k not in skipped},
                vendor_limits=base_policy.vendor_limits,
                live=base_policy.live,
            )
            violations.extend(_budget_violations(measurement, temp_policy, "comparison policy"))
        else:
            violations.extend(_budget_violations(measurement, base_policy, "comparison policy"))
    resolved_cases = cases_dir or ROOT / "benchmarks" / "cases"
    current_cases = set(_case_ids(ROOT, resolved_cases))
    required_cases = set(policy.live.required_cases)
    if current_cases != required_cases:
        missing = sorted(required_cases - current_cases)
        extra = sorted(current_cases - required_cases)
        violations.append(
            {
                "code": "live_case_inventory_changed",
                "target": f"{AGENT}.live.cases",
                "message": f"live cases do not match policy; missing={missing}, extra={extra}",
            }
        )
    info: list[str] = []
    if measurement.skill_metadata_method != reference.skill_metadata_method:
        info.append(
            "skill_metadata accounting changed from "
            f"{reference.skill_metadata_method} to {measurement.skill_metadata_method}; "
            "counts are not directly comparable"
        )
    return violations, _deltas(measurement, reference), info


def _delta_lines(deltas: object) -> list[str]:
    if not isinstance(deltas, dict):
        return []
    lines = [
        "## Category deltas",
        "",
        "| Category | Before | After | Delta | Added | Removed | Changed |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name in CATEGORIES:
        entry = deltas.get(name)
        if isinstance(entry, dict):
            if entry.get("comparable") is False:
                lines.append(
                    f"| {name} | {entry['bytes_before']} | {entry['bytes_after']} | not comparable | — | — | — |"
                )
                continue
            lines.append(
                f"| {name} | {entry['bytes_before']} | {entry['bytes_after']} | {entry['bytes_delta']:+d} | "
                f"{len(entry['added'])} | {len(entry['removed'])} | {len(entry['changed'])} |"
            )
    lines.append("")
    for name in CATEGORIES:
        entry = deltas.get(name)
        if not isinstance(entry, dict):
            continue
        for label in ("added", "removed", "changed"):
            values = entry[label]
            if isinstance(values, list) and values:
                lines.append(f"- **{name} {label}:** " + ", ".join(f"`{value}`" for value in values))
    return [*lines, ""]


def _case_lines(value: object) -> list[str]:
    if not isinstance(value, dict):
        return []
    cases = value.get("cases")
    if not isinstance(cases, list):
        return []
    names = ", ".join(str(case) for case in cases)
    return [f"- Live cases ({len(cases)}): {names or 'none'}"]


def _report_markdown(report: JsonObject) -> str:
    status = str(report.get("status", "failed")).upper()
    measurement = report.get("measurement")
    method = measurement.get("skill_metadata_method", "unavailable") if isinstance(measurement, dict) else "unavailable"
    lines = [
        f"# OpenCode baseline report — {status}",
        "",
        "- Agent: OpenCode",
        "- Deferred agents: Claude Code, Codex, Pi",
        f"- Commit: `{report.get('commit') or 'unknown'}`",
        f"- Comparison revision: `{report.get('comparison_revision') or 'not requested'}`",
        f"- Workflow run: {report.get('run_url') or 'local'}",
        f"- Skill metadata accounting: `{method}`",
        *_case_lines(report.get("live_cases")),
        "",
        *_delta_lines(report.get("deltas")),
        "## Policy violations",
        "",
    ]
    violations = report.get("violations")
    if isinstance(violations, list) and violations:
        lines.extend(
            f"- **{item['code']}** ({item['target']}): {item['message']}"
            for item in violations
            if isinstance(item, dict)
        )
    else:
        lines.append("None.")
    missing = report.get("missing_evidence")
    lines.extend(["", "## Missing evidence", ""])
    if isinstance(missing, list) and missing:
        lines.extend(f"- {item}" for item in missing)
    else:
        lines.append("None.")
    lines.append("")
    return "\n".join(lines)


def _write_reports(
    report: JsonObject,
    json_path: Path | None,
    markdown_path: Path | None,
) -> None:
    if json_path is not None:
        _write_json(json_path, report)
    if markdown_path is not None:
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(_report_markdown(report), encoding="utf-8")


def check(
    root: Path = ROOT,
    *,
    reference_path: Path | None = None,
    policy_path: Path | None = None,
    approvals_dir: Path | None = None,
    measurement: Measurement | None = None,
    comparison_ref: str | None = None,
    commit: str = "",
    run_url: str = "",
    report_json: Path | None = None,
    report_markdown: Path | None = None,
) -> int:
    """Evaluate a measurement against approved policy and an optional comparison revision."""
    reference_file = reference_path or root / "benchmarks" / "reference.json"
    policy_file = policy_path or root / "benchmarks" / "policy.json"
    approvals = approvals_dir or root / "benchmarks" / "approvals"
    live_cases = list(_case_ids(root, root / "benchmarks" / "cases"))
    report: JsonObject = {
        "schema_version": SCHEMA_VERSION,
        "agent": AGENT,
        "agents": AGENT_STATUS,
        "status": "failed",
        "commit": commit or _source_revision(root),
        "comparison_revision": None,
        "run_url": run_url,
        "live_cases": {"count": len(live_cases), "cases": live_cases},
        "deltas": {},
        "violations": [],
        "missing_evidence": [
            "startup_tokens and token_usage (live OpenCode sessions)",
            "rule_discovery and adherence (live OpenCode sessions)",
        ],
    }
    try:
        current_measurement = measurement or measure(root)
        reference = load_reference(reference_file)
        policy = load_policy(policy_file)
        base_policy: Policy | None = None
        approved_weakening = False
        if comparison_ref:
            commit_id, _, base_policy = _comparison_objects(root, comparison_ref, reference_file, policy_file)
            report["comparison_revision"] = commit_id
        weakening: list[str] = []
        if base_policy is not None:
            weakening = policy_weakenings(base_policy, policy)
            if weakening:
                approved_weakening = approval_present(approvals, policy)
                if not approved_weakening:
                    report["violations"] = [
                        {
                            "code": "policy_change_unapproved",
                            "target": f"{AGENT}.policy",
                            "message": "; ".join(weakening)
                            + "; run the protected baseline approval workflow before accepting weaker checks",
                        }
                    ]
        violations, deltas, info = evaluate(
            current_measurement,
            reference,
            policy,
            base_policy=base_policy,
            approved_weakening=approved_weakening,
            cases_dir=root / "benchmarks" / "cases",
        )
        existing = report["violations"]
        if isinstance(existing, list):
            violations = [*existing, *violations]
        report.update(
            {
                "status": "passed" if not violations else "failed",
                "measurement": current_measurement.to_obj(),
                "deltas": deltas,
                "violations": violations,
                "info": info,
            }
        )
    except BaselineError as exc:
        report["violations"] = [{"code": "baseline_invalid", "target": f"{AGENT}.baseline", "message": str(exc)}]
    _write_reports(report, report_json, report_markdown)
    print(_report_markdown(report))
    return 0 if report["status"] == "passed" else 1


def candidate(
    root: Path = ROOT,
    *,
    reason: str,
    evidence: str,
    allow_policy_change: bool = False,
) -> tuple[Reference, Policy]:
    """Create an explicit reference/policy candidate from the current tree."""
    if not reason.strip() or not evidence.strip():
        _fail("a candidate reference requires a non-empty reason and evidence")
    measurement = measure(root)
    problems = _clean_measurement(measurement)
    if problems:
        _fail("cannot create a reference from an invalid measurement: " + "; ".join(problems))
    reference_file = root / "benchmarks" / "reference.json"
    policy_file = root / "benchmarks" / "policy.json"
    approvals = root / "benchmarks" / "approvals"
    budgets = {category: measurement.categories[category].size for category in BLOCKING_CATEGORIES}
    existing_policy = load_policy(policy_file) if policy_file.is_file() else None
    if existing_policy is None:
        policy = _default_policy(root, budgets)
    else:
        policy = Policy(
            blocking_categories=BLOCKING_CATEGORIES,
            budgets=budgets,
            vendor_limits=existing_policy.vendor_limits,
            live=LivePolicy(
                repetitions=existing_policy.live.repetitions,
                startup_growth_percent=existing_policy.live.startup_growth_percent,
                startup_growth_tokens=existing_policy.live.startup_growth_tokens,
                min_pass_repetitions=existing_policy.live.min_pass_repetitions,
                release_max_age_days=existing_policy.live.release_max_age_days,
                missing_run_days=existing_policy.live.missing_run_days,
                required_cases=_case_ids(root),
            ),
        )
    weakenings = policy_weakenings(existing_policy, policy) if existing_policy else []
    if weakenings and not allow_policy_change:
        _fail(
            "candidate weakens policy: "
            + "; ".join(weakenings)
            + "; use the protected approval workflow with --approve-policy-change"
        )
    path_set = sorted(entry.path for category in measurement.categories.values() for entry in category.files)
    reference = Reference(
        source_revision=measurement.source_revision,
        fixture_digest=measurement.fixture_digest,
        skill_metadata_method=measurement.skill_metadata_method,
        expected_files=tuple(path_set),
        categories=measurement.categories,
        reason=reason,
        evidence=evidence,
    )
    _write_json(reference_file, reference.to_obj())
    _write_json(policy_file, policy.to_obj())
    if weakenings and allow_policy_change:
        _write_approval(approvals, policy, reason, evidence)
    return reference, policy


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Measure and verify the OpenCode baseline.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    measure_parser = subparsers.add_parser("measure", help="emit a deterministic offline measurement")
    measure_parser.add_argument("--root", type=Path, default=ROOT)
    measure_parser.add_argument("--output", type=Path)

    check_parser = subparsers.add_parser("check", help="compare current installation with policy and reference")
    check_parser.add_argument("--root", type=Path, default=ROOT)
    check_parser.add_argument("--reference", type=Path)
    check_parser.add_argument("--policy", type=Path)
    check_parser.add_argument("--measurement", type=Path)
    check_parser.add_argument("--comparison-ref")
    check_parser.add_argument("--commit", default="")
    check_parser.add_argument("--run-url", default="")
    check_parser.add_argument("--report-json", type=Path)
    check_parser.add_argument("--report-markdown", type=Path)

    candidate_parser = subparsers.add_parser("candidate", help="write a reviewed baseline candidate")
    candidate_parser.add_argument("--root", type=Path, default=ROOT)
    candidate_parser.add_argument("--reason", required=True)
    candidate_parser.add_argument("--evidence", required=True)
    candidate_parser.add_argument("--approve-policy-change", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the requested baseline operation."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "measure":
            measured = measure(args.root)
            rendered = json.dumps(measured.to_obj(), indent=2, sort_keys=True) + "\n"
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(rendered, encoding="utf-8")
            else:
                print(rendered, end="")
            return 0
        if args.command == "candidate":
            reference, policy = candidate(
                args.root,
                reason=args.reason,
                evidence=args.evidence,
                allow_policy_change=args.approve_policy_change,
            )
            print(f"reference: {reference.source_revision}")
            print("budgets: " + ", ".join(f"{key}={value}" for key, value in policy.budgets.items()))
            return 0
        selected_measurement: Measurement | None = None
        if args.measurement:
            try:
                selected_measurement = parse_measurement(_read_json(args.measurement))
            except BaselineError as exc:
                report: JsonObject = {
                    "schema_version": SCHEMA_VERSION,
                    "agent": AGENT,
                    "status": "failed",
                    "commit": args.commit,
                    "comparison_revision": None,
                    "run_url": args.run_url,
                    "deltas": {},
                    "violations": [
                        {
                            "code": "measurement_invalid",
                            "target": f"{AGENT}.measurement",
                            "message": str(exc),
                        }
                    ],
                    "missing_evidence": [],
                }
                _write_reports(report, args.report_json, args.report_markdown)
                print(_report_markdown(report))
                return 1
        return check(
            args.root,
            reference_path=args.reference,
            policy_path=args.policy,
            measurement=selected_measurement,
            comparison_ref=args.comparison_ref,
            commit=args.commit,
            run_url=args.run_url,
            report_json=args.report_json,
            report_markdown=args.report_markdown,
        )
    except BaselineError as exc:
        print(f"baseline error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
