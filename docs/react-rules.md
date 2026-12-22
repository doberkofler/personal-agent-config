# React Component Rules

Apply the accompanying TypeScript rules for naming, exports, `readonly` and type imports.

## Component Design

- Prefer function components for new code.
- Give each component one responsibility. Aim for under 100 lines; project limits take precedence.
- Extract when a component has more than about eight props, multiple concerns, deep JSX
  nesting, multiple state/effect clusters, or repeated markup.
- Extraction order: subcomponent → custom hook → pure helper.
- Keep one primary component per file. Type props explicitly with an immutable named `Props` type.
- Prefer destructuring props in the component signature, e.g. `function FieldLabel({label}: Props)`.
  Keep a named `props` parameter when the component needs the object as a whole.

## Hooks

- Custom hooks use `useX` naming, own one concern each, return a typed value,
  and contain no JSX.
- Separate data-fetching from presentational concerns where it aids testability
  (prefer a custom hook over a container component wrapper).
- Extract logic into hooks or pure functions for unit testability; test
  behavior, not implementation.

## State and Effects

- Derive values during render; never mirror props or other state.
- `useState` for simple local state; `useReducer` for ≥3 related transitions.
- Server state via a query library (for example TanStack Query), not manual
  `useEffect` + `useState`.
- Effects are for external synchronization only, never for derived data; always
  return a cleanup function.
- Fix the pattern instead of suppressing a rule. Remount via `key` when appropriate and give effects explicit ownership.

## Lists

- Use stable identity keys. Never use array indices for reorderable lists.

## Review

Reject oversized multi-purpose components, excessive props, mirrored state, inline `style` props,
array-index keys and suppressions that hide design problems.
