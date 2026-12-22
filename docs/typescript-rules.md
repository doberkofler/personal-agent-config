# TypeScript Best Practices

Write maintainable modern ECMAScript with strict type checking and linting.
Never weaken type safety for convenience. When in doubt, choose the stricter option.

## Scope and precedence

Apply this baseline to language, types, runtime boundaries, modules, naming and API documentation.
Use the accompanying Oxlint and Oxfmt rules for enforcement and the React rules for component design.
Overrides require a local rule stating scope, replacement and reason. Keep the baseline elsewhere.
Verify examples against the consuming project's pinned tools, lockfile, configuration and tests.

## Formatting and naming

- Let Oxfmt enforce tabs, semicolons, single quotes, spacing, and wrapping.
- Always use braces, including for single-line control flow.

### Naming Conventions
- **Variables/Functions**: `camelCase`
- **Non-component modules**: `camelCase` (e.g., `user.ts`, `supplierInvoice.ts`).
- **Hooks**: `camelCase` with a `use` prefix (`useUser.ts`).
- **Named React component modules**: `PascalCase.tsx` (e.g., `UserCard.tsx`).
- **Module entrypoints**: `index.ts` and `index.tsx` are exempt from the module-name
  convention.
- **Tests and stories**: mirror the production filename before the suffix
  (`UserCard.test.tsx`, `UserCard.stories.tsx`, `useUser.test.ts`). Generated and
  framework-mandated filenames are exempt.
- **Constants**: `UPPER_CASE` for global constants

## Type Safety & Configuration

- Set the universal strictness baseline in `tsconfig.json`:

```json
{
	"strict": true,
	"noUnusedLocals": true,
	"noUnusedParameters": true,
	"noImplicitReturns": true,
	"noFallthroughCasesInSwitch": true,
	"noUncheckedIndexedAccess": true,
	"noImplicitOverride": true,
	"noPropertyAccessFromIndexSignature": true,
	"exactOptionalPropertyTypes": true,
	"allowUnreachableCode": false,
	"allowUnusedLabels": false,
	"forceConsistentCasingInFileNames": true
}
```

- Pin TypeScript. `strict` inherits the entire strict-mode family, including future additions.
  Treat new errors after upgrades as real findings. Never replace `strict` with a hand-maintained list
  or repeat individual flags unless overriding one.
  Examples include `noImplicitAny`, `strictNullChecks`, `strictFunctionTypes`, `strictBindCallApply`,
  `strictPropertyInitialization`, `noImplicitThis`, `useUnknownInCatchVariables`, `alwaysStrict`
  and `strictBuiltinIteratorReturn`.
- Keep every other option above explicit; `strict` alone does not enable them.
  Any relaxation, including disabling `noUncheckedIndexedAccess`, must name the exact flag and meet
  the scoped override and suppression approval requirements.

### Semantic safety

Enforce these language constraints through Oxlint. Each closes a failure mode that the
type checker alone does not:

- **Coercion safety**: use strict equality and an explicit radix; reject implicit
  coercion except explicit boolean coercion with `!!`.
- **Control-flow safety**: use `const` unless reassigned, `let` otherwise. Never use `var`. Reject
  shadowing and invalid derived-class construction.
- **Code-execution security**: reject `eval`, implied evaluation, `new Function`, `with`,
  and native-object extension.
- **Promise handling**: reject floating and misused promises.
- **`any` containment**: reject unsafe `any` operations and unnecessary assertions and
  constraints.
- **Error contracts**: throw `Error` objects rather than literals and reject invalid
  thrown values.
- **Module and configuration boundaries**: require explicit module-boundary types and
  explicit member accessibility, and keep direct environment access inside the project's
  runtime boundary.
- Reject array deletion, dynamic property deletion, duplicate union constituents, wrapper
  object types, and unbound methods.

Readability and architecture rules are guidance, not correctness rules, and stay separate
so each can be weighed rather than treated as a defect:

