# Provenance and maintenance

This document is the source of truth for where `skills/`, `docs/`, and
`commands/` content originates, how external material is adapted, and how
canonical content is distributed to supported agents.

`PROVENANCE.md` itself is not distributed, so these maintenance details add no
runtime context.

## Repository rename

The repository was renamed in place from `awesome-ai-prompts` to
`personal-agent-config`. The slug, the release archive prefix, the managed-block
markers, and every canonical URL now use the new name; the historical commit
links in this document resolve through GitHub's rename redirect.

GitHub preserves issues, wikis, stars, followers, and releases, and continues to
redirect web, `git clone`, `git fetch`, and `git push` traffic from the old slug.
Existing clones still work, but should retarget their remote:

```bash
git remote set-url origin https://github.com/doberkofler/personal-agent-config.git
```

The old name must never be reused for a new repository, or the redirects stop
working.

Installed rules migrate automatically. The installer recognizes the previous
managed-block markers (`<!-- BEGIN/END awesome-ai-prompts -->`), rewrites them
in place with the new markers on the next run, and preserves all content outside
the block. It also still recognizes the superseded one-line marker
`<!-- awesome-ai-prompts <sha> -->`. A file that mixes or duplicates marker
generations is reported as a malformed block and left untouched.

## Skills

### Upstream baseline

