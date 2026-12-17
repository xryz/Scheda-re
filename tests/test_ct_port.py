"""The `.ct` port: syntax.ct compiled by the core compiler must match the Python implementation."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from ct_port_harness import (check_emit_expr, check_emit_func, check_emit_stmt,  # noqa: E402
                              check_emit_tail, check_expr, check_func, check_lexer,
                              check_stmts, check_syntax, check_types)


class CtPort(unittest.TestCase):
    def test_syntax_matches_python(self):
        passed, failed = check_syntax(os.path.join(ROOT, "ct_port", "syntax.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_lexer_matches_python(self):
        passed, failed = check_lexer(os.path.join(ROOT, "ct_port", "lexer.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 30)

    def test_emit_stmt_matches_python(self):
        passed, failed = check_emit_stmt(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_expr_matches_python(self):
        passed, failed = check_expr(os.path.join(ROOT, "ct_port", "expr.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 20)

    def test_stmts_matches_python(self):
        passed, failed = check_stmts(os.path.join(ROOT, "ct_port", "stmts.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 9)

    def test_func_matches_python(self):
        matched, failed, unported = check_func(os.path.join(ROOT, "ct_port", "func.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(matched, 16)
        self.assertEqual(matched + unported, 31)

    def test_emit_expr_matches_python(self):
        passed, failed = check_emit_expr(os.path.join(ROOT, "ct_port", "emit_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 30)

    def test_emit_stmt_matches_python(self):
        passed, failed = check_emit_stmt(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_types_matches_python(self):
        passed, failed, _skipped = check_types(os.path.join(ROOT, "ct_port", "types.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 20)

    def test_stmts_matches_python(self):
        passed, failed = check_stmts(os.path.join(ROOT, "ct_port", "stmts.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 9)

    def test_func_matches_python(self):
        matched, failed, unported = check_func(os.path.join(ROOT, "ct_port", "func.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(matched, 16)
        self.assertEqual(matched + unported, 31)

    def test_emit_expr_matches_python(self):
        passed, failed = check_emit_expr(os.path.join(ROOT, "ct_port", "emit_expr.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 30)

    def test_emit_stmt_matches_python(self):
        passed, failed = check_emit_stmt(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 60)

    def test_emit_tail_matches_python(self):
        passed, failed = check_emit_tail(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)

    def test_emit_func_matches_python(self):
        passed, failed = check_emit_func(os.path.join(ROOT, "ct_port", "emit_stmt.ct"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 25)


if __name__ == "__main__":
    unittest.main()