- Treat complexity limits as advisory signals, not correctness failures. Default warning
  thresholds are complexity 30, nesting depth 10, 1,300 lines, 10 parameters, 150
  statements, and 10 nested callbacks. Projects may override these thresholds explicitly.
- Prefer conventional over Yoda conditions, declare variables near their first use, and
  use property dot notation except for snake-case keys. Report `prefer-const` as a warning.
- Do not configure lint rules requiring template literals, object shorthand, spread syntax, or bans on increments
  and numeric literals.

### Suppressions

Treat production suppressions as temporary debt. Use only this form:

```typescript
// @ts-expect-error TS2345 -- NOTE: why it is unavoidable; what removes it.
```

- **Never use `@ts-ignore`.** It keeps hiding new errors after the original cause is fixed.
- In type tests alone, a bare `// @ts-expect-error` is the assertion and needs no description or approval.
- In production, verify the diagnostic code manually. TypeScript suppresses any error on the next line
  without checking the documented code. Delete the directive as soon as the error is gone.
- Before adding a production suppression or relaxing any lint or TypeScript rule (including inline disables,
  weaker `tsconfig` flags and casts to `any`), demonstrate necessity and **obtain explicit permission**.
  Require a `NOTE: ` comment at the site explaining why it is unavoidable and what removes it.
  Keep the exact `-- NOTE: ` delimiter for production `@ts-expect-error`.

## Compiler profiles

Use ES modules only. Choose one compatible `target`, `module`, `moduleResolution` and emit profile
per project or package, including inherited settings. Keep these out of the universal baseline.

Prefer `target: "ES2024"` for new projects using TypeScript 5.7 or newer.
Choose a lower target, such as `ES2022`, when the oldest supported runtime needs it.
Match library types to runtime APIs: `target` changes the default `lib`, but does not
polyfill missing APIs.

### Bundler-owned application

Use when a bundler owns JavaScript output:

```json
{
	"compilerOptions": {
		"target": "ES2024",
		"module": "Preserve",
		"moduleResolution": "Bundler",
		"noEmit": true,
		"verbatimModuleSyntax": true
	}
}
```

- Set the deployment target in the bundler; TypeScript does not emit the bundle.
- Add `allowImportingTsExtensions: true` only when the bundler accepts TypeScript
  extensions.
- `Preserve` reflects what most modern bundlers and Bun accept. A project that uses
  `ESNext` instead must record that scoped replacement and its reason.

### Node-compatible ESM

Use `"type": "module"` in `package.json` or `.mts` files, with:

```json
{
	"compilerOptions": {
		"target": "ES2024",
		"module": "NodeNext",
		"moduleResolution": "NodeNext",
		"verbatimModuleSyntax": true
	}
}
```

- Write runtime JavaScript extensions in TypeScript source:
  `import {helper} from './helper.js';`.
- When `tsc` emits the JavaScript, also set `noEmitOnError: true` and an output
  directory.
- When another build tool owns output, set `noEmit: true`; do not add
  `allowImportingTsExtensions` merely to replace runtime `.js` specifiers with `.ts`.

### Direct Node TypeScript execution

For Node's built-in type stripping:

```json
{
	"compilerOptions": {
		"target": "ESNext",
		"module": "NodeNext",
		"moduleResolution": "NodeNext",
		"noEmit": true,
		"allowImportingTsExtensions": true,
		"erasableSyntaxOnly": true,
		"verbatimModuleSyntax": true
	}
}
```

- Use explicit TypeScript extensions in relative specifiers.
- Node recommends TypeScript 5.8 or newer, ignores `tsconfig.json` while executing, does
  not support `.tsx`, and accepts only erasable syntax: enums, runtime namespaces,
  parameter properties, and import aliases fail.

### TypeScript extension rewriting

TypeScript 5.7 or newer can rewrite supported relative TypeScript extensions:

