# Personal Agent Configuration — TODO

**Next:** Obtain approval before pushing `main` or publishing sanitized [OpenCode baseline](baseline-ci-plan.md)
records to `baseline-history`. Recheck release evidence before tagging.
The local run for `65b37d0` passes for unchanged inputs until 2026-12-31 10:27 UTC.
Keep `docs/general-guidelines.md` fully loaded in every session across OpenCode, Claude Code, Codex, and Pi.
Preserve each agent's built-in prompt.

## 1. Measure the baseline

**Scope:** OpenCode only. Claude Code, Codex, and Pi baselines are postponed.

- [x] Capture a versioned OpenCode reference and test installed content on every change.
  Global rules start at 57,538 bytes and skill metadata at 2,574 bytes.
- [x] Enforce OpenCode offline regression checks in both Git hooks, CI, and release builds.
- [x] Add ten repeatable OpenCode tasks with a live runner for startup tokens, rule discovery,
  adherence, and outcomes.
- [x] Separate instruction and startup estimates from first-request and session usage.
  Block incomplete comparisons while reporting independently observable task regressions.
- [x] Add offline-tested cases for SQL leading commas, PL/SQL private procedures and temporary TS suppressions.
- [x] Publish trends, flag missing runs, retain sanitized history, and block releases on
  stale, incomplete, or confirmed live regressions.
- [x] Run the three-way live OpenCode suite with `deepseek/deepseek-flash` and approved
  provider credentials; validate the pinned `benchmarks/reference-revision.txt` baseline.
- [ ] Extend baseline measurement, reference tracking, and live adapters to Claude Code, Codex,
  and Pi.

