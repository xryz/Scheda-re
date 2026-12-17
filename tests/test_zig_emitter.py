"""Zig emitter: mapping checks plus the differential harness against gcc-built C."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cleartext_re import emit, parse_function
from cleartext_re.ir import RERaw, UnsafeConstruct, assign_node_ids, IRReturn
from diff_harness_zig import ZIG, compare_zig

EX = os.path.join(ROOT, "examples")


class ZigEmitter(unittest.TestCase):
    def test_wrapping_arithmetic(self):
        out = emit(parse_function("int add(int a, int b) { return a + b; }"), "zig")
        self.assertIn("fn add(a: i32, b: i32) i32", out)
        self.assertIn("(a +% b)", out)

    def test_mutated_param_is_copied_and_locals_typed(self):
        src = ("int fact(int n) { int acc = 1; while (n > 1) { acc = acc * n; n = n - 1; } "
               "return acc; }")
        out = emit(parse_function(src), "zig")
        self.assertIn("fn fact(arg_n: i32) i32", out)
        self.assertIn("var n: i32 = arg_n;", out)
        self.assertIn("var acc: i32 = 1;", out)
        self.assertIn("(acc *% n)", out)

    def test_cast_truncates_with_explicit_builtin(self):
        out = emit(parse_function("int narrow(unsigned int a) { return (unsigned char)a; }"),
                   "zig")
        self.assertIn("@as(u8, @truncate(a))", out)

    def test_division_and_remainder_use_builtins(self):
        out = emit(parse_function("int f(int a, int b) { return a / b; }"), "zig")
        self.assertIn("@divTrunc(a, b)", out)
        out = emit(parse_function("int f(int a, int b) { return a % b; }"), "zig")
        self.assertIn("@rem(a, b)", out)

    def test_raw_refuses(self):
        fn = parse_function("int f(int a) { return a; }")
        bad = IRReturn(span=fn.span, node_id="", expression=RERaw(
            span=fn.span, node_id="", why="type punning"))
        fn2 = fn.__class__(span=fn.span, node_id="", source_name="f", symbol_name="f",
                           function_id="re:f", parameters=fn.parameters,
                           body=[assign_node_ids(bad)], return_type="int32")
        with self.assertRaises(UnsafeConstruct):
            emit(fn2, "zig")


@unittest.skipUnless(ZIG, "zig not installed")
class ZigDifferential(unittest.TestCase):
    def test_examples_match_c(self):
        for f in ["add.c", "bits.c", "cast.c", "forloop.c", "div.c"]:
            p, fl, sk, n = compare_zig(os.path.join(EX, f))
            self.assertEqual(fl, 0, f)
            self.assertGreater(p, 0, f)


if __name__ == "__main__":
    unittest.main(verbosity=2)
