---
description: Read-only scan for duplicated code and custom code reinventing builtins, frameworks, or packages.
agent: plan
disable-model-invocation: true
---

# Find Reinventions

Scope: `$ARGUMENTS` or repo root. Skip `node_modules/`, `dist/`, `build/`, anything in `.gitignore`,
and generated files (`*_generated.*`, `*.pb.go`, `*_pb2.py`, minified bundles).

## Preconditions and Scope Outcomes

Before scanning, verify the scope and available tooling.

- **Invalid scope**: if `$ARGUMENTS` points to a path that does not exist, is not a
  TypeScript/Node repository, or is outside the repository root, stop and report the invalid scope.
  Do not scan a fallback directory unless the user explicitly asks.
- **Missing tools**: if required search/read tools (file listing, content search, file reading) are
  unavailable, state which tool is missing and stop. Do not guess findings from memory.
- **Repository too large to inspect safely**: bound the scan to at most 2,000 files, 5 MiB of
  source, and directory depth 10, prioritizing the requested scope and most-used source
  directories. State the bounds and what was covered. If the whole scope cannot be inspected
  within the bound, stop and report the coverage limit and unexamined areas explicitly. Never
  present a partial scan as complete.
- **Insufficient evidence**: if a finding cannot be supported with file locations and concrete
  evidence, omit it or state it as unverified; do not speculate.

## Pass A — Internal Duplication

Look for functions or modules that do the same thing. Group by structural or token-level similarity
and state which basis you used, not just matching names. For each group, report which one looks
canonical (most usages or simplest) and where the others are used.

## Pass B — Existing Alternatives

For each hand-rolled utility (retry, debounce, deep clone, crypto, serialization, caching, parsing,
etc.), check all four:

1. Node/Web builtin (`structuredClone`, `crypto.subtle`, `AbortSignal`, …)
2. A first-class primitive of a framework already in use
3. Already a dependency in `package.json`/lockfile
4. A well-known npm package (e.g. `lodash.debounce`, `p-retry`, `jose`)

Recommend the simplest option already available. A builtin wins whenever it is equivalent to the
custom code. Any suggested package not already in `package.json`/lockfile is unverified — no network
calls, so mark it `(unverified)` rather than asserting it fits or is current.

## Rules

- Flag hand-rolled crypto/auth/secret handling first — always report it.
- State what version or context a claim depends on (e.g. "Node ≥17 for `structuredClone`") — do not
  assume; note the assumption.
- If you cannot verify something, say so instead of guessing.
- Every finding must include concrete evidence (file path and line or symbol), precise location,
  confidence (`high`, `medium`, or `low`), and severity (`high`, `medium`, or `low`).
- Keep the scan read-only. Make no changes and ask no questions.

## Report

| # | location | severity | confidence | issue | evidence | suggestion |
|---|---|---|---|---|---|---|

One row per finding. Include the basis for similarity (structural or token-level) in the evidence
column. No fixes, no questions — just the table and any scope/coverage limitation stated above it.
