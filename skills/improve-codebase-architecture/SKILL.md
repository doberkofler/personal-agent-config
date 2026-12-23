---
name: improve-codebase-architecture
description: Scan a codebase for deepening opportunities, present them as a visual HTML report, then grill through whichever one you pick.
disable-model-invocation: true
---

# Improve Codebase Architecture

Surface architectural friction and propose **deepening opportunities**: refactors that turn shallow modules into deep ones. The aim is testability and AI-navigability.

This command is _informed_ by the project's domain model and built on a shared design vocabulary:

- Call the Skill tool with "codebase-design" for the architecture vocabulary (**module**, **interface**, **depth**, **seam**, **adapter**, **leverage**, **locality**) and its principles (the deletion test, "the interface is the test surface", "one adapter = hypothetical seam, two = real"). Use these terms exactly in every suggestion, and don't drift into "component," "service," "API," or "boundary."
- The domain language in `CONTEXT.md` gives names to good seams; ADRs (recorded according to
  `CONTEXT-MAP.md` or under `docs/adr/`) record decisions this skill should not re-litigate.

## Process

### 1. Explore

**Scope before you scan: YAGNI.** Deepening a module pays off by making future changes to it easier, so put extra weight on the parts of the codebase that have recently changed. Decide *where* to look before you look:

- If the user named a direction (a module, a subsystem, a pain point), take it, and skip the inference below.
- Otherwise, walk back a good stretch of the commit history (`git log --oneline`) to find the codebase's hot spots, the files and areas that keep coming up, and let those paths pull your attention first. If the changes are scattered with no clear hot spot, widen the net.

Read the project's `CONTEXT.md` (or the matching context via `CONTEXT-MAP.md`) and any ADRs in
the area you're touching first. If no context document exists, use the repository's existing
vocabulary without creating `CONTEXT.md` until a domain decision crystallises.

Then spawn a sub-agent with a fresh context window to walk the codebase. If the runtime cannot
background or delegate work, or the user declines delegation, walk it in the current session and
disclose the constraint. Don't follow rigid heuristics; explore organically and note where you
experience friction:

- Where does understanding one concept require bouncing between many small modules?
- Where are modules **shallow**, with an interface nearly as complex as the implementation?
- Where have pure functions been extracted just for testability, but the real bugs hide in how they're called (no **locality**)?
- Where do tightly-coupled modules leak across their seams?
- Which parts of the codebase are untested, or hard to test through their current interface?

Apply the **deletion test** to anything you suspect is shallow: would deleting it concentrate complexity, or just move it? A "yes, concentrates" is the signal you want.

### 2. Present candidates as an HTML report

Write a unique, owner-only HTML file in the OS temp directory (mode `0600`, random name) so nothing lands in the repo. Resolve the temp dir from `$TMPDIR`, falling back to `/tmp` (or `%TEMP%` on Windows). Tell the user the absolute path so they can open or delete it; the temp location limits repository pollution, not disclosure.

The report uses pinned **Tailwind via CDN** for layout and styling, and pinned **Mermaid via CDN** for diagrams where a graph/flow/sequence reliably communicates the structure. Before opening the report, check whether the repository is private/internal or the findings include sensitive names, paths, symbols, secrets, or customer data. If so, tell the user which repository/path/symbol details and CDN origins would be sent and obtain explicit permission before opening; if permission is not granted, do not open it and present the review in chat as Markdown, or write an offline report with no external scripts if the user wants a visual file. For a public repository with no sensitive details, opening it automatically is fine; disclose the CDN requests either way. When opening is allowed, use `xdg-open "<path>"` on Linux, `open "<path>"` on macOS, or `cmd /c start "" "<path>"` on Windows. Mix Mermaid with hand-crafted CSS/SVG visuals: use Mermaid when relationships are graph-shaped (call graphs, dependencies, sequences), and hand-built divs/SVG when you want something more editorial (mass diagrams, cross-sections, collapse animations). Each candidate gets a **before/after visualisation**. Be visual. Escape all inserted repository text and follow the safety rules in [HTML-REPORT.md](HTML-REPORT.md).

For each candidate, render a card with:

- **Files**: which files/modules are involved
- **Problem**: why the current architecture is causing friction
- **Solution**: plain English description of what would change
- **Benefits**: explained in terms of locality and leverage, and how tests would improve
- **Before / After diagram**: side-by-side, custom-drawn, illustrating the shallowness and the deepening
- **Recommendation strength**: one of `Strong`, `Worth exploring`, `Speculative`, rendered as a badge

End the report with a **Top recommendation** section: which candidate you'd tackle first and why.

**Use `CONTEXT.md` vocabulary for the domain, and the `codebase-design` skill's vocabulary for the architecture.** If `CONTEXT.md` defines "Order," talk about "the Order intake module," not "the FooBarHandler," and not "the Order service."

**ADR conflicts**: if a candidate contradicts an existing ADR, only surface it when the friction is real enough to warrant revisiting the ADR. Mark it clearly in the card (e.g. a warning callout: _"contradicts ADR-0007, but worth reopening because…"_). Don't list every theoretical refactor an ADR forbids.

See [HTML-REPORT.md](HTML-REPORT.md) for the full HTML scaffold, diagram patterns, and styling guidance.

Do NOT propose interfaces yet. After the file is written, ask the user: "Which of these would you like to explore?"

### 3. Grilling loop

Once the user picks a candidate, call the Skill tool twice, for "grilling" and "domain-modeling". Walk the decision tree with them: constraints, dependencies, the shape of the deepened module, what sits behind the seam, what tests survive.

Side effects happen inline as decisions crystallize:

- **Naming a deepened module after a concept not in `CONTEXT.md`?** Add the term using
  `CONTEXT-FORMAT.md`. Create `CONTEXT.md` lazily if it doesn't exist.
- **Sharpening a fuzzy term during the conversation?** Update `CONTEXT.md` right there.
- **User rejects the candidate with a load-bearing reason?** Offer an ADR using `ADR-FORMAT.md`,
  framed as: _"Want me to record this as an ADR so future architecture reviews don't re-suggest
  it?"_ Only offer when the reason would actually be needed by a future explorer to avoid
  re-suggesting the same thing; skip ephemeral reasons ("not worth it right now") and self-evident
  ones. If a new ADR replaces an old one, preserve and mark the old record as superseded.
- **Want to explore alternative interfaces for the deepened module?** Call the Skill tool with "codebase-design" and use its design-it-twice parallel sub-agent pattern.
