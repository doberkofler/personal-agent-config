"""Isolated harness for exercising ``sync_ai_rules.py`` as a subprocess.

The installer resolves every target through ``Path.home()``. Running a copy of
the script with ``HOME`` pointed at a temporary directory therefore exercises
the real code path without touching the operator's home directory. The source
tree is also a temporary fixture, so tests never clone or pull.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_NAME = "sync_ai_rules.py"

# Mirror the target layout declared in sync_ai_rules.py.
RULE_PATHS = {
    "opencode": Path(".config/opencode/AGENTS.md"),
    "claude": Path(".claude/CLAUDE.md"),
    "codex": Path(".codex/AGENTS.md"),
    "pi": Path(".pi/agent/AGENTS.md"),
}
COMMAND_DIRS = {
    "opencode": Path(".config/opencode/commands"),
    "claude": Path(".claude/commands"),
    "codex": Path(".codex/prompts"),
    "pi": Path(".pi/agent/prompts"),
}
SKILL_DIRS = (
    Path(".agents/skills"),
    Path(".claude/skills"),
)

# Real-home paths the installer must never mutate during tests. The same set
# describes the managed layout under a temporary HOME.
REAL_HOME_TARGETS = (
    *RULE_PATHS.values(),
    *(path.parent / "rule-examples" for path in RULE_PATHS.values()),
    *COMMAND_DIRS.values(),
    *SKILL_DIRS,
    Path(".ai-rules"),
)
INSTALL_TARGETS = REAL_HOME_TARGETS


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root: Path, relatives: tuple[Path, ...]) -> dict[str, str]:
    """Hash every file under ``root / relative`` for change detection."""
    state: dict[str, str] = {}
    for relative in relatives:
        base = root / relative
        if not base.exists():
            continue
        state[str(relative)] = "<dir>" if base.is_dir() else _digest(base)
        if base.is_dir():
            for child in sorted(base.rglob("*")):
                if child.is_file():
                    state[str(child.relative_to(root))] = _digest(child)
    return state


class InstalledManifest(TypedDict):
    """Fields asserted by the installer integration tests."""

    version: int
    repo: str
    files: dict[str, dict[str, str]]
    blocks: dict[str, dict[str, str]]


class InstallerFixture:
    """A temporary source repository plus a temporary ``HOME``."""

    def __init__(self, root: Path) -> None:
        """Copy the entry point into a fresh source tree with an isolated home."""
        self.root = root
        self.src = root / "src"
        self.home = root / "home"
        self.src.mkdir(parents=True)
        self.home.mkdir(parents=True)
        shutil.copy2(REPO_ROOT / SCRIPT_NAME, self.src / SCRIPT_NAME)
        for directory in ("docs", "skills", "commands"):
            (self.src / directory).mkdir()

    # -- source mutation -------------------------------------------------
    def set_doc(self, name: str, text: str) -> None:
        """Create or replace a source rule."""
        (self.src / "docs" / name).write_text(text, encoding="utf-8")

    def remove_doc(self, name: str) -> None:
        """Delete a rule from the source tree."""
        (self.src / "docs" / name).unlink()

    def set_skill(self, name: str, files: dict[str, str]) -> None:
        """Replace an entire skill, including nested resources."""
        skill = self.src / "skills" / name
        if skill.exists():
            shutil.rmtree(skill)
        for relative, text in files.items():
            target = skill / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

    def remove_skill(self, name: str) -> None:
        """Remove a source skill and its resources."""
        shutil.rmtree(self.src / "skills" / name)

    def set_command(self, name: str, text: str) -> None:
        """Create or replace a source command."""
        (self.src / "commands" / name).write_text(text, encoding="utf-8")

    def remove_command(self, name: str) -> None:
        """Delete a command from the source tree."""
        (self.src / "commands" / name).unlink()

    # -- execution -------------------------------------------------------
    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        """Run the installer with all home-relative targets inside the fixture."""
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        env["USERPROFILE"] = str(self.home)
        for variable in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            env.pop(variable, None)
        return subprocess.run(  # noqa: S603 - Execute the fixture's installer with the test interpreter.
            [sys.executable, str(self.src / SCRIPT_NAME), *args],
            cwd=str(self.src),
            check=False,
            env=env,
            capture_output=True,
            text=True,
        )

    # -- installed paths -------------------------------------------------
    def rules(self, agent: str) -> Path:
        """Locate the installed global rules for an agent."""
        return self.home / RULE_PATHS[agent]

    def commands_dir(self, agent: str) -> Path:
        """Locate an agent's installed commands."""
        return self.home / COMMAND_DIRS[agent]

    def skill(self, directory: Path, name: str) -> Path:
        """Locate a skill in one of the shared installation directories."""
        return self.home / directory / name

    # -- manifest --------------------------------------------------------
    def manifest_file(self) -> Path:
        """Locate the fixture's installation record."""
        return self.home / ".ai-rules" / "manifest.json"

    def manifest(self) -> InstalledManifest:
        """Read the recorded fields independently of the production parser."""
        data: object = json.loads(self.manifest_file().read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            msg = "Expected an installation manifest object"
            raise TypeError(msg)
        return InstalledManifest(version=data["version"], repo=data["repo"], files=data["files"], blocks=data["blocks"])

    def backups_dir(self) -> Path:
        """Locate the fixture's backup directory."""
        return self.home / ".ai-rules" / "backups"

    def latest_backup(self) -> Path:
        """Find the last backup by its sortable directory name."""
        candidates = sorted(p for p in self.backups_dir().iterdir() if p.is_dir())
        return candidates[-1]
