# Selecting initial standards in OpenCode

**OpenCode 2.6.7 · macOS · 2026-12-22 · rules from `4f5ab77`**

Use the [standalone launcher](../README.md#select-technical-standards-for-an-opencode-session)
when the task's scope is known. Keep ordinary launches on the full distribution.
In scripted requests for all 13 fixtures, the selected standards and the complete general guidelines
appeared once before the first edit. No other technical rule body appeared.
These tests establish delivery. They cannot tell whether a model will follow the guidance.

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

## Startup estimates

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
No model inference ran. Scripted token counters provide no evidence about billed usage or whole-session savings.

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

The live release suite still measures the ordinary installation.
Keep profile measurements separate until model behavior, task outcomes and session cost have been calibrated.
