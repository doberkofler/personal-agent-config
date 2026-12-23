# Skill dry runs

Offline review of adopted and updated skills after advancing `mattpocock/skills` to
`6634aff3416b6cd9cc6ac825ab68349096ff35eb` on 2026-12-23. These dry runs check instruction
coherence and available runtime behavior without paid model inference. They do not replace
smoke tests in the respective agent runtimes.

| Skill | Scenario checked | Outcome |
| --- | --- | --- |
| `code-review` | Fixed-point review with modified and untracked local files | Reports the committed scope, explicitly excludes local work, and offers a separate review |
| `domain-modeling` | Definition references another term; accepted ADR is replaced | Cross-references bold glossary terms; new ADR records dropped approach and old ADR stays as superseded |
| `grilling` | Frontier question needs a repository fact | Fact-finding completes before the session closes; decisions still wait for the user |
| `handoff` | Conversation compacted and later resumed | Handoff starts with timestamp and warns that mutable branch/PR/issue state must be rechecked |
| `prototype` | Logic versus UI question | Reads `LOGIC.md` or `UI.md` directly; local tracker-free capture rule remains |
| `retro` | Session review proposes steering-file changes | Uses `writing-for-agents` for steering-file style while retaining evidence requirements and local standards discovery |
| `tdd` | Test mocks a boundary dependency | Mock behavior must come from recorded response, docs/types, or contract test; local seam-agreement adaptation remains |
| `to-spec` | Synthesize pending release-evidence initiative without a tracker | Produced concise specification with confirmed facts, open decisions, test commands and exclusions; adopted |
| `improve-codebase-architecture` | Read-only review and [offline report](#offline-architecture-report) | Identified duplicated ownership and decision checks; verified the synthetic report in Chromium |

Scripted OpenCode checks cover installation, frontmatter validation, visibility of advertised
skills, explicit loading of user-invoked skills, complete rule delivery and rule adherence on
edits. Existing benchmark cases test coding rules, not skill workflow completion.

## Offline architecture report

On 2026-12-23, generated a synthetic postage-pricing review from the
[HTML scaffold](../skills/improve-codebase-architecture/HTML-REPORT.md#scaffold).
Removed both CDN scripts, used inline CSS for the before/after diagrams and blocked external resources
with a content security policy.

- Created a randomly named temporary HTML file and verified its owner and `0600` mode.
- Escaped `&`, `<`, `>`, double quotes and apostrophes in the repository name, path and diagram label.
  Chromium displayed the original strings as text, including image and script markup.
  Neither element appeared in the DOM.
- Loaded the file in offline Chromium 161 at widths of 1280 and 390 pixels with request interception enabled.
  Observed zero external requests, subresources or browser errors.
  Both diagrams fit the viewport and the recommendation link reached the candidate.

The CDN pins, strict Mermaid configuration and consent instructions were reviewed separately.
This dry run exercised the offline fallback only.
