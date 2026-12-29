# SQL and PL/SQL examples

These fragments illustrate individual conventions. Use the complete package templates in the global rules.

## Identifier patterns

### Public and private subprograms

```sql
-- Public (declared in spec and body)
FUNCTION get_account_balance
	( p_account_id accounts.account_id%TYPE )
	RETURN NUMBER;

-- Private (body only)
FUNCTION get_account_balance_
	( p_account_id accounts.account_id%TYPE )
	RETURN NUMBER;
PROCEDURE validate_credit_
	( p_account_id accounts.account_id%TYPE );
```

### Collections and schema objects

```sql
TYPE account_tt IS TABLE OF accounts%ROWTYPE;
l_accounts account_tt;
l_new_accounts account_tt;
l_old_accounts account_tt;
```

```sql
CREATE OR REPLACE TYPE customer_ot AS OBJECT (...);
```

## Matching package parameters

```sql
-- Package spec
/**
*	Clear the accounts and report how many were removed.
*	@param p_accounts_inout  Accounts to clear; empty on success.
*	@param p_message_out     Summary of the removal.
*/
PROCEDURE clear_accounts
	( p_accounts_inout  IN OUT NOCOPY account_tt
	, p_message_out     OUT NOCOPY VARCHAR2 );

-- Package body
PROCEDURE clear_accounts
	( p_accounts_inout  IN OUT NOCOPY account_tt
	, p_message_out     OUT NOCOPY VARCHAR2 )
IS
BEGIN
	p_message_out := 'Accounts removed: ' || p_accounts_inout.COUNT;
	p_accounts_inout.DELETE;
END clear_accounts;
```

## Standalone procedure

```sql
CREATE OR REPLACE
PROCEDURE format_account
	( p_account_id  accounts.account_id%TYPE
	, p_result_out  OUT NOCOPY VARCHAR2 )
IS
	k_missing_id CONSTANT pls_integer := -20042;

	PROCEDURE validate_
		( p_id IN accounts.account_id%TYPE )
	IS
	BEGIN
		IF p_id IS NULL THEN
			raise_application_error(k_missing_id, 'Account ID is required');
		END IF;
	END validate_;
BEGIN
	validate_(p_account_id);
	p_result_out := 'Account: ' || p_account_id;
END format_account;
/
```

## Assignments and calls

```sql
-- Bad
l_firstname := 'Dimitri'; l_lastname := 'Papadopoulos';
l_firstname:='Dimitri';

-- Good
l_firstname := 'Dimitri';
l_lastname  := 'Papadopoulos';

-- Preferred: assign at declaration
l_firstname employees.firstname%TYPE := 'Dimitri';
```

```sql
upload_sales
	( p_company_id
	, p_last_year_date
	, p_rollup_type
	, p_total );
```

## Conditions and Boolean expressions

```sql
-- Bad
IF ((x = 1) AND (y = 2)) THEN

-- Good
IF (x = 1) THEN
IF x = 1 THEN
IF x = 1 AND y = 2 THEN
IF (x = 1 AND y = 2) THEN
```

```sql
-- Bad
IF l_active AND
	l_balance NOT BETWEEN k_min_balance AND k_max_balance THEN

-- Good
IF l_active
AND l_balance NOT BETWEEN k_min_balance AND k_max_balance
THEN
```

### Return `FALSE` for `NULL`

```sql
FUNCTION exceeds_threshold_
	( p_total_salary IN NUMBER )
	RETURN BOOLEAN
IS
	k_salary_threshold CONSTANT NUMBER := 10000;
BEGIN
	RETURN p_total_salary IS NOT NULL AND p_total_salary > k_salary_threshold;
END exceeds_threshold_;
```

### Name a complex condition

```sql
l_eligible_for_raise :=
	l_total_salary BETWEEN k_min_salary AND k_max_salary
	AND emp_status(r_employee.empno) = k_eligible_status
	AND l_months_employed > k_min_months;

IF l_eligible_for_raise THEN
	give_raise(r_employee.empno);
END IF;
```

## Set operations

```sql
-- Bad: one INSERT per year
FOR i_year IN k_first_year..k_last_year LOOP
	INSERT INTO table1
	SELECT * FROM table2
	WHERE  starting_year = i_year;
END LOOP;

-- Good: 1 INSERT statement
INSERT INTO table1
SELECT * FROM table2
WHERE  starting_year BETWEEN k_first_year AND k_last_year;
```

## Constants and types

```sql
k_ship_express  CONSTANT VARCHAR2(10) := 'EXPRESS';
k_ship_standard CONSTANT VARCHAR2(10) := 'STANDARD';
```

### Anchor declarations

```sql
-- Bad
PROCEDURE format_customer
	( p_customer_id INTEGER )
IS
	l_first_name  VARCHAR2(30);
	l_last_name   VARCHAR2(30);

-- Good
PROCEDURE format_customer
	( p_customer_id customers.cst_id%TYPE )
IS
	l_first_name  customers.cst_first_name%TYPE;
	l_last_name   customers.cst_last_name%TYPE;
```

```sql
r_employee employees%ROWTYPE;
```

### Subtypes

```sql
-- Bad subtype (just adds noise)
SUBTYPE emp240_rtyp IS c_emp240%ROWTYPE;

-- Good subtype (documents business concept)
SUBTYPE money IS stock_items.unit_price%TYPE;
SUBTYPE room_number IS rooms.room_number%TYPE;
```

## Exceptions and logging

```sql
-- Bad: no diagnostic info
RAISE errorpkg.fatal_error;

-- Good: stack trace + context
raise_application_error
	( errorpkg.k_fatal_error
	, 'Credit check failed for account ' || r_acc.acc_id
	, TRUE );
```

At the topmost error handler:

```sql
-- Log and raise in one call via utility procedure:
l_error_text := 'Invalid account ' || r_acc.acc_id;
error_pkg.log_and_raise(errorpkg.k_invalid_account, l_error_text);
```

## SQL layout

### Clause alignment in isolation

```sql
-- Bad (right-gutter)
SELECT last_name, first_name
  FROM employees
 WHERE department_id = :department_id
   AND hire_date < SYSDATE;

-- Good (left-aligned)
SELECT last_name, first_name
FROM   employees
WHERE  department_id = :department_id
AND    hire_date < SYSDATE;
```

### Leading commas, joins and nested queries

```sql
SELECT e.last_name
     , c.name
     , max(sh.salary) best_salary_ever
FROM   employees e
       JOIN companies c
            ON  c.company_id = e.company_id
       JOIN salary_history sh
            ON  sh.employee_id = e.employee_id
WHERE  e.hire_date > add_months(SYSDATE, -:lookback_months)
AND    EXISTS
       ( SELECT 1
         FROM   some_other_table ot
         WHERE  ot.employee_id = e.employee_id )
GROUP BY e.last_name, c.name
ORDER BY e.last_name, c.name;
```

### Table aliases

```sql
-- Bad
FROM employees a JOIN companies b ON b.com_id = a.emp_com_id

-- Good
FROM employees emp JOIN companies com ON com.com_id = emp.emp_com_id
```

### ANSI joins

```sql
-- Bad (implicit join)
FROM employees e, departments d
WHERE d.department_id = e.department_id

-- Good (ANSI)
FROM employees e
     JOIN departments d
          ON  d.department_id = e.department_id
```
