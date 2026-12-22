# TypeScript examples

Use these independent snippets with the TypeScript rules and the consuming project's pinned toolchain.

## Shared ESM re-export

```typescript
export {schema} from './schema.js';
```

## TypeDoc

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

## Import alternatives by resolver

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

## JSON validation

### Direct parsing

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

### Separate syntax errors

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

### Unsafe patterns to reject

```typescript
// ❌ WRONG: no runtime validation
const data = JSON.parse(raw) as User;

// ❌ WRONG: the parsed value is `any`, so the later check is only partial protection
const parsed = JSON.parse(raw);
const user = UserSchema.parse(parsed);
```

### Storage and arbitrary JSON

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

## Schema and inferred type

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

## Transport adapter implementation

Keep this logic inside the adapter. Application code calls the established transport abstraction.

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

## Node environment adapter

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
