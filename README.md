# Personal Agent Configuration

## What this is

A personal installer that distributes my agent rules, commands, and skills to the
local configuration of every supported agent. It is a personal policy repository,
not a curated public list: the content encodes my preferences and is published so
that it can be installed and updated with one command.

- **Audience:** primarily me; usable by anyone who wants opinionated, versioned
  agent rules.
- **Scope:** local distribution only. The installer never fetches rules from
  elsewhere; it copies the content committed in this repository.
- **Status:** personal policy. External material is adapted selectively and
  recorded in [`PROVENANCE.md`](PROVENANCE.md).

## Install / update the AI rules

Distributes the rules in [`docs/`](docs/), plus [`commands/`](commands/) and
[`skills/`](skills/), to your local agent configurations:

| Agent | Rules | Commands | Skills |
| --- | --- | --- | --- |
| OpenCode V2 | `~/.config/opencode/AGENTS.md` | `~/.config/opencode/commands/` | reads `~/.agents/skills/` |
| Claude Code | `~/.claude/CLAUDE.md` | `~/.claude/commands/` | `~/.claude/skills/` |
| Codex | `~/.codex/AGENTS.md` | `~/.codex/prompts/` | `~/.agents/skills/` |
| Pi | `~/.pi/agent/AGENTS.md` | `~/.pi/agent/prompts/` | reads `~/.agents/skills/` |

The installer concatenates the six top-level rules into each agent's global file.
Optional examples live in `rule-examples/` alongside that file and can be read on demand.
Skills are written to only **two** directories — `~/.agents/skills/` (read by OpenCode V2,
Codex, and Pi) and `~/.claude/skills/` (read by Claude Code) — because each
harness scans several skills directories at once and duplicate skill names across
them collide. OpenCode V2 officially supports `~/.agents/skills/` as a global
compatibility source; using it avoids a second copy in its native skills directory.

Requires `git` and Python 3.

### Release install (recommended)

