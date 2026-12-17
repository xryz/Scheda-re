"""The vertical slice: C -> core-envelope IR -> python, executed and checked.

Also pins the rebase: lifted nodes ARE the core's `cleartext.ir` nodes where the core's
meaning is exact, and RE extension nodes only where it is not.
"""
import json
import sys
import unittest

sys.path.insert(0, "/opt/cleartext-re")
from cleartext_re import emit, parse_function, serialize_function
from cleartext_re.ir import (
    RERaw, REWhile, UnsafeConstruct, assign_node_ids,
    IRBinary, IRFunction, IRIf, IRReturn,
)


def run_py(src: str, fn_name: str, *args):
    ns = {}
    exec(emit(parse_function(src), "python"), ns)
    return ns[fn_name](*args)


ADD = "int add(int a, int b) { return a + b; }"
FACT = "int fact(int n) { int acc = 1; while (n > 1) { acc = acc * n; n = n - 1; } return acc; }"


class Slice(unittest.TestCase):
    def test_add(self):
        self.assertEqual(run_py(ADD, "add", 2, 3), 5)

    def test_factorial(self):
        self.assertEqual(run_py(FACT, "fact", 5), 120)

    def test_width_is_kept(self):
        # int32 wraps: 2147483647 + 1 -> -2147483648, not Python's unbounded 2147483648
        src = "int bump(int a) { return a + 1; }"
        self.assertEqual(run_py(src, "bump", 2147483647), -2147483648)

    def test_unsigned_width_is_kept(self):
        src = "unsigned int wrapu(unsigned int a) { return a + 1; }"
        self.assertEqual(run_py(src, "wrapu", 4294967295), 0)

    def test_zig_emits_wrapping(self):
        # Zig is implemented now (S3): the same add emits wrapping arithmetic.
        out = emit(parse_function(ADD), "zig")
        self.assertIn("fn add(a: i32, b: i32) i32", out)
        self.assertIn("+%", out)


class Rebase(unittest.TestCase):
    def test_nodes_are_core_nodes_where_exact(self):
        import cleartext.ir as core
        fn = parse_function(ADD)
        self.assertIsInstance(fn, IRFunction)          # the core's class, not a copy
        self.assertIsInstance(fn, core.IRFunction)
        self.assertIsInstance(fn.body[0], core.IRReturn)
        self.assertIsInstance(fn.body[0].expression, core.IRBinary)
        self.assertIsInstance(fn.parameters[0], core.IRParameter)

    def test_extension_node_where_core_would_change_meaning(self):
        # `/` and `%` have different meaning in C; they must not become core IRBinary
        fn = parse_function("int m(int a, int b) { return a % b; }")
        self.assertNotIsInstance(fn.body[0].expression, IRBinary)

    def test_spans_and_ids_follow_the_core_scheme(self):
        fn = parse_function(FACT)
        self.assertEqual(fn.span.line, 1)
        self.assertEqual(fn.span.column, 1)
        self.assertTrue(fn.node_id.startswith("ir:REFunction:1:1:"))
        loop = fn.body[1]
        self.assertIsInstance(loop, REWhile)
        self.assertEqual(loop.span.line, 1)
        self.assertTrue(loop.node_id)

    def test_multiline_span_lines(self):
        src = "int f(int a) {\n  return a;\n}\n"
        fn = parse_function(src)
        self.assertEqual(fn.body[0].span.line, 2)
        self.assertEqual(fn.body[0].span.column, 3)

    def test_serialization_uses_core_envelope(self):
        fn = parse_function(ADD)
        payload = serialize_function(fn)
        self.assertEqual(payload["kind"], "function")
        self.assertIn("node_id", payload)
        self.assertEqual(set(payload["span"]), {"line", "column", "length"})
        json.dumps(payload)  # must be JSON-serializable
        self.assertEqual(payload["return_type"], "int32")

    def test_raw_refuses_to_emit(self):
        fn = parse_function(ADD)
        raw = RERaw(span=fn.span, node_id="x", why="type punning")
        bad = assign_node_ids(IRReturn(span=fn.span, node_id="", expression=raw))
        with self.assertRaises(UnsafeConstruct):
            emit(parse_function("int f(int a) { return a; }").__class__(
                span=fn.span, node_id="", source_name="f", symbol_name="f",
                function_id="re:f",
                parameters=parse_function(ADD).parameters[:1],
                body=[bad],
            ), "python")


class CSemantics(unittest.TestCase):
    def test_integer_division_truncates_toward_zero(self):
        src = "int t(int a, int b) { return a / b; }"
        self.assertEqual(run_py(src, "t", -7, 2), -3)
        self.assertEqual(run_py(src, "t", 7, -2), -3)
        self.assertEqual(run_py(src, "t", 7, 2), 3)

    def test_remainder_keeps_dividend_sign(self):
        src = "int r(int a, int b) { return a % b; }"
        self.assertEqual(run_py(src, "r", -7, 2), -1)   # Python gives 1
        self.assertEqual(run_py(src, "r", 7, -2), 1)

    def test_logical_ops_yield_int(self):
        src = "int both(int a, int b) { return a && b; }"
        self.assertEqual(run_py(src, "both", 5, 3), 1)
        self.assertEqual(run_py(src, "both", 5, 0), 0)

    def test_not_yields_int(self):
        src = "int n(int a) { return !a; }"
        self.assertEqual(run_py(src, "n", 0), 1)
        self.assertEqual(run_py(src, "n", 7), 0)

    def test_narrowing_return_truncates_to_declared_type(self):
        src = "unsigned char f(int a) { return a; }"
        self.assertEqual(run_py(src, "f", 300), 44)


if __name__ == "__main__":
    unittest.main(verbosity=2)
