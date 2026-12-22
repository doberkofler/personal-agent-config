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

usage() {
    cat <<'USAGE'
Usage:
  ./benchmark.sh [case-id]   Run one case (3 sessions), or a quick 1-repetition suite by default.
  ./benchmark.sh --full      Run the full 3-repetition release-qualifying suite.
  ./benchmark.sh --profiles  Run one experimental 3-repetition comparison without retries or release evidence.
  ./benchmark.sh --usage     Report tokens and estimated cost from persisted evidence.
  ./benchmark.sh --help      Show this help.

Ordinary comparisons resume matching sessions and archive completed runs under .baseline/local-history.
Each --profiles invocation starts a fresh batch under .baseline/profiles.
Priced models: deepseek/deepseek-flash and local ollama/*.

Environment:
  OPENCODE_MODEL                       Default: deepseek/deepseek-flash
  OPENCODE_BENCHMARK_BUDGET_USD        Per-run conservative budget (defaults: quick 0.25, full 1.00)
  OPENCODE_BENCHMARK_DAILY_BUDGET_USD  UTC daily budget (default: 2.00)
USAGE
}

opencode="$(command -v opencode || true)"
if [ -z "$opencode" ]; then
    echo "opencode is not on PATH." >&2
    exit 1
fi
model="${OPENCODE_MODEL:-deepseek/deepseek-flash}"
ledger=".baseline/usage-ledger.json"
daily_budget="${OPENCODE_BENCHMARK_DAILY_BUDGET_USD:-2.00}"

case "${1:-}" in
    -h|--help)
        usage
        exit 0
        ;;
    --usage)
        exec "$python" -m scripts.benchmark_sessions usage
        ;;
    --profiles)
        if [ "$#" -ne 1 ]; then
            usage >&2
            exit 2
        fi
        exec "$python" -m scripts.benchmark_sessions profiles \
            --opencode "$opencode" \
            --model "$model" \
            --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
            --budget-usd "${OPENCODE_BENCHMARK_BUDGET_USD:-1.00}" \
            --daily-budget-usd "$daily_budget"
        ;;
    --full)
        if [ "$#" -ne 1 ]; then
            usage >&2
            exit 2
        fi
        budget="${OPENCODE_BENCHMARK_BUDGET_USD:-1.00}"
        exec "$python" -m scripts.benchmark_sessions suite \
            --root . \
            --policy benchmarks/policy.json \
            --output-dir .baseline/live \
            --opencode "$opencode" \
            --model "$model" \
            --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
            --trigger local \
            --reuse \
            --resume \
            --budget-usd "$budget" \
            --daily-budget-usd "$daily_budget" \
            --ledger "$ledger"
        ;;
    "")
        budget="${OPENCODE_BENCHMARK_BUDGET_USD:-0.25}"
        exec "$python" -m scripts.benchmark_sessions suite \
            --root . \
            --policy benchmarks/policy.json \
            --output-dir .baseline/quick \
            --opencode "$opencode" \
            --model "$model" \
            --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
            --trigger local \
            --quick \
            --reuse \
            --resume \
            --budget-usd "$budget" \
            --daily-budget-usd "$daily_budget" \
            --ledger "$ledger"
        ;;
    --*)
        usage >&2
        exit 2
        ;;
esac

if [ "$#" -ne 1 ]; then
    usage >&2
    exit 2
fi
budget="${OPENCODE_BENCHMARK_BUDGET_USD:-0.25}"
exec "$python" -m scripts.benchmark_sessions run \
    --root . \
    --policy benchmarks/policy.json \
    --output .baseline/live/evidence.json \
    --opencode "$opencode" \
    --model "$model" \
    --repetitions 1 \
    --case "$1" \
    --revision "$(git rev-parse HEAD 2>/dev/null || echo unknown)" \
    --trigger local \
    --resume \
    --budget-usd "$budget" \
    --daily-budget-usd "$daily_budget" \
    --ledger "$ledger"
