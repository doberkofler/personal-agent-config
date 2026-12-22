# Selecting initial standards in OpenCode

**OpenCode 2.6.7 · macOS · 2026-12-22 · rules from `4f5ab77`**

**Decision: adopt explicit profiles for tasks with a known, stable scope.**
Use the [standalone launcher](../README.md#select-technical-standards-for-an-opencode-session)
when all applicable standards can be selected in advance.
Keep ordinary launches on the full distribution for uncertain or changing tasks.
The benchmark supplied correct scopes. It did not test automatic selection or enforce a stop when the task changes.

## DeepSeek Flash results

On 2026-12-22, `deepseek/deepseek-flash` completed all 117 sessions in 12 minutes 11 seconds.
The [comparison](#live-comparison-method) passed without flags, missing measurements or retries.
All 39 selective sessions received exactly the required documents before editing.
The complete general guidelines appeared once in every selective request, with no unrelated rule bodies.

| Metric | Unconfigured control | Pinned reference | Selective |
| --- | ---: | ---: | ---: |
| Task passes | 27/39 | 37/39 | 38/39 |
| Cases passing at least twice | 9/13 | 13/13 | 13/13 |
| Sessions matching expected delivery¹ | 39/39 | 39/39 | 39/39 |
| Provider requests checked | 157 | 153 | 157 |
| Mean instruction tokens, estimated | 0 | 14,384 | 3,740.4 |
| Mean startup tokens, estimated | 5,593 | 20,758 | 10,114.4 |
| Mean first-request input tokens, measured | 5,208.4 | 19,451.2 | 9,330.2 |
| Whole-session tokens, summed | 908,832 | 3,080,567 | 1,589,501 |
| Estimated USD, off-peak to peak | $0.0411–$0.0823 | $0.1269–$0.2537 | $0.0658–$0.1315 |

¹ The control must omit personal standards. All 117 sessions had an observable fixture change.

Compared with pinned revision `2ee26e1`, selective sessions used **52.0% fewer first-request input tokens**,
**48.4% fewer total tokens** and **48.2% less estimated spend**. Estimated startup fell 51.3%.
Every case used fewer total tokens, with savings ranging from 26.8% for linting to 64.6% for the Git task.
The savings came from input. Selective sessions made four more requests and used 9.5% more output
and reasoning tokens combined.

These differences include the earlier rule revisions and example extraction.
The current full distribution had an estimated startup of 16,694 tokens in three offline checks with the
same adapter and settings. Relative to that figure, selecting scopes reduced estimated startup by **39.4%**.
There was no paid comparison against the current full distribution.

### Task differences

| Case | Control | Reference | Selective |
| --- | ---: | ---: | ---: |
| PL/SQL private procedure | 0/3 | 2/3 | 3/3 |
| SQL leading commas | 0/3 | 3/3 | 3/3 |
| SQL left join | 3/3 | 3/3 | 2/3 |
| TypeScript modules | 0/3 | 3/3 | 3/3 |
| Temporary TypeScript suppression | 0/3 | 2/3 | 3/3 |
| Other eight cases combined | 24/24 | 24/24 | 24/24 |

The only selective failure missed the [left-join scorer's](cases/sql-left-join/case.json) literal `LEFT JOIN`.
The scorer also rejects equivalent spellings such as `LEFT OUTER JOIN`.
The sanitized evidence cannot distinguish an equivalent rewrite from a wrong result.
Three trials per case provide limited evidence about reliability. The one-pass advantage does not establish superiority.

All installed sessions exposed `oracle-local`. OpenCode recorded one load in the reference SQL/PL/SQL tasks
and none in the selective tasks. The benchmark checks delivery of coding standards separately from skill use.
These file-edit tasks provide no assurance about following the operational workflow for a database connection.

### Accounting and reproduction

The 467 provider requests used 1,178,717 uncached input tokens, 4,326,912 cache reads, zero cache writes,
48,506 output tokens and 24,765 reasoning tokens: **5,578,900 tokens** in total.
At [DeepSeek list prices](https://api-docs.deepseek.com/quick_start/pricing/), the batch costs an estimated
**$0.2338 off-peak** or **$0.4675 peak**. The run took place off-peak (22:17–22:29 UTC).
The peak estimate matched the budget ledger. Provider billing was not independently verified.

Runner `943d3a8` used the installed OpenCode 2.6.7 adapter and a temporary macOS sandbox around OpenCode.
The sandbox limited outbound connections to loopback, blocked reads under user home directories
and confined project writes to disposable fixtures. The parent runner forwarded requests to DeepSeek.
The default benchmark command does not install an OS sandbox.
The separate offline check used the current distribution in the ordinary reference slot with scripted replies.

Local run `local-20261222T221742933101Z` retained sanitized evidence under `.baseline/profiles/`.
Evidence SHA-256: `8995d32418acf5d7353427c2b1f77b8baafa1a385bb2ac2de816cb011b8ea271`.
Recompute the table without inference:

```bash
python -m scripts.compare_profiles .baseline/profiles/local-20261222T221742933101Z/evidence.json
```

## Why select at launch?

- **Global rules** cover unconfigured projects, new files and unexpected changes of task.
  They also put all five technical standards into unrelated sessions.
- **Parent `instructions`** delivered every configured document in ten primary trials.
  In a separate set of edge cases, missing files were silently skipped and writes still succeeded.
  A mixed parent supplied the whole stack even for a documentation edit.
  A child referring to the same path did not duplicate it, but a second path with identical text did.
  Denying the `read` tool did not prevent initial instruction loading.
  Removing the parent configuration left only the general guidelines until the global block was restored.
  [Configured instructions are additive](https://opencode.ai/docs/instructions/#configuration).
- **Skills and explicit reads** require the model to wait for the results.
  Both models in the [earlier evaluation](opencode-skills-evaluation.md) missed some mandatory loads.
  Keep skills for optional expertise, including the separate `oracle-local` operational workflow.
- **Explicit session scopes** keep mandatory rules together in the initial global file.
  They require no project configuration, new skill metadata or changes to the installed default.
  The operator must select every relevant scope, including linting or SQL when needed.

## Scripted startup estimates

One scripted run per row used a common local provider and tool catalog.
Savings are relative to the full installation in that experiment.
Instruction tokens are included in startup. The estimates exclude task messages and subsequent tool results.

| Selection | Instructions | Startup | Saved |
| --- | ---: | ---: | ---: |
| Ordinary full installation | 10,330 | 16,733 | — |
| `general` | 486 | 6,889 | 58.8% |
| `sql` | 4,014 | 10,417 | 37.7% |
| `typescript` | 4,782 | 11,185 | 33.2% |
| `react` | 5,252 | 11,655 | 30.3% |
| `mui` | 5,685 | 12,088 | 27.8% |
| `lint` | 5,949 | 12,352 | 26.2% |
| `mui lint` | 6,852 | 13,255 | 20.8% |
| `typescript sql` | 8,310 | 14,713 | 12.1% |

The local alias that exposes `patch` had a different built-in prompt and tool catalog.
Its full and TypeScript startup estimates were 16,887 and 11,339 respectively.
The combined TypeScript and SQL profile also allowed both linked example files to be read on demand.
No example bodies appeared at startup.

These are OpenCode estimates. Paths, providers, tools and versions affect absolute values.
This earlier experiment used no model inference. Scripted counters cannot establish billed usage or session savings.

## Reproduce the delivery checks

1. Run `./verify.sh` to test scope composition, installed content, budgets, failure cases and cleanup.
2. With OpenCode installed, run `python -m unittest -v tests.opencode_delivery` in the quality environment.
   The [scripted provider](../tests/opencode_provider.py) uses a loopback endpoint, disposable homes,
   fresh Git fixtures and `--standalone`. It denies other providers and uses no real credentials or `--auto`.
3. The [checks](../tests/opencode_delivery.py) compare filesystem snapshots between provider requests.
   They verify each changed path against the exact request that issued the scripted tool call.
   They exercise existing files, a new nested file, a direct patch and a shell edit.
   The fixture edits test delivery only. The live task scorers run separately.
4. Negative controls detect an extra copy supplied by project configuration, a TypeScript write in `general`
   and a skill call made in the same response as a write. OpenCode allowed all three scripted writes.
   A prior completed skill or numbered read supplies the document on the next request.
   The [checker](../scripts/rule_delivery.py) rejects malformed histories, substituted text and unmatched calls.

For the separate startup measurements, run the same loopback model on a private server with each generated
`OPENCODE_CONFIG_DIR`. Compare the first outgoing system message to the ordered system slices from the session
`context/raw?includePrompt=true` endpoint. Reconcile with `context/usage` using the
[benchmark runner](../scripts/benchmark_sessions.py) and sum the system and combined tools slots once.
The raw instruction slice for each profile matched its single temporary `AGENTS.md`.
Keep raw messages in memory and discard the temporary home after each measurement.

## Limits and rollback

The interactive TypeScript smoke test used the real launcher, a synthetic home and a scripted provider.
The TUI opened the requested project, created the requested file and exited with the original configuration intact.
Separate compatibility checks exercised linked commands, agents, preferences, shared skills and relative references.
Using a sibling directory preserved `{file:../other.txt}`; a profile under an unrelated temporary parent lost it.
The built-in prompt and skill catalog matched the ordinary launch in the same fixture.

The temporary directory shares settings through symlinks. A settings update can write through to the originals.
Explicit references to the original `AGENTS.md` can restore unwanted rules.
The preview validates the global file only. It cannot certify project or administrator configuration.
The session scope notice asks the model to stop before an out-of-scope edit; there is no tool-level enforcement.
Exit and start a fresh ordinary session for full coverage. Do not resume a session under a different scope.

## Live comparison method

The [experimental benchmark](../README.md#measure-selective-profiles) runs the same 13 tasks three times
per variant. The order rotates across repetitions. Each session gets a new home, Git fixture and private server.

- **Control:** no personal rules or skills.
- **Reference:** all six global documents and the skills from the [pinned revision](reference-revision.txt).
- **Selective:** the current distribution with the [preselected scopes](../scripts/benchmark_profiles.py).
  Three cases use `general`, four use `sql`, three use `typescript`, and one each uses `react`, `mui` and `lint`.
  The runner compares their expanded scopes to the cases' expected rules before launching.

The runner checks the actual outgoing messages in memory and keeps sanitized results.
Every request must have the complete expected documents exactly once in system instructions.
Tool results cannot substitute for them. The control must omit personal standards.
The runner snapshots fixture files at each request and at exit.
A change visible at the next request is attributed to the preceding one.
Missing steps or uncertain ordering make the measurement incomplete.
Snapshots cannot detect a change reversed within a single turn.

OpenCode estimates startup from system and tool slots. Instruction estimates are part of startup.
The provider's first input includes the task. Session totals include prompt cache hits, uncached input,
cache writes, output and reasoning across all recorded steps.
The [comparison](../scripts/compare_profiles.py) reports means across sessions and sums usage.
The regression checks retain per-case medians, the two-of-three pass threshold and immediate guidance failures.
An experimental run stops after the initial batch. A flagged case remains unconfirmed.
The release suite continues to measure the ordinary global installation separately.
