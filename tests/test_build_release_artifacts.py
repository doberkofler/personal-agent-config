"""Tests for the internal release artifact builder.

The script builds from ``git archive HEAD``, so these tests exercise the real
release path against the repository checkout without writing into it.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from typing import override

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = REPO_ROOT / "scripts" / "build-release-artifacts.py"
VERSION = "v0.0.0-test"


def build_artifacts(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the builder against the checkout and preserve its exit status."""
    return subprocess.run(  # noqa: S603 - Only invoke the repository's builder.
        [sys.executable, str(BUILD_SCRIPT), *args],
        cwd=str(REPO_ROOT),
        check=False,
        capture_output=True,
        text=True,
    )


class BuildReleaseArtifactsTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.output = Path(self._tmp.name)

    def test_build_produces_archive_and_checksum(self) -> None:
        result = build_artifacts("--version", VERSION, "--output", str(self.output))
        self.assertEqual(0, result.returncode, result.stderr)

        archive = self.output / f"personal-agent-config-{VERSION}.tar.gz"
        checksums = self.output / "SHA256SUMS"
        self.assertTrue(archive.is_file())
        self.assertTrue(checksums.is_file())

        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertIn(digest, result.stdout)
        self.assertEqual(f"{digest}  {archive.name}\n", checksums.read_text(encoding="utf-8"))

    def test_archive_contains_tracked_content_at_release_root(self) -> None:
        result = build_artifacts("--version", VERSION, "--output", str(self.output))
        self.assertEqual(0, result.returncode, result.stderr)
        archive = self.output / f"personal-agent-config-{VERSION}.tar.gz"

        with tarfile.open(archive, "r:gz") as tar:
            names = set(tar.getnames())

        prefix = f"personal-agent-config-{VERSION}/"
        self.assertIn(prefix + "sync_ai_rules.py", names)
        self.assertIn(prefix + "docs/lint-rules.md", names)
        self.assertIn(prefix + "LICENSE", names)
        # The tracked plan is marked export-ignore in .gitattributes.
        self.assertNotIn(prefix + "todo.md", names)

    def test_invalid_version_is_rejected(self) -> None:
        result = build_artifacts("--version", "1.0.0", "--output", str(self.output))
        self.assertNotEqual(0, result.returncode)
        self.assertIn("invalid version", result.stderr)


if __name__ == "__main__":
    unittest.main()
