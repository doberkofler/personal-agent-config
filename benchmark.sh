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

opencode="$(command -v opencode || true)"
if [ -z "$opencode" ]; then
    echo "opencode is not on PATH." >&2
    exit 1
fi
model="${OPENCODE_MODEL:-deepseek/deepseek-flash}"

if [ "$#" -eq 0 ]; then
    exec "$python" -m scripts.benchmark_sessions suite \
        --root . \
        --policy benchmarks/policy.json \
        --output-dir .baseline/live \
        --opencode "$opencode" \
        --model "$model" \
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
    --model "$model" \
    --repetitions 1 \
    --case "$1" \
    --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
    --trigger "local"
