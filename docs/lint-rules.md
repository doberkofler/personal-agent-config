# Oxlint and Oxfmt Configuration

Implement the accompanying TypeScript and React standards in the consuming project's tool configuration.
Verify enforcement with that project's pinned versions, lockfile and tests.

## Ownership

| Owner | Responsibility |
| --- | --- |
| TypeScript | Authoritative type and module correctness |
| Oxlint | Semantic static analysis |
| Oxfmt | Formatting |

### Replacement invariant

For TypeScript files, disable a base JavaScript rule exactly where its type-aware replacement is enabled.
Type information lets the replacement cover cases the base rule cannot classify.
Document each project override's scope, effective replacement and reason.
Never lower coverage or severity. Disable a rule only with an enabled replacement in the same scope.

## Oxlint

- Keep semantic rules, file scopes, runtime globals, ignores and exceptions in the project's Oxlint configuration.
- Prefer native Oxlint rules to JavaScript-plugin equivalents. Claim only configured coverage.
- Report stale suppression directives and unused inline configuration.

### Type checking and type-aware linting

- Enable `options.typeAware` in the root Oxlint configuration.
- Require `tsc --noEmit` as the authoritative type and module release check even with type-aware linting.
  Oxlint's experimental full `typeCheck` mode remains optional.

### Rule namespaces

Use explicit plugin namespaces in configuration — `eslint/*`, `typescript/*`, `node/*`,
`react/*`, and `vitest/*`. Additional plugins may be added, but do not abbreviate or
omit the namespace of a configured rule.

### Import rules

Align `typescript/consistent-type-imports`, `typescript/consistent-type-specifier-style` and
`import/no-duplicates` so diagnostics and fixes agree on one declaration with inline type specifiers.

### Required rule configuration

- `typescript/ban-ts-comment`: reject `@ts-ignore`, and require a description on
  `@ts-expect-error` (`allow-with-description`, with `minimumDescriptionLength` and an
  optional `descriptionFormat`). Relax the description requirement for type-test files with
  an `overrides` entry.
- `typescript/no-explicit-any`: leave `ignoreRestArgs` disabled so rest and callback
  signatures are checked like any other type, and exclude generated declaration files
  (`ignorePatterns` or `overrides`) instead of disabling the rule.
- Enable `typescript/no-unsafe-assignment`, `typescript/no-unsafe-call`, `typescript/no-unsafe-member-access`,
  `typescript/no-unsafe-argument` and `typescript/no-unsafe-return` with type-aware linting.
- `typescript/return-await`: set to `error-handling-correctness-only`, so `await` is required
  where omitting it would change `try`/`catch`/`finally` behavior while direct Promise
  returns stay permitted.
- `typescript/require-await`: use the TypeScript-aware rule instead of also enabling the base
  `require-await`, which would duplicate or contradict its diagnostics.
- `node/no-process-env`: enable it for application code, and disable it only through a
  scoped `overrides` entry for the designated environment adapters, build scripts, and
  test harnesses that require direct access.
- `eslint/no-throw-literal` is deprecated for TypeScript files: disable it and enable
  `typescript/only-throw-error` in the same scope so thrown values are checked by type.

### Scoping

Scope every rule family to the files where it is semantically valid:

| Rule scope | Applies to |
| --- | --- |
| TypeScript | TypeScript files (`.ts`, `.tsx`, and other configured extensions) |
| React | React-owned frontend files, including `.ts` hooks, not only `.tsx` |
| Vitest | Unit-test, setup, and Vitest configuration files |
| Browser | Browser-owned application code |
| Node | Node packages, scripts, server code, and configuration |
| Playwright | E2E files and `playwright.config.*` |

- Document whether Playwright coverage comes from Oxlint's JavaScript-plugin bridge, an
  accepted coverage reduction, or a narrow fallback linter; never imply full plugin parity.

### Ignores and overrides

- Target live files in every override. Remove ineffective overrides or narrow the conflicting ignore pattern.
- Keep generated, vendored, and unsupported files in ignore patterns instead of weakening
  rules for them.

## Oxfmt

- Configure Oxfmt as the sole formatting owner for supported authored files.
- Keep indentation, semicolons, quotes, spacing, wrapping, and trailing-comma choices
  in Oxfmt configuration.
- Exclude generated, vendored and unsupported files. Never add competing formatting rules to Oxlint.
- Remove a formatting constraint from Oxlint only once Oxfmt demonstrably enforces it for
  the same files.
