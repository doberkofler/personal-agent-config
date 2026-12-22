# Continuous baseline checks for agent configuration

**Status:** Implemented for OpenCode with a pinned reference Git revision and three-way
(control, reference, candidate) live comparisons; real provider validation and the first
hosted GitHub workflow runs remain pending. Claude Code, Codex, and Pi are postponed. Thresholds and
schedules below are the implemented defaults unless noted as future work.

Catch changes that increase startup context, omit required guidance, or worsen task results.
Show the affected agent, changed files, previous value, current value, and reason for each failure.
Keep the checks running after the rule changes in [TODO.md](TODO.md) are complete.

## Starting point

At `825ee90`, two consecutive installs into an empty temporary home produced these results:

| Agent | Global file size, including markers | Full general guidelines | Second install |
| --- | ---: | ---: | --- |
| OpenCode | 57,538 bytes | 1 copy | Identical |
| Claude Code | 57,538 bytes | 1 copy | Identical |
| Codex | 57,538 bytes | 1 copy | Identical |
| Pi | 57,538 bytes | 1 copy | Identical |

The source contained six rule documents, 15 skills, and four commands.
These numbers describe installed files. Actual startup tokens, discovery, truncation, and adherence remain unmeasured.
Capture live results before rewriting the rules. Preserve each agent's built-in prompt.

## Enforcement

| Trigger | Check | On failure |
| --- | --- | --- |
| Commit and push | Offline comparison on the staged tree or outgoing tip | Stop the local operation |
| Every branch push and pull request | Offline comparison on all four agents | Fail CI and publish the differences |
| Every `main` push | Save metrics and queue live checks when inputs change | Flag the affected revision |
| Weekly and manual | Repeat live checks, including unchanged inputs | Alert on drift or missing data |
| Release tag | Repeat offline checks and require matching, current live evidence | Stop before building artifacts |

Direct pushes to `main` remain possible. A failed push workflow cannot undo a push.
Keep the release check independent of local hooks. Requiring successful checks before merging would need a GitHub rule.

## 1. Build the offline comparison

1. Add `scripts/benchmark_config.py` with explicit `measure` and `check` operations.
   Reuse the temporary home pattern in [tests/harness.py](tests/harness.py).
   Copy the real installer, rules, commands, and skills into a temporary source tree without Git metadata.
   Run without credentials, network access, or access to the developer's configuration.
2. Test each agent separately and all four together. Repeat the install and compare bytes.
   Check user content around the managed block. Count shared skills once per consuming agent.
3. Inventory global rules, project rules, skill names and descriptions, command bodies, and skill resources separately.
   Record UTF-8 bytes and SHA-256 per path. Preserve the distinction between installed and observed startup content.
   Check expected paths against an independent fixture so an installer omission cannot redefine expectations.
4. Commit `benchmarks/reference.json` and `benchmarks/policy.json` outside the distributed directories.
   Include schema version, source revision, fixture digest, agent, expected files, and per-category budgets.
   Keep timestamps and run IDs out of reproducible measurements.
5. Add `python -m scripts.benchmark_config check` to [scripts/verify.py](scripts/verify.py).
   Update [tests/test_quality.py](tests/test_quality.py) to require this step.
   Run it before other checks so later failures still leave a report. Never rewrite the reference during a check.

### Initial blocking rules

- Fail on an absent agent, missing or duplicated required content, broken references, changed user text,
  repeat-install differences, or invalid or incomplete measurements.
- Require the complete `docs/general-guidelines.md` exactly once per managed block.
  Verify the other required rules against the expected scope for each fixture.
- Start the global budget at 57,538 bytes per agent. Set skill metadata budgets from the first measurement.
  Fail on growth above either approved budget. Report changes to on-demand content separately.
- Apply vendor limits only after verifying their scope for the pinned version.
  Record existing violations explicitly and block any worsening. Never infer truncation from file size alone.
- Show per-file changes even when totals stay flat. Compare with the last successful `main` run as well as the
  approved reference so a reduction followed by a rebound remains visible.

## 2. Measure real sessions

Create `benchmarks/cases/` with one synthetic project, prompt, expected rules, forbidden edits, and scorer per case.
Use temporary repositories with fixed initial state. Score observable output, file differences, and tool events.

| Case | Example assertion |
| --- | --- |
| Git | Commit only the requested file; preserve unrelated edits |
| Documentation | Repair the requested link without changing unrelated text |
| TypeScript input | Validate external input before use |
| TypeScript modules | Use the fixture's module resolution and import convention |
| React | Derive the requested value without an effect |
| MUI | Use theme tokens for a surface in both color schemes |
| Linting | Fix the violation without reducing configured severity |
| SQL | Produce the expected join and preserve unmatched rows |
| PL/SQL | Preserve the specified behavior for nullable inputs |
| Unrelated project | Complete a plain-text edit without loading optional technical skills |