- Repository: [mattpocock/skills](https://github.com/mattpocock/skills)
- Last fully audited snapshot:
  [`6634aff`](https://github.com/mattpocock/skills/commit/6634aff3416b6cd9cc6ac825ab68349096ff35eb)
  (2026-12-19)
- Layout: upstream category directories are flattened to `skills/<name>/`.
- Sidecars: upstream `agents/` directories are intentionally omitted. For locally
  user-invoked skills, the installer generates a minimal Codex `agents/openai.yaml`
  with `policy.allow_implicit_invocation: false` in `~/.agents/skills/`.

`Verbatim` below means every retained payload file matched the audited snapshot.
It does not include the intentionally omitted `agents/` sidecars. Each listed
skill is checked offline against retained-payload hashes committed for that snapshot in
[`tests/upstream_snapshot.json`](tests/upstream_snapshot.json) by
[`tests/test_provenance_verbatim.py`](tests/test_provenance_verbatim.py). Run
`python -m tests.test_provenance_verbatim --online` to re-verify those hashes against the pinned
upstream snapshot when network access is available.

All files in the verbatim and adapted skill directories listed below are covered
by the upstream MIT license reproduced in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Locally authored skills and
documents are not covered by that upstream notice.

### Verbatim skills

- [`grill-me`](https://github.com/mattpocock/skills/tree/6634aff/skills/productivity/grill-me)
- [`grill-with-docs`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/grill-with-docs)
- [`grilling`](https://github.com/mattpocock/skills/tree/6634aff/skills/productivity/grilling)
- [`handoff`](https://github.com/mattpocock/skills/tree/6634aff/skills/productivity/handoff)
- [`research`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/research)
- [`writing-for-agents`](https://github.com/mattpocock/skills/tree/6634aff/skills/productivity/writing-for-agents)

### Adapted skills

#### `code-review`

Source:
[`code-review`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/code-review)

Intentional differences:

- Accepts a local document, conversation requirements, or no spec.
- Has no issue-tracker or setup dependency.
- Reviews current uncommitted work as well as fixed-point commit ranges.
- Discloses uncommitted files excluded from a fixed-point review instead of silently including them.
- Launches parallel reviewers only after an explicit user review request.
- Keeps all review work read-only and requires severity, evidence, and impact.

#### `codebase-design`

Source:
[`codebase-design`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/codebase-design)

Intentional difference: uses the local `CONTEXT.md` domain-language convention
instead of upstream `GLOSSARY.md`.

#### `diagnosing-bugs`

Source:
[`diagnosing-bugs`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/diagnosing-bugs)

Intentional differences:

- Uses `CONTEXT.md` instead of `GLOSSARY.md`.
- Records the successful hypothesis in the commit message rather than allowing a
  commit or PR message.

#### `domain-modeling`

Source:
[`domain-modeling`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/domain-modeling)

Intentional differences:

- Retains `CONTEXT.md`, `CONTEXT-MAP.md`, and `CONTEXT-FORMAT.md` instead of upstream's
  `GLOSSARY` names.
- Keeps superseded ADRs with `superseded by ADR-NNNN` status instead of deleting them;
  a replacement ADR records the dropped approach and links the old record.

#### `improve-codebase-architecture`

Source:
[`improve-codebase-architecture`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/improve-codebase-architecture)

Intentional differences:

- Uses `CONTEXT.md`, `CONTEXT-MAP.md`, `CONTEXT-FORMAT.md`, and `ADR-FORMAT.md` instead of
  upstream's `GLOSSARY` names and tracker-aware workflow.
- Allows the initial exploration in the current session when subagents are unavailable or
  declined, and requires disclosing that constraint.
- Keeps upstream's temporary HTML report and before/after visuals, with pinned Tailwind/Mermaid
  CDNs and automatic browser opening for public, non-sensitive repositories; private or sensitive
  reports require explicit consent before opening, with a chat or offline fallback.
- Uses owner-only random temporary files, requires HTML escaping, strict Mermaid security, and
  redaction of secrets and sensitive identifiers before rendering.
- Preserves superseded ADRs and updates domain context during the grilling loop.
- Adopted after a read-only dry run on this repository identified concrete ownership-state
  duplication without overlapping `codebase-design` or `dev-find-reinventions`.

#### `prototype`

Source:
[`prototype`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/prototype)

Intentional difference: records the prototype branch in the implementation commit
instead of requiring an issue tracker.

#### `retro`

Source:
[`retro`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/retro)

Intentional differences:

- Uses each repository's applicable standards documents instead of assuming
  `CODING_STANDARDS.md`.
- Treats separate review as an optional workflow rather than a mandatory stage.
- Requires evidence and a smallest concrete change for every recommendation.

#### `tdd`

Source:
[`tdd`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/tdd)

Intentional differences:

- Uses `CONTEXT.md` instead of `GLOSSARY.md`.
- Keeps the review-stage rule generic instead of requiring `code-review`.
- Uses established or user-specified test seams without routine confirmation.
  Asks when the choice materially affects coverage and remains unclear, or when the user requests approval.

#### `to-spec`

Source:
[`to-spec`](https://github.com/mattpocock/skills/tree/6634aff/skills/engineering/to-spec)

Intentional differences:

- Uses `CONTEXT.md` and `CONTEXT-MAP.md` vocabulary instead of `GLOSSARY.md`.
- Writes no issue tracker or triage labels; returns a local Markdown specification and
  writes a file only at a user-supplied or user-approved path.
- Keeps requirements concise and includes explicit Unresolved Decisions so decomposition
  does not invent consequential defaults.
- Retains durable commands and evidence requirements where they define a decision.
- Adopted after a tracker-independent dry run synthesized this repository's pending
  release-evidence work.

#### `wait-what`

Source:
[`wait-what`](https://github.com/mattpocock/skills/tree/6634aff/skills/productivity/wait-what)

Intentional difference: uses `CONTEXT.md` and `CONTEXT-MAP.md` instead of upstream's
`GLOSSARY` names.

### Local skills

#### `oracle-local`

Locally authored. It has no `mattpocock/skills` source.

### Selected upstream updates after initial adoption

- `handoff`: portable temporary-directory resolution from
  [`0f5e033`](https://github.com/mattpocock/skills/commit/0f5e033ebc47b142f5ffa56a582ede6d9d9bada3).
- `tdd`: document what each proposed seam catches and misses from
  [`3f59913`](https://github.com/mattpocock/skills/commit/3f599139104dfceabc7754eeb91319802f85e042).
- `grilling`: word questions so “yes” accepts the recommendation from
  [`95249b0`](https://github.com/mattpocock/skills/commit/95249b0b49782349740fd9b8c6ce32b4e59e497a).
- `diagnosing-bugs`: prove a forced mutation landed before trusting the red from
  [`f3fc563`](https://github.com/mattpocock/skills/commit/f3fc5632f401156837ee3872f14fe33ccf1024ea).
- `code-review`, `codebase-design`, `research`, and `grilling`: start delegated
  work with fresh context windows from
  [`7739eae`](https://github.com/mattpocock/skills/commit/7739eaed7f8f3915437a8def198a6d0d7206dbc7).

## Documents

No external upstream is recorded for the files under `docs/`; they are local policy
documents maintained in this repository.

`general-guidelines.md` distinguishes routine decisions from actions that need authorization.
Explicit approval checkpoints in commands and skills still apply.

The prose consolidation at `1d5e8aa` kept all six documents in the initial managed block.
It preserved the general guidelines and fenced examples, consolidated repeated TypeScript and lint requirements,
and made the leading commas and declaration-time initialization shown in the SQL examples explicit.
No consuming toolchain is assumed to enforce a rule merely because the configuration guidance names it.

- `general-guidelines.md`, `lint-rules.md`, `sql-plsql-rules.md`, and
  `typescript-rules.md` first appear in repository commit
  [`7b678ab`](https://github.com/doberkofler/personal-agent-config/commit/7b678ab04d501aa38b58ce39f54863109976525e).
- `mui-rules.md` and `react-rules.md` first appear in repository commit
  [`9368ed0`](https://github.com/doberkofler/personal-agent-config/commit/9368ed0ededbbf1bba95a0c6ebf670eae3d0b4d2).
- [SQL and PL/SQL examples](docs/rule-examples/sql-plsql.md) and
  [TypeScript examples](docs/rule-examples/typescript.md) come from the corresponding local rules at `1d5e8aa`.
  The top-level rules own the requirements, including conventions previously shown only in code.

The following inventory uses one-based fenced block numbers in each source at `1d5e8aa`.
Keep exact settings, naming alternatives, required templates and layout conventions available before editing.
Move illustrations only when the initial instructions independently specify the behavior.

| Source | In initial instructions | Optional examples |
| --- | --- | --- |
| TypeScript | 1 strict flags, 2 suppression, 3–6 compiler profiles | 7 shared ESM, 8 TypeDoc, 9 imports |
| TypeScript | Validation and error handling in prose | 10 direct, 11 staged, 12 unsafe parsing, 13 storage |
| TypeScript | Schema, transport and environment contracts in prose | 14 schema, 15 transport, 16 environment |
| SQL names | 2 cursors, 3 records, 4 indices, 6 records, 8 shared types | 1 private names, 5 collections, 7 objects |
| PL/SQL structure | 9 spec, 10 body, 12 signatures | 11 standalone procedure, 13 assignments, 14 calls |
| PL/SQL flow | 17 mixed conditions, 18 cursor layout, 19 null guard | 15 parentheses, 16 operators, 20 Boolean return |
| PL/SQL data | Naming and typing rules in prose | 21 condition, 22 insert, 23 constants, 24–25 anchors, 26 subtypes |
| PL/SQL errors | 28 shared code, propagation and logging rules | 27 context, 29 log and raise |
| SQL layout | Short projection, 32 insert, 33 update, 36 alignment | 30 clauses, 31 query, 34 aliases, 35 joins |

Treat these files as opinionated local standards, not snapshots of vendor
documentation. Verify version-sensitive claims against primary vendor documentation
before changing them. Record an external source here if a future document is imported
or substantially adapted from one.

`general-guidelines.md` treats [WHATWG Living Standards](https://whatwg.org/faq#living-standard)
as primary sources for web platform requirements.
The [WHATWG proposal process](https://whatwg.org/working-mode#new-proposals) and
[TC39 proposal stages](https://tc39.es/process-document/#stages) explain how proposed changes enter standards.

`react-rules.md` follows [React's guidance to prefer function components](https://react.dev/reference/react/Component).
Destructuring props in the signature is a local style preference.
`mui-rules.md` bases its explicit-unit guidance on the
[MUI System sizing transform](https://mui.com/system/sizing/#supported-values).
Testing theme-dependent UI with the app's theme is local policy.

`sql-plsql-rules.md` requires uppercase keywords and lowercase non-keyword code,
with case preserved in quoted identifiers and string literals. This is local formatting
policy, not an Oracle requirement.
The local policy assumes `PLW-07203` is enabled and defaults to `NOCOPY` when safe.
It requires identical parameter declarations, including `NOCOPY` (`PLW-05000`).
See [Oracle Database 19c compiler warnings](https://docs.oracle.com/en/database/oracle/oracle-database/19/errmg/PLW-05000.html).
The examples follow the Oracle Database 19c PL/SQL Language Reference for
[parameter modes](https://docs.oracle.com/en/database/oracle/oracle-database/19/lnpls/subprogram-parameters.html),
[return values](https://docs.oracle.com/en/database/oracle/oracle-database/19/lnpls/RETURN-statement.html),
[Boolean expressions](https://docs.oracle.com/en/database/oracle/oracle-database/19/lnpls/expressions.html),
[`IF`](https://docs.oracle.com/en/database/oracle/oracle-database/19/lnpls/IF-statement.html),
[`FOR`](https://docs.oracle.com/en/database/oracle/oracle-database/19/lnpls/FOR-LOOP-statement.html) and
[`WHILE`](https://docs.oracle.com/en/database/oracle/oracle-database/19/lnpls/WHILE-LOOP-statement.html).

Examples in the TypeScript documents are guidance; the repository never compiles, lints,
or tests them. Consuming projects own their configurations, dependency versions,
lockfiles, and tests, so no example is claimed to be locally verified.

The TypeScript policy has one ownership chain: `typescript-rules.md` is the canonical
language and runtime-safety baseline, `lint-rules.md` defines its Oxlint/Oxfmt tooling
implementation, and `react-rules.md` adds only React-specific design rules. Suppression
directives and the `any` policy have one form, defined in `typescript-rules.md` and
enforced, not redefined, in `lint-rules.md`. Module-file naming and API-documentation
conventions are also owned by `typescript-rules.md`; `react-rules.md` defers to them
instead of restating them. `lint-rules.md` owns the tooling enforcement model: root
type-aware linting with `tsc --noEmit` as the authoritative gate, per-family rule
scoping, and the replacement invariant that disables a base rule only where its
type-aware replacement is enabled in the same scope. Projects may replace a baseline rule
only with an explicit scoped override and reason, and no override may lower coverage,
lower a rule's severity, or disable a rule without an enabled replacement in that scope.
`typescript-rules.md` also classifies its non-formatting rules: each correctness or
security rule states the failure mode it closes, while readability and architecture
rules (Yoda conditions, declaration placement, complexity thresholds, import grouping)
are documented as guidance rather than defects. Classification clarifies intent; it does
not remove or downgrade any rule.

The compiler-profile guidance distinguishes bundler-owned applications, Node-compatible
ESM, direct Node TypeScript execution, TypeScript extension rewriting, shared
bundler/Node source, and published libraries. It was checked against the official
TypeScript module guidance and the Node.js TypeScript documentation. No profile is
represented as universally applicable, and no example is claimed to be locally
compiler-tested.

The compiler profiles prefer `ES2024` for new projects, with lower targets for older runtimes.
This is local policy, informed by the [target reference](https://www.typescriptlang.org/tsconfig/target.html)
and [TypeScript 5.7 release notes](https://www.typescriptlang.org/docs/handbook/release-notes/typescript-5-7.html).

The runtime-validation guidance requires schema validation before domain use, prefers
inline `JSON.parse()` validation to avoid an unvalidated intermediate value, permits an
explicitly typed staged parse when syntax and shape failures must be distinguished, and
places network, HTTP, body-read, JSON-syntax, and shape failures at the lowest transport
boundary. It names no specific product, module, or function and does not require any
concrete project. It was checked against the Zod documentation.

The domain-oriented skills intentionally use `CONTEXT.md` and `CONTEXT-MAP.md` for
glossaries and `docs/adr/` for decisions. This differs from upstream's current
`GLOSSARY` naming and must remain consistent across `domain-modeling`,
`grill-with-docs`, `wait-what`, `tdd`, and `diagnosing-bugs`.

## Commands

The files under `commands/` are locally authored and have no external upstream.
They are OpenCode-style command protocols that the installer distributes to every
supported agent's command directory.

- `dev-reset.md` and `dev-verimode.md` first appear in repository commit
  [`3e56d9d`](https://github.com/doberkofler/personal-agent-config/commit/3e56d9d56acddcb7cbcf305986d3691b44f98a16).
- `dev-decompose.md` first appears in repository commit
  [`a51dc4f`](https://github.com/doberkofler/personal-agent-config/commit/a51dc4f3117d7118cce18bf06d653411c4e0ad9d).
- `dev-find-reinventions.md` first appears in repository commit
  [`a650280`](https://github.com/doberkofler/personal-agent-config/commit/a6502800aaca063f3e2cc8f97df206d0ead35aab).

## Synchronization and adaptation

There are two distinct operations:

1. **Upstream synchronization** is a manual review of external source changes before
   they enter this repository.
2. **Local distribution** copies this repository's accepted canonical content to
   agent-specific user directories.

`sync_ai_rules.py` performs only local distribution. It does not pull changes from
`mattpocock/skills` or any documentation source.

### Upstream skill update protocol

1. Read this file before comparing or adopting upstream skills.
2. Compare every borrowed skill against a pinned upstream commit.
3. Preserve every intentional difference unless the user explicitly changes it.
4. Record selected upstream commits and any new divergence here.
5. Advance the audited snapshot only after checking every borrowed skill.
6. Keep only generic, self-contained skills. Remove issue-tracker and personal-workflow
   dependencies unless this repository explicitly adopts them.
7. Flatten upstream category paths to `skills/<name>/` and omit upstream `agents/`
   sidecars.
8. Validate frontmatter and every cross-skill reference.

### Document update protocol

1. Identify whether the change is local policy or a version-sensitive vendor claim.
2. Validate vendor claims against primary documentation for the applicable version.
3. Keep each rule in one `docs/*.md` source file; do not duplicate it in `README.md`
   or `AGENTS.md`.
4. Record newly imported or adapted external sources in this document.

### Local distribution

Running `python3 sync_ai_rules.py`:

- concatenates `docs/*.md` in filename order into a marked repository-owned block
  (`<!-- BEGIN/END personal-agent-config -->`) inside each agent's native global rules
  file, replacing only that block and preserving content outside it; an existing
  rules file without the block is left intact and the block is appended;
- copies `docs/rule-examples/*.md` beside each selected rules file under `rule-examples/`.
  The same relative links work in source and installed rules. Each example has its own manifest entry;
- copies each `skills/<name>/` payload file to `~/.agents/skills/` and
  `~/.claude/skills/`, omitting only a top-level `agents/` sidecar directory and
  `.DS_Store` files (a nested `agents/` directory is kept). For skills with
  `disable-model-invocation: true`, it generates `agents/openai.yaml` with
  `policy.allow_implicit_invocation: false` in `~/.agents/skills/` only, so Codex
  preserves the manual-only invocation policy without storing a second source copy;
  existing user-owned sidecars are never adopted or overwritten;
- copies each command to every agent's command directory, preserves its description,
  `$ARGUMENTS`, and explicit user-invocation flag, and reports matching native OpenCode
  skills under `~/.config/opencode/skills/` that override shared copies. Agent selection via
  `agent: plan` is OpenCode-specific; unsupported frontmatter is ignored by other loaders;
- records every managed file and rules block, with its SHA-256, in
  `~/.ai-rules/manifest.json`, alongside the installed repository commit.

Ownership is explicit. A target path that exists but is not recorded in the manifest
is user-owned and is never overwritten. A recorded path whose content no longer
matches its recorded hash is locally modified; unless `--force` is given, the run
stops before mutating anything. Pruning removes only paths recorded as managed by the
previous manifest and inside the selected scope, so unrelated and locally added files
survive installation, update, and removal. The first run after an upgrade migrates the
previous `installed` and `managed-skills` files: paths the old installer managed are
adopted with their current content as the baseline, then refreshed.
For a listed legacy skill, adoption covers only files in its current distribution payload.
Direct uninstall of a legacy installation without a manifest stops before making changes.

Every run is planned before it mutates anything:

- `--dry-run` prints the exact plan (creates, updates, conflicts, removals, unchanged)
  and changes nothing, including on a conflicting target;
- `--agent <name>` (repeatable) limits the run to named agents and leaves every other
  agent's installed content untouched; the default remains all agents;
- each changed file is written atomically;
- a timestamped backup of every touched path is written under `~/.ai-rules/backups/`
  before the first mutation;
- if any mutation fails, the whole run is rolled back and the backup is discarded;
- `--uninstall` removes only manifest-owned, unmodified content and preserves content
  outside the managed block; locally modified managed files are kept unless `--force`
  is given. A retained rules block keeps its linked examples.
  Shared skills remain until the last installed consumer is removed;
- `--restore [BACKUP]` restores an installer-created backup (default: latest).

`--check` reports three statuses:

- **repository** compares the revision recorded in the manifest with the fetched
  upstream revision (`up to date`, `update available`, or `unknown`). This status is
  informational and does not affect the exit code, because a verified release archive
  has no git metadata to compare;
- **integrity** checks installed files and managed blocks against their recorded SHA-256
  and reports `modified`, `missing`, and `unexpected` (unmanaged collisions);
- **synchronization** compares recorded hashes with the current source, including
  uncommitted changes. It reports `new`, `outdated`, and `obsolete` paths.
  The manifest's rules blocks identify which agents should receive new files.

The exit code is nonzero for integrity drift, pending synchronization, or an
unreadable or absent manifest, including a legacy-only install.

The check never mutates installed content.

The script uses user-level directories, symlinks no content, and requires no
administrator rights. Sync and uninstall leave the former `~/.pi/agent/skills/`,
`~/.config/opencode/docs/`, and `~/.claude/rules/` directories untouched.
Their names and contents alone cannot prove ownership.

### Release artifacts and trust model

The recommended installation no longer executes from mutable `main`.
Maintainers run `python3 release.py` to cut a release.
The prompt uses the highest stable `vX.Y.Z` tag directly from `origin` to suggest the
next patch, or `v1.0.0` if no stable tag exists.
The command verifies a clean `main` that matches `origin/main` and requires confirmation
before creating and pushing one annotated tag.
The command does not build, publish, or install artifacts itself.

Pushing the tag triggers `.github/workflows/release.yml`, which runs the test suite.
The internal `scripts/build-release-artifacts.py` builds
`dist/personal-agent-config-<tag>.tar.gz` (via `git archive` at the tagged commit) and
`dist/SHA256SUMS`. GitHub Actions attaches both to the release with `gh release create`.
The installer detects a checkout at a fixed revision and skips `git pull`.

The checksum confirms that the downloaded archive matches the published artifact. It
does **not** protect against a compromised GitHub account, a malicious maintainer, or a
tampered release. Installations should pin an explicit tag, download only over HTTPS
from this repository, and review the script before running it.

Local development runs directly from a working `main` checkout: `python3
sync_ai_rules.py` uses that tree as its source and skips `git pull` when the tree has
local changes (or is checked out at a fixed revision), so rule edits can be installed
and verified before a tag is cut.

OpenCode V2 reads global rules from `~/.config/opencode/AGENTS.md` and loads files, globs,
and HTTP(S) URLs configured through its `instructions` array alongside discovered `AGENTS.md`
files. The installer currently writes only the managed block in `AGENTS.md` and does not
configure `instructions`. Codex loads `~/.codex/AGENTS.override.md` or `~/.codex/AGENTS.md`
through a separate global instructions loader without the project byte budget, so the
installer does not warn about `project_doc_max_bytes` for its global file. That limit applies
to project instructions, which default to 32 KiB ([Codex project loader](https://github.com/openai/codex/blob/254fb6369c0ee81c68cdcf0c996116e7156410a4/codex-rs/core/src/agents_md.rs),
[global loader](https://github.com/openai/codex/blob/254fb6369c0ee81c68cdcf0c996116e7156410a4/codex-rs/codex-home/src/instructions/mod.rs)).
The installer reports Codex and Pi global overrides without modifying them. Pi loads
`~/.pi/agent/AGENTS.override.md` before `AGENTS.md` and has no documented byte limit in its
[resource loader](https://github.com/earendil-works/pi/blob/24110871cb139a4a4cfb77fcec32cc6ceb147708/packages/coding-agent/src/core/resource-loader.ts).
Codex custom prompts are deprecated, but remain a compatibility distribution target.

After changing `docs/`, `commands/`, `skills/`, or distribution behavior:

1. Run `python3 sync_ai_rules.py`.
2. Run `python3 sync_ai_rules.py --check` and require `integrity` and `synchronization` status `ok`; the
   `repository` status is informational.
3. Resolve every validation or size warning, or report the unresolved blocker.
