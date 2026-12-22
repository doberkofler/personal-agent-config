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
if [ -z "${OPENCODE_MODEL:-}" ]; then
    echo "Set OPENCODE_MODEL to the pinned OpenCode model identifier." >&2
    exit 1
fi
opencode="$(command -v opencode || true)"
if [ -z "$opencode" ]; then
    echo "opencode is not on PATH." >&2
    exit 1
fi

if [ "$#" -eq 0 ]; then
    if [ ! -f benchmarks/live-reference.json ]; then
        echo "Missing benchmarks/live-reference.json. Use the Baseline Live bootstrap workflow first." >&2
        exit 1
    fi
    exec "$python" -m scripts.benchmark_sessions suite \
        --root . \
        --policy benchmarks/policy.json \
        --reference benchmarks/live-reference.json \
        --output-dir .baseline/live \
        --opencode "$opencode" \
        --model "${OPENCODE_MODEL}" \
        --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
        --trigger "local"
fi

if [ "$#" -ne 1 ]; then
    echo "Usage: ./benchmark.sh [case-id]" >&2
    exit 2
fi

exec "$python" -m scripts.benchmark_sessions run \
    --root . \
    --policy benchmarks/policy.json \
    --output .baseline/live/evidence.json \
    --opencode "$opencode" \
    --model "${OPENCODE_MODEL}" \
    --repetitions 1 \
    --case "$1" \
    --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
    --trigger "local"
