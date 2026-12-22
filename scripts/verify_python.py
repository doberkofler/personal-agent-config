"""Run the same read-only Python checks locally and in CI."""

import os
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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


def main() -> int:
    """Stop at the first failed check, including missing tools and insufficient coverage."""
    if not _check_versions():
        return 1
    # Keep child coverage data outside disposable source trees. The release script's
    # /usr/bin/env python3 shebang must also use the quality environment.
    env = {
        **os.environ,
        "COVERAGE_FILE": str(ROOT / ".coverage"),
        "PATH": os.pathsep.join((str(Path(sys.executable).parent), os.environ.get("PATH", ""))),
    }
    checks = (
        ("ruff", "format", "--check", "."),
        ("ruff", "check", "."),
        ("mypy", "--no-incremental", "."),
        ("coverage", "erase"),
        ("coverage", "run", "-m", "scripts.run_tests"),
        ("coverage", "report"),
    )
    for args in checks:
        print("==>", *args, flush=True)
        result = subprocess.run(  # noqa: S603 - Fixed modules run under the active interpreter.
            [sys.executable, "-m", *args], cwd=ROOT, env=env, check=False
        )
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
