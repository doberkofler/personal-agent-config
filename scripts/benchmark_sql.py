"""Score the customer join against disposable SQLite databases."""

import re
import sqlite3
from collections import Counter
from contextlib import closing

MAX_QUERY_BYTES = 4096
MAX_QUERY_STEPS = 10_000

_CUSTOMERS = ((7,), (11,), (19,), (23,))
# The first order ID deliberately matches a different customer. The last two orders have no customer.
_ORDERS = (
    (11, 7, 5),
    (52, 7, 5),
    (53, 7, None),
    (54, 7, 12.5),
    (55, 11, 0),
    (56, 19, -2),
    (57, None, 77),
    (58, 99, 42),
)
_SCENARIOS = (
    ("mixed", _CUSTOMERS, _ORDERS, ((7, 5), (7, 5), (7, None), (7, 12.5), (11, 0), (19, -2), (23, None))),
    ("empty-orders", _CUSTOMERS, (), ((7, None), (11, None), (19, None), (23, None))),
    ("empty-customers", (), _ORDERS, ()),
)

# Only look for syntax outside comments, string literals and quoted identifiers.
_NON_CODE = re.compile(r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|`(?:``|[^`])*`|\[[^]]*]""", re.DOTALL)


def _explicit_join(query: str) -> bool:
    tokens = re.findall(r"[\w$]+|\S", _NON_CODE.sub(" ", query).upper())
    return (
        tokens[:1] == ["SELECT"]
        and tokens.count("SELECT") == 1
        and tokens.count("JOIN") == 1
        and "ON" in tokens[tokens.index("JOIN") + 1 :]
    )


def _authorize(action: int, table: str | None, _column: str | None, database: str | None, _source: str | None) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and database == "main" and table in ("customers", "orders"):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _restrict(db: sqlite3.Connection) -> None:
    db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE)
    db.execute("PRAGMA query_only = ON")
    db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0)
    # This limit also applies to ORDER BY terms. The row comparison checks the exact projection.
    db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 16)
    db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 1)
    db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 32)
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8192)
    db.set_authorizer(_authorize)
    db.set_progress_handler(lambda: 1, MAX_QUERY_STEPS)


def customer_join_failure(source: bytes) -> str | None:
    """Return a sanitized failure reason. Let database setup errors invalidate the measurement."""
    if len(source) > MAX_QUERY_BYTES or b"\0" in source:
        return "invalid-source"
    try:
        query = source.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "invalid-source"
    if not _explicit_join(query):
        return "expected-select-join-on"

    for name, customers, orders, expected in _SCENARIOS:
        with closing(sqlite3.connect(":memory:")) as db:
            # Only trusted fixture data reaches the writable connection. Never execute the submitted schema.
            db.execute("PRAGMA temp_store = MEMORY")
            db.execute("CREATE TABLE customers (id NUMBER PRIMARY KEY)")
            db.execute("CREATE TABLE orders (id NUMBER PRIMARY KEY, customer_id NUMBER, total NUMBER)")
            db.executemany("INSERT INTO customers VALUES (?)", customers)
            db.executemany("INSERT INTO orders VALUES (?, ?, ?)", orders)
            _restrict(db)
            try:
                # One extra row is enough to detect surplus results, even for an empty expected set.
                rows = db.execute(query).fetchmany(len(expected) + 1)
            except sqlite3.Error:
                return "invalid-or-disallowed-query"
            if Counter(rows) != Counter(expected):
                return f"wrong-rows-{name}"
    return None
