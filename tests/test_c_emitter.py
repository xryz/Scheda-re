"""C emitter + differential harness: the reimplementation compiled next to the original."""
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from cleartext_re import emit, parse_function
from cleartext_re.ir import RERaw, UnsafeConstruct, assign_node_ids, IRReturn
from diff_harness import compare

EX = os.path.join(ROOT, "examples")


class CEmitter(unittest.TestCase):
    def test_widths_are_fixed_width_types(self):
        src = "unsigned int f(unsigned int a) { return a + 1; }"
        out = emit(parse_function(src), "c")
        self.assertIn("uint32_t f(uint32_t a)", out)
        self.assertIn("return (a + 1);", out)

    def test_control_flow(self):
        src = "int f(int a) { while (a > 0) { a = a - 1; } return a; }"
        out = emit(parse_function(src), "c")
        self.assertIn("while ((a > 0))", out)
        self.assertIn("return a;", out)

    def test_raw_refuses(self):
        fn = parse_function("int f(int a) { return a; }")
        bad = IRReturn(span=fn.span, node_id="", expression=RERaw(
            span=fn.span, node_id="", why="type punning"))
        fn2 = fn.__class__(
            span=fn.span, node_id="", source_name="f", symbol_name="f",
            function_id="re:f", parameters=fn.parameters,
            body=[assign_node_ids(bad)], return_type="int32")
        with self.assertRaises(UnsafeConstruct):
            emit(fn2, "c")

    @unittest.skipUnless(shutil.which("gcc"), "gcc not available")
    def test_differential_examples(self):
        files = ["add.c", "div.c", "mod.c", "wrapu.c", "bits.c", "logic.c", "ifelse.c"]
        for f in files:
            passed, failed, skipped, total = compare(os.path.join(EX, f))
            self.assertEqual(failed, 0, f"{f}: {failed} mismatched of {total}")
            self.assertGreater(passed, 0, f"{f}: no cases ran")

    @unittest.skipUnless(shutil.which("gcc"), "gcc not available")
    def test_differential_factorial(self):
        passed, failed, skipped, total = compare(os.path.join(EX, "fact.c"))
        self.assertEqual(failed, 0)
        self.assertGreaterEqual(passed, 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
