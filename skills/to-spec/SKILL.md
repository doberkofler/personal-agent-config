---
name: to-spec
description: Turn an existing conversation into a concise local Markdown specification. Use when the user wants planning decisions synthesized without another interview or issue-tracker publication.
disable-model-invocation: true
---

Turn what is already known into a specification. Do not start an interview or publish to an
issue tracker. Use `CONTEXT.md` and `CONTEXT-MAP.md` vocabulary when they exist, and respect
ADRs in the area you are touching.

## Process

1. Synthesize the current conversation and any user-supplied documents. Read the relevant
   repository files when they are missing from the conversation; do not invent requirements.
   If a fact needed to choose a test seam is unknown, record it under Unresolved Decisions.
2. Prefer an existing public seam for verification. Use the highest seam that can prove the
   behavior, and keep the number of new seams small. Note what each proposed seam catches and
   misses.
3. Write the specification using the template below. Return it in the conversation by default;
   write a local Markdown file only when the user supplied or approved a path. Never post,
   message anyone, or write to an external system without approval.

<spec-template>

## Problem Statement

The problem the user is facing, from the user's perspective.

## Proposed Solution

The intended outcome from the user's perspective, without implementation detail.

## Requirements

- Concise, verifiable user-visible outcomes.

Use user stories only when they clarify intent; avoid long or repetitive lists.

## Implementation Decisions

The decisions already made: affected modules or concepts, interfaces, contracts, schema changes,
and deliberate technical constraints. Keep durable commands and evidence requirements when they
are part of the decision. Omit stale file paths and speculative code snippets. A prototype may be
quoted only for the minimal type, schema, reducer, or state transition that defines a decision.

## Testing Decisions

- The behavior worth verifying and the seam where it is observable.
- Existing test patterns or prior art to follow.
- What the seam catches and what it cannot cover.

## Unresolved Decisions

List each open consequential question, why it matters, and what information or decision is
needed. Do not silently fill gaps with defaults. Write "None" when all decisions are settled.

## Out of Scope

Work explicitly excluded from this specification.

## Further Notes

Constraints, references, or context that do not fit above.

</spec-template>

Keep the specification concise and traceable to what was discussed. Preserve accepted
decisions, separate open questions from facts, and do not turn routine implementation details
into extra ceremony.
