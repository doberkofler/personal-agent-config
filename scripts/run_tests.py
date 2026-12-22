"""Run required tests under coverage, rejecting empty and incomplete runs."""

import os
import sys
import unittest


def main() -> int:
    """Require every applicable test to run, including the network provenance check."""
    suite = unittest.defaultTestLoader.discover("tests", top_level_dir=".")
    result = unittest.TextTestRunner().run(suite)
    if not result.wasSuccessful() or not result.testsRun:
        return 1
    for case, reason in result.skipped:
        if (
            os.name != "posix"
            and case.id() == "tests.test_release.ReleaseEntrypointTests.test_release_script_runs_directly"
        ):
            continue
        print(f"Required test skipped: {case.id()}: {reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