```json
{
	"compilerOptions": {
		"target": "ES2024",
		"module": "NodeNext",
		"moduleResolution": "NodeNext",
		"rewriteRelativeImportExtensions": true,
		"verbatimModuleSyntax": true,
		"noEmitOnError": true,
		"outDir": "dist"
	}
}
```

- Rewriting applies only to supported literal relative paths ending in `.ts`, `.tsx`,
  `.mts`, or `.cts`.
- It does not rewrite package imports, path aliases, package import/export mappings,
  extensionless paths, or computed dynamic-import paths.

### Shared source consumed by bundlers and Node

When the same source is consumed by a bundler and by Node-compatible ESM, use JavaScript
extensions in relative specifiers:

```typescript
export {schema} from './schema.js';
```

Bundlers accept this syntax, while Node-compatible ESM requires the runtime extension.
Validate shared source with the strictest consumer resolution rather than Bundler
resolution alone.

### Published libraries

Validate a published library with a consumer-compatible module profile rather than
Bundler resolution alone. Target the oldest supported runtime, emit declaration files,
and verify those declarations from representative consumer configurations.

## Documentation

- Document public APIs and non-obvious contracts; do not document every export merely
  because it is exported.
- Cover the applicable invariants, side effects, return semantics, and thrown errors.
- Use TypeDoc-compatible documentation comments (`/** ... */`). Do not repeat
  TypeScript types in `@param`/`@returns` tags — TypeDoc derives them from the
  signature.
- Prefer `@returns` over `@return` for consistency with TypeDoc's canonical tag.

```typescript
/**
 * Loads a user from persistent storage.
 *
 * @param userId - Identifier of the requested user.
 * @returns The matching user.
 * @throws {@link UserNotFoundError} When no user exists for the identifier.
 */
export const loadUser = (userId: UserId): Promise<User> => { /* ... */ };
```

## Type Definitions

- **Never use `any`.** Narrow `unknown` explicitly. Replace `any[]` in rest and callback signatures with
  concrete tuples, constrained generics or `unknown[]`. Handle unavoidable interoperability with a localized, justified,
  approved suppression. Keep type-aware checks for inferred and dependency-sourced `any`.
- Explicitly type function parameters.
- Require explicit return types at public API, recursive, and overload boundaries;
  otherwise allow TypeScript inference.
- No enums. Use union types.
- Use `readonly` modifiers for immutable properties and arrays.
- Use `private` modifiers for private class members.
- Leverage utility types (`Partial`, `Required`, `Pick`, `Omit`, `Record`, etc.).
- Use discriminated unions with exhaustiveness checking for type narrowing.
- Handle `null` and `undefined` explicitly — never assume.
- Prefer `type` over `interface`.

## Advanced Patterns

- Implement generics with appropriate constraints — avoid unconstrained `T` where a bound is possible.
- Use mapped types and conditional types to reduce type duplication.
- Use `const` assertions for literal types.
- Use branded or nominal types where domain correctness matters (e.g., `UserId`, `EmailAddress`).

## Code Organization

- Colocate types with the implementation they describe by default.
- Create a shared type module (`types.ts` or `src/types/`) only for concepts genuinely
  shared across multiple modules.

## Best Practices

- Use `??` and `?.` where appropriate. Never substitute `||` for `??`: it also replaces valid falsy values.
- Prefix only intentionally unused parameters with `_` (e.g., `_unusedParam`); remove unused
  local variables so `noUnusedLocals` fails the build instead of hiding them.
- Return the Promise directly. Use `return await` only when it changes `try`/`catch`/`finally` behavior.
- Prefer object spread (`{...args}`) over `Object.assign`.
- Use rest parameters instead of `arguments`.
- Use template literals instead of string concatenation.
- Prefer `structuredClone` over manual deep-copy patterns.
- Use `satisfies` operator to validate shapes without widening the inferred type.

