#!/usr/bin/env python3
"""Cut a release by pushing one confirmed annotated tag to origin."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from scripts.release_version import is_release_version, suggest_version

REPO_ROOT = Path(__file__).resolve().parent
MAIN_REF = "refs/heads/main"
TAG_REF_PREFIX = "refs/tags/"


class ReleaseError(Exception):
    """A release preflight or Git operation failed."""


def git(*args: str) -> str:
    """Run Git at the repository root and surface failures as release errors."""
    result = subprocess.run(  # noqa: S603 - Git arguments never pass through a shell.
        ["git", *args],  # noqa: S607 - Use the maintainer's Git on PATH.
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        details = result.stderr.strip() or f"exit status {result.returncode}"
        msg = f"git {args[0]} failed: {details}"
        raise ReleaseError(msg)
    return result.stdout.strip()


def origin_refs(*patterns: str) -> dict[str, str]:
    """Fetch matching ref names and object IDs directly from origin."""
    refs: dict[str, str] = {}
    for line in git("ls-remote", "--refs", "origin", *patterns).splitlines():
        object_id, ref = line.split("\t", 1)
        refs[ref] = object_id
    return refs


def prompt_version() -> str:
    """Suggest the next stable patch and let the maintainer override it."""
    tags = (
        ref.removeprefix(TAG_REF_PREFIX) for ref in origin_refs(f"{TAG_REF_PREFIX}v*") if ref.startswith(TAG_REF_PREFIX)
    )
    latest, suggested = suggest_version(tags)
    print(f"Latest stable tag on origin: {latest or 'none'}")
    return input(f"Release version [{suggested}]: ").strip() or suggested


def validate_version(version: str) -> str:
    """Check release syntax and return a valid fully qualified Git tag ref."""
    if not is_release_version(version):
        msg = f"Invalid version {version!r}; expected a tag like v1.2.3."
        raise ReleaseError(msg)
    tag_ref = f"{TAG_REF_PREFIX}{version}"
    try:
        git("check-ref-format", tag_ref)
    except ReleaseError as error:
        msg = f"Invalid version {version!r}; not a valid Git tag."
        raise ReleaseError(msg) from error
    return tag_ref


def release_candidate(version: str, tag_ref: str) -> str:
    """Return the clean commit shared by local and remote main if the tag is free."""
    if git("branch", "--show-current") != "main":
        msg = "Run this from the main branch."
        raise ReleaseError(msg)
    if git("status", "--porcelain", "--untracked-files=all"):
        msg = "Release requires a clean working tree."
        raise ReleaseError(msg)
    if git("tag", "--list", version):
        msg = f"Tag {version} already exists locally."
        raise ReleaseError(msg)

    commit = git("rev-parse", "--verify", "HEAD")
    # Read origin directly; the local tracking ref may be stale.
    remote_refs = origin_refs(MAIN_REF, tag_ref)
    if tag_ref in remote_refs:
        msg = f"Tag {version} already exists on origin."
        raise ReleaseError(msg)
    if MAIN_REF not in remote_refs:
        msg = "origin/main is missing."
        raise ReleaseError(msg)
    if remote_refs[MAIN_REF] != commit:
        msg = "Local main does not match origin/main. Sync it before releasing."
        raise ReleaseError(msg)
    return commit


def cut_release() -> None:
    """Recheck the confirmed commit before creating and pushing a single tag."""
    version = prompt_version()
    tag_ref = validate_version(version)
    commit = release_candidate(version, tag_ref)
    print(f"{version} -> {commit} (origin/main)")
    confirmation = input("Create and push this tag to origin? [y/N] ").strip().lower()
    if confirmation not in {"y", "yes"}:
        print("Cancelled. No tag was created.")
        return

    if release_candidate(version, tag_ref) != commit:
        msg = "The release candidate changed. Run the command again."
        raise ReleaseError(msg)
    git("tag", "--annotate", "--message", f"Release {version}", version, commit)
    try:
        git("push", "--no-follow-tags", "origin", tag_ref)
    except (ReleaseError, OSError) as error:
        msg = f"{error}\nLocal tag {version} was kept. Check origin before retrying the push."
        raise ReleaseError(msg) from error
    print(f"Pushed {version}. The GitHub Actions release workflow now builds and publishes it.")


def main() -> int:
    """Translate release errors and interruptions to command exit codes."""
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        cut_release()
    except (ReleaseError, OSError) as error:
        print(f"Release stopped: {error}", file=sys.stderr)
        return 1
    except EOFError:
        print("\nRelease stopped: input ended.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nRelease interrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