**Done when:** The [OpenCode acceptance tests](baseline-ci-plan.md#acceptance-tests) pass, the
three-way live suite has a validated `deepseek/deepseek-flash` baseline, and section 4 can
reuse the same checks for each agent.

## 2. Correct the existing rules and documentation

- [x] Classify WHATWG Living Standards as primary sources in `docs/general-guidelines.md`.
  Distinguish published standards from proposals.
- [x] In `docs/sql-plsql-rules.md`, declare `p_result_out` as `OUT` and preserve `FALSE` for `NULL` inputs
  in both Boolean examples.
- [x] Reconcile PL/SQL package headers and block comments with the general comment rules.
  Require `@return` only for functions.
- [x] Correct the OpenCode `instructions` claim in `PROVENANCE.md` using the supported version's loader.
- [x] Verify which Codex files `project_doc_max_bytes` limits. Remove the global-size warning;
  the limit applies only to project instructions.

## 3. Simplify the rules

### Global guidelines

- [x] Add one parameterized test verifying that every generated global block contains the full
  `docs/general-guidelines.md` exactly once.
- [x] Investigate discoverable facts first. Pause for material ambiguity and batch independent questions.
  State consequential assumptions and reconfirm missing constraints across sessions.
- [x] Limit extreme brevity to chat. Use clear grammar in documentation, commits, and other deliverables.
- [x] Describe the expected engineering behavior, evidence, uncertainty, and independent judgment.
  Explain material tradeoffs. Leave consequential decisions to the user.
- [x] Add safeguards for destructive actions, scope changes, secrets, and sharing data with third parties.

### Technical standards

- [x] Remove duplication, obvious defaults, and installer-specific commentary from TypeScript, React, MUI,
  linting, and SQL/PLSQL guidance.
- [x] Retain mechanical rules unless the consuming toolchain demonstrably enforces them.
  Retain design rationale, project exceptions, and requirements that tools cannot check.
- [x] [Classify the 52 fenced blocks](PROVENANCE.md#documents) and move 31 illustrations to linked references.
  Keep mandatory compiler settings, package templates and SQL layout in the initial instructions.
  Verify installed links for all four agents and read the examples through OpenCode's tools.

## 4. Verify global rule delivery

Keep all six rule documents in the global instructions so a change of task preserves coverage.
Load optional examples and expertise on demand.

- [x] [Compare OpenCode skills with initial instructions](benchmarks/opencode-skills-evaluation.md)
  in isolated projects. Both local models missed mandatory guidance before some edits.
- [x] [Verify full rule text on scripted OpenCode edit requests](tests/opencode_delivery.py)
  for new files, direct patches and shell edits. Reject missing, late, duplicated or substituted standards.
- [x] [Check customer joins with SQLite](scripts/benchmark_sql.py).
  Verify unmatched customers, duplicate totals, NULLs and empty tables. Preserve historical scores.
- [x] Verify OpenCode 2.6.7 discovery, `CLAUDE.md` fallback, duplicate detection, 32/64 KiB delivery
  and built-in prompt preservation with scripted requests.
- [x] Verify OpenCode skill visibility, `metadata.opencode/autoinvoke` precedence, and explicit
  loading of user-invoked skills with scripted requests.
- [x] Preserve user-invoked behavior in Codex with generated `agents/openai.yaml` policy while
  protecting user-owned and legacy sidecars.
- [x] Count only advertised skill metadata in the startup budget, lower both budgets, and retain
  method-labelled historical measurements without cross-method comparisons.
- [x] Document discovery, overrides, size limits, command syntax and skill metadata for each
  supported agent, and warn about Codex and Pi global override files without modifying them.
- [ ] Verify Claude Code, Codex and Pi runtime discovery, overrides and size limits when available.
- [x] Keep Oracle coding standards separate from the `oracle-local` database workflow.
- [x] Pilot a tracker-independent `to-spec` skill on the pending release-evidence initiative;
  adopt the local variant that preserves unresolved decisions without issue-tracker dependencies.
- [x] Pilot `improve-codebase-architecture` on this repository; adopt the local variant with
  `CONTEXT.md` and optional delegation while retaining its visual HTML report for evaluation.
- [x] Document individual dry runs for the two newly adopted skills; changed existing skills
  have provenance, frontmatter, reference and scripted visibility coverage. Full behavioural
  skill evaluation remains outside the 13 coding-rule benchmark cases.
- [x] Review the architecture report's CDN pins, strict Mermaid settings and consent instructions.
  [Render a synthetic report offline](benchmarks/skill-dry-runs.md#offline-architecture-report)
  and verify escaping, owner-only permissions and zero external requests.
- [x] Run all 13 OpenCode tasks with all six global documents against the pinned reference.
  On 2026-12-23, OpenCode 2.6.7 and `deepseek/deepseek-flash` completed 117 sessions without retries,
  missing measurements or flagged regressions. All 39 candidate sessions loaded the expected rules
  with one copy of the general guidelines. Local release verification passed.

| Configuration | Passed | Median estimated startup tokens | Total session tokens |
| --- | ---: | ---: | ---: |
| Unconfigured control | 27/39 | 6,838 | 1,060,617 |
| Reference `2ee26e1` | 36/39 | 22,003 | 3,309,589 |
| Candidate `65b37d0` | 39/39 | 17,939 | 2,597,812 |

The full comparison used 6,968,018 tokens at an estimated $0.2672–$0.5344.
Obtain separate approval for any further paid inference.

**Done when:** All four agents receive the complete global rules once before editing, without truncation.

## 5. Make commands portable and predictable

- [x] `dev-decompose`: Limit verification retries and explain when to stop and report a blocker.
  Include only relevant excerpts within a size limit. Stop on unresolved consequential decisions,
  split wide refactors into expand–migrate–contract waves with explicit verification outcomes, and
  confirm the breakdown before writing full tasks.
- [x] `dev-find-reinventions`: Require evidence, locations, confidence, and severity for each finding.
  Define how to handle invalid scope, missing tools, and repositories too large to inspect safely.
- [x] `dev-verimode`: Warn users before sending search terms to third parties and require consent.
- [x] `dev-reset`: Shorten the frontmatter description while preserving behavior.
- [x] Verify OpenCode discovery and argument expansion for all four developer commands through the
  scripted command API test, and document nested-command and argument handling per agent. Runtime
  verification outside OpenCode remains deferred.

**Done when:** Each supported command has a clear stopping condition and produces verifiable results.

## 6. Enforce strict Python quality checks

Use `pyproject.toml` and `tools/verify_python.py` in `ljs_app/trunk` as references.
Cover the installer, release scripts, helpers, and tests on supported Python versions, including CI.

- [x] Pin the quality tools. Run `ruff format --check` and `ruff check` with all stable lint rules selected.
  Justify exclusions for this repository individually.
- [x] Enable strict mypy and additional checks for `Any`, unreachable code, stale ignores, redundant casts,
  strict equality, missing overrides, and unused awaitables.
- [x] Fix violations. Keep exceptions narrow, documented, and checked for staleness.
- [x] Document `python -m scripts.verify` and use it in the pre-commit hook, CI, and release workflow.
- [x] Confirm the first GitHub Actions run passes after pushing the workflow.
- [x] Verify that missing tools, skipped required checks, and deliberate formatting, lint, type, or test failures
  produce a nonzero exit.
- [x] Check committed snapshot hashes offline and test malformed manifests and payload changes.
  Use the same file comparison for the optional online audit against the pinned upstream snapshot.

**Done when:** The same command passes locally and in CI and detects each tested failure.

## Checks for every change

- Baseline coverage is OpenCode-only until the remaining agent adapters are implemented.
- Keep commits independently usable. Protect user-owned files and add regression tests for behavior changes.
- Verify version-sensitive claims against primary sources. Distinguish potential risks from observed failures.
- Run `./verify.sh`.
- Update `PROVENANCE.md` when changing rules, commands, adopted skills, or distribution behavior.
- After distribution changes, sync and run `python3 sync_ai_rules.py --check`.
  Require both integrity and synchronization to report `ok`.

## Deferred

- [ ] Revisit complexity thresholds once project evidence supports a decision.

## Completed

- [x] `7334c18` — Protect user files during cleanup and migration. Refuse legacy uninstall without a manifest.
  Retain shared skills until their last installed consumer is removed.
- [x] `7334c18` — Report upstream revision, integrity, and synchronization separately.
  Fail `--check` on local drift or pending rule, command, and skill changes, including partial installations.
  Keep upstream revision informational.
- [x] `67141e8` — Add token and cost reporting, quick/full benchmark modes, evidence reuse,
  launch budgets, PL/SQL scorer fixes, and OpenCode upgrade coverage.
- [x] Local benchmark follow-up — Share budgets across retries, price models accurately,
  aggregate repetition tokens, resume checkpoints, retain local usage history, and fail closed
  on missing release evidence.

## Decisions already made

- Retain the import grouping, named exports, and `structuredClone` decisions in `docs/typescript-rules.md`.
- Keep emoji headings unless a rendering or accessibility defect is demonstrated.
- Keep this repository focused on personal policy. Public-project governance files are out of scope.
- Keep TypeScript examples documentation-only. Do not add a Node toolchain, fixtures, or lockfiles for them.