## Import Organization

- Keep imports at the top. Group and order them for easier review.
- Group order: `built-in → external → internal → parent → sibling → index → object → type`
- Blank line between groups.
- Alphabetical sort within groups.
- Reject circular imports. Enforce one declaration per module with inline type specifiers:
  `import {createUser, type User} from 'user-library';` or `import {type MyType} from '...';`.
  Reject separate declarations such as `import type {User} from ...` and `import type {MyType}`.
- Named exports/imports only. No default exports.

### Relative import extensions

Select relative import specifiers from the profile that owns resolution:

| Profile | Source specifier |
| --- | --- |
| Bundler-owned application | Follow the bundler; extensionless imports are permitted |
| Node-compatible ESM | Use the runtime `.js`, `.mjs`, or `.cjs` extension |
| Direct TypeScript execution | Use `.ts`, `.tsx`, `.mts`, or `.cts` where the runtime supports it |
| TypeScript extension rewriting | Use a TypeScript extension the compiler rewrites |
| Shared source consumed by bundlers and Node | Use the Node-compatible JavaScript extension |

These rules apply to relative specifiers. Package imports, package subpaths, and project
aliases are governed by package exports, package imports, or the selected resolver.

```typescript
// Bundler-owned application
import {helper} from './helper';

// Node-compatible ESM or shared bundler/Node source
import {helper} from './helper.js';

// Direct TypeScript execution or extension rewriting
import {helper} from './helper.ts';

// Package or configured alias
import {helper} from '@application/helper';
```

## Runtime Validation with Zod

Validate all external data (API responses, parsed JSON, environment variables, queue payloads and storage)
with a runtime schema **before domain use**. Never assert external data with `as`; assertions perform no validation.
- Use `schema.parse()` when a validation failure should throw.
- Use `schema.safeParse()` when the error branch must be handled explicitly.
- Add `.refine()` / `.superRefine()` for domain-level constraints, not just shape.
- Use `.default()` for optional fields with known fallbacks.
- Use `.transform()` for data normalization at the boundary.
- Keep malformed input and well-formed-but-invalid shape technically distinct when
  diagnostics or behavior depend on the difference.
- Preserve maximum diagnostics: carry formatted schema output in the message and retain
  the original validation error as `Error.cause`.

### JSON parsing

`JSON.parse()` returns `any`. Never leave an intermediate inferred as `any` (`const parsed = JSON.parse(raw)`),
even if later validated.
Validation may follow parsing; a blanket syntax ban on `JSON.parse()` cannot prove validation before use.

Pass `JSON.parse()` directly into the schema by default:

```typescript
// ✅ Preferred: no unvalidated intermediate value
const user = UserSchema.parse(JSON.parse(raw));

// ✅ Preferred: explicit error branch
const result = UserSchema.safeParse(JSON.parse(raw));
if (!result.success) {
	throw new Error(`Invalid shape:\n${z.prettifyError(result.error)}`, {
		cause: result.error,
	});
}
const user = result.data;
```

Stage the parse only for reuse or separate handling of syntax and shape errors, and
type the staged value as `unknown`:

```typescript
// ✅ Acceptable: staged and explicitly typed
let parsed: unknown;
try {
	parsed = JSON.parse(raw);
} catch (cause: unknown) {
	throw new Error('Malformed JSON', {cause});
}
const user = UserSchema.parse(parsed);
```

```typescript
// ❌ WRONG: no runtime validation
const data = JSON.parse(raw) as User;

// ❌ WRONG: the parsed value is `any`, so the later check is only partial protection
const parsed = JSON.parse(raw);
const user = UserSchema.parse(parsed);
```

A generic JSON, storage or transport helper must never return a caller-chosen type. Return `unknown`
and let the caller validate, or accept a schema and return the schema's validated output:

