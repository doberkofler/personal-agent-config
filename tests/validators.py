"""Repository-standard validators shared by the test suite and CI.

Each ``*_errors`` function returns a list of human-readable problems. An empty
list means the repository satisfies that standard. The validators only inspect
tracked Markdown, so temporary untracked files never affect CI.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

_FRONTMATTER_DELIMITER = "---"
_KEY = re.compile(r"^([A-Za-z0-9_-]+):\s*(.*)$")
_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_HEADING = re.compile(r"^(#{1,6})\s")

DESCRIPTION_MAX_LENGTH = 1024


def tracked_markdown(root: Path = REPO_ROOT) -> list[Path]:
    """Return tracked Markdown paths, falling back to the working tree."""
    result = subprocess.run(
        ["git", "ls-files", "*.md"],  # noqa: S607 - Use the checkout's Git on PATH.
        cwd=str(root),
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        paths = []
        for line in result.stdout.splitlines():
            relative = Path(line)
            if not line.strip():
                continue
            if relative.parts[:2] == ("benchmarks", "cases") and "fixture" in relative.parts:
                continue
            paths.append(root / relative)
        return paths
    return sorted(
        p
        for p in root.rglob("*.md")
        if ".git" not in p.parts
        and not (p.relative_to(root).parts[:2] == ("benchmarks", "cases") and "fixture" in p.relative_to(root).parts)
    )


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, str]:
    """Parse simple ``key: value`` frontmatter, including folded values.

    Returns ``(None, text)`` when the document has no opening/closing delimiter.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_DELIMITER:
        return None, text
    closing = next(
        (i for i in range(1, len(lines)) if lines[i].strip() == _FRONTMATTER_DELIMITER),
        None,
    )
    if closing is None:
        return None, text
    data: dict[str, str] = {}
    key: str | None = None
    for line in lines[1:closing]:
        if not line.strip():
            continue
        if not line[0].isspace():
            match = _KEY.match(line)
            if match:
                key = match.group(1)
                data[key] = match.group(2).strip()
                continue
        if key is not None and line[0].isspace():
            data[key] = f"{data[key]} {line.strip()}".strip()
    return data, "\n".join(lines[closing + 1 :])


def strip_fenced_code(text: str) -> str:
    """Blank out fenced code blocks so links inside examples are ignored."""
    out: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            out.append("")
            continue
        out.append("" if in_fence else line)
    return "\n".join(out)


def _command_frontmatter_errors(rel: Path, data: dict[str, str], body: str) -> list[str]:
    errors: list[str] = []
    if not data.get("agent"):
        errors.append(f"{rel}: frontmatter is missing an 'agent'")
    if data.get("disable-model-invocation") != "true":
        errors.append(f"{rel}: command frontmatter is missing 'disable-model-invocation: true'")
    if "$ARGUMENTS" not in body:
        errors.append(f"{rel}: command body is missing '$ARGUMENTS'")
    return errors


def _skill_frontmatter_errors(rel: Path, data: dict[str, str]) -> list[str]:
    errors: list[str] = []
    expected = rel.parts[1]
    if data.get("name") != expected:
        errors.append(f"{rel}: frontmatter name {data.get('name')!r} must match directory {expected!r}")
    description = data.get("description", "").strip("'\"")
    if len(description) > DESCRIPTION_MAX_LENGTH:
        errors.append(f"{rel}: description is {len(description)} characters (limit {DESCRIPTION_MAX_LENGTH})")
    if data.get("disable-model-invocation") not in (None, "true"):
        errors.append(f"{rel}: 'disable-model-invocation' must be 'true' when present")
    return errors


def frontmatter_errors(root: Path = REPO_ROOT) -> list[str]:
    """Validate command and skill frontmatter."""
    errors: list[str] = []
    for path in tracked_markdown(root):
        rel = path.relative_to(root)
        is_command = rel.parent == Path("commands")
        is_skill = rel.parent.parent == Path("skills") and path.name == "SKILL.md"
        if not (is_command or is_skill):
            continue

        data, body = parse_frontmatter(path.read_text(encoding="utf-8"))
        if data is None:
            errors.append(f"{rel}: missing YAML frontmatter delimited by '---'")
            continue
        if not data.get("description"):
            errors.append(f"{rel}: frontmatter is missing a 'description'")

        if is_command:
            errors.extend(_command_frontmatter_errors(rel, data, body))
        else:
            errors.extend(_skill_frontmatter_errors(rel, data))
    return errors


