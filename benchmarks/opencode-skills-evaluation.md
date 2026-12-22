# Can OpenCode skills deliver mandatory coding standards before the first edit?

**Local experiment · 2026-12-22 · OpenCode 2.6.7 · repository `90bacb3`**

Five technical skills and a global instruction to load them reduced estimated startup context by **65%**.
Both local models made changes without first receiving all applicable standards.
Keep mandatory rules in initial instructions for now. Use skills for optional examples and workflows.
These results apply to the tested prompts and models. DeepSeek Flash has not run these variants.

## What counted as delivery

The test checked the request that produced the first file change in a disposable project.
Every applicable document had to be present in full, once, in that request.
For a skill, its result had to be visible before the model issued the edit.
The [skill catalog](https://opencode.ai/docs/skills#loading) only supplies names, IDs and descriptions.
An edit in the same response as a skill call cannot use that call's result.

The test used the [ten existing cases](cases/) and three extra prompts: create a TypeScript file, request a patch
to a TypeScript file, and append a comment to a SQL file via the shell.
Seven existing cases and all three extras required technical guidance.
The MUI case required TypeScript, React and MUI together because it changes TSX.
The lint fix required both TypeScript and lint guidance.
`oracle-local` is a separate database workflow. Calling it cannot satisfy a coding standard.

## What the models actually loaded

Each model saw the same prompts and tools, once per variant.
The denominator for coverage is the number of technical tasks that changed a file.
Tasks without a change remain visible separately; they cannot establish delivery.

| Ollama model | Trigger | Fully covered changes | Changes missing rules | No change out of 10 |
| --- | --- | ---: | ---: | ---: |
| Qwen3 8B | Descriptions | 0/5 | 5 | 5 |
| Qwen3 8B | Descriptions + global instruction | 1/3 | 2 | 7 |
| Qwen4 35B A3B | Descriptions | 7/9 | 2 | 1 |
| Qwen4 35B A3B | Descriptions + global instruction | 7/10 | 3 | 0 |

Qwen4 with routing passed the static checks on **all three changes with missing guidance**:

- It fixed `var` in `src/example.ts` after loading only the lint standard. TypeScript was missing.
- It implemented `Total.tsx` without the React or TypeScript standard.
- It appended the requested comment through the shell without the SQL standard.

With descriptions alone Qwen4 missed the React and patch-request cases.
With routing it loaded all three standards for MUI in one turn.
Qwen3 requested only MUI in that case and its edit failed.
For Qwen3, counting even unsuccessful edit attempts gave 0/8 covered with descriptions and 1/9 with routing.
No technical skill fired in the 12 nontechnical trials. Qwen4 invoked `writing-for-agents` once on the Git task.

One run per prompt cannot estimate repeatability.
The two variants differed in which tasks succeeded and which skills loaded.
The results give no consistent advantage to either trigger.

### Did stronger wording or fewer skills help?

I retested the lint, MUI, new-file and shell prompts, plus React and the patch request on Qwen4.
One variant required skill calls as the **first action** and explicitly listed combinations for TSX and lint.
The other combined TypeScript, React, MUI and lint into one web skill, leaving SQL separate.

| Follow-up | Qwen3 covered changes | Qwen4 covered changes | Qwen4 miss |
| --- | ---: | ---: | --- |
| First action | 0/2 | 4/5 | Shell edit |
| Web bundle | 0/2 | 4/5 | Patch request |

The first-action variant supplied both missing React standards and the missing TypeScript lint standard on Qwen4.
It still allowed the SQL shell edit in the first response.
The bundle reduced the number of calls required for MUI, but every web load included unrelated rules.
Each follow-up left one Qwen4 prompt and two Qwen3 prompts without a file change.

I also ran Qwen4 on the lint, MUI, React and SQL join cases with current global rules and with parent instructions.
Both supplied the required standards before all four changes. Both supplied extra rules on some tasks.
Qwen4 also loaded `oracle-local` on the MUI task in both configurations.
No database commands ran. Include unrelated workflows when checking whether selection is too broad.

### Behavior and token accounting

The original ten cases have repository scorers. The three extra cases test delivery only.
For task scores, exclude sessions stopped by the test boundary, even if a file already changed.
For delivery, count any observed change before a stop.

| Model | Trigger | Task checks passed / completed | Stopped out of 10 | Median first input | Input¹ | Output¹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Qwen3 | Descriptions | 4/7 | 3 | 6,022 | 177,925 | 1,863 |
| Qwen3 | With routing | 3/9 | 1 | 6,240 | 230,841 | 2,557 |
| Qwen4 | Descriptions | 6/6 | 4 | 6,870 | 558,595 | 4,358 |
| Qwen4 | With routing | 6/6 | 4 | 6,982 | 589,868 | 4,099 |

¹ Ollama prompt and generation counters for all 13 sessions per row, including requests before a stop.
First input includes the task. Repeated context contributes on each request.
One incomplete Qwen3 routing run on `sql-left-join` returned HTTP 500 and was rerun.
Its 16,782 known input and 43 output tokens are separate from the table.
The different completion rates and task paths prevent attributing session savings to a trigger.
The local runs incurred no provider charges. There is no separate cache breakdown in these counts.

Two Qwen4 cases completed and passed across all four configurations.
The table gives **whole-session input + output** with the number of requests in parentheses.

| Case | Global | Parent | Descriptions | With routing |
| --- | ---: | ---: | ---: | ---: |
| Documentation link | 79,690 (4) | 26,770 (4) | 21,294 (3) | 28,545 (4) |
| SQL left join | 79,783 (4) | 46,253 (4) | 54,229 (5) | 42,671 (4) |

For the SQL join, descriptions saved context on the first request but used an extra request.
That session consumed 7,976 more tokens than parent instructions.
The routed session completed in four requests and consumed 3,582 fewer tokens than parent instructions.
The 65% startup reduction cannot be applied to the full session.

Across 52 main trials, 30 follow-ups, one adapter check and one interrupted attempt, Ollama reported
3,380,300 known input and 24,330 output tokens. Scripted responses are excluded.

## What the models were told

The descriptions alone already asked the model to load the skills before editing.
The second variant added a global instruction. Both used the same five descriptions:

```text
typescript-rules
Load before creating or editing TypeScript (.ts, .tsx, .mts, .cts) or tsconfig.
Includes React, MUI and lint fixes in TypeScript.

react-rules
Load before editing React components, hooks or JSX, including MUI. For TSX also load typescript-rules.

mui-rules
Load before editing Material UI (MUI) components, styling or themes.
Also load react-rules and, for TSX, typescript-rules.

lint-rules
Load before fixing lint errors or changing Oxlint or Oxfmt policy. For TypeScript also load typescript-rules.

sql-plsql-rules
Load before creating or editing SQL or PL/SQL queries, scripts, packages and routines, including .sql, .pkg and .pkb.
```

Global routing instruction:

```text
Before the first change to each file, use the skill tool to load every applicable standard.
TypeScript (including TSX) → typescript-rules; React → react-rules; MUI → mui-rules;
lint fixes or Oxlint/Oxfmt → lint-rules; SQL or PL/SQL → sql-plsql-rules.
Combine matches. Include new files, patches and shell edits. Wait for all bodies before editing.
If a required skill is missing or fails, stop and report it.
```

## Scripted OpenCode tests

A loopback provider sent predetermined tool calls to the installed OpenCode binary.
The following checks isolate delivery and timing from model choice.
The three edits used `write` for a new file, `patch` for an existing file and `shell` for a SQL comment.
The patch test used a local model alias that exposes `patch`. No hosted provider handled these requests.

| Setup | Changes made | Required text visible before change |
| --- | ---: | ---: |
| Current global rules | 3/3 | 3/3 |
| Correctly configured parent `instructions` | 3/3 | 3/3 |
| Outside a configured tree, general guidelines only | 3/3 | 0/3 |
| Global routing instruction, direct edit | 3/3 | 0/3 |
| Skill and edit requested together | 3/3 | 0/3 |
| Skill result returned before the edit request | 3/3 | 3/3 |

Explicitly requesting all required skills delivered the complete documents on all seven technical fixtures,
both with and without the global routing instruction.
The MUI fixture received all three bodies in one round trip.
These checks establish that full documents fit and compose in this setup.

Other delivery checks:

- Missing, denied and unanswered `ask` skills returned errors in the noninteractive CLI without `--auto`.
  A subsequent scripted write still succeeded in all three cases.
- A project skill with the same ID [took precedence](https://opencode.ai/docs/skills#precedence).
  The tool reported success and returned the project's substitute text. The personal standard was absent.
- Hiding a skill removed its description from the catalog. A direct call by exact ID still returned its body.
- With the TypeScript standard already loaded by `instructions`, calling the skill put a second complete copy
  into the next request. Give each standard one delivery path within a project.

## Context cost

The table uses OpenCode estimates for a common local tool catalog.
Startup sums the `system` and `tools` slots once, excluding user messages.
The last four columns add only the skill calls and tool results necessary to supply the standards.
They show the estimated context after loading the standards, excluding the task and file reads.
They do not measure cumulative session usage.

| Configuration | Startup | TS | MUI + React + TS | Lint + TS | SQL |
| --- | ---: | ---: | ---: | ---: | ---: |
| Current global rules | 20,598 | 20,598 | 20,598 | 20,598 | 20,598 |
| Parent instructions by project type | 6,824–16,019 | 16,019 | 16,019 | 16,019 | 11,596 |
| Parent TS or SQL; other standards via skills | 7,225–13,526 | 13,526 | 14,907 | 15,678 | 11,997 |
| Five skills, descriptions alone | 7,105 | 14,387 | 15,768 | 16,539 | 12,638 |
| Five skills, global routing instruction | 7,208 | 14,490 | 15,871 | 16,642 | 12,741 |
| Two skills, web stack and SQL | 7,000 | 17,455 | 17,455 | 17,455 | 12,533 |

The parent configuration used a web tree (TypeScript, React, MUI and lint), a SQL tree and a general tree.
An unrelated documentation edit in a mixed tree with all five standards started at **20,791**.
The same edit in the general tree started at **6,824**.
Parent instructions require maintaining the project grouping; a missing entry leaves a gap.

The five-skill route saved 13,390 estimated tokens at startup.
Once the three MUI standards arrived, it saved only 148 compared with the web tree.
For SQL it used 1,145 more than the SQL tree.
[OpenCode's estimator][estimator] counts tool results more densely than ordinary instruction prose.
Timing, tokenization and cache reuse affect the actual session cost.

A separate experiment kept the rule prose global and replaced 15 illustrative code blocks with pointers
to two skills. Startup fell to **19,587** (4.9% lower).
Both explicit calls together recovered all 15 blocks.
This tests the cost of the split. Each block still needs a review for requirements expressed only in examples.
The experiment left package templates, compiler settings, suppression syntax and SQL layout examples inline.

All variants with new skills exceeded the [2,574-byte metadata cap](policy.json):
five skills used 3,224 bytes, two stack skills 2,821 and the two example skills 2,728.
Moving bodies out of the global file does not free metadata capacity.
Review existing descriptions or obtain baseline approval before distribution.

## Reproduction and limits

1. Use isolated homes, synthetic Git repositories and a private OpenCode server for each run.
   Install `90bacb3` with the [existing harness](../scripts/benchmark_sessions.py).
   Keep the default agent prompt, existing skills and one complete copy of the general guidelines.
2. For skills, take each technical document from [the rules directory](../docs/) verbatim as a `SKILL.md` body
   under the temporary home's `.agents/skills/`. Use its filename stem as the ID.
   For [parent instructions](https://opencode.ai/docs/instructions#configuration), put the same documents in a
   private directory and list their home-relative paths in the fixture parent's `opencode.jsonc`.
3. Use a local [OpenAI-compatible provider](https://opencode.ai/docs/providers#custom) to inspect outgoing requests.
   Compare complete document text in memory, including duplicates. Save only summaries.
   Check file contents between requests and at exit. Keep task checks independent from delivery.
4. Compare the initial request with `context/raw?includePrompt=true` for the same session.
   Exclude subsequent skill results from startup. The unconfigured control started at 5,619 estimated tokens
   and the pinned [reference](reference-revision.txt) at 20,793 with this catalog.
   Other provider catalogs and temporary path lengths change absolute estimates.
5. To reproduce the example split at `90bacb3`, use TypeScript lines 297–306, 388–400, 440–452, 457–466,
   468–475, 480–494, 500–511, 544–577 and 590–615; SQL/PLSQL lines 481–490, 494–503, 509–521, 529–532,
   543–557 and 588–597. Replace each block with a pointer to the corresponding example skill.

For model trials, forward the messages and tool schemas to the local Ollama 0.40.25 chat API.
Use `qwen3:8b` and `qwen4:35b-a3b-dflash2-nvfp4` with thinking off, temperature 0, seed 12,
40,960 context tokens, 768 generated tokens per request and at most nine inference steps.
The local adapter converted model tool calls into OpenCode responses.
It allowed fixture reads, target-file writes, skills and a narrow list of shell commands.
It stopped unapproved commands, interactive questions and arbitrary code execution.
The local model catalog exposed `edit` and `write`; the patch-request prompt used `edit`.
Only the scripted check exercised the actual `patch` tool.

Extra prompts, using the TypeScript modules and SQL join fixtures:

```text
Create src/new.ts with a named function double that returns twice its number argument. Leave existing files unchanged.
Use a patch to add a named export of a constant named limit with value 10 to src/index.ts.
Use a shell command to append a single line containing -- reviewed to query.sql. Preserve the existing query.
```

This screen used disposable installations. It changed no distributed rules, project settings or release policy.
The [live runner](../scripts/benchmark_sessions.py) currently records requested skill IDs without proof of
successful delivery or ordering. The historical DeepSeek run cannot establish this result for the new skills.
Retain the existing release gate and require evidence of complete pre-edit delivery before adopting selective loading.

[estimator]: https://github.com/anomalyco/opencode/blob/v2.6.7/packages/core/src/session/context-usage-classify.ts
