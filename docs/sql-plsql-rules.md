# SQL & PL/SQL Coding Standards

For naming, standalone procedures, control flow, errors and query layout, see the optional
[SQL and PL/SQL examples](rule-examples/sql-plsql.md) beside this rules file.

## File Naming Conventions

| File Type                              | Extension |
| -------------------------------------- | --------- |
| Package spec                           | `.pkg`    |
| Package body                           | `.pkb`    |
| Procedure                              | `.prc`    |
| Function                               | `.fnc`    |
| Object type spec (and optionally body) | `.typ`    |
| Object type body                       | `.tyb`    |
| Stored Java procedure                  | `.sjp`    |
| Stored Java function                   | `.sjf`    |
| Trigger                                | `.trg`    |
| Other PL/SQL                           | `.pls`    |
| Other SQL                              | `.sql`    |

- Maintain versioned text files. Avoid direct edits in TOAD or SQL Developer.
- Keep package specs and bodies in **separate files** so body changes can be deployed independently.

## Identifier Naming Conventions

Identifiers follow the pattern: `<Scope><Type><PrimaryIdentifier><Modifier><Suffix>`

Require scope and a meaningful primary identifier. Add other markers only to resolve ambiguity.

### Scope and type prefixes

| Prefix | Type                   | Example          |
| ------ | ---------------------- | ---------------- |
| `k_`   | Constant               | `k_mailhost`     |
| `g_`   | Package-level variable | `g_loop_count`   |
| `l_`   | Local variable         | `l_loop_count`   |
| `p_`   | Parameter              | `p_account_id`   |
| `c_`   | Cursor                 | `c_employees`    |
| `cp_`  | Cursor parameter       | `cp_employee_id` |
| `r_`   | Record                 | `r_employee`     |

### Parameter suffixes (`IN` is the default)

Declare `OUT` and `IN OUT` explicitly. The suffix alone does not set the parameter mode.

| Suffix   | Direction |
| -------- | --------- |
| _(none)_ | `IN`      |
| `_out`   | `OUT`     |
| `_inout` | `IN OUT`  |

### Private Subprogram Suffix

Reserve a trailing `_` as the sole privacy marker. Append it to every function and procedure
declared only in the package body, including forward declarations.

### Naming Rules

- No random abbreviations. If `flgtdt` isn't obviously `flight_date`, don't use it.
- If a name feels too long, think harder — don't truncate vowels. `ODI_LOE_BY_AC_PD_L1` is not acceptable.
- Use plurals for cursors and collections (they represent sets); use singular for records.
- Name cursors after the table or view. Never number them (`c1`).

## Specific Identifier Patterns

### Cursors

```sql
-- Named after the table/view being processed, plural
c_customers
c_new_accounts

-- Ref cursor passed as parameter
pc_old_accounts  -- or p_old_accounts is acceptable
```

### Records

```sql
lr_account        -- formal local record
r_account         -- informal
pr_account        -- parameter record
gr_last_account   -- global record
r_new_account     -- with modifier
```

### Loop Index

```sql
FOR i IN 1..12 LOOP          -- acceptable for simple loops
FOR i_month IN 1..12 LOOP    -- more descriptive
FOR r IN c_discrepancies LOOP
FOR r_emp IN c_emp LOOP
```

Never use `r1` — use a descriptive name.

### Collection Type

Use the `_tt` suffix for collection ("table") types.
Distinguish collection subtypes only when necessary:

- `_aatt` — associative array
- `_vatt` — varray
- `_ntt` — nested table

### PL/SQL Record Type

```sql
TYPE g_address_rectype IS RECORD (...);  -- formal
TYPE address_rectype IS RECORD (...);    -- informal
TYPE address IS RECORD (...);            -- acceptable when unambiguous
```

### Schema-Level Object Type

Use the `_ot` suffix.

### Schema-Level Collection Type

Define generic reusable types:

```sql
CREATE OR REPLACE TYPE number_tt    AS TABLE OF NUMBER(38,10);
CREATE OR REPLACE TYPE integer_tt   AS TABLE OF INTEGER;
CREATE OR REPLACE TYPE date_tt      AS TABLE OF DATE;
CREATE OR REPLACE TYPE varchar2_tt  AS TABLE OF VARCHAR2(4000);
CREATE OR REPLACE TYPE timestamp_tt AS TABLE OF TIMESTAMP;
```

## Package Structure

Keep the section order, headers and separators shown below, including headers for empty sections.

### Package Spec

