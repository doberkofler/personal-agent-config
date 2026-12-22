#!/bin/sh
set -eu

cd "$(dirname "$0")"

python=".venv-quality/bin/python"
if [ ! -x "$python" ]; then
    python=".venv-quality/Scripts/python.exe"
fi
if [ ! -x "$python" ]; then
    echo "Missing .venv-quality. See Verification in README.md." >&2
    exit 1
fi

git diff --check

commit="$(git rev-parse --verify HEAD 2>/dev/null || true)"
if [ -n "$commit" ]; then
    export BASELINE_COMPARISON_REF="$commit"
    export BASELINE_COMMIT="$commit"
fi
export VERIFY_BRANCH="$(git branch --show-current 2>/dev/null || true)"
if [ -n "$(git status --porcelain 2>/dev/null || true)" ]; then
    export VERIFY_DIRTY=1
else
    export VERIFY_DIRTY=0
fi

exec "$python" -m scripts.verify "$@"
