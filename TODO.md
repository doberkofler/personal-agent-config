# Personal Agent Configuration — TODO

**Next:** Keep [OpenCode profiles](benchmarks/opencode-profiles.md) opt-in for known, stable tasks.
The ordinary full distribution still needs its own fresh release evidence before publication.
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
- [ ] Verify which Codex files `project_doc_max_bytes` limits. Align the installer warning, tests, and docs.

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

## 4. Load technical standards where needed

Maintain one source per standard. Load mandatory rules before the first edit.
Use skills for optional expertise.

- [x] [Compare OpenCode skills with initial instructions](benchmarks/opencode-skills-evaluation.md)
  in isolated projects. Both local models missed mandatory guidance before some edits.
- [x] [Verify full rule text on scripted OpenCode edit requests](benchmarks/opencode-profiles.md),
  including earlier tool results. Reject missing, late, duplicated or substituted standards.
- [x] Offer explicit OpenCode session scopes that preserve the full default outside a selected session.
  Verify new files, direct patches, shell edits and rollback with the installed CLI.
- [x] [Calibrate the selected scopes with DeepSeek Flash](benchmarks/opencode-profiles.md#deepseek-flash-results)
  separately from ordinary global release evidence.
  Keep unknown edit ordering incomplete and check for task changes outside the selected scopes.
- [ ] Check how the [left-join scorer](benchmarks/cases/sql-left-join/case.json) handles equivalent SQL joins.
  Preserve the measured result and require evidence of correct unmatched-row behavior before revising the scorer.
- [ ] Verify discovery, overrides, and size limits for each supported agent version.
- [ ] Configure project-wide standards through OpenCode `instructions`, Claude Code `@` imports,
  and project `AGENTS.md` files for Codex and Pi.
- [ ] Use Claude Code `paths:` rules and nested instructions where supported.
  Test new files and shell edits. Check actual framework usage before applying React or MUI rules.
- [x] Allow TypeScript, React, and MUI guidance to load together in OpenCode.
  Keep Oracle coding standards separate from the `oracle-local` database workflow.
- [x] Repeat the 13 OpenCode tasks against the pinned reference. Compare token use, rule loading,
  adherence and task outcomes. Keep full coverage as the default for changing or uncertain work.

**Done when:** All four agents load the full global guidelines under default limits without truncation.
Unrelated sessions omit specialized rule bodies. Relevant tasks receive mandatory guidance before editing.

## 5. Make commands portable and predictable

- [ ] `dev-decompose`: Limit verification retries and explain when to stop and report a blocker.
  Include only relevant excerpts within a size limit. Remove repeated instructions while preserving CI requirements.
- [ ] `dev-find-reinventions`: Require evidence, locations, confidence, and severity for each finding.
  Define how to handle invalid scope, missing tools, and repositories too large to inspect safely.
- [ ] `dev-verimode`: Warn users before sending search terms to third parties.
- [ ] `dev-reset`: Shorten the frontmatter description while preserving behavior.
- [ ] Verify invocation syntax, arguments, and metadata on each agent.
  Adapt unsupported formats or stop distributing them. Document compatibility.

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