```typescript
const readStoredValue = <S extends z.ZodType>(
	key: string,
	schema: S,
): z.output<S> | null => {
	const raw = storage.getItem(key);
	if (raw === null) {
		return null;
	}
	return schema.parse(JSON.parse(raw));
};

// Arbitrary JSON rather than a domain shape
const value = z.json().parse(JSON.parse(raw));
```

### Schema definition

Derive types from schemas, never the reverse.

```typescript
import {z} from 'zod';

const UserSchema = z.object({
	id: z.uuid(),
	name: z.string().min(1),
	email: z.email(),
	age: z.number().int().min(13),
});

type User = z.infer<typeof UserSchema>;
```

- Use top-level formats such as `z.uuid()`, `z.email()`, and `z.url()`. The chained
  `z.string().uuid()` forms are deprecated.
- Do not stack redundant constraints. `z.number().int().min(13)` already excludes zero
  and negatives, so an additional `.positive()` adds nothing.
- Replace the deprecated `error.format()` with `z.prettifyError()` for text output or
  `z.treeifyError()` for structured, path-based output.

### Fetch and transport boundaries

Use the established transport abstraction when one exists. Do not call `fetch` directly
from application or domain code to duplicate behavior the abstraction already owns.

The lowest-level transport boundary owns and distinguishes these failure classes:

1. Network or transport failure.
2. Non-successful HTTP status.
3. Response-body read failure.
4. Malformed JSON.
5. Well-formed JSON whose shape is invalid.

Endpoint boundaries own the endpoint-specific schema. Application code owns business
behavior and user-facing fallbacks. A user-facing fallback may be identical for several
internal failures, but the internal classification must stay distinct.

Interpret status before treating a body as a successful payload. Use `response.ok` by
default and document intentional status-specific semantics, such as a no-content
success, a protocol-signalling error status, or a health probe that reports availability
through the status code.

The pattern below is for **transport-adapter implementations**, not ordinary call sites:

```typescript
let response: Response;
try {
	response = await fetch(url);
} catch (cause: unknown) {
	throw new Error('Network request failed', {cause});
}

if (!response.ok) {
	throw new Error(`HTTP request failed: ${response.status}`);
}

let text: string;
try {
	text = await response.text();
} catch (cause: unknown) {
	throw new Error('Response body could not be read', {cause});
}

let parsed: unknown;
try {
	parsed = JSON.parse(text);
} catch (cause: unknown) {
	throw new Error('Response contains malformed JSON', {cause});
}

const result = UserSchema.safeParse(parsed);
if (!result.success) {
	throw new Error(`Invalid response shape:\n${z.prettifyError(result.error)}`, {
		cause: result.error,
	});
}
return result.data;
```

- Read the body as text before parsing when body-read failure and JSON-syntax failure
  must be distinguished; `response.json()` merges the two.

### Environment Boundary

Treat environment variables as untrusted strings. Read `process.env` or its equivalent only in one
configuration adapter per runtime or executable. Validate once with Zod at startup and export the parsed
configuration for application code to import.

```typescript
import {z} from 'zod';

const EnvironmentSchema = z.object({
	DATABASE_URL: z.url(),
	PORT: z.coerce.number().int().positive().default(3000),
	NODE_ENV: z.enum(['development', 'production', 'test']),
});

type Environment = z.infer<typeof EnvironmentSchema>;

const parseEnvironment = (source: unknown): Environment => {
	const result = EnvironmentSchema.safeParse(source);

	if (!result.success) {
		throw new Error(`Invalid environment:\n${z.prettifyError(result.error)}`, {
			cause: result.error,
		});
	}

	return result.data;
};

/** Validated environment for this executable; the only reader of the environment source. */
export const environment = parseEnvironment(process.env);
```
- Give each runtime or executable its own adapter: Node reads `process.env`, browser
  bundles read `import.meta.env`, and other runtimes use their own source.
- Preserve diagnostics: put the formatted Zod output in the thrown message and retain
  the original error as `cause`.
