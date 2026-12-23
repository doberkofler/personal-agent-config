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
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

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


def _upstream_paths(text: str, snapshot: str, skills: set[str]) -> dict[str, str]:
    """Require the same audited snapshot and exact skill inventory in both modes."""
    audited = _AUDITED_SNAPSHOT.search(text)
    if audited is None or audited.group(2) != snapshot or not snapshot.startswith(audited.group(1)):
        msg = "manifest snapshot does not match the audited PROVENANCE snapshot"
        raise ValueError(msg)
    body = _section(text, "### Verbatim skills")
    paths: dict[str, str] = {}
    for label, sha, path in _VERBATIM_LINK.findall(body):
        name = label.strip("`")
        if not snapshot.startswith(sha):
            msg = f"{name}: snapshot link {sha} does not match manifest {snapshot}"
            raise ValueError(msg)
        if name in paths or Path(path).name != name or ".." in Path(path).parts:
            msg = f"{name}: duplicate or invalid Verbatim path"
            raise ValueError(msg)
        paths[name] = path
    if paths.keys() != skills:
        msg = "manifest skills do not match PROVENANCE verbatim entries"
        raise ValueError(msg)
    return paths


def _file_hashes(files: object) -> dict[str, str]:
    if not isinstance(files, dict) or "SKILL.md" not in files:
        msg = "snapshot manifest must include SKILL.md for each skill"
        raise ValueError(msg)
    hashes: dict[str, str] = {}
    for relative, digest in files.items():
        if not isinstance(relative, str) or not isinstance(digest, str):
            msg = "snapshot manifest contains an invalid file entry"
            raise TypeError(msg)
        if "\\" in relative or ":" in relative or any(part in ("", ".", "..") for part in relative.split("/")):
            msg = f"snapshot manifest contains an unsafe path: {relative}"
            raise ValueError(msg)
        if not _SHA256.fullmatch(digest):
            msg = f"snapshot manifest contains an invalid digest: {relative}"
            raise ValueError(msg)
        hashes[relative] = digest
    return hashes


def _load_manifest(path: Path = SNAPSHOT_MANIFEST) -> tuple[str, dict[str, dict[str, str]]]:
    loaded: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        msg = "snapshot manifest must be a JSON object"
        raise TypeError(msg)
    repository = loaded.get("repository")
    snapshot = loaded.get("snapshot")
    raw_skills = loaded.get("skills")
    if repository != REPOSITORY:
        msg = "unexpected snapshot repository"
        raise ValueError(msg)
    if not isinstance(snapshot, str) or not _SNAPSHOT.fullmatch(snapshot):
        msg = "snapshot manifest must contain a full Git snapshot identifier"
        raise ValueError(msg)
    if not isinstance(raw_skills, dict) or not raw_skills:
        msg = "snapshot manifest must contain skills"
        raise ValueError(msg)
    skills: dict[str, dict[str, str]] = {}
    for name, files in raw_skills.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
            msg = "snapshot manifest contains an invalid skill name"
            raise ValueError(msg)
        skills[name] = _file_hashes(files)
    return snapshot, skills


