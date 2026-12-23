"""Verify the ``Verbatim`` skill claims in PROVENANCE.md against the pinned snapshot.

Routine tests compare local files with the committed snapshot hashes and do not
use the network. Run ``python -m tests.test_provenance_verbatim --online`` to
re-download the pinned upstream snapshot and verify those hashes against GitHub.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PROVENANCE = REPO_ROOT / "PROVENANCE.md"
SNAPSHOT_MANIFEST = REPO_ROOT / "tests/upstream_snapshot.json"
REPOSITORY = "https://github.com/mattpocock/skills"
SNAPSHOT_URL = "https://codeload.github.com/mattpocock/skills/tar.gz/{sha}"

_VERBATIM_LINK = re.compile(
    r"\[(?P<name>[^\]]+)\]\("
    r"https://github\.com/mattpocock/skills/tree/"
    r"(?P<sha>[0-9a-f]{7,40})/(?P<path>skills/[^)]+)\)"
)
_AUDITED_SNAPSHOT = re.compile(
    r"Last fully audited snapshot:\s*\[`([0-9a-f]+)`\]"
    r"\(https://github\.com/mattpocock/skills/commit/([0-9a-f]+)\)"
)
_SNAPSHOT = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _section(text: str, heading: str) -> str:
    """Return the body of ``heading`` up to the next H2/H3 heading."""
    start = text.index(heading) + len(heading)
    rest = text[start:]
    match = re.search(r"^#{2,3} ", rest, re.MULTILINE)
    return rest[: match.start()] if match else rest


def _verbatim_entries() -> list[tuple[str, str, str]]:
    """Return ``(name, sha, upstream_path)`` for each Verbatim skill bullet."""
    body = _section(PROVENANCE.read_text(encoding="utf-8"), "### Verbatim skills")
    return [(name.strip("`"), sha, path) for name, sha, path in _VERBATIM_LINK.findall(body)]


def _load_manifest() -> tuple[str, str, dict[str, dict[str, str]]]:
    loaded: object = json.loads(SNAPSHOT_MANIFEST.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        msg = "snapshot manifest must be a JSON object"
        raise TypeError(msg)
    repository = loaded.get("repository")
    snapshot = loaded.get("snapshot")
    raw_skills = loaded.get("skills")
    if not isinstance(repository, str) or not isinstance(snapshot, str) or not isinstance(raw_skills, dict):
        msg = "snapshot manifest is missing repository, snapshot, or skills"
        raise TypeError(msg)
    if not _SNAPSHOT.fullmatch(snapshot):
        msg = "snapshot manifest must contain a full Git snapshot identifier"
        raise ValueError(msg)
    skills: dict[str, dict[str, str]] = {}
    for name, files in raw_skills.items():
        if not isinstance(name, str) or not name or not isinstance(files, dict) or not files:
            msg = "snapshot manifest contains an invalid skill entry"
            raise TypeError(msg)
        hashes: dict[str, str] = {}
        for relative, digest in files.items():
            if not isinstance(relative, str) or not relative or not isinstance(digest, str):
                msg = "snapshot manifest contains an invalid file entry"
                raise TypeError(msg)
            parts = relative.split("/")
            if relative.startswith("/") or any(part in ("", ".", "..") for part in parts):
                msg = f"snapshot manifest contains an unsafe path: {relative}"
                raise ValueError(msg)
            if not _SHA256.fullmatch(digest):
                msg = f"snapshot manifest contains an invalid digest: {relative}"
                raise ValueError(msg)
            hashes[relative] = digest
        skills[name] = hashes
    return repository, snapshot, skills


def _local_hashes(skill: str) -> dict[str, str]:
    root = REPO_ROOT / "skills" / skill
    if not root.is_dir():
        msg = f"missing local skill: {skill}"
        raise AssertionError(msg)
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if relative.name == ".DS_Store" or relative.parts[0] == "agents":
            continue
        hashes[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


def _download_to(target: Path, sha: str) -> None:
    url = SNAPSHOT_URL.format(sha=sha)
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - Fixed HTTPS origin and hex SHA.
        payload = response.read()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        archive.extractall(target, filter="data")


class VerbatimProvenanceTests(unittest.TestCase):
    def test_verbatim_skills_share_audited_snapshot(self) -> None:
        audited = _AUDITED_SNAPSHOT.search(PROVENANCE.read_text(encoding="utf-8"))
        if audited is None:
            self.fail("audited snapshot reference not found")
        entries = _verbatim_entries()
        self.assertTrue(entries, "no Verbatim skills parsed from PROVENANCE.md")
        repository, snapshot, manifest_skills = _load_manifest()
        self.assertEqual(REPOSITORY, repository)
        self.assertEqual(audited.group(2), snapshot)
        self.assertEqual({name for name, _, _ in entries}, set(manifest_skills))
        for name, sha, path in entries:
            self.assertTrue(
                audited.group(2).startswith(sha),
                f"Verbatim link {sha} is not the audited snapshot",
            )
            self.assertEqual(name, path.rstrip("/").split("/")[-1], f"Verbatim path mismatch for {name}")

    def test_verbatim_skills_match_snapshot(self) -> None:
        _, snapshot, manifest_skills = _load_manifest()
        entries = _verbatim_entries()
        audited = _AUDITED_SNAPSHOT.search(PROVENANCE.read_text(encoding="utf-8"))
        if audited is None or audited.group(2) != snapshot:
            self.fail("manifest snapshot does not match the audited PROVENANCE snapshot")
        for name, _, _ in entries:
            with self.subTest(skill=name):
                expected = manifest_skills.get(name)
                self.assertIsNotNone(expected, f"missing manifest hashes for {name}")
                self.assertEqual(expected, _local_hashes(name), f"{name}: payload differs from the pinned snapshot")


def _verify_downloaded(
    target: Path,
    snapshot: str,
    entries: list[tuple[str, str, str]],
    manifest_skills: dict[str, dict[str, str]],
) -> list[str]:
    problems: list[str] = []
    upstream_root = target / f"skills-{snapshot}"
    for name, _, upstream_path in entries:
        upstream_hashes = _local_hashes_from_dir(upstream_root / upstream_path, name)
        if upstream_hashes != manifest_skills[name]:
            problems.append(f"{name}: manifest differs from the upstream snapshot")
        elif upstream_hashes != _local_hashes(name):
            problems.append(f"{name}: local files differ from the upstream snapshot")
    return problems


def verify_online() -> int:
    """Download the pinned snapshot and verify manifest and local files against it."""
    repository, snapshot, manifest_skills = _load_manifest()
    entries = _verbatim_entries()
    problems: list[str] = []
    if repository != REPOSITORY:
        problems.append(f"unexpected snapshot repository: {repository}")
    if {name for name, _, _ in entries} != set(manifest_skills):
        problems.append("manifest skills do not match PROVENANCE verbatim entries")
    for name, sha, _ in entries:
        if not snapshot.startswith(sha):
            problems.append(f"{name}: snapshot link {sha} does not match manifest {snapshot}")
    if not problems:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)
                _download_to(target, snapshot)
                problems.extend(_verify_downloaded(target, snapshot, entries, manifest_skills))
        except (urllib.error.URLError, OSError, TimeoutError, tarfile.TarError) as exc:
            problems.append(f"online provenance check failed: {exc}")
    if problems:
        sys.stderr.write("\n".join(problems) + "\n")
        return 1
    sys.stdout.write(f"upstream snapshot verified: {snapshot}\n")
    return 0


def _local_hashes_from_dir(root: Path, name: str) -> dict[str, str]:
    if not root.is_dir():
        msg = f"missing upstream skill: {name}"
        raise AssertionError(msg)
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if relative.name == ".DS_Store" or relative.parts[0] == "agents":
            continue
        hashes[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


if __name__ == "__main__":
    if "--online" in sys.argv:
        raise SystemExit(verify_online())
    unittest.main()
