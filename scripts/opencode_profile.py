"""Start a fresh OpenCode session with an explicitly selected set of initial rules."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from scripts.rule_delivery import check_request
from sync_ai_rules import block_body, doc_files, example_files, find_block, render_block, replace_block

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

ROOT = Path(__file__).resolve().parents[1]
GENERAL = "general-guidelines.md"
TS = "typescript-rules.md"
REACT = "react-rules.md"
SCOPES = {
    "general": (),
    "typescript": (TS,),
    "react": (TS, REACT),
    "mui": (TS, REACT, "mui-rules.md"),
    "lint": (TS, "lint-rules.md"),
    "sql": ("sql-plsql-rules.md",),
}
# OpenCode 2.6.7 skips oversized local instructions, including any personal text.
MAX_INSTRUCTION_BYTES = 512 * 1024


class ProfileError(Exception):
    """The selected session cannot safely use the installed configuration."""


def selected_rules(scopes: Sequence[str]) -> tuple[str, ...]:
    """Combine requested scopes in the same order as the default installation."""
    if not scopes or set(scopes).difference(SCOPES) or ("general" in scopes and len(scopes) != 1):
        msg = "choose general alone or one or more technical scopes"
        raise ProfileError(msg)
    return tuple(sorted({GENERAL, *(name for scope in scopes for name in SCOPES[scope])}))


def _render(config: Path, scopes: Sequence[str]) -> str:
    selected = selected_rules(scopes)
    docs = {path.name: path.read_text(encoding="utf-8").rstrip("\n") for path in doc_files(ROOT)}
    if set(docs) != {GENERAL, *(name for group in SCOPES.values() for name in group)}:
        msg = "unrecognized or missing standard; review the scope definitions"
        raise ProfileError(msg)
    original = (config / "AGENTS.md").read_bytes().decode("utf-8")
    normalized = original.replace("\r\n", "\n")
    if not find_block(normalized) or block_body(normalized) != "\n\n".join(docs.values()):
        msg = "installed OpenCode rules differ from this checkout; check synchronization"
        raise ProfileError(msg)
    if check_request([{"role": "system", "content": normalized}], docs, tuple(docs)):
        msg = "invalid or duplicate rule in the global instructions"
        raise ProfileError(msg)
    for example in example_files(ROOT):
        if (config / "rule-examples" / example.name).read_bytes() != example.read_bytes():
            msg = "installed rule examples differ from this checkout"
            raise ProfileError(msg)
    body = "\n\n".join(docs[name] for name in selected)
    omitted = [name.removesuffix("-rules.md") for name in docs if name not in selected]
    if omitted:
        body += (
            f"\n\n## Session scope\n\nOmitted standards: {', '.join(omitted)}.\n"
            "If any apply or scope is uncertain, stop before editing (including new files, patches and shell edits).\n"
            "Request a fresh session with the full rules."
        )
    result = replace_block(original, render_block(body))
    if len(result.encode("utf-8")) > MAX_INSTRUCTION_BYTES:
        msg = "profile exceeds the local OpenCode instruction file limit"
        raise ProfileError(msg)
    return result


@contextmanager
def profile_directory(config: Path, scopes: Sequence[str]) -> Iterator[Path]:
    """Keep the original settings and resources reachable without replacing the installed block."""
    content = _render(config, scopes)
    # A sibling keeps ../ references relative to the same parent. Do not copy
    # credentials or write through these links when building the profile.
    with tempfile.TemporaryDirectory(dir=config.parent, prefix=".opencode-profile-") as directory:
        profile = Path(directory).resolve()
        # Create this before adding links: a case-insensitive AGENTS.md alias
        # must fail on collision, never redirect a write to the real config.
        with (profile / "AGENTS.md").open("x", encoding="utf-8", newline="\n") as rules:
            rules.write(content)
        for entry in config.iterdir():
            if entry.name != "AGENTS.md":
                (profile / entry.name).symlink_to(entry.absolute(), target_is_directory=entry.is_dir())
        yield profile


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the TUI in the requested workspace without forwarding session or server flags."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="directory to open in a fresh session")
    parser.add_argument("scopes", nargs="+", choices=sorted(SCOPES), help="combine technical scopes or use general")
    parser.add_argument("--preview", action="store_true", help="check the profile and report its size without starting")
    args = parser.parse_args(argv)
    if not args.project.is_dir():
        parser.error("project must be an existing directory")
    parent = Path.home() / ".config"
    if (
        os.environ.get("OPENCODE_CONFIG_DIR")
        or os.environ.get("OPENCODE_TEST_HOME")
        or Path(os.environ.get("XDG_CONFIG_HOME") or parent) != parent
    ):
        parser.error("a profile requires the default global OpenCode configuration directory")
    try:
        with profile_directory(parent / "opencode", args.scopes) as profile:
            size = (profile / "AGENTS.md").stat().st_size
            sys.stderr.write(f"OpenCode AGENTS.md ({size:,} bytes): {', '.join(selected_rules(args.scopes))}\n")
            if args.preview:
                return 0
            # Resolve relative PATH entries before switching into the target project.
            executable = shutil.which("opencode")
            if not executable:
                parser.error("opencode is not on PATH")
            return subprocess.run(  # noqa: S603 - Fixed arguments and the installed CLI, no shell.
                [str(Path(executable).absolute()), "--standalone"],
                env={**os.environ, "OPENCODE_CONFIG_DIR": str(profile)},
                cwd=args.project,
                check=False,
            ).returncode
    except (OSError, UnicodeError, ProfileError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