Every release publishes a source archive and its SHA-256 checksum under
[Releases](https://github.com/doberkofler/personal-agent-config/releases). Set
`VERSION` to the release tag you want (for example `v1.0.0`), then download,
verify the checksum, and extract.

macOS / Linux:

```bash
VERSION=v1.0.0
BASE="https://github.com/doberkofler/personal-agent-config/releases/download/${VERSION}"
TMP="$(mktemp -d)"
curl -fsSL -o "$TMP/personal-agent-config-${VERSION}.tar.gz" "$BASE/personal-agent-config-${VERSION}.tar.gz"
curl -fsSL -o "$TMP/SHA256SUMS" "$BASE/SHA256SUMS"
( cd "$TMP" && sha256sum -c SHA256SUMS )      # macOS: shasum -a 256 -c SHA256SUMS
mkdir -p ~/.ai-rules/src
tar -xzf "$TMP/personal-agent-config-${VERSION}.tar.gz" -C ~/.ai-rules/src --strip-components=1
python3 ~/.ai-rules/src/sync_ai_rules.py
```

Windows (PowerShell):

```powershell
$Version = "v1.0.0"
$Base = "https://github.com/doberkofler/personal-agent-config/releases/download/$Version"
$Tmp = Join-Path $env:TEMP "ai-rules-$Version"
New-Item -ItemType Directory -Force -Path $Tmp | Out-Null
Invoke-WebRequest "$Base/personal-agent-config-$Version.tar.gz" -OutFile "$Tmp/personal-agent-config-$Version.tar.gz"
Invoke-WebRequest "$Base/SHA256SUMS" -OutFile "$Tmp/SHA256SUMS"
Get-Content "$Tmp/SHA256SUMS"   # confirm it matches Get-FileHash -Algorithm SHA256
New-Item -ItemType Directory -Force -Path "$HOME/.ai-rules/src" | Out-Null
tar -xzf "$Tmp/personal-agent-config-$Version.tar.gz" -C "$HOME/.ai-rules/src" --strip-components=1
python "$HOME/.ai-rules/src/sync_ai_rules.py"
```

### Or clone at a pinned tag

```bash
VERSION=v1.0.0
git clone --branch "$VERSION" --depth 1 https://github.com/doberkofler/personal-agent-config.git ~/.ai-rules/src
python3 ~/.ai-rules/src/sync_ai_rules.py
```

### Local development

If you are developing the rules rather than consuming them, work in a `main`
checkout and run the installer directly against your working tree:

```bash
git clone https://github.com/doberkofler/personal-agent-config.git
cd personal-agent-config
python3 sync_ai_rules.py --dry-run   # preview the plan
python3 sync_ai_rules.py             # install the working-tree content
```

When the script runs from a checkout it uses that directory as its source. It
skips `git pull` when the checkout has local changes (and when it is checked out
at a fixed revision), so you can edit `docs/`, `commands/`, and `skills/` and
re-run to install your edits.

### Update and verify

```bash
python3 ~/.ai-rules/src/sync_ai_rules.py            # install the checked-out content
python3 ~/.ai-rules/src/sync_ai_rules.py --check    # revision, integrity, and synchronization
```

`--check` reports three statuses:

- **Repository:** installed revision compared with upstream (informational).
- **Integrity:** local changes, missing files, and unmanaged collisions.
- **Synchronization:** new, outdated, or obsolete rules, examples, commands, and skill files
  for installed agents, compared with the current source tree.

The check exits nonzero if either required check fails or the manifest is unavailable.
Review local changes before syncing. Sync and uninstall leave untracked files in
former installation directories for manual cleanup, even with `--force`.
To update, install a newer release tag, or
`git -C ~/.ai-rules/src fetch --tags && git -C ~/.ai-rules/src checkout "$VERSION"`.

Optional alias: `alias ai-rules='python3 ~/.ai-rules/src/sync_ai_rules.py'`.

### Select technical standards for an OpenCode session

Ordinary `opencode` launches keep all six rules. For a task with a known scope, start a fresh session
from this checkout with Python 3.12 and a synchronized OpenCode installation:

```bash
python -m scripts.opencode_profile ../my-project mui lint --preview
python -m scripts.opencode_profile ../my-project mui lint
```

`--preview` checks the temporary global file and reports its size without starting OpenCode.
Launching the TUI uses your usual providers, credentials and session storage. Normal inference charges apply.
Select **all** relevant scopes up front. Every profile includes the complete general guidelines once.

| Scope | Additional initial guidance |
| --- | --- |
| `general` | None. Use alone for tasks outside the technical standards. |
| `typescript` | TypeScript |
| `react` | TypeScript and React |
| `mui` | TypeScript, React and Material UI |
| `lint` | TypeScript, Oxlint and Oxfmt |
| `sql` | SQL and PL/SQL. The `oracle-local` operational skill stays separate. |

Combine scopes, e.g. `typescript sql`. Overlapping documents load once.
The selection applies throughout the session. It cannot detect a change of task or enforce a stop before an
out-of-scope edit. If scope is uncertain or expands, start a new ordinary `opencode` session.
Use fresh sessions only. Existing project and configured instructions still apply and may duplicate standards.

The [launcher](scripts/opencode_profile.py) uses `--standalone` and a temporary sibling of `~/.config/opencode/`.
It preserves personal text around the managed block and links other configuration entries to their originals.
This requires symlink support. Settings and resources remain shared; avoid editing configuration in this session.
The launcher removes the temporary directory on normal exit. It makes no project or installer changes.
In the [DeepSeek Flash comparison](benchmarks/opencode-profiles.md#deepseek-flash-results), selective profiles passed
38/39 tasks and used 48.4% fewer total tokens than the pinned reference.
This comparison includes earlier rule changes. Use profiles when the task's scope is known and stable.

### Trust and update model

Installing runs code from this repository. Releases are built by CI from an
annotated `v*` tag and published with a SHA-256 checksum. Verifying the checksum
confirms the downloaded archive matches the published artifact; it does **not**
protect against a compromised GitHub account, a malicious maintainer, or a
tampered release. Pin an explicit `VERSION`, download only over HTTPS from this
repository, and review the script before running it.

### Verification

Use Python 3.12 for development. Create the quality environment once:

```bash
python3.12 -m venv .venv-quality
source .venv-quality/bin/activate
python -m pip install -r requirements-quality.txt
git config --local core.hooksPath .githooks
```

In PowerShell, activate with `.venv-quality\Scripts\Activate.ps1`.
The Git setting selects the repository hooks for this checkout. Check for existing custom hooks first.
The pre-commit hook tests a temporary checkout of the staged files, including partially staged changes.
The pre-push hook checks each distinct outgoing branch or tag tip in isolation.
It skips deletions and blocks the entire push if any check fails.
Commit the verification scripts before pushing: older snapshots without them fail verification.
Local hooks can be bypassed. GitHub Actions runs the same verification on branch pushes, pull requests,
and before publishing releases. Require the `test` check in branch protection to block merges on failure.

Run the local verification wrapper, which also checks whitespace and compares the benchmark
against `HEAD`:

```bash
./verify.sh
python3 sync_ai_rules.py --check
```

Verification checks pinned tool versions, Ruff formatting and linting, strict mypy, and the test suite.
Coverage includes branches and subprocesses, with an 80% minimum combined score.
The provenance test downloads a pinned public snapshot from GitHub. Missing tools and skipped required tests fail.
Distribution integrity and synchronization must both report `ok` after syncing distribution changes.
The installer needs no quality tools. TypeScript examples remain documentation-only.

### OpenCode baseline checks

Continuous baseline checks currently cover **OpenCode only**. Claude Code, Codex, and Pi
baselines are postponed. Installer tests cover all four agents.

`python -m scripts.verify` first runs `python -m scripts.benchmark_config check` and writes
`.baseline/report.json` plus `.baseline/report.md`. The check installs the current tree into a
disposable home, compares it with an independent expected layout, checks required content and
references, repeats the install, verifies user-owned rules survive, and enforces
`benchmarks/policy.json` budgets against `benchmarks/reference.json`. The current fixed budget
is 57,538 bytes for global rules and 2,574 bytes for skill metadata. On-demand commands,
rule examples and skill resources are reported separately. OpenCode V2.6.7 documents no global `AGENTS.md`
truncation limit, so file size alone is not treated as truncation.

Git hooks pass the staged or outgoing snapshot and its comparison revision to verification.
CI also compares against the pull request base or previous remote commit, publishes the report
even when verification fails, and records history on the `baseline-history` branch for pushes
to `main`. History records are compact and sanitized; raw transcripts are never stored.

Generate a reviewed reference candidate explicitly after an intentional change:

```bash
python -m scripts.benchmark_config candidate \
  --reason "Why the baseline changes" \
  --evidence "Link or description of supporting evidence"
```

Lowering budgets or adding cases does not need extra approval. Raising budgets, removing cases,
removing blocking categories, or weakening live thresholds requires the protected
[Approve Baseline Change](.github/workflows/baseline-approve.yml) workflow with environment
`baseline-approval`. A candidate cannot raise a budget in the same change that exceeds the
comparison revision's budget without that approval record.

Live OpenCode measurements use 13 repeatable cases in [`benchmarks/cases/`](benchmarks/cases/).
`benchmarks/reference-revision.txt` pins the approved reference distribution to a full Git
SHA. Each repetition creates fresh homes, synthetic Git projects, and private OpenCode servers
for three variants under the same current model: **control** (no configuration), **reference**
(the pinned revision), and **candidate** (the current tree). This separates model drift from
configuration regressions. It records the OpenCode version, discovered and completed skills,
guidance checks and task outcomes. It runs three repetitions per case and retries initially flagged cases once as a fresh
batch. Missing credentials, telemetry, or timeouts are incomplete evidence, never zeroes or
passes. OpenCode upgrades do not require a policy edit: all variants use the installed version
and the version is retained in evidence and history. Thresholds are five percent and 100 startup
tokens, plus a drop from at least two passing repetitions to fewer than two.

The `opencode-raw-slots-v1` method reports four overlapping readings. Never sum them:

- `instruction_tokens`: estimated global and project instructions in the system prompt.
- `startup_tokens`: estimated system prompt including those instructions, plus the combined tool catalog once.
  Messages, including subsequent skill loads, are excluded.
- `first_request_tokens`: provider input for the first step, including the task and cache reads and writes.
- `session_tokens`: totals across all steps, including the first, with output and reasoning separate.

The runner reconciles ordered CLI events with the context API and checks the reconstructed initial instructions
against the isolated installation. This supports the current static distribution. It cannot certify the timing
of dynamically loaded guidance. A completed skill call alone provides no credit for a mandatory rule.
Compaction, missing steps and mismatched snapshots block a pass. Known usage still counts toward launch budgets.
Older bucket estimates remain readable for usage reporting. Only the current method qualifies for reuse or release.
The 5% threshold now applies to the whole startup estimate, including the built-in prompt and tool definitions.

Run `python -m unittest -v tests.opencode_delivery` separately with OpenCode installed.
This optional test uses disposable homes, synthetic repositories and a scripted loopback provider.
It checks complete rule text in each request that issues a change, then verifies which files actually changed.
Only system instructions and matching, earlier `read` or `skill` results can supply a standard.
Missing, altered, duplicate and unexpected standards fail the check.
The test uses no provider login or inference and supplies no release evidence.

Three tasks test personal conventions without naming them in the task: SQL leading commas, PL/SQL private
procedure naming and one explicitly authorized temporary TypeScript suppression.
Their static checks compare the result with the fixture and can reject equivalent rewrites.
They do not compile code or prove runtime behavior. Inspect each variant's passes out of three:
a reference majority with a control minority suggests a useful distinction, subject to sampling noise.

Live baseline setup:

1. The default model is `deepseek/deepseek-flash`. Set the repository variable
   `OPENCODE_MODEL` to override it.
2. Locally, the runner reuses OpenCode's existing stored login (`opencode auth login`) or
   provider environment variables; the key is only needed for local runs. The hosted live
   workflows are disabled unless the repository variable `OPENCODE_MODEL` is explicitly set;
   without it, GitHub runs only offline checks and local benchmark results remain local.
3. Update `benchmarks/reference-revision.txt` when approving a new reference configuration.

Run live OpenCode benchmarks locally with provider credentials configured:

```bash
./benchmark.sh --usage        # free token and estimated-cost report
./benchmark.sh typescript-input
./benchmark.sh               # quick 1-repetition comparison
./benchmark.sh --full        # release-qualifying 3-repetition comparison
```

The default suite is `quick`: one repetition of control, reference, and candidate per case
(39 sessions). `--full` runs the three-repetition suite (117 sessions before retries).
Passing a case ID runs one repetition
of that case (three sessions) without evaluation and writes `.baseline/live/evidence.json`.
Only a fresh passing `--full` decision with mode `full` and the policy repetition count can
qualify for release verification; quick results are never promoted.

### Measure selective profiles

`./benchmark.sh --profiles` starts a **fresh, paid** DeepSeek Flash comparison by default.
It sends synthetic tasks, applicable rules, tool definitions and session messages to DeepSeek.
The [profile runner](scripts/benchmark_profiles.py) uses a private loopback endpoint to inspect each
request in memory and forward it to the selected provider.
The child process receives a temporary token. The provider login stays in the runner.
Use `OPENCODE_MODEL=ollama/<local-model>` with a locally served model for local inference.

Each invocation runs the 13 tasks three times per variant, with the full run and daily budgets.
The control has no installed rules. The reference uses the pinned global distribution.
Only the candidate uses the [explicit launch profiles](benchmarks/opencode-profiles.md).
The runner checks each selection against the fixture's independent expectations before starting.
It compares snapshots between requests to attribute edits, including shell changes.
An unobserved request or ambiguous edit order makes the measurement incomplete.
Multiple changes within one turn are visible only through their net effect.

The runner checkpoints sanitized metrics after each session in `.baseline/profiles/<run>/evidence.json`.
It writes `evaluation.json` alongside them. It never schedules a retry or writes a release decision.
Flags are unconfirmed. Compare a complete run offline with:

`python -m scripts.compare_profiles .baseline/profiles/<run>/evidence.json`

### Usage, budgets and release evidence

Progress shows per-session and cumulative tokens plus a conservative peak-price estimate.
`./benchmark.sh --usage` reports retained evidence totals in uncached input, cached input,
cached writes, output, reasoning, total tokens, and estimated off-peak/peak USD. DeepSeek Flash
uses its list prices, local `ollama/*` models cost zero, and other models are reported as
unpriced (`n/a`) rather than assigned DeepSeek prices. Reasoning is conservatively billed as
output, so estimates can differ from actual provider billing.

A suite reuses a fresh passing matching decision when inputs, model, and OpenCode version are
unchanged. Matching incomplete runs checkpoint after every session and resume only complete
sessions when inputs, model, and OpenCode version still match; remove `.baseline/quick` or
`.baseline/live` to force new sessions. Completed ordinary runs are archived as sanitized records
under `.baseline/local-history`; usage reporting scans that archive, profile runs and current evidence
without double-counting identical copies. Before launching each session, the runner checks
`OPENCODE_BENCHMARK_BUDGET_USD` (defaults: quick and single case 0.25, full 1.00) and
`OPENCODE_BENCHMARK_DAILY_BUDGET_USD` (default 2.00), using conservative peak cost and a UTC
daily ledger at `.baseline/usage-ledger.json`. Initial and retry sessions share one run budget.
Budgets require a priced model (`deepseek/deepseek-flash` or `ollama/*`). In-flight requests can
exceed the check, so these are launch safeguards rather than provider-enforced billing caps.

The live workflow runs weekly and on distribution changes to `main`. The
[Baseline Monitor](.github/workflows/baseline-monitor.yml) runs daily, keeps trends, opens or
updates one issue per active regression, and closes recovered issues after eight days without
a fresh live run. Release builds require current passing live evidence for the same
distribution, installer, cases, scorer, policy, and reference revision within eight days;
the measured OpenCode version is retained in history. If evidence is missing, stale, or failed
and hosted inference is not configured, the release gate fails closed. If `OPENCODE_MODEL` is
set, the protected live gate runs the suite for the tag and must pass before publication. With
hosted inference disabled, publish the sanitized records from
`.baseline/local-history/records/live/opencode/` to `baseline-history` before tagging. See
[`baseline-ci-plan.md`](baseline-ci-plan.md) for the design and deferred agent scope.

## Cut a release

From a clean `main` checkout that matches `origin/main`, run:

```bash
python3 release.py
```

The prompt shows the highest stable `vX.Y.Z` tag on `origin`.
Press Enter to accept the next patch version (`v1.0.0` if there is no stable tag),
or enter a different unused version.
Review the commit and confirm to create and push the annotated tag.
[GitHub Actions](.github/workflows/release.yml) tests
the tagged commit, builds the archive and checksum, and publishes both to
[GitHub Releases](https://github.com/doberkofler/personal-agent-config/releases).
Local installation is a separate step.

See [`PROVENANCE.md`](PROVENANCE.md) for content origins, intentional adaptations,
upstream maintenance, distribution behavior, and the release process.

## What gets installed

### Rules (`docs/`)

The installer concatenates `docs/*.md` in filename order into each agent's global rules file.

| Document | Focus |
| --- | --- |
| [general-guidelines.md](docs/general-guidelines.md) | Persona, clarification protocol, verbosity, validation sources |
| [lint-rules.md](docs/lint-rules.md) | Oxlint static-analysis and Oxfmt formatting configuration |
| [mui-rules.md](docs/mui-rules.md) | Material UI usage, theming, and color schemes |
| [react-rules.md](docs/react-rules.md) | React component and hook design |
| [sql-plsql-rules.md](docs/sql-plsql-rules.md) | SQL and PL/SQL coding standards |
| [typescript-rules.md](docs/typescript-rules.md) | Canonical TypeScript baseline and Zod validation |

### Optional examples (`docs/rule-examples/`)

Resolve each link relative to the global rules file. For example, OpenCode installs
`~/.config/opencode/rule-examples/typescript.md`.
The installer tracks each copy separately and leaves agent permissions unchanged.
Required settings and package templates remain in the global rules.

- [SQL and PL/SQL](docs/rule-examples/sql-plsql.md): standalone procedure, declarations, conditions, errors and queries.
- [TypeScript](docs/rule-examples/typescript.md): imports, TypeDoc, JSON, storage, transport and environment validation.

### Commands (`commands/`)

OpenCode-style command protocols, distributed to every supported agent's command
directory.

| Command | Purpose |
| --- | --- |
| [dev-decompose.md](commands/dev-decompose.md) | Decomposes a researched plan into wave-ordered, self-contained task specs |
| [dev-find-reinventions.md](commands/dev-find-reinventions.md) | Finds internal duplication and reinvented builtin/framework/npm functionality |
| [dev-reset.md](commands/dev-reset.md) | A formalized epistemic reset protocol |
| [dev-verimode.md](commands/dev-verimode.md) | A verification-first, documentation-grounded response protocol |

### Skills (`skills/`)

Each skill is a directory containing a `SKILL.md`; the installer copies the whole
directory.

| Skill | Purpose |
| --- | --- |
| [code-review](skills/code-review/SKILL.md) | Independent review of a branch, commit range, or worktree against repository standards |
| [codebase-design](skills/codebase-design/SKILL.md) | Vocabulary for designing deep modules and choosing seams |
| [diagnosing-bugs](skills/diagnosing-bugs/SKILL.md) | Diagnosis loop for hard bugs and performance regressions |
| [domain-modeling](skills/domain-modeling/SKILL.md) | Build and sharpen a project's domain model and ADRs |
| [grill-me](skills/grill-me/SKILL.md) | Relentless interview to sharpen a plan or design |
| [grill-with-docs](skills/grill-with-docs/SKILL.md) | Relentless interview that also writes ADRs and a glossary |
| [grilling](skills/grilling/SKILL.md) | Grill a plan, decision, or idea to stress-test it |
| [handoff](skills/handoff/SKILL.md) | Compact a conversation into a handoff document |
| [oracle-local](skills/oracle-local/SKILL.md) | Query, test, and validate against a local Oracle database |
| [prototype](skills/prototype/SKILL.md) | Build a throwaway prototype to answer a design question |
| [research](skills/research/SKILL.md) | Investigate a topic against primary sources and capture the findings |
| [retro](skills/retro/SKILL.md) | Review a coding session for improvements to the agent environment |
| [tdd](skills/tdd/SKILL.md) | Test-driven development and red-green-refactor |
| [wait-what](skills/wait-what/SKILL.md) | Re-pitch the previous message when it did not land |
| [writing-for-agents](skills/writing-for-agents/SKILL.md) | Write skills, `AGENTS.md`, and `CLAUDE.md` for agents |

## General meta-prompts

Short prompts used while working with an agent. Not distributed; kept here for
reference.

| Name | Description | Prompt |
| --- | --- | --- |
| Epistemic reset | Forces separation of fact from inference | “What do you actually know vs. assume here?” |
| Assumption audit | Surfaces hidden priors before they compound | “List every assumption embedded in your last response.” |
| Steelman the opposite | Breaks confirmation bias | “What’s the strongest case against your current approach?” |
| Constraint surfacing | Catches over-engineering and scope creep | “What are you optimizing for, and did anyone ask you to?” |
| Uncertainty declaration | Prevents hallucination laundering | “Rate your confidence per claim and flag what you’d need to verify.” |

## External resources

Inclusion criteria: the link must be a general reference or collection for a topic
covered by `docs/`, `commands/`, or `skills/`, and it must be non-commercial in
intent. One-off blog posts, SEO prompt dumps, and personal marketing pages are
excluded.

### OpenCode

- [awesome-opencode](https://github.com/awesome-opencode/awesome-opencode) - a curated list of OpenCode resources.

### Prompt engineering

- [prompts.chat](https://prompts.chat/prompts) - share, discover, and collect prompts.
- [awesome-prompts](https://github.com/ai-boost/awesome-prompts) - a curated list of prompts.

### Cursor rules

- [awesome-cursorrules](https://github.com/PatrickJS/awesome-cursorrules) - configuration files with custom rules and behaviors.
- [cursor-rules](https://cursor.directory/rules) - Cursor directory rules.

### Frontend design

- [impeccable](https://github.com/pbakaus/impeccable) - curated anti-patterns for impeccable frontend design.