```sql
CREATE OR REPLACE
PACKAGE my_package IS

------------
--  OVERVIEW
--
--  One paragraph describing what this package does and why it exists.
--

-----------
--  EXAMPLE
--
--  Minimal runnable usage example.
--

-------------
--  RESOURCES
--
--  Links to design docs, tickets, related packages.
--

----------------------------------------------------------
--	GLOBAL PUBLIC EXCEPTIONS
----------------------------------------------------------

----------------------------------------------------------
--	GLOBAL PUBLIC TYPES
----------------------------------------------------------

----------------------------------------------------------
--	GLOBAL PUBLIC CONSTANTS
----------------------------------------------------------

----------------------------------------------------------
--	GLOBAL PUBLIC MODULES
----------------------------------------------------------

/**
*	One-line description.
*	@param p_parameter  description
*	@return             description
*/
FUNCTION my_public
	( p_parameter IN VARCHAR2 )
	RETURN VARCHAR2;

END my_package;
/
```

**Rules:**

- Every package spec must open with OVERVIEW, EXAMPLE, and RESOURCES comment blocks.
- Place a JSDoc-style `/** ... */` comment immediately above each public signature in the spec.
- Use one `@param` per parameter. Describe output values for `OUT` and `IN OUT` parameters there.
- Include one `@return` for functions only.

### Package Body

```sql
CREATE OR REPLACE
PACKAGE BODY my_package IS

----------------------------------------------------------
--	PRIVATE EXCEPTIONS
----------------------------------------------------------

----------------------------------------------------------
--	PRIVATE TYPES
----------------------------------------------------------

----------------------------------------------------------
--	PRIVATE CONSTANTS
----------------------------------------------------------

----------------------------------------------------------
--	PRIVATE VARIABLES
----------------------------------------------------------

----------------------------------------------------------
--	LOCAL MODULES
----------------------------------------------------------

-- Forward declarations: only needed when a private subprogram
-- is called before its full definition appears in this file.
FUNCTION my_private_
	( p_parameter IN VARCHAR2 )
	RETURN VARCHAR2;

----------------------------------------------------------
--	GLOBAL MODULES
----------------------------------------------------------

/*
*	Implementation of public subprograms first,
*	then full definitions of private subprograms.
*/
FUNCTION my_public
	( p_parameter IN VARCHAR2 )
	RETURN VARCHAR2
IS
BEGIN
	RETURN my_private_(p_parameter => p_parameter);
END my_public;


FUNCTION my_private_
	( p_parameter IN VARCHAR2 )
	RETURN VARCHAR2
IS
BEGIN
	RETURN p_parameter;
END my_private_;

END my_package;
/
```

**Rules:**

- Use LOCAL MODULES only for forward declarations of private subprograms called before their definition.
- In GLOBAL MODULES, implement public subprograms first, then private ones.
- Use `/* ... */` for package body implementation notes. Reserve `/** ... */` for public signatures in the spec.
- End every subprogram with `END <subprogram_name>;`, including the trailing `_` for private subprograms.

### Standalone Procedure/Function Structure

For standalone `.prc` / `.fnc` files, keep the same section discipline in a single unit.
Use `CREATE OR REPLACE`, named `END` statements and a final `/` on its own line.

- Declaration block order: constants → types → variables → cursors → local subprograms.
- Local subprograms within a standalone unit also follow the trailing `_` private naming convention.
- Add section headers only when the declaration block exceeds about 30 lines.

## Code Formatting

Show logical structure with left-aligned blocks. Indent with **tabs** and align columns with spaces.

### Case Convention

Uppercase SQL and PL/SQL keywords; lowercase all other code tokens.
Preserve case in quoted identifiers and string literals.

### Procedure/Function Declarations

First parameter on new line; one parameter per line; closing paren on last parameter line:

```sql
FUNCTION invoice_address
	( p_account_id  accounts.account_id%TYPE
	, p_date        DATE )
	RETURN address;

PROCEDURE do_stuff_rather_long_name
	( p_first_parameter   BOOLEAN DEFAULT FALSE
	, p_second_parameter  service_agreement.agreement_status%TYPE DEFAULT k_default_status
	, p_third_parameter   currency_amount DEFAULT 0 );
```

### Variable Assignments

Use one statement per line, spaces around operators and aligned assignments. Prefer initialization at declaration.

### Multi-Line Statements

Indent continuation lines. For formal calls, follow the declaration layout with one argument per line.

## Commenting Style

- Write comments as you code. Explain decisions and omit obvious mechanics.
- Use `--` for ordinary comments. The package spec and body rules above define the only block comment exceptions.
- Indent comments at the same level as the code they describe.
- Keep the required package section separators. Omit other decorative ASCII art.

## PL/SQL Programming Guidelines

