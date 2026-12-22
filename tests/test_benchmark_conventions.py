"""Fixture-specific acceptance and rejection examples, independent of the installed rules."""

import shutil
import tempfile
import unittest
from pathlib import Path

from scripts import benchmark_sessions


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