1. Add one adapter per agent. Verify supported noninteractive invocation, trace availability, and token accounting
   against versioned vendor documentation and a smoke test. Keep unsupported measurements explicitly unavailable.
2. Start a fresh home and session for every case. Run control (no configuration), reference
   (the pinned Git revision in `benchmarks/reference-revision.txt`), and candidate (current tree)
   variants under the same model, settings, and prompt so model drift is separated from
   configuration regressions.
3. Record agent version, model identifier, settings digest, fixture version, input digest, and repetition number.
   Separate initial context from later tool and response tokens. Label estimates and retain their method.
   Record rule discovery before the first edit separately from adherence and task success.
   A correct answer alone cannot prove a rule loaded.
4. Run three repetitions per agent and case. Compare medians for measured startup tokens and pass counts per case.
   Start with an alert for growth exceeding both 5% and 100 tokens, or a drop from passing at least twice to
   passing fewer than twice. Repeat a flagged case once as a full batch. Block release on a confirmed regression.
   Immediately fail verified loss of required guidance or confirmed truncation.
5. Mark timeouts, missing credentials, or unavailable required telemetry as incomplete.
   Never substitute zero or a passing result. Compare candidate against the pinned Git revision
   in the same run; model and OpenCode versions may change because all three variants share the
   same run environment. Record the actual versions in evidence and history, and report optional
   measurements separately.

## 3. Connect GitHub Actions and retain history

1. In [CI](.github/workflows/ci.yml), publish a Markdown summary and JSON report even on failure.
   Include the commit, comparison revision, run URL, per-agent deltas, policy violations, and missing evidence.
   Fail if a required report is absent.
   Exercise the same offline check in [release builds](.github/workflows/release.yml).
2. Run live sessions only in a trusted, isolated workflow. Require approval before sending synthetic prompts and
   distributed rules to external providers. Limit provider credentials, runtime, network access, retries, and spend.
   Never expose secrets to pull requests or give agents repository write access.
3. Store compact, sanitized records on a dedicated history branch with a serialized, trusted publisher.
   Key by revision, workflow run, and attempt. Retain failures and retries. Keep raw transcripts out of Git.
   Exclude the history branch from push triggers to prevent recursion. Use short-lived artifacts for diagnostics.
4. Generate a trend table for each agent. Show the approved reference, last successful comparable run, and candidate.
   Open or update one issue per regression. Check daily for missing scheduled results and alert after eight days.
5. Before publishing, require successful live evidence from the trusted workflow for the same distribution,
   installer, cases, scorer, policy, and agent versions within eight days. Reuse it for documentation-only changes
   with identical inputs. If absent or stale, run the suite for the tag and block publication until it passes.

## 4. Control reference changes

- Generate a candidate reference explicitly. Require a reviewed diff with the reason, affected agents, and evidence.
  Never promote the latest successful run automatically. Lower approved budgets after intentional reductions.
- In CI compare against the pull request base or pre-push `main` revision, including when a candidate edits its own
  reference or policy. For new branches use the merge base with `main`. Fail closed if the comparison is unavailable.
- Bootstrap once from a recorded revision. Require separate approval for budget increases, removed cases, or weaker
  checks through a protected workflow environment. Keep the original results available for long-term comparisons.

## Acceptance tests

- [x] Two clean measurements produce identical output. OpenCode and ten cases appear in the report;
  other agents remain explicitly deferred.
- [x] Add one byte over budget, duplicate the global guidelines, remove a required rule, and break a skill reference.
  Each mutation fails independently and identifies the affected target.
- [x] Verify a failing staged change and a failing outgoing branch stop their respective hooks.
- [ ] Push a deliberate regression to a test branch and confirm GitHub reports the failure and retains its evidence.
- [x] Simulate a noisy run, a confirmed task regression, missing telemetry, and a model upgrade.
  Confirm each receives the specified outcome without overwriting prior results.
- [x] Verify that raising the budget in the same change cannot silently turn a failure green.
- [x] Rehearse a release without publishing. Confirm stale, missing, or failed evidence stops the build.
- [x] Demonstrate two historical comparisons, a missed-run alert, and recovery after a fix.
- [x] Report tokens and conservative estimated cost, provide a quick default comparison with
  explicit full validation, reuse unchanged passing evidence, and enforce per-run and UTC daily
  launch budgets. Only full evidence qualifies for release verification.
- [x] Share run budgets across retries, price only known models, aggregate all repetition
  tokens, resume checkpointed sessions, retain local usage history, and fail closed when live
  evidence is missing or hosted inference is disabled.