def _payload_errors(root: Path, expected: dict[str, str]) -> list[str]:
    """Compare a local or upstream skill with the same retained-file inventory."""
    actual: dict[str, str] = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root)
        if relative.name == ".DS_Store" or (len(relative.parts) > 1 and relative.parts[0] == "agents"):
            continue
        actual[relative.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return [
        *(f"missing: {name}" for name in sorted(expected.keys() - actual.keys())),
        *(f"unexpected: {name}" for name in sorted(actual.keys() - expected.keys())),
        *(f"modified: {name}" for name in sorted(expected.keys() & actual.keys()) if actual[name] != expected[name]),
    ]


def _download_to(target: Path, sha: str) -> None:
    url = SNAPSHOT_URL.format(sha=sha)
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - Fixed HTTPS origin and hex SHA.
        payload = response.read()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        archive.extractall(target, filter="data")


class VerbatimProvenanceTests(unittest.TestCase):
    def test_verbatim_skills_share_audited_snapshot(self) -> None:
        snapshot, skills = _load_manifest()
        _upstream_paths(PROVENANCE.read_text(encoding="utf-8"), snapshot, set(skills))

    def test_verbatim_skills_match_snapshot(self) -> None:
        _, skills = _load_manifest()
        for name, expected in skills.items():
            with self.subTest(skill=name):
                self.assertEqual([], _payload_errors(REPO_ROOT / "skills" / name, expected))


class ProvenanceValidatorTests(unittest.TestCase):
    @contextmanager
    def _rejected(self, error: type[Exception], reason: str) -> Iterator[None]:
        try:
            yield
        except error as exc:
            self.assertIn(reason, str(exc))
        else:
            self.fail(f"expected {error.__name__}: {reason}")

    def test_rejects_malformed_manifests(self) -> None:
        digest = "a" * 64
        files = {"SKILL.md": digest}
        valid = {"repository": REPOSITORY, "snapshot": "b" * 40, "skills": {"sample": files}}
        cases = (
            ("{", json.JSONDecodeError, "property name"),
            ("[]", TypeError, "JSON object"),
            (json.dumps({**valid, "repository": "other"}), ValueError, "repository"),
            (json.dumps({**valid, "snapshot": "b" * 7}), ValueError, "Git snapshot"),
            (json.dumps({**valid, "snapshot": digest}), ValueError, "Git snapshot"),
            (json.dumps({**valid, "skills": {}}), ValueError, "contain skills"),
            (json.dumps({**valid, "skills": {"../sample": files}}), ValueError, "skill name"),
            (json.dumps({**valid, "skills": {"sample": {}}}), ValueError, "SKILL.md"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            for raw, error, message in cases:
                with self.subTest(raw=raw):
                    path.write_text(raw, encoding="utf-8")
                    with self._rejected(error, message):
                        _load_manifest(path)

    def test_rejects_unsafe_paths_and_invalid_digests(self) -> None:
        digest = "a" * 64
        for name in ("", "/file", "../file", "sub/./file", "sub//file", r"..\file", "C:/file"):
            with self.subTest(path=name), self._rejected(ValueError, "unsafe path"):
                _file_hashes({"SKILL.md": digest, name: digest})
        for invalid in ("a" * 40, "g" * 64, digest + "\n"):
            with self.subTest(digest=invalid), self._rejected(ValueError, "invalid digest"):
                _file_hashes({"SKILL.md": invalid})
        with self._rejected(TypeError, "invalid file entry"):
            _file_hashes({"SKILL.md": None})

    def test_rejects_snapshot_and_inventory_drift(self) -> None:
        snapshot, skills = _load_manifest()
        text = PROVENANCE.read_text(encoding="utf-8")
        with self._rejected(ValueError, "audited PROVENANCE snapshot"):
            _upstream_paths(text, "0" * 40, set(skills))
        with self._rejected(ValueError, "verbatim entries"):
            _upstream_paths(text, snapshot, set(skills) | {"extra"})

    def test_detects_payload_drift_and_omits_only_sidecars_and_finder_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "SKILL.md"
            skill.write_bytes(b"original\n")
            expected = {"SKILL.md": hashlib.sha256(b"original\n").hexdigest()}
            (root / "agents").mkdir()
            (root / "agents/openai.yaml").write_bytes(b"generated")
            (root / ".DS_Store").touch()
            self.assertEqual([], _payload_errors(root, expected))
            skill.write_bytes(b"modified\n")
            self.assertEqual(["modified: SKILL.md"], _payload_errors(root, expected))
            skill.unlink()
            nested = root / "examples/agents/extra.md"
            nested.parent.mkdir(parents=True)
            nested.touch()
            self.assertEqual(
                ["missing: SKILL.md", "unexpected: examples/agents/extra.md"], _payload_errors(root, expected)
            )


def verify_online() -> int:
    """Download the pinned snapshot and verify manifest and local files against it."""
    problems: list[str] = []
    try:
        snapshot, skills = _load_manifest()
        paths = _upstream_paths(PROVENANCE.read_text(encoding="utf-8"), snapshot, set(skills))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            _download_to(target, snapshot)
            for name, upstream_path in paths.items():
                upstream = target / f"skills-{snapshot}" / upstream_path
                local = REPO_ROOT / "skills" / name
                for source, root in (("upstream", upstream), ("local", local)):
                    problems.extend(f"{source} {name}: {error}" for error in _payload_errors(root, skills[name]))
    except (OSError, tarfile.TarError, TypeError, ValueError) as exc:
        sys.stderr.write(f"online provenance check failed: {exc}\n")
        return 1
    if problems:
        sys.stderr.write("\n".join(problems) + "\n")
        return 1
    sys.stdout.write(f"upstream snapshot verified: {snapshot}\n")
    return 0


if __name__ == "__main__":
    if "--online" in sys.argv:
        raise SystemExit(verify_online())
    unittest.main()