def markdown_structure_errors(root: Path = REPO_ROOT) -> list[str]:
    """Validate encoding, line endings, code fences, and heading nesting."""
    errors: list[str] = []
    for path in tracked_markdown(root):
        rel = path.relative_to(root)
        raw = path.read_bytes()
        if b"\r\n" in raw:
            errors.append(f"{rel}: contains CRLF line endings")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            errors.append(f"{rel}: is not valid UTF-8")
            continue
        if not text.strip():
            errors.append(f"{rel}: is empty")
            continue
        if not text.endswith("\n"):
            errors.append(f"{rel}: does not end with a newline")

        fence_count = sum(1 for line in text.splitlines() if line.lstrip().startswith("```"))
        if fence_count % 2:
            errors.append(f"{rel}: has an unclosed fenced code block")

        errors.extend(_heading_errors(rel, text))
    return errors


def _heading_errors(rel: Path, text: str) -> list[str]:
    errors: list[str] = []
    previous_level = 0
    for number, line in enumerate(strip_fenced_code(text).splitlines(), start=1):
        match = _HEADING.match(line)
        if not match:
            continue
        level = len(match.group(1))
        if previous_level and level > previous_level + 1:
            errors.append(f"{rel}:{number}: heading jumps from h{previous_level} to h{level}")
        previous_level = level
    return errors


def internal_link_errors(root: Path = REPO_ROOT) -> list[str]:
    """Validate that repo-relative Markdown links resolve to existing paths."""
    errors: list[str] = []
    for path in tracked_markdown(root):
        rel = path.relative_to(root)
        text = strip_fenced_code(path.read_text(encoding="utf-8"))
        for raw_target in _LINK.findall(text):
            target = raw_target.strip()
            if not target:
                continue
            target = target.split()[0].strip("<>")
            if target.startswith(("http://", "https://", "mailto:", "#", "tel:", "data:")):
                continue
            relative = target.split("#", 1)[0]
            if not relative:
                continue
            if not (path.parent / relative).exists():
                errors.append(f"{rel}: link target does not exist: {target}")
    return errors


def _mentions(text: str, token: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(token)}(?![\w-])", text) is not None


def provenance_errors(root: Path = REPO_ROOT) -> list[str]:
    """Validate that every skill and document is accounted for in provenance."""
    errors: list[str] = []
    provenance = root / "PROVENANCE.md"
    if not provenance.is_file():
        return ["PROVENANCE.md is missing"]
    text = provenance.read_text(encoding="utf-8")

    skills = root / "skills"
    if skills.is_dir():
        for skill in sorted(skills.iterdir()):
            if not (skill / "SKILL.md").is_file():
                continue
            if not _mentions(text, skill.name):
                errors.append(f"PROVENANCE.md does not cover skill: {skill.name}")

    for directory, kind in (("docs", "document"), ("docs/rule-examples", "example"), ("commands", "command")):
        errors.extend(
            f"PROVENANCE.md does not cover {kind}: {path.name}"
            for path in sorted((root / directory).glob("*.md"))
            if not _mentions(text, path.name)
        )
    return errors


def distributed_files(root: Path = REPO_ROOT) -> list[Path]:
    """Return every rule, linked example, command and skill entry point."""
    files: list[Path] = []
    for pattern in ("docs/*.md", "docs/rule-examples/*.md", "commands/*.md"):
        files.extend(sorted(root.glob(pattern)))
    skills = root / "skills"
    if skills.is_dir():
        files.extend(skill / "SKILL.md" for skill in sorted(skills.iterdir()) if (skill / "SKILL.md").is_file())
    return files


def readme_index_errors(root: Path = REPO_ROOT) -> list[str]:
    """Validate that every distributed file is linked from the README index."""
    readme = root / "README.md"
    if not readme.is_file():
        return ["README.md is missing"]
    text = strip_fenced_code(readme.read_text(encoding="utf-8"))
    targets: set[Path] = set()
    for raw_target in _LINK.findall(text):
        target = raw_target.strip()
        if not target:
            continue
        target = target.split()[0].strip("<>")
        if target.startswith(("http://", "https://", "mailto:", "#", "tel:", "data:")):
            continue
        relative = target.split("#", 1)[0]
        if relative:
            targets.add((readme.parent / relative).resolve())
    return [
        f"README.md does not link distributed file: {path.relative_to(root)}"
        for path in distributed_files(root)
        if path.resolve() not in targets
    ]


def all_errors(root: Path = REPO_ROOT) -> dict[str, list[str]]:
    """Run every validator and return the non-empty result sets."""
    return {
        "frontmatter": frontmatter_errors(root),
        "markdown structure": markdown_structure_errors(root),
        "internal links": internal_link_errors(root),
        "provenance coverage": provenance_errors(root),
        "readme index": readme_index_errors(root),
    }