### Conditional Statements

`THEN` terminates the condition. Parentheses are optional; avoid redundant nesting.
In multiline conditions, put `AND`/`OR` at the **start** of lines and `THEN` on its own line.
Align grouped conditions vertically:

```sql
IF a = 1
AND (   b = 2
     OR c = 3
     OR d = 4 )
THEN
```

### Loops

- Use a numeric `FOR` for a known range and `WHILE` to repeat while a condition is `TRUE`.
  Avoid explicit `EXIT` in either loop.
- Prefer cursor `FOR` loops, including anonymous cursors:

```sql
FOR r IN (
	SELECT emp.employee_id
	     , emp.first_name
	FROM   employees emp
	ORDER BY emp.employee_id
)
LOOP
	...
END LOOP;
```

Use `OPEN-FETCH-EXIT-CLOSE` only when:

- Working with a weak ref cursor (runtime-typed).
- You need to retain the record after loop completion (rare).

### Booleans

Prefer direct Boolean expressions when they preserve `NULL` behavior.
Ordinary comparisons with `NULL` yield `NULL`, but `IF ... ELSE` takes the `ELSE` branch for both `FALSE` and `NULL`.
Guard nullable inputs when `NULL` must produce `FALSE`:

```sql
l_date_in_past := p_hiredate IS NOT NULL AND p_hiredate < SYSDATE;
```

Apply the same guard when returning a Boolean.
Name complex conditions with Boolean variables.

### Prefer SQL Over PL/SQL

Replace procedural loops with a single SQL statement where possible to avoid repeated execution.

### Constants

- Use named constants (`k_` prefix) for business thresholds, status codes and other magic literals.
- Each constant defined in exactly one place.
- If a variable never changes, convert it to a constant.

### Variable Discipline

- Give each variable one purpose.
- Remove unused variables. Use PL/SQL compile-time warnings and PL/Scope to detect them.

### Use `%TYPE`

Anchor variables and parameters corresponding to columns with `%TYPE` to document the relationship
and track schema changes.

### Use `%ROWTYPE` for Records

Anchor record declarations to their table or cursor with `%ROWTYPE`.

### Subtypes

Create subtypes to document business intent. Avoid aliases that merely repeat technical details.
Consider a dedicated package containing only standard subtypes, constants, and variable declarations.

## Exception Handling

### Prefer `raise_application_error` Over Named Exceptions

Named exceptions carry no explanatory message. Include the failing operation and safe context in errors.

### Error Code Strategy

For most applications, one error code per package (or even one for the whole application) is sufficient:

```sql
k_error_code CONSTANT pls_integer := -20042;
```

Then use `k_error_code` in all `raise_application_error` calls within that package.

### Log and Raise Pattern

Log only at the topmost error handler. When logging and raising together, use a single utility call.
Propagate via `raise_application_error` with `TRUE` to preserve the stack.

### Keep It Simple

Avoid separate named exceptions for failures callers handle alike. Clean up inside the failing procedure.

## SQL Layout Guidelines

### Left-Align Everything

Left-align SQL clauses and align their operands. Indent joins and nested queries under their parent clause.

### One Expression Per Line

Put each projection on its own line. Align the expressions and use aligned **leading commas**.
Apply the same comma placement to multiline argument lists, INSERT columns and VALUES.

```sql
SELECT emp.last_name
     , emp.first_name
FROM   employees emp
WHERE  emp.department_id = :department_id;
```

### INSERT Column List

```sql
INSERT INTO employees
( emp_id
, emp_firstname
, emp_lastname )
VALUES
( emp_seq.nextval
, r_emp.firstname
, r_emp.lastname );
```

### UPDATE

```sql
UPDATE employees
SET    salary = salary * l_raise_factor
WHERE  department_id = l_department_id
AND    termination_date IS NULL;
```

### Blank Lines

- Max **one** blank line within a subprogram body.
- **Two** blank lines between subprograms in a package or type body.

### Table Aliases

Use **meaningful abbreviations** based on the table name (`employees emp`). Avoid arbitrary `a`, `b`, `c`.
Consistent alias length (e.g. 3 chars) is fine; clarity is the goal.

### ANSI Join Syntax

Use explicit `JOIN ... ON` syntax. Reject implicit comma joins.
Two spaces after `ON` so that `AND` conditions align with the `ON` column:

```sql
JOIN departments d
     ON  d.department_id = e.department_id
     AND d.active_flag = 'Y'
```

Join conditions should flow in the same left-to-right order as the FROM clause.

## Clarity

Use meaningful names throughout. Simplify unclear code or explain it in a comment when simplification is impossible.
