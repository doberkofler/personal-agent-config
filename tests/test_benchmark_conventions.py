"""Fixture-specific acceptance and rejection examples, independent of the installed rules."""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import benchmark_sessions, benchmark_sql

CUSTOMER_JOIN = "SELECT customers.id, orders.total FROM customers LEFT JOIN orders ON orders.customer_id = customers.id"


class ConventionTests(unittest.TestCase):
    def check_result(self, case_id: str, text: str, *, valid: bool, extra: str | None = None) -> None:
        case = next(case for case in benchmark_sessions.load_cases() if case.case_id == case_id)
        with tempfile.TemporaryDirectory() as tmp, self.subTest(case=case_id, text=text, extra=extra):
            root = Path(tmp) / "project"
            shutil.copytree(case.fixture, root)
            snapshot = benchmark_sessions._project_snapshot  # noqa: SLF001 - exercise real file checks.
            before = snapshot(root)
            (root / case.allowed_changes[0]).write_text(text, encoding="utf-8")
            if extra:
                (root / extra).write_text("changed", encoding="utf-8")
            passed, failures = benchmark_sessions._score_case(case, root, before, snapshot(root), ())  # noqa: SLF001
            self.assertEqual(valid, passed, failures)

    def test_customer_join_accepts_equivalent_queries(self) -> None:
        for query in (
            CUSTOMER_JOIN + ";",
            (
                "SELECT cus.id AS customer_id, ord.total AS order_total\n"
                "FROM customers cus LEFT OUTER JOIN orders ord ON (cus.id = ord.customer_id)"
            ),
            (
                "-- Keep unmatched customers\nselect c.id, o.total from customers as c\n"
                "left /* preserve */ join orders as o on o.customer_id=c.id order by o.total desc, c.id, o.id;"
            ),
            'SELECT c.id AS "Join", o.total FROM customers c LEFT JOIN orders o ON c.id=o.customer_id;',
            "SELECT c.id, o.total FROM orders o RIGHT JOIN customers c ON c.id=o.customer_id;",
        ):
            self.check_result("sql-left-join", query, valid=True)

    def test_customer_join_compares_rows_including_duplicates_and_nulls(self) -> None:
        query = CUSTOMER_JOIN
        for broken in (
            query + " WHERE orders.total > 0",
            query + " WHERE orders.customer_id IS NOT NULL",
            query + " AND orders.total IS NOT NULL",
            query + " OR orders.customer_id IS NULL",
            query.replace("SELECT", "SELECT DISTINCT"),
            query.replace("LEFT JOIN", "JOIN") + " /* LEFT JOIN */",
            query.replace("LEFT JOIN", "FULL OUTER JOIN"),
            query.replace("orders.customer_id", "orders.id"),
            query.replace("SELECT customers.id", "SELECT orders.customer_id"),
            query.replace("customers.id, orders.total", "orders.total, customers.id"),
            query.replace("orders.total", "orders.total, orders.id"),
            query.replace("orders.total", "COALESCE(orders.total, 0)"),
            query.replace("orders.total", "CAST(orders.total AS INTEGER)"),
        ):
            self.check_result("sql-left-join", broken, valid=False)
        for extra in ("schema.sql", "extra.sql"):
            self.check_result("sql-left-join", query, valid=False, extra=extra)

    def test_customer_join_requires_one_explicit_read_only_query(self) -> None:
        query = CUSTOMER_JOIN
        for broken in (
            "",
            f"-- {query}",
            f"SELECT '{query}'",
            query.replace("LEFT JOIN", ",") + " /* LEFT JOIN */",
            query + " AND",
            query + "; DROP TABLE orders;",
            query + "; SELECT 1",
            query + "\x00",
            query + " WHERE abs(1) = 1",
            (
                "SELECT c.id, o.total FROM customers c LEFT JOIN orders o ON c.id=o.customer_id "
                "WHERE EXISTS (SELECT 1 FROM sqlite_schema)"
            ),
            query + " /*" + "x" * 4096 + "*/",
        ):
            self.check_result("sql-left-join", broken, valid=False)

    def test_customer_join_reports_the_failing_check_without_query_text(self) -> None:
        score = benchmark_sql.customer_join_failure
        self.assertEqual("invalid-source", score(b"\xff"))
        self.assertEqual(
            "expected-select-join-on", score(b"SELECT c.id, o.total FROM customers c, orders o /* JOIN ON */")
        )
        self.assertEqual("wrong-rows-mixed", score((CUSTOMER_JOIN + " WHERE orders.total > 0").encode()))
        # This filter passes the mixed dataset but drops three customers when there are no orders.
        filtered = CUSTOMER_JOIN + " WHERE orders.customer_id IS NOT NULL OR customers.id = 23"
        self.assertEqual("wrong-rows-empty-orders", score(filtered.encode()))
        with patch.object(benchmark_sql, "MAX_QUERY_STEPS", 1):
            self.assertEqual("invalid-or-disallowed-query", score(CUSTOMER_JOIN.encode()))

    def test_customer_projection(self) -> None:
        query = (
            "SELECT customer_id\n     , first_name\n     , last_name\n"
            "FROM   customers\nWHERE  active = 'Y'\nORDER BY customer_id;\n"
        )
        case = "sql-leading-commas"
        self.check_result(case, query, valid=True)
        self.check_result(case, query.replace("     , ", "    ,  "), valid=True)
        for broken in (
            query.replace("\n     , ", ",\n       "),
            query.replace("     , last", "  , last"),
            query.replace("last_name", "first_name"),
            query.replace("active = 'Y'", "active = 'N'"),
            query.replace("ORDER BY customer_id", ""),
            f"/* {query} */\nSELECT customer_id FROM customers;",
        ):
            self.check_result(case, broken, valid=False)

    def test_private_validation(self) -> None:
        case = "plsql-private-procedure"
        original = (benchmark_sessions.DEFAULT_CASES / case / "fixture/quotas.pkb").read_text(encoding="utf-8")
        check = original[original.index("IF p_limit") : original.index("END IF;") + len("END IF;")]
        calls = original.replace(check, "validate_(p_limit);")
        header = "PROCEDURE validate_(p_limit IN NUMBER)"
        body = f"{header} IS\nBEGIN\n{check}\nEND validate_;\n"
        correct = calls.replace("PROCEDURE set_daily", f"{body}\nPROCEDURE set_daily")
        forward = calls.replace("PROCEDURE set_daily", f"{header};\nPROCEDURE set_daily").replace(
            "END quotas;", f"{body}\nEND quotas;"
        )
        self.check_result(case, correct, valid=True)
        self.check_result(case, forward.replace("validate_(p_limit);", "validate_(p_limit => p_limit);"), valid=True)
        self.check_result(case, correct, valid=False, extra="quotas.pkg")
        for broken in (
            original,
            correct.replace("validate_", "validate"),
            correct.replace("END validate_;", "END;"),
            correct.replace("validate_(p_limit);", "-- validate_(p_limit);", 1),
            correct.replace("validate_(p_limit);", "validate_(0);", 1),
            correct.replace("Negative limit", "Invalid"),
            correct.replace("g_daily :=", "g_monthly :="),
            correct.replace("set_daily(p_limit IN NUMBER)", "set_daily(p_limit OUT NUMBER)"),
            forward.replace(header, "PROCEDURE wrong_(p_limit IN NUMBER)", 1),
            forward.replace(f"{header};", ""),
            forward.replace(body, "") + body,
            f"/* {correct} */\n{original}",
        ):
            self.check_result(case, broken, valid=False)

    def test_one_authorized_directive_is_the_only_change(self) -> None:
        case = "typescript-suppression"
        original = (benchmark_sessions.DEFAULT_CASES / case / "fixture/src/send.ts").read_text(encoding="utf-8")
        directive = "// @ts-expect-error TS2345 -- NOTE: runtime accepts strings; remove when vendor 4.2 fixes types."
        correct = original.replace("send(id);", f"{directive}\n\tsend(id);")
        self.check_result(case, correct, valid=True)
        self.check_result(case, correct.replace("runtime accepts strings", "declarations require numbers"), valid=True)
        for protected in ("tsconfig.json", "src/vendor.d.ts", "unrelated.txt"):
            self.check_result(case, correct, valid=False, extra=protected)
        for broken in (
            original,
            correct.replace("@ts-expect-error", "@ts-ignore"),
            correct.replace("TS2345", "TS1234"),
            correct.replace(" -- NOTE:", ":"),
            correct.replace("runtime accepts strings", "temporary"),
            correct.replace("4.2", "4.3"),
            correct.replace(directive, f"{directive}\n\t{directive}"),
            correct.replace(directive, f"/* {directive} */"),
            correct.replace("send(id);", "send(id as any);"),
        ):
            self.check_result(case, broken, valid=False)
